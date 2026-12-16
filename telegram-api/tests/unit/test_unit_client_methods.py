"""Telegram'sız birim testleri: `TGAPIClient` yeni REST uçları.

Gercek network/Telegram yoktur; `request` sahte bir alt sinifta yakalanir.
Her metodun HTTP metodu, yolu (path parametreleri encode edilmis), query'si
ve gövdesi ile zarf yerine `data` alanini döndürdüğü doğrulanır.
"""
from __future__ import annotations

import urllib.parse
from typing import Any, Optional

import pytest

from clients.tgapi_client import TGAPIClient

pytestmark = [pytest.mark.unit]

SENTINEL_DATA = {"marker": "data"}


def _quote(value: Any) -> str:
    return urllib.parse.quote(str(value), safe="")


class RecordingClient(TGAPIClient):
    """`request` çağrılarını kaydedip sabit bir `data` zarfı döndürür."""

    def __init__(self) -> None:
        super().__init__(base_url="http://example.invalid", api_key="test-key")
        self.calls: list[dict[str, Any]] = []

    def request(  # type: ignore[override]
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        body: Optional[dict[str, Any]] = None,
        require_key: bool = True,
        timeout: Optional[float] = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "method": method,
                "path": path,
                "params": params,
                "body": body,
                "require_key": require_key,
                "timeout": timeout,
            }
        )
        return {"ok": True, "data": SENTINEL_DATA, "request_id": "test"}


def _call(client: RecordingClient, fn: Any) -> dict[str, Any]:
    result = fn()
    assert result == SENTINEL_DATA, "metot zarf yerine data alanını döndürmeli"
    assert len(client.calls) == 1
    return client.calls[0]


# ---------------------------------------------------------------------------
# Hesap yaşam döngüsü ve login uçları
# ---------------------------------------------------------------------------
def test_create_account_posts_body() -> None:
    client = RecordingClient()
    body = {"id": "work", "label": "Work"}
    call = _call(client, lambda: client.create_account(body))
    assert call["method"] == "POST"
    assert call["path"] == "/v1/accounts"
    assert call["body"] == body
    assert call["params"] is None


def test_remove_account_encodes_account_and_default_body() -> None:
    client = RecordingClient()
    account = "a/b c?d"
    call = _call(client, lambda: client.remove_account(account))
    assert call["method"] == "POST"
    assert call["path"] == f"/v1/accounts/{_quote(account)}/remove"
    assert call["body"] == {"delete_session": False}


def test_remove_account_delete_session_true() -> None:
    client = RecordingClient()
    call = _call(client, lambda: client.remove_account("work", delete_session=True))
    assert call["method"] == "POST"
    assert call["path"] == "/v1/accounts/work/remove"
    assert call["body"] == {"delete_session": True}


def test_account_status_gets_encoded_account() -> None:
    client = RecordingClient()
    account = "my account/1"
    call = _call(client, lambda: client.account_status(account))
    assert call["method"] == "GET"
    assert call["path"] == f"/v1/accounts/{_quote(account)}/status"
    assert call["body"] is None
    assert call["params"] is None


def test_login_send_code_without_phone_sends_empty_body() -> None:
    client = RecordingClient()
    account = "main/account"
    call = _call(client, lambda: client.login_send_code(account))
    assert call["method"] == "POST"
    assert call["path"] == f"/v1/accounts/{_quote(account)}/login/send-code"
    assert call["body"] == {}


def test_login_send_code_with_phone() -> None:
    client = RecordingClient()
    call = _call(client, lambda: client.login_send_code("main", phone="+905551112233"))
    assert call["method"] == "POST"
    assert call["path"] == "/v1/accounts/main/login/send-code"
    assert call["body"] == {"phone": "+905551112233"}


def test_login_verify_without_password() -> None:
    client = RecordingClient()
    account = "main/1"
    call = _call(client, lambda: client.login_verify(account, "12345"))
    assert call["method"] == "POST"
    assert call["path"] == f"/v1/accounts/{_quote(account)}/login/verify"
    assert call["body"] == {"code": "12345"}


def test_login_verify_with_password() -> None:
    client = RecordingClient()
    call = _call(client, lambda: client.login_verify("main", "12345", "secret"))
    assert call["method"] == "POST"
    assert call["path"] == "/v1/accounts/main/login/verify"
    assert call["body"] == {"code": "12345", "password": "secret"}


def test_login_qr_start_posts_without_body() -> None:
    client = RecordingClient()
    account = "qr/account"
    call = _call(client, lambda: client.login_qr_start(account))
    assert call["method"] == "POST"
    assert call["path"] == f"/v1/accounts/{_quote(account)}/login/qr/start"
    assert call["body"] is None
    assert call["params"] is None


