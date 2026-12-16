"""Telegram'sız birim testleri: sohbet/grup yönetimi uçları (`chat_admin`).

Gerçek Telegram/HTTP bağlantısı YOKTUR. `TelegramManager` mixin'i fake Telethon
istemcisiyle, şemalar ise Pydantic ile deterministik olarak sınanır.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from telethon import errors, functions, types

from tgapi.api.schemas.chat_admin import (
    ChatInviteRequest,
    ChatJoinRequest,
    ChatLeaveRequest,
    ChatPinRequest,
    TopicCreateRequest,
    TopicUpdateRequest,
)
from tgapi.domain.errors import ApiError
from tgapi.services import chat_admin_service
from tgapi.telegram import chat_admin as tm
from tgapi.telegram.manager import TelegramManager
from tgapi.telegram.mapping import chat_profile

pytestmark = pytest.mark.unit

DATE = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
CHANNEL_ID = 1_234_567_890
MAX_MESSAGE_ID = 2_147_483_647


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _channel(*, forum: bool = True, username: str | None = "forumchat") -> types.Channel:
    return types.Channel(
        id=CHANNEL_ID,
        title="Test Forum",
        photo=None,
        date=DATE,
        access_hash=1,
        username=username,
        megagroup=True,
        forum=forum,
    )


def _user(uid: int, *, first_name: str = "User", last_name: str | None = None, username: str | None = None, bot: bool = False) -> types.User:
    return types.User(
        id=uid,
        first_name=first_name,
        last_name=last_name,
        username=username,
        bot=bot,
    )


def _legacy_chat(*, chat_id: int = 555, title: str = "Eski Grup") -> types.Chat:
    return types.Chat(
        id=chat_id,
        title=title,
        photo=None,
        participants_count=3,
        date=DATE,
        version=1,
    )


class FakeClient:
    """Telethon istemcisi taklidi; `get_entity` ve istek çağrılarını yakalar."""

    def __init__(
        self,
        entity: Any = None,
        *,
        handler: Any = None,
        get_entity_error: Exception | None = None,
    ) -> None:
        self.entity = entity
        self.handler = handler
        self.get_entity_error = get_entity_error
        self.get_entity_calls: list[Any] = []
        self.requests: list[Any] = []

    async def get_entity(self, peer: Any) -> Any:
        self.get_entity_calls.append(peer)
        if self.get_entity_error is not None:
            raise self.get_entity_error
        return self.entity

    async def __call__(self, request: Any) -> Any:
        self.requests.append(request)
        if self.handler is None:
            return None
        return self.handler(request)


def _manager(monkeypatch: pytest.MonkeyPatch, client: FakeClient) -> tuple[TelegramManager, list[str]]:
    manager = object.__new__(TelegramManager)
    manager.config = SimpleNamespace(max_flood_wait_s=5)
    manager.default_account = "test"
    manager._accounts = {"test": {"session": "test"}}
    manager._states = {}
    calls: list[str] = []

    async def fake_get_client(account: str) -> FakeClient:
        calls.append(account)
        return client

    monkeypatch.setattr(manager, "get_client", fake_get_client)
    return manager, calls


def _assert_api_error(coro: Any, code: str, status: int, *, retryable: bool = False) -> ApiError:
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(coro)
    err = excinfo.value
    assert err.code == code
    assert err.status_code == status
    assert err.retryable is retryable
    return err


# ---------------------------------------------------------------------------
# join: kullanıcıadı vs davet linki
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("chat", "expected_hash"),
    [
        ("https://t.me/+AbCdEf_123", "AbCdEf_123"),
        ("t.me/joinchat/AbCdEf_123", "AbCdEf_123"),
        ("tg://join?invite=AbCdEf_123", "AbCdEf_123"),
        ("+AbCdEf_123", "AbCdEf_123"),
        ("joinchat/AbCdEf_123", "AbCdEf_123"),
    ],
)
def test_invite_hash_parses_known_invite_formats(chat, expected_hash):
    assert tm.invite_hash(chat) == expected_hash


def test_invite_hash_returns_none_for_username_and_numeric_target():
    assert tm.invite_hash("@forumchat") is None
    assert tm.invite_hash("forumchat") is None
    assert tm.invite_hash("-1001234567890") is None


def test_join_chat_by_username_uses_join_channel(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.channels.JoinChannelRequest)
        assert request.channel is entity
        return SimpleNamespace(chats=[entity])

    client = FakeClient(entity, handler=handler)
    manager, calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.join_chat("test", "@forumchat"))

    assert data == {"joined": True, "chat": chat_profile(entity)}
    assert calls == ["test"]
    assert client.get_entity_calls == ["forumchat"]
    assert len(client.requests) == 1


def test_join_chat_by_numeric_id_resolves_numeric_peer(monkeypatch):
    entity = _channel()
    client = FakeClient(
        entity,
        handler=lambda request: (_ for _ in ()).throw(AssertionError("beklenmeyen istek"))
        if not isinstance(request, functions.channels.JoinChannelRequest)
        else None,
    )
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.join_chat("test", str(-1001234567890)))

    assert data == {"joined": True, "chat": chat_profile(entity)}
    assert client.get_entity_calls == [-1001234567890]


def test_join_chat_by_invite_link_uses_import_chat_invite(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.messages.ImportChatInviteRequest)
        assert request.hash == "AbCdEf_123"
        # 1.46 `ChatInviteJoinResultOk(updates=Updates(...))` biçimi
        return SimpleNamespace(updates=SimpleNamespace(chats=[entity]))

    client = FakeClient(handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.join_chat("test", "https://t.me/+AbCdEf_123"))

    assert data == {"joined": True, "chat": chat_profile(entity)}
    assert client.get_entity_calls == []
    assert len(client.requests) == 1


def test_join_chat_already_participant_is_idempotent(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.channels.JoinChannelRequest)
        raise errors.UserAlreadyParticipantError(None, "USER_ALREADY_PARTICIPANT")

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.join_chat("test", "forumchat"))

    assert data == {"joined": True, "chat": chat_profile(entity)}


def test_join_invite_already_participant_returns_joined_without_chat(monkeypatch):
    def handler(request):
        assert isinstance(request, functions.messages.ImportChatInviteRequest)
        raise errors.UserAlreadyParticipantError(None, "USER_ALREADY_PARTICIPANT")

    client = FakeClient(handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.join_chat("test", "https://t.me/+AbCdEf_123"))

    assert data == {"joined": True, "chat": None}


def test_join_chat_rejects_me_without_rpc(monkeypatch):
    client = FakeClient(_channel(), handler=lambda request: (_ for _ in ()).throw(AssertionError("RPC yapılmamalı")))
    manager, calls = _manager(monkeypatch, client)

    err = _assert_api_error(manager.join_chat("test", "me"), "TARGET_INVALID", 400)

    assert err.details == {"chat": "me"}
    assert calls == []
    assert client.get_entity_calls == []
    assert client.requests == []


def test_join_chat_rejects_user_target_without_channel_rpc(monkeypatch):
    client = FakeClient(
        _user(9, first_name="Ali", username="ali"),
        handler=lambda request: (_ for _ in ()).throw(AssertionError("kanal RPC yapılmamalı")),
    )
    manager, _calls = _manager(monkeypatch, client)

    err = _assert_api_error(manager.join_chat("test", "@ali"), "TARGET_INVALID", 400)

    assert err.details["entity_type"] == "User"
    assert client.get_entity_calls == ["ali"]
    assert client.requests == []


def test_join_chat_rejects_legacy_chat_target_without_channel_rpc(monkeypatch):
    client = FakeClient(
        _legacy_chat(),
        handler=lambda request: (_ for _ in ()).throw(AssertionError("kanal RPC yapılmamalı")),
    )
    manager, _calls = _manager(monkeypatch, client)

    err = _assert_api_error(manager.join_chat("test", "-555"), "TARGET_INVALID", 400)

    assert err.details["entity_type"] == "Chat"
    assert client.get_entity_calls == [-555]
    assert client.requests == []


# ---------------------------------------------------------------------------
# leave
# ---------------------------------------------------------------------------
def test_leave_chat_uses_leave_channel(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.channels.LeaveChannelRequest)
        assert request.channel is entity
        return None

    client = FakeClient(entity, handler=handler)
    manager, calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.leave_chat("test", "@forumchat"))

    assert data == {"left": True, "chat": chat_profile(entity)}
    assert calls == ["test"]
    assert len(client.requests) == 1


def test_leave_chat_supports_legacy_chat(monkeypatch):
    entity = _legacy_chat()

    def handler(request):
        assert isinstance(request, functions.messages.DeleteChatUserRequest)
        assert request.chat_id == entity.id
        assert isinstance(request.user_id, types.InputUserSelf)
        return None

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.leave_chat("test", "-555"))

    assert data == {"left": True, "chat": chat_profile(entity)}
    assert data["chat"]["type"] == "group"
    assert len(client.requests) == 1


def test_leave_chat_rejects_user_target_without_rpc(monkeypatch):
    client = FakeClient(
        _user(9, first_name="Ali", username="ali"),
        handler=lambda request: (_ for _ in ()).throw(AssertionError("RPC yapılmamalı")),
    )
    manager, _calls = _manager(monkeypatch, client)

    err = _assert_api_error(manager.leave_chat("test", "@ali"), "TARGET_INVALID", 400)

    assert err.details["entity_type"] == "User"
    assert client.requests == []


def test_admin_targets_reject_me_without_rpc(monkeypatch):
    client = FakeClient(_channel(), handler=lambda request: (_ for _ in ()).throw(AssertionError("RPC yapılmamalı")))
    manager, calls = _manager(monkeypatch, client)

    _assert_api_error(manager.leave_chat("test", "me"), "TARGET_INVALID", 400)
    _assert_api_error(manager.get_participants("test", "me"), "TARGET_INVALID", 400)

    assert calls == []
    assert client.get_entity_calls == []
    assert client.requests == []


# ---------------------------------------------------------------------------
# participants: limit/search + güvenli kullanıcı özeti
# ---------------------------------------------------------------------------
def test_get_participants_uses_search_filter_and_maps_users(monkeypatch):
    entity = _channel()
    creator = types.ChannelParticipantCreator(
        user_id=1,
        admin_rights=types.ChatAdminRights(),
    )
    member = types.ChannelParticipant(user_id=2, date=DATE)
    users = [
        _user(1, first_name="Alice", username="alice"),
        _user(2, first_name="Bot", last_name="X", username=None, bot=True),
    ]

    def handler(request):
        assert isinstance(request, functions.channels.GetParticipantsRequest)
        assert request.channel is entity
        assert request.offset == 0
        assert request.limit == 17
        assert request.hash == 0
        assert isinstance(request.filter, types.ChannelParticipantsSearch)
        assert request.filter.q == "ali"
        return SimpleNamespace(participants=[creator, member], users=users, count=25)

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.get_participants("test", "@forumchat", limit=17, search="  ali  "))

    assert data == {
        "participants": [
            {
                "id": 1,
                "username": "alice",
                "first_name": "Alice",
                "last_name": None,
                "bot": False,
                "admin": True,
            },
            {
                "id": 2,
                "username": None,
                "first_name": "Bot",
                "last_name": "X",
                "bot": True,
                "admin": False,
            },
        ],
        "count": 2,
        "total": 25,
    }
    assert client.get_entity_calls == ["forumchat"]


def test_get_participants_clamps_limit_and_defaults_total(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.channels.GetParticipantsRequest)
        assert request.limit == 200
        assert request.filter.q == ""
        return SimpleNamespace(participants=[], users=[])

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.get_participants("test", "@forumchat", limit=999, search=None))

    assert data == {"participants": [], "count": 0, "total": 0}


def test_get_participants_supports_legacy_chat_with_local_search_and_limit(monkeypatch):
    entity = _legacy_chat()
    participants_obj = types.ChatParticipants(
        chat_id=entity.id,
        participants=[
            types.ChatParticipantAdmin(user_id=1, inviter_id=1, date=DATE),
            types.ChatParticipant(user_id=2, inviter_id=1, date=DATE),
        ],
        version=1,
    )
    result = SimpleNamespace(
        full_chat=SimpleNamespace(participants=participants_obj),
        users=[
            _user(1, first_name="Alice", username="alice"),
            _user(2, first_name="Bob", username="bob"),
        ],
    )

    def handler(request):
        assert isinstance(request, functions.messages.GetFullChatRequest)
        assert request.chat_id == entity.id
        return result

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    found = asyncio.run(manager.get_participants("test", "-555", limit=10, search="ali"))

    assert found == {
        "participants": [
            {
                "id": 1,
                "username": "alice",
                "first_name": "Alice",
                "last_name": None,
                "bot": False,
                "admin": True,
            }
        ],
        "count": 1,
        "total": 1,
    }

    limited = asyncio.run(manager.get_participants("test", "-555", limit=1, search=None))

    assert limited["count"] == 1
    assert limited["total"] == 2
    assert [item["id"] for item in limited["participants"]] == [1]
    assert len(client.requests) == 2


def test_get_participants_rejects_user_target_without_rpc(monkeypatch):
    client = FakeClient(
        _user(9, first_name="Ali", username="ali"),
        handler=lambda request: (_ for _ in ()).throw(AssertionError("RPC yapılmamalı")),
    )
    manager, _calls = _manager(monkeypatch, client)

    err = _assert_api_error(manager.get_participants("test", "@ali"), "TARGET_INVALID", 400)

    assert err.details["entity_type"] == "User"
    assert client.requests == []


# ---------------------------------------------------------------------------
# davet linki
# ---------------------------------------------------------------------------
def test_create_chat_invite_builds_export_request(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.messages.ExportChatInviteRequest)
        assert request.peer is entity
        assert request.usage_limit == 10
        assert request.request_needed is True
        assert isinstance(request.expire_date, datetime)
        assert request.expire_date.tzinfo is not None
        return SimpleNamespace(
            link="https://t.me/+NewInvite",
            expire_date=DATE,
            usage_limit=10,
            request_needed=True,
        )

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(
        manager.create_chat_invite(
            "test",
            "@forumchat",
            expire_seconds=3600,
            usage_limit=10,
            request_needed=True,
        )
    )

    assert data == {
        "invite_link": "https://t.me/+NewInvite",
        "expire_date": "2026-12-16T12:00:00Z",
        "usage_limit": 10,
        "request_needed": True,
    }


def test_create_chat_invite_defaults_are_permanent(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.messages.ExportChatInviteRequest)
        assert request.expire_date is None
        assert request.usage_limit is None
        assert request.request_needed is None
        return SimpleNamespace(link="https://t.me/+Permanent", expire_date=None, usage_limit=None)

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.create_chat_invite("test", "@forumchat"))

    assert data == {
        "invite_link": "https://t.me/+Permanent",
        "expire_date": None,
        "usage_limit": None,
        "request_needed": False,
    }


# ---------------------------------------------------------------------------
# forum konusu oluşturma / güncelleme
# ---------------------------------------------------------------------------
def test_create_forum_topic_extracts_topic_from_updates(monkeypatch):
    entity = _channel(forum=True)
    action = types.MessageActionTopicCreate(title="Yeni Konu", icon_color=7322096, icon_emoji_id=555)

    def handler(request):
        assert isinstance(request, functions.messages.CreateForumTopicRequest)
        assert request.peer is entity
        assert request.title == "Yeni Konu"
        assert request.icon_color == 7322096
        assert request.icon_emoji_id == 555
        message = SimpleNamespace(id=77, date=DATE, action=action)
        return SimpleNamespace(
            updates=[
                types.UpdateMessageID(id=77, random_id=42),
                SimpleNamespace(message=message),
            ]
        )

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(
        manager.create_forum_topic(
            "test",
            "@forumchat",
            title="  Yeni Konu  ",
            icon_color=7322096,
            icon_emoji_id=555,
        )
    )

    assert data == {
        "id": 77,
        "title": "Yeni Konu",
        "top_message": 77,
        "unread_count": 0,
        "closed": False,
        "pinned": False,
        "hidden": False,
        "date": "2026-12-16T12:00:00Z",
        "icon_color": 7322096,
        "icon_emoji_id": 555,
    }


def test_create_forum_topic_rejects_non_forum_without_rpc(monkeypatch):
    entity = _channel(forum=False)
    client = FakeClient(entity, handler=lambda request: (_ for _ in ()).throw(AssertionError("RPC yapılmamalı")))
    manager, _calls = _manager(monkeypatch, client)

    err = _assert_api_error(
        manager.create_forum_topic("test", "@forumchat", title="Konu"),
        "NOT_A_FORUM",
        400,
    )
    assert err.details == {"chat": "@forumchat"}
    assert client.requests == []


def test_edit_forum_topic_sends_request_and_returns_current_topic(monkeypatch):
    entity = _channel(forum=True)
    topic_obj = SimpleNamespace(
        id=5,
        title="Yeni Başlık",
        top_message=55,
        unread_count=2,
        closed=True,
        pinned=False,
        hidden=False,
        date=DATE,
        icon_color=7322096,
        icon_emoji_id=999,
    )

    def handler(request):
        if isinstance(request, functions.messages.EditForumTopicRequest):
            assert request.peer is entity
            assert request.topic_id == 5
            assert request.title == "Yeni Başlık"
            assert request.closed is True
            return SimpleNamespace(updates=[])
        assert isinstance(request, functions.messages.GetForumTopicsByIDRequest)
        assert request.peer is entity
        assert request.topics == [5]
        return SimpleNamespace(topics=[topic_obj])

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(
        manager.edit_forum_topic("test", "@forumchat", 5, title="  Yeni Başlık  ", closed=True)
    )

    assert data == {
        "id": 5,
        "title": "Yeni Başlık",
        "top_message": 55,
        "unread_count": 2,
        "closed": True,
        "pinned": False,
        "hidden": False,
        "date": "2026-12-16T12:00:00Z",
        "icon_color": 7322096,
        "icon_emoji_id": 999,
    }
    assert len(client.requests) == 2


@pytest.mark.parametrize(
    "by_id_result",
    [
        SimpleNamespace(topics=[]),
        SimpleNamespace(topics=[types.ForumTopicDeleted(id=5)]),
    ],
)
def test_edit_forum_topic_falls_back_to_list_when_by_id_empty(monkeypatch, by_id_result):
    entity = _channel(forum=True)
    topic_obj = SimpleNamespace(
        id=5,
        title="Yeni Başlık",
        top_message=55,
        unread_count=2,
        closed=True,
        pinned=False,
        hidden=False,
        date=DATE,
        icon_color=7322096,
        icon_emoji_id=999,
    )

    def handler(request):
        if isinstance(request, functions.messages.EditForumTopicRequest):
            assert request.topic_id == 5
            assert request.title == "Yeni Başlık"
            return SimpleNamespace(updates=[])
        if isinstance(request, functions.messages.GetForumTopicsByIDRequest):
            assert request.topics == [5]
            return by_id_result
        assert isinstance(request, functions.messages.GetForumTopicsRequest)
        assert request.peer is entity
        assert request.limit == 100
        assert request.q is None
        return SimpleNamespace(topics=[types.ForumTopicDeleted(id=5), topic_obj])

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(
        manager.edit_forum_topic("test", "@forumchat", 5, title="Yeni Başlık", closed=True)
    )

    assert data["id"] == 5
    assert data["title"] == "Yeni Başlık"
    assert data["closed"] is True
    assert data["icon_color"] == 7322096
    assert data["icon_emoji_id"] == 999
    assert [type(request) for request in client.requests] == [
        functions.messages.EditForumTopicRequest,
        functions.messages.GetForumTopicsByIDRequest,
        functions.messages.GetForumTopicsRequest,
    ]


def test_edit_forum_topic_only_closed_passes_title_none(monkeypatch):
    entity = _channel(forum=True)
    topic_obj = SimpleNamespace(
        id=5,
        title="Başlık",
        top_message=55,
        unread_count=0,
        closed=False,
        pinned=False,
        hidden=False,
        date=DATE,
        icon_color=0,
        icon_emoji_id=None,
    )

    def handler(request):
        if isinstance(request, functions.messages.EditForumTopicRequest):
            assert request.title is None
            assert request.closed is False
            return SimpleNamespace(updates=[])
        return SimpleNamespace(topics=[topic_obj])

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.edit_forum_topic("test", "@forumchat", 5, closed=False))

    assert data["id"] == 5
    assert data["closed"] is False


def test_edit_forum_topic_missing_fields_without_rpc(monkeypatch):
    entity = _channel(forum=True)
    client = FakeClient(entity, handler=lambda request: (_ for _ in ()).throw(AssertionError("RPC yapılmamalı")))
    manager, _calls = _manager(monkeypatch, client)

    _assert_api_error(
        manager.edit_forum_topic("test", "@forumchat", 5),
        "VALIDATION_ERROR",
        422,
    )
    assert client.get_entity_calls == []
    assert client.requests == []


# ---------------------------------------------------------------------------
# pin / unpin + 32-bit guard
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(("unpin", "pinned"), [(False, True), (True, False)])
def test_pin_message_sets_unpin_flag(monkeypatch, unpin, pinned):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.messages.UpdatePinnedMessageRequest)
        assert request.peer is entity
        assert request.id == 123
        assert request.unpin is unpin
        assert request.silent is True
        return None

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.pin_message("test", "@forumchat", 123, unpin=unpin))

    assert data == {"chat": chat_profile(entity), "message_id": 123, "pinned": pinned}


@pytest.mark.parametrize("bad_id", [-1, 0, MAX_MESSAGE_ID + 1])
def test_pin_message_rejects_out_of_32bit_range_without_rpc(monkeypatch, bad_id):
    client = FakeClient(_channel(), handler=lambda request: (_ for _ in ()).throw(AssertionError("RPC yapılmamalı")))
    manager, calls = _manager(monkeypatch, client)

    err = _assert_api_error(
        manager.pin_message("test", "@forumchat", bad_id),
        "MESSAGE_NOT_FOUND",
        404,
    )
    assert err.details == {"chat": "@forumchat", "message_id": bad_id}
    assert calls == []
    assert client.get_entity_calls == []
    assert client.requests == []


def test_pin_message_accepts_32bit_max_boundary(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.messages.UpdatePinnedMessageRequest)
        assert request.id == MAX_MESSAGE_ID
        return None

    client = FakeClient(entity, handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    data = asyncio.run(manager.pin_message("test", "@forumchat", MAX_MESSAGE_ID))

    assert data["message_id"] == MAX_MESSAGE_ID
    assert data["pinned"] is True


# ---------------------------------------------------------------------------
# hata eşlemesi
# ---------------------------------------------------------------------------
def test_chat_write_forbidden_maps_to_403(monkeypatch):
    def handler(request):
        assert isinstance(request, functions.channels.LeaveChannelRequest)
        raise errors.ChatWriteForbiddenError(None, "CHAT_WRITE_FORBIDDEN")

    client = FakeClient(_channel(), handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    _assert_api_error(manager.leave_chat("test", "@forumchat"), "CHAT_WRITE_FORBIDDEN", 403)


def test_peer_id_invalid_maps_to_chat_not_found(monkeypatch):
    client = FakeClient(get_entity_error=errors.PeerIdInvalidError(None, "PEER_ID_INVALID"))
    manager, _calls = _manager(monkeypatch, client)

    _assert_api_error(manager.leave_chat("test", "-1009999999999"), "CHAT_NOT_FOUND", 404)
    assert client.get_entity_calls == [-1009999999999]
    assert client.requests == []


def test_username_not_occupied_maps_to_chat_not_found(monkeypatch):
    client = FakeClient(get_entity_error=errors.UsernameNotOccupiedError(None, "USERNAME_NOT_OCCUPIED"))
    manager, _calls = _manager(monkeypatch, client)

    _assert_api_error(manager.join_chat("test", "@yokboyle"), "CHAT_NOT_FOUND", 404)


def test_message_id_invalid_maps_to_message_not_found(monkeypatch):
    def handler(request):
        assert isinstance(request, functions.messages.UpdatePinnedMessageRequest)
        raise errors.MessageIdInvalidError(None, "MESSAGE_ID_INVALID")

    client = FakeClient(_channel(), handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    _assert_api_error(manager.pin_message("test", "@forumchat", 123), "MESSAGE_NOT_FOUND", 404)


def test_admin_required_maps_to_forbidden(monkeypatch):
    def handler(request):
        assert isinstance(request, functions.channels.GetParticipantsRequest)
        raise errors.ChatAdminRequiredError(None, "CHAT_ADMIN_REQUIRED")

    client = FakeClient(_channel(), handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    _assert_api_error(
        manager.get_participants("test", "@forumchat"),
        "FORBIDDEN",
        403,
    )


def test_invite_hash_expired_maps_to_target_invalid(monkeypatch):
    def handler(request):
        assert isinstance(request, functions.messages.ImportChatInviteRequest)
        raise errors.InviteHashExpiredError(None, "INVITE_HASH_EXPIRED")

    client = FakeClient(handler=handler)
    manager, _calls = _manager(monkeypatch, client)

    _assert_api_error(
        manager.join_chat("test", "https://t.me/+ExpiredHash"),
        "TARGET_INVALID",
        400,
    )


# ---------------------------------------------------------------------------
# servis: hesap çözümleme
# ---------------------------------------------------------------------------
def test_service_join_unknown_account_returns_account_unknown_without_client(monkeypatch):
    client = FakeClient(_channel(), handler=lambda request: (_ for _ in ()).throw(AssertionError("RPC yapılmamalı")))
    manager, calls = _manager(monkeypatch, client)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(chat_admin_service.join_chat(manager, account="yok", chat="@forumchat"))

    err = excinfo.value
    assert err.code == "ACCOUNT_UNKNOWN"
    assert err.status_code == 404
    assert calls == []


def test_service_default_account_is_used_for_participants(monkeypatch):
    entity = _channel()

    def handler(request):
        assert isinstance(request, functions.channels.GetParticipantsRequest)
        return SimpleNamespace(participants=[], users=[], count=0)

    client = FakeClient(entity, handler=handler)
    manager, calls = _manager(monkeypatch, client)

    data = asyncio.run(
        chat_admin_service.get_participants(
            manager, account=None, chat="@forumchat", limit=50, search=None
        )
    )

    assert data == {"participants": [], "count": 0, "total": 0}
    assert calls == ["test"]


# ---------------------------------------------------------------------------
# Pydantic şemaları (Telegram'a gitmez)
# ---------------------------------------------------------------------------
def test_join_and_leave_request_validation():
    with pytest.raises(ValidationError):
        ChatJoinRequest.model_validate({"chat": ""})
    with pytest.raises(ValidationError):
        ChatJoinRequest.model_validate({"chat": "@a", "extra": 1})
    with pytest.raises(ValidationError):
        ChatLeaveRequest.model_validate({})
    assert ChatJoinRequest.model_validate({"chat": "@forumchat"}).account is None
    assert ChatLeaveRequest.model_validate({"account": "test", "chat": "-1001"}).chat == "-1001"


def test_topic_create_request_rejects_blank_or_long_title():
    with pytest.raises(ValidationError):
        TopicCreateRequest.model_validate({"title": "   "})
    with pytest.raises(ValidationError):
        TopicCreateRequest.model_validate({"title": "x" * 129})
    req = TopicCreateRequest.model_validate({"title": "  Duyuru  ", "icon_color": 10})
    assert req.title == "Duyuru"
    assert req.icon_color == 10


def test_topic_update_request_requires_at_least_one_field():
    with pytest.raises(ValidationError):
        TopicUpdateRequest.model_validate({"account": "test"})
    with pytest.raises(ValidationError):
        TopicUpdateRequest.model_validate({"title": "   "})
    req = TopicUpdateRequest.model_validate({"closed": True})
    assert req.title is None
    assert req.closed is True


def test_invite_request_bounds_and_defaults():
    req = ChatInviteRequest.model_validate({})
    assert req.expire_seconds is None
    assert req.usage_limit is None
    assert req.request_needed is False
    with pytest.raises(ValidationError):
        ChatInviteRequest.model_validate({"expire_seconds": 0})
    with pytest.raises(ValidationError):
        ChatInviteRequest.model_validate({"usage_limit": 0})
    with pytest.raises(ValidationError):
        ChatInviteRequest.model_validate({"unknown": True})


def test_pin_request_leaves_range_guard_to_manager():
    # 32-bit dışı değerler şema tarafından 422 değil, RPC'siz 404 olarak işlenmeli.
    for bad_id in (-1, 0, MAX_MESSAGE_ID + 1):
        req = ChatPinRequest.model_validate({"message_id": bad_id})
        assert req.message_id == bad_id
    req = ChatPinRequest.model_validate({"message_id": 42, "unpin": True})
    assert req.message_id == 42
    assert req.unpin is True
    with pytest.raises(ValidationError):
        ChatPinRequest.model_validate({"message_id": 42, "extra": 1})
