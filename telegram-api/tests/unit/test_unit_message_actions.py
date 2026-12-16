"""Telegram'sız birim testleri: mesaj edit/delete/react (senkron uçlar).

Gerçek Telegram bağlantısı YOKTUR. `TelegramManager` `object.__new__` ile minimal
kurulur; `get_client`/`resolve_entity` sahte istemciyle değiştirilir.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from telethon import errors, functions, types

from tgapi.api.router import build_router
from tgapi.api.schemas.message_actions import (
    DeleteMessageRequest,
    EditMessageRequest,
    ReactMessageRequest,
    normalize_reaction_emoji,
)
from tgapi.domain.errors import ApiError
from tgapi.services import message_service
from tgapi.telegram import manager as tm
from tgapi.telegram.manager import TelegramManager

pytestmark = [pytest.mark.unit]

USER_ENTITY = types.User(id=777, first_name="Kullanici", username="kullanici")
CHAT_PROFILE = {
    "id": 777,
    "title": "Kullanici",
    "type": "user",
    "username": "kullanici",
    "is_forum": False,
}
INPUT_PEER = SimpleNamespace(_marker="input-peer")


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _manager(monkeypatch, client, *, entity=USER_ENTITY, max_flood_wait_s=5):
    manager = object.__new__(TelegramManager)
    manager.config = SimpleNamespace(max_flood_wait_s=max_flood_wait_s)

    async def get_client(account):
        return client

    async def resolve_entity(account, target):
        return entity

    monkeypatch.setattr(manager, "get_client", get_client)
    monkeypatch.setattr(manager, "resolve_entity", resolve_entity)
    return manager


class FakeClient:
    def __init__(self, *, edit_error=None, delete_error=None, react_error=None):
        self.edit_error = edit_error
        self.delete_error = delete_error
        self.react_error = react_error
        self.edit_calls = []
        self.delete_calls = []
        self.input_calls = []
        self.requests = []
        self.react_calls = 0

    async def edit_message(self, entity, message_id, text, parse_mode=None):
        self.edit_calls.append(
            {
                "entity": entity,
                "message_id": message_id,
                "text": text,
                "parse_mode": parse_mode,
            }
        )
        if self.edit_error is not None:
            raise self.edit_error
        return SimpleNamespace(id=message_id)

    async def delete_messages(self, entity, message_ids, revoke=True):
        self.delete_calls.append({"entity": entity, "message_ids": message_ids, "revoke": revoke})
        if self.delete_error is not None:
            raise self.delete_error
        return SimpleNamespace()

    async def get_input_entity(self, entity):
        self.input_calls.append(entity)
        return INPUT_PEER

    async def __call__(self, request):
        self.react_calls += 1
        if self.react_error is not None:
            error = self.react_error
            if isinstance(error, list):
                # Sıralı hatalar (ör. flood retry): son çağrıda başarı.
                index = min(self.react_calls - 1, len(error) - 1)
                if index < len(error) and error[index] is not None:
                    raise error[index]
            else:
                raise error
        self.requests.append(request)
        return SimpleNamespace()


def _fake_manager():
    class FakeManager:
        default_account = "test"
        calls: list[tuple] = []

        def is_known(self, account):
            return account == "test"

        def account_ids(self):
            return ["test"]

        async def edit_message(self, account, target, message_id, **kwargs):
            self.calls.append(("edit", account, target, message_id, kwargs))
            return {"chat": CHAT_PROFILE, "message_id": message_id}

        async def delete_message(self, account, target, message_id, **kwargs):
            self.calls.append(("delete", account, target, message_id, kwargs))
            return {"chat": CHAT_PROFILE, "message_id": message_id, "revoke": kwargs.get("revoke", True)}

        async def react_message(self, account, target, message_id, **kwargs):
            self.calls.append(("react", account, target, message_id, kwargs))
            return {"chat": CHAT_PROFILE, "message_id": message_id}

    return FakeManager()


# ---------------------------------------------------------------------------
# Emoji doğrulama
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("👍", "👍"),
        (" ❤️ ", "❤️"),
        ("👍🏽", "👍🏽"),
        ("🇹🇷", "🇹🇷"),
        ("1️⃣", "1️⃣"),
        ("👨‍👩‍👧‍👦", "👨‍👩‍👧‍👦"),
        ("👩‍❤️‍💋‍👨", "👩‍❤️‍💋‍👨"),
        ("🏳️‍🌈", "🏳️‍🌈"),
        ("👨‍⚕️", "👨‍⚕️"),
        ("🐻‍❄️", "🐻‍❄️"),
        ("🫱🏻‍🫲🏽", "🫱🏻‍🫲🏽"),
        ("🐈‍⬛", "🐈‍⬛"),
        ("🏃‍♀️", "🏃‍♀️"),
        ("👩🏻‍❤️‍💋‍👨🏿", "👩🏻‍❤️‍💋‍👨🏿"),
    ],
)
def test_normalize_reaction_emoji_valid(raw, expected):
    assert normalize_reaction_emoji(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "👍👍",
        "👍 👍",
        "ok",
        "abc👍",
        "🇹",
        "🇹🇷🇹🇷",
        "👍\u0000",
        "😀😀😀😀😀😀😀😀😀",
        "‍👍",
        "😀\u200d😀",
        "👍🏻🏽",
        "👍🏽🏻",
        "👍\u200d🏽",
        "😀\u200d😀\u200d😀",
        "🐻\u200d🔥",
        "👨\u200d🌈",
    ],
)
def test_normalize_reaction_emoji_invalid(raw):
    with pytest.raises(ValueError):
        normalize_reaction_emoji(raw)


def test_react_schema_rejects_invalid_emoji():
    with pytest.raises(ValidationError):
        ReactMessageRequest(target="me", message_id=1, emoji="👍👍")
    with pytest.raises(ValidationError):
        ReactMessageRequest(target="me", message_id=1, emoji="not-emoji")
    with pytest.raises(ValidationError):
        ReactMessageRequest(target="me", message_id=1, emoji="😀\u200d😀")
    with pytest.raises(ValidationError):
        ReactMessageRequest(target="me", message_id=1, emoji="👍🏻🏽")
    with pytest.raises(ValidationError):
        ReactMessageRequest(target="me", message_id=1, emoji="🐻\u200d🔥")
    with pytest.raises(ValidationError):
        ReactMessageRequest(target="me", message_id=1, emoji="👨\u200d🌈")


def test_react_schema_empty_emoji_normalizes_to_none():
    body = ReactMessageRequest(target="me", message_id=1, emoji="  ")
    assert body.emoji is None
    assert body.big is False


def test_edit_schema_validation_and_extra_forbid():
    body = EditMessageRequest(
        account="test",
        target="me",
        message_id=42,
        text="yeni metin",
        parse_mode="html",
    )
    assert body.parse_mode == "html"
    with pytest.raises(ValidationError):
        EditMessageRequest(target="me", message_id=42, text="")
    with pytest.raises(ValidationError):
        EditMessageRequest(target="me", message_id=42, text="x", parse_mode="markdownv2")
    with pytest.raises(ValidationError):
        EditMessageRequest(target="me", message_id=42, text="x", bilinmeyen=1)


def test_delete_schema_defaults_revoke_true():
    body = DeleteMessageRequest(target="me", message_id=42)
    assert body.revoke is True
    with pytest.raises(ValidationError):
        DeleteMessageRequest(target="me", message_id=42, extra_field=True)


def test_message_id_out_of_range_accepted_by_schema_for_404_guard():
    # 32-bit guard Pydantic'te değil, RPC öncesi manager'da 404 MESSAGE_NOT_FOUND üretir.
    body = EditMessageRequest(target="me", message_id=2_147_483_648, text="x")
    assert body.message_id == 2_147_483_648


# ---------------------------------------------------------------------------
# Servis use-case'leri
# ---------------------------------------------------------------------------
def test_service_edit_message_normalizes_target_and_passes_fields():
    manager = _fake_manager()
    body = EditMessageRequest(
        account=None,
        target="me",
        message_id=42,
        text="düzeltildi",
        parse_mode="md",
    )
    data = asyncio.run(message_service.edit_message(manager, body))
    assert manager.calls == [("edit", "test", "me", 42, {"text": "düzeltildi", "parse_mode": "md"})]
    assert data == {
        "account": "test",
        "chat": CHAT_PROFILE,
        "message_id": 42,
        "edited": True,
    }


def test_service_delete_message_passes_revoke_and_returns_deleted():
    manager = _fake_manager()
    body = DeleteMessageRequest(account="test", target=" -100123 ", message_id=42, revoke=False)
    data = asyncio.run(message_service.delete_message(manager, body))
    assert manager.calls == [("delete", "test", "-100123", 42, {"revoke": False})]
    assert data == {
        "account": "test",
        "chat": CHAT_PROFILE,
        "message_id": 42,
        "deleted": True,
        "revoke": False,
    }


def test_service_react_message_sets_emoji():
    manager = _fake_manager()
    body = ReactMessageRequest(account="test", target="@kullanici", message_id=42, emoji="👍", big=True)
    data = asyncio.run(message_service.react_message(manager, body))
    assert manager.calls == [("react", "test", "@kullanici", 42, {"emoji": "👍", "big": True})]
    assert data == {
        "account": "test",
        "chat": CHAT_PROFILE,
        "message_id": 42,
        "reacted": True,
        "emoji": "👍",
    }


@pytest.mark.parametrize("raw_emoji", [None, "", "   "])
def test_service_react_message_clears_reaction(raw_emoji):
    manager = _fake_manager()
    body = ReactMessageRequest(account="test", target="me", message_id=42, emoji=raw_emoji)
    data = asyncio.run(message_service.react_message(manager, body))
    assert manager.calls == [("react", "test", "me", 42, {"emoji": None, "big": False})]
    assert data["reacted"] is False
    assert data["emoji"] is None


def test_service_react_message_revalidates_bypassed_emoji_without_rpc():
    manager = _fake_manager()
    body = ReactMessageRequest.model_construct(
        account="test", target="me", message_id=42, emoji="👍👍", big=False
    )
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(message_service.react_message(manager, body))
    err = excinfo.value
    assert err.code == "VALIDATION_ERROR"
    assert err.status_code == 422
    assert err.details == {"field": "emoji"}
    assert manager.calls == []


def test_service_unknown_account_is_404():
    manager = _fake_manager()
    body = EditMessageRequest(account="yok", target="me", message_id=42, text="x")
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(message_service.edit_message(manager, body))
    err = excinfo.value
    assert err.code == "ACCOUNT_UNKNOWN"
    assert err.status_code == 404
    assert manager.calls == []


def test_service_invalid_target_is_400():
    manager = _fake_manager()
    body = DeleteMessageRequest(account="test", target="gecersiz hedef", message_id=42)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(message_service.delete_message(manager, body))
    err = excinfo.value
    assert err.code == "TARGET_INVALID"
    assert err.status_code == 400
    assert manager.calls == []


# ---------------------------------------------------------------------------
# TelegramManager: guard ve Telethon çağrıları
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_id", [0, -1, 2_147_483_648, 9_999_999_999])
def test_manager_edit_delete_react_reject_out_of_range_id_without_rpc(monkeypatch, bad_id):
    client = FakeClient()
    manager = _manager(monkeypatch, client)
    for call in (
        lambda: manager.edit_message("test", "me", bad_id, text="x"),
        lambda: manager.delete_message("test", "me", bad_id),
        lambda: manager.react_message("test", "me", bad_id, emoji="👍"),
    ):
        with pytest.raises(ApiError) as excinfo:
            asyncio.run(call())
        err = excinfo.value
        assert err.code == "MESSAGE_NOT_FOUND"
        assert err.status_code == 404
        assert err.retryable is False
        assert err.details == {"chat": "me", "message_id": bad_id}
    assert client.edit_calls == []
    assert client.delete_calls == []
    assert client.requests == []
    assert client.input_calls == []


def test_manager_edit_message_calls_telethon_with_parse_mode(monkeypatch):
    client = FakeClient()
    manager = _manager(monkeypatch, client)
    data = asyncio.run(
        manager.edit_message("test", "me", 42, text="<b>yeni</b>", parse_mode="html")
    )
    assert client.edit_calls == [
        {"entity": USER_ENTITY, "message_id": 42, "text": "<b>yeni</b>", "parse_mode": "html"}
    ]
    assert data == {"chat": CHAT_PROFILE, "message_id": 42}


def test_manager_delete_message_calls_telethon_with_revoke(monkeypatch):
    client = FakeClient()
    manager = _manager(monkeypatch, client)
    data = asyncio.run(manager.delete_message("test", "me", 42, revoke=False))
    assert client.delete_calls == [
        {"entity": USER_ENTITY, "message_ids": [42], "revoke": False}
    ]
    assert data == {"chat": CHAT_PROFILE, "message_id": 42, "revoke": False}


def test_manager_react_message_builds_send_reaction_request(monkeypatch):
    client = FakeClient()
    manager = _manager(monkeypatch, client)
    data = asyncio.run(manager.react_message("test", "me", 42, emoji="👍", big=True))
    assert client.input_calls == [USER_ENTITY]
    assert len(client.requests) == 1
    req = client.requests[0]
    assert isinstance(req, functions.messages.SendReactionRequest)
    assert req.peer is INPUT_PEER
    assert req.msg_id == 42
    assert req.big is True
    assert len(req.reaction) == 1
    assert isinstance(req.reaction[0], types.ReactionEmoji)
    assert req.reaction[0].emoticon == "👍"
    assert data == {
        "chat": CHAT_PROFILE,
        "message_id": 42,
        "reacted": True,
        "emoji": "👍",
    }


@pytest.mark.parametrize("emoji", [None, "", "   "])
def test_manager_react_message_empty_emoji_clears_reaction(monkeypatch, emoji):
    client = FakeClient()
    manager = _manager(monkeypatch, client)
    data = asyncio.run(manager.react_message("test", "me", 42, emoji=emoji, big=False))
    req = client.requests[0]
    assert isinstance(req, functions.messages.SendReactionRequest)
    assert req.msg_id == 42
    assert req.big is False
    assert req.reaction == []
    assert data == {
        "chat": CHAT_PROFILE,
        "message_id": 42,
        "reacted": False,
        "emoji": None,
    }


# ---------------------------------------------------------------------------
# Hata eşlemesi
# ---------------------------------------------------------------------------
def test_manager_edit_message_id_invalid_maps_to_message_id_invalid(monkeypatch):
    client = FakeClient(edit_error=errors.MessageIdInvalidError(request=None))
    manager = _manager(monkeypatch, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.edit_message("test", "me", 42, text="x"))
    err = excinfo.value
    assert err.code == "MESSAGE_ID_INVALID"
    assert err.status_code == 400
    assert err.retryable is False


def test_manager_edit_not_modified_is_idempotent_success(monkeypatch):
    client = FakeClient(edit_error=errors.MessageNotModifiedError(request=None))
    manager = _manager(monkeypatch, client)
    data = asyncio.run(manager.edit_message("test", "me", 42, text="aynı"))
    assert data == {"chat": CHAT_PROFILE, "message_id": 42}


def test_manager_edit_parse_value_error_maps_to_validation_error(monkeypatch):
    client = FakeClient(edit_error=ValueError('Unexpected end tag at byte offset 7 ("<b></b>")'))
    manager = _manager(monkeypatch, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.edit_message("test", "me", 42, text="<b></b>", parse_mode="html"))
    err = excinfo.value
    assert err.code == "VALIDATION_ERROR"
    assert err.status_code == 422
    assert err.retryable is False
    assert err.details["field"] == "text"
    assert client.edit_calls == [
        {"entity": USER_ENTITY, "message_id": 42, "text": "<b></b>", "parse_mode": "html"}
    ]


def test_manager_edit_author_required_maps_to_forbidden(monkeypatch):
    client = FakeClient(edit_error=errors.MessageAuthorRequiredError(request=None))
    manager = _manager(monkeypatch, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.edit_message("test", "me", 42, text="x"))
    err = excinfo.value
    assert err.code == "FORBIDDEN"
    assert err.status_code == 403
    assert err.retryable is False


def test_manager_delete_write_forbidden_maps_to_chat_write_forbidden(monkeypatch):
    client = FakeClient(delete_error=errors.ChatWriteForbiddenError(request=None))
    manager = _manager(monkeypatch, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.delete_message("test", "me", 42))
    err = excinfo.value
    assert err.code == "CHAT_WRITE_FORBIDDEN"
    assert err.status_code == 403
    assert err.retryable is False


def test_manager_delete_forbidden_maps_to_chat_write_forbidden(monkeypatch):
    client = FakeClient(delete_error=errors.MessageDeleteForbiddenError(request=None))
    manager = _manager(monkeypatch, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.delete_message("test", "me", 42))
    err = excinfo.value
    assert err.code == "CHAT_WRITE_FORBIDDEN"
    assert err.status_code == 403


def test_manager_react_invalid_reaction_maps_to_validation_error(monkeypatch):
    client = FakeClient(react_error=errors.ReactionInvalidError(request=None))
    manager = _manager(monkeypatch, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.react_message("test", "me", 42, emoji="👍"))
    err = excinfo.value
    assert err.code == "VALIDATION_ERROR"
    assert err.status_code == 422
    assert err.retryable is False
    assert err.details["field"] == "emoji"


def test_manager_generic_rpc_error_maps_to_message_action_failed(monkeypatch):
    client = FakeClient(edit_error=errors.BadRequestError(request=None, message="CHAT_INVALID"))
    manager = _manager(monkeypatch, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.edit_message("test", "me", 42, text="x"))
    err = excinfo.value
    assert err.code == "MESSAGE_ACTION_FAILED"
    assert err.status_code == 502
    assert err.retryable is True


def test_manager_react_flood_retries_then_succeeds(monkeypatch):
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(float(seconds))

    monkeypatch.setattr(tm.asyncio, "sleep", fake_sleep)
    flood = errors.FloodWaitError(request=None, capture=1)
    client = FakeClient(react_error=[flood, None])
    manager = _manager(monkeypatch, client, max_flood_wait_s=5)
    data = asyncio.run(manager.react_message("test", "me", 42, emoji="👍"))
    assert client.react_calls == 2
    assert sleeps == [2.0]
    assert len(client.requests) == 1
    assert data["reacted"] is True


# ---------------------------------------------------------------------------
# Route kaydı: POST /v1/messages/{edit,delete,react}; DELETE metodu yok
# ---------------------------------------------------------------------------
def test_message_action_routes_registered_post_only():
    router = build_router()
    by_path = {}
    for route in router.routes:
        candidates = route.effective_candidates() if hasattr(route, "effective_candidates") else [route]
        for candidate in candidates:
            path = getattr(candidate, "path", None)
            if path:
                by_path.setdefault(path, set()).update(getattr(candidate, "methods", set()) or set())
    for path in ("/v1/messages/edit", "/v1/messages/delete", "/v1/messages/react"):
        assert path in by_path
        assert "POST" in by_path[path]
        assert "DELETE" not in by_path[path]
    assert "DELETE" not in by_path.get("/v1/messages/delete", set())