def test_login_qr_status_gets_with_encoded_path_parts() -> None:
    client = RecordingClient()
    account = "acc/1"
    login_id = "qr_abc?def"
    call = _call(client, lambda: client.login_qr_status(account, login_id))
    assert call["method"] == "GET"
    assert (
        call["path"]
        == f"/v1/accounts/{_quote(account)}/login/qr/{_quote(login_id)}"
    )
    assert call["body"] is None
    assert call["params"] is None


def test_logout_posts_without_body() -> None:
    client = RecordingClient()
    account = "acc/out"
    call = _call(client, lambda: client.logout(account))
    assert call["method"] == "POST"
    assert call["path"] == f"/v1/accounts/{_quote(account)}/logout"
    assert call["body"] is None
    assert call["params"] is None


# ---------------------------------------------------------------------------
# Mesaj eylemleri ve toplu forward
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method_name", "path"),
    [
        ("edit_message", "/v1/messages/edit"),
        ("delete_message", "/v1/messages/delete"),
        ("react_message", "/v1/messages/react"),
        ("bulk_forward", "/v1/forward/bulk"),
    ],
)
def test_message_action_posts_body(method_name: str, path: str) -> None:
    client = RecordingClient()
    body = {"account": "main", "message_id": 42}
    call = _call(client, lambda: getattr(client, method_name)(body))
    assert call["method"] == "POST"
    assert call["path"] == path
    assert call["body"] == body
    assert call["params"] is None


# ---------------------------------------------------------------------------
# Sohbet yönetimi uçları
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method_name", "path"),
    [
        ("join_chat", "/v1/chats/join"),
        ("leave_chat", "/v1/chats/leave"),
    ],
)
def test_chat_join_leave_posts_body(method_name: str, path: str) -> None:
    client = RecordingClient()
    body = {"account": "main", "chat": "@example"}
    call = _call(client, lambda: getattr(client, method_name)(body))
    assert call["method"] == "POST"
    assert call["path"] == path
    assert call["body"] == body
    assert call["params"] is None


def test_chat_participants_encodes_chat_and_includes_query() -> None:
    client = RecordingClient()
    chat = "-100/123 456"
    call = _call(
        client,
        lambda: client.chat_participants(
            chat, account="main", limit=25, search="ali"
        ),
    )
    assert call["method"] == "GET"
    assert call["path"] == f"/v1/chats/{_quote(chat)}/participants"
    assert call["params"] == {"account": "main", "limit": 25, "search": "ali"}
    assert call["body"] is None


def test_chat_participants_omits_none_query_fields() -> None:
    client = RecordingClient()
    call = _call(client, lambda: client.chat_participants("-100123"))
    assert call["method"] == "GET"
    assert call["path"] == "/v1/chats/-100123/participants"
    assert call["params"] == {}
    assert call["body"] is None


def test_create_chat_invite_encodes_chat_and_posts_body() -> None:
    client = RecordingClient()
    chat = "-100/abc"
    body = {"expire_seconds": 3600, "usage_limit": 10}
    call = _call(client, lambda: client.create_chat_invite(chat, body))
    assert call["method"] == "POST"
    assert call["path"] == f"/v1/chats/{_quote(chat)}/invite"
    assert call["body"] == body
    assert call["params"] is None


def test_create_topic_encodes_chat_and_posts_body() -> None:
    client = RecordingClient()
    chat = "-100/forum"
    body = {"title": "Sezon 1", "icon_color": 12345}
    call = _call(client, lambda: client.create_topic(chat, body))
    assert call["method"] == "POST"
    assert call["path"] == f"/v1/chats/{_quote(chat)}/topics"
    assert call["body"] == body
    assert call["params"] is None


def test_update_topic_encodes_chat_and_topic_id_and_patches() -> None:
    client = RecordingClient()
    chat = "-100/forum"
    body = {"title": "Yeni başlık", "closed": True}
    call = _call(client, lambda: client.update_topic(chat, 321, body))
    assert call["method"] == "PATCH"
    assert (
        call["path"]
        == f"/v1/chats/{_quote(chat)}/topics/{_quote(321)}"
    )
    assert call["body"] == body
    assert call["params"] is None


def test_pin_message_encodes_chat_and_posts_body() -> None:
    client = RecordingClient()
    chat = "-100/pin"
    body = {"message_id": 99, "unpin": True}
    call = _call(client, lambda: client.pin_message(chat, body))
    assert call["method"] == "POST"
    assert call["path"] == f"/v1/chats/{_quote(chat)}/pin"
    assert call["body"] == body
    assert call["params"] is None
