"""MCP tüm araçlar birim testleri (46 araç; gerçek ağ/Telegram YOK).

Registry'de 46 aracın ve her biri için geçerli JSON Schema'nın bulunduğunu,
32 yeni aracın fake `TGAPIClient` üzerinde doğru istemci metodunu/argümanlarını
çağırdığını, `tg_job_events` SSE ayrıştırma/timeout davranışını ve hata
zarflarını deterministik olarak sınar.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional

import pytest

from clients.tgapi_client import ApiError
from clients.tgapi_mcp.server import MCPServer
from clients.tgapi_mcp.tools import jobs as jobs_tools
from clients.tgapi_mcp.tools.registry import TOOL_HANDLERS
from clients.tgapi_mcp.tools.schemas import TOOLS
from clients.tgapi_mcp.hints import HINTS, ToolValidationError

pytestmark = pytest.mark.unit

EXISTING_TOOLS = [
    "tg_health",
    "tg_list_accounts",
    "tg_upload_file",
    "tg_send_message",
    "tg_get_job",
    "tg_wait_job",
    "tg_list_chats",
    "tg_get_messages",
    "tg_list_topics",
    "tg_search",
    "tg_precheck_upload",
    "tg_download",
    "tg_forward",
    "tg_send_album",
]

NEW_TOOLS = [
    "tg_get_account",
    "tg_add_account",
    "tg_remove_account",
    "tg_account_status",
    "tg_login_send_code",
    "tg_login_verify",
    "tg_login_qr_start",
    "tg_login_qr_status",
    "tg_logout",
    "tg_edit_message",
    "tg_delete_message",
    "tg_react_message",
    "tg_bulk_forward",
    "tg_get_chat",
    "tg_join_chat",
    "tg_leave_chat",
    "tg_list_participants",
    "tg_create_invite",
    "tg_create_topic",
    "tg_get_topic",
    "tg_update_topic",
    "tg_pin_message",
    "tg_list_jobs",
    "tg_cancel_job",
    "tg_retry_job",
    "tg_job_events",
    "tg_list_webhooks",
    "tg_create_webhook",
    "tg_get_webhook",
    "tg_update_webhook",
    "tg_test_webhook",
    "tg_list_webhook_deliveries",
]

ALL_TOOLS = EXISTING_TOOLS + NEW_TOOLS


class FakeClient:
    """Kayıtlı çağrılar döndüren, ağa çıkmayan fake TGAPIClient."""

    def __init__(
        self,
        *,
        event_lines: Optional[List[str]] = None,
        fail_on: Optional[str] = None,
    ) -> None:
        self.calls: List[tuple[str, tuple[Any, ...], Dict[str, Any]]] = []
        self.last_request_id = "req-fake"
        self.event_lines = list(event_lines or [])
        self.fail_on = fail_on
        self.stream_closed = False

    def _record(self, method: str, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        if self.fail_on == method:
            raise ApiError(
                code="NOT_FOUND",
                message="Kayıt bulunamadı",
                status=404,
                request_id="req-err",
            )
        self.calls.append((method, args, kwargs))
        return {"method": method}

    # -- hesap -------------------------------------------------------------
    def create_account(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("create_account", dict(body))

    def remove_account(
        self, account: str, delete_session: bool = False
    ) -> Dict[str, Any]:
        return self._record(
            "remove_account", account, delete_session=delete_session
        )

    def account_status(self, account: str) -> Dict[str, Any]:
        return self._record("account_status", account)

    def login_send_code(
        self, account: str, phone: Optional[str] = None
    ) -> Dict[str, Any]:
        return self._record("login_send_code", account, phone=phone)

    def login_verify(
        self, account: str, code: str, password: Optional[str] = None
    ) -> Dict[str, Any]:
        return self._record(
            "login_verify", account, code, password=password
        )

    def login_qr_start(self, account: str) -> Dict[str, Any]:
        return self._record("login_qr_start", account)

    def login_qr_status(self, account: str, login_id: str) -> Dict[str, Any]:
        return self._record("login_qr_status", account, login_id)

    def logout(self, account: str) -> Dict[str, Any]:
        return self._record("logout", account)

    # -- mevcut okuma ------------------------------------------------------
    def account(self, account: str) -> Dict[str, Any]:
        return self._record("account", account)

    def chat(
        self, chat: str, *, account: Optional[str] = None
    ) -> Dict[str, Any]:
        return self._record("chat", chat, account=account)

    def topic(
        self, chat: str, topic_id: int, *, account: Optional[str] = None
    ) -> Dict[str, Any]:
        return self._record("topic", chat, topic_id, account=account)

    # -- mesaj eylemleri / toplu forward -----------------------------------
    def edit_message(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("edit_message", dict(body))

    def delete_message(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("delete_message", dict(body))

    def react_message(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("react_message", dict(body))

    def bulk_forward(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("bulk_forward", dict(body))

    # -- sohbet yönetimi ---------------------------------------------------
    def join_chat(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("join_chat", dict(body))

    def leave_chat(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("leave_chat", dict(body))

    def chat_participants(
        self,
        chat: str,
        account: Optional[str] = None,
        limit: Optional[int] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self._record(
            "chat_participants",
            chat,
            account=account,
            limit=limit,
            search=search,
        )

    def create_chat_invite(
        self, chat: str, body: Mapping[str, Any]
    ) -> Dict[str, Any]:
        return self._record("create_chat_invite", chat, dict(body))

    def create_topic(
        self, chat: str, body: Mapping[str, Any]
    ) -> Dict[str, Any]:
        return self._record("create_topic", chat, dict(body))

    def update_topic(
        self, chat: str, topic_id: int, body: Mapping[str, Any]
    ) -> Dict[str, Any]:
        return self._record("update_topic", chat, topic_id, dict(body))

    def pin_message(self, chat: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("pin_message", chat, dict(body))

    # -- job ---------------------------------------------------------------
    def jobs(
        self,
        *,
        account: Optional[str] = None,
        status: Optional[str] = None,
        kind: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> Dict[str, Any]:
        return self._record(
            "jobs",
            account=account,
            status=status,
            kind=kind,
            limit=limit,
            offset=offset,
        )

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        return self._record("cancel_job", job_id)

    def retry_job(self, job_id: str) -> Dict[str, Any]:
        return self._record("retry_job", job_id)

    def job_events(
        self,
        job_id: str,
        *,
        timeout_seconds: Optional[int] = None,
        timeout: Optional[float] = None,
    ):
        self.calls.append(
            (
                "job_events",
                (job_id,),
                {"timeout_seconds": timeout_seconds, "timeout": timeout},
            )
        )
        try:
            for line in self.event_lines:
                yield line
        finally:
            self.stream_closed = True

    # -- webhook -----------------------------------------------------------
    def webhooks(self) -> Dict[str, Any]:
        return self._record("webhooks")

    def create_webhook(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._record("create_webhook", dict(body))

    def webhook(self, webhook_id: str) -> Dict[str, Any]:
        return self._record("webhook", webhook_id)

    def update_webhook(
        self, webhook_id: str, body: Mapping[str, Any]
    ) -> Dict[str, Any]:
        return self._record("update_webhook", webhook_id, dict(body))

    def test_webhook(self, webhook_id: str) -> Dict[str, Any]:
        return self._record("test_webhook", webhook_id)

    def webhook_deliveries(
        self, webhook_id: str, *, limit: Optional[int] = None
    ) -> Dict[str, Any]:
        return self._record("webhook_deliveries", webhook_id, limit=limit)


# ---------------------------------------------------------------------------
# Registry / şema bütünlüğü
# ---------------------------------------------------------------------------
def test_registry_has_46_tools_and_schemas():
    assert len(EXISTING_TOOLS) == 14
    assert len(NEW_TOOLS) == 32
    assert len(ALL_TOOLS) == 46
    assert len(set(ALL_TOOLS)) == 46

    handler_names = list(TOOL_HANDLERS)
    assert len(handler_names) == 46, f"handler sayısı: {len(handler_names)}"
    assert set(handler_names) == set(ALL_TOOLS)

    schema_names = [tool["name"] for tool in TOOLS]
    assert len(TOOLS) == 46, f"schema sayısı: {len(TOOLS)}"
    assert len(set(schema_names)) == 46
    assert set(schema_names) == set(ALL_TOOLS)
    assert set(schema_names) == set(handler_names)


def test_every_tool_schema_is_valid_object_and_unique():
    for tool in TOOLS:
        name = tool["name"]
        assert isinstance(tool.get("description"), str) and tool["description"], name
        schema = tool.get("inputSchema")
        assert isinstance(schema, dict), name
        assert schema.get("type") == "object", name
        assert isinstance(schema.get("properties"), dict), name
        assert schema.get("additionalProperties") is False, name
        for key, prop in schema["properties"].items():
            assert isinstance(prop, dict), f"{name}.{key}"
            assert "type" in prop or "enum" in prop, f"{name}.{key}"


def test_required_fields_match_contract_for_new_tools():
    by_name = {tool["name"]: tool["inputSchema"] for tool in TOOLS}
    expected_required = {
        "tg_get_account": {"account"},
        "tg_add_account": {"id"},
        "tg_remove_account": {"account"},
        "tg_account_status": {"account"},
        "tg_login_send_code": {"account"},
        "tg_login_verify": {"account", "code"},
        "tg_login_qr_start": {"account"},
        "tg_login_qr_status": {"account", "login_id"},
        "tg_logout": {"account"},
        "tg_edit_message": {"target", "message_id", "text"},
        "tg_delete_message": {"target", "message_id"},
        "tg_react_message": {"target", "message_id"},
        "tg_bulk_forward": {"target", "messages"},
        "tg_get_chat": {"chat"},
        "tg_join_chat": {"account", "chat"},
        "tg_leave_chat": {"account", "chat"},
        "tg_list_participants": {"chat"},
        "tg_create_invite": {"chat", "account"},
        "tg_create_topic": {"chat", "account", "title"},
        "tg_get_topic": {"chat", "topic_id"},
        "tg_update_topic": {"chat", "topic_id", "account"},
        "tg_pin_message": {"chat", "account", "message_id"},
        "tg_list_jobs": set(),
        "tg_cancel_job": {"job_id"},
        "tg_retry_job": {"job_id"},
        "tg_job_events": {"job_id"},
        "tg_list_webhooks": set(),
        "tg_create_webhook": {"url"},
        "tg_get_webhook": {"webhook_id"},
        "tg_update_webhook": {"webhook_id"},
        "tg_test_webhook": {"webhook_id"},
        "tg_list_webhook_deliveries": {"webhook_id"},
    }
    assert set(expected_required) == set(NEW_TOOLS)
    for name, required in expected_required.items():
        schema = by_name[name]
        for field in required:
            assert field in schema["properties"], f"{name}.{field} yok"
        assert set(schema.get("required") or []) == required, name
    bulk_messages = by_name["tg_bulk_forward"]["properties"]["messages"]
    assert bulk_messages["minItems"] == 1
    assert bulk_messages["maxItems"] == 50
    assert bulk_messages["items"]["additionalProperties"] is False


def test_schema_allows_downloading_status_and_null_react_emoji():
    by_name = {tool["name"]: tool["inputSchema"] for tool in TOOLS}
    status_schema = by_name["tg_list_jobs"]["properties"]["status"]
    assert "downloading" in (status_schema.get("enum") or [])
    emoji_schema = by_name["tg_react_message"]["properties"]["emoji"]
    assert emoji_schema.get("type") == ["string", "null"]


def test_hints_cover_account_busy_rate_limited_and_forbidden():
    for code in ("ACCOUNT_BUSY", "RATE_LIMITED", "FORBIDDEN"):
        hint = HINTS.get(code)
        assert isinstance(hint, str) and hint.strip(), f"HINTS[{code!r}] eksik"


# ---------------------------------------------------------------------------
# Yeni araçlar: doğru client metodu/argümanları
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tool,arguments,method,expected_args,expected_kwargs",
    [
        ("tg_get_account", {"account": "test"}, "account", ("test",), {}),
        (
            "tg_add_account",
            {
                "id": "acc2",
                "label": "Yeni",
                "session": "/tmp/session",
                "api_id": 123,
                "api_hash": "secret-hash",
            },
            "create_account",
            (
                {
                    "id": "acc2",
                    "label": "Yeni",
                    "session": "/tmp/session",
                    "api_id": 123,
                    "api_hash": "secret-hash",
                },
            ),
            {},
        ),
        (
            "tg_remove_account",
            {"account": "test", "delete_session": True},
            "remove_account",
            ("test",),
            {"delete_session": True},
        ),
        (
            "tg_account_status",
            {"account": "test"},
            "account_status",
            ("test",),
            {},
        ),
        (
            "tg_login_send_code",
            {"account": "test", "phone": "+905551112233"},
            "login_send_code",
            ("test",),
            {"phone": "+905551112233"},
        ),
        (
            "tg_login_verify",
            {"account": "test", "code": "12345", "password": "pw"},
            "login_verify",
            ("test", "12345"),
            {"password": "pw"},
        ),
        (
            "tg_login_qr_start",
            {"account": "test"},
            "login_qr_start",
            ("test",),
            {},
        ),
        (
            "tg_login_qr_status",
            {"account": "test", "login_id": "qr-1"},
            "login_qr_status",
            ("test", "qr-1"),
            {},
        ),
        ("tg_logout", {"account": "test"}, "logout", ("test",), {}),
        (
            "tg_edit_message",
            {
                "account": "test",
                "target": "me",
                "message_id": 5,
                "text": "yeni metin",
                "parse_mode": "html",
            },
            "edit_message",
            (
                {
                    "account": "test",
                    "target": "me",
                    "message_id": 5,
                    "text": "yeni metin",
                    "parse_mode": "html",
                },
            ),
            {},
        ),
        (
            "tg_delete_message",
            {"account": "test", "target": "me", "message_id": 5, "revoke": False},
            "delete_message",
            (
                {
                    "account": "test",
                    "target": "me",
                    "message_id": 5,
                    "revoke": False,
                },
            ),
            {},
        ),
        (
            "tg_react_message",
            {
                "account": "test",
                "target": "me",
                "message_id": 5,
                "emoji": "👍",
                "big": True,
            },
            "react_message",
            (
                {
                    "account": "test",
                    "target": "me",
                    "message_id": 5,
                    "emoji": "👍",
                    "big": True,
                },
            ),
            {},
        ),
        (
            "tg_bulk_forward",
            {
                "account": "test",
                "target": "me",
                "topic": 7,
                "hide_author": True,
                "drop_media_captions": True,
                "messages": [
                    {"message_link": "https://t.me/c/1/2"},
                    {
                        "chat": "@kanal",
                        "message_id": 3,
                        "idempotency_key": "k1",
                        "hide_author": False,
                        "drop_media_captions": False,
                        "topic": 9,
                    },
                ],
            },
            "bulk_forward",
            (
                {
                    "target": "me",
                    "messages": [
                        {"message_link": "https://t.me/c/1/2"},
                        {
                            "chat": "@kanal",
                            "message_id": 3,
                            "idempotency_key": "k1",
                            "hide_author": False,
                            "drop_media_captions": False,
                            "topic": 9,
                        },
                    ],
                    "account": "test",
                    "topic": 7,
                    "hide_author": True,
                    "drop_media_captions": True,
                },
            ),
            {},
        ),
        (
            "tg_get_chat",
            {"chat": "@kanal", "account": "test"},
            "chat",
            ("@kanal",),
            {"account": "test"},
        ),
        (
            "tg_join_chat",
            {"account": "test", "chat": "@kanal"},
            "join_chat",
            ({"account": "test", "chat": "@kanal"},),
            {},
        ),
        (
            "tg_leave_chat",
            {"account": "test", "chat": "@kanal"},
            "leave_chat",
            ({"account": "test", "chat": "@kanal"},),
            {},
        ),
        (
            "tg_list_participants",
            {"chat": "@kanal", "account": "test", "limit": 25, "search": "ali"},
            "chat_participants",
            ("@kanal",),
            {"account": "test", "limit": 25, "search": "ali"},
        ),
        (
            "tg_create_invite",
            {
                "chat": "@kanal",
                "account": "test",
                "expire_seconds": 60,
                "usage_limit": 5,
                "request_needed": True,
            },
            "create_chat_invite",
            (
                "@kanal",
                {
                    "account": "test",
                    "expire_seconds": 60,
                    "usage_limit": 5,
                    "request_needed": True,
                },
            ),
            {},
        ),
        (
            "tg_create_topic",
            {
                "chat": "@forum",
                "account": "test",
                "title": "Duyuru",
                "icon_color": 123,
                "icon_emoji_id": 456,
            },
            "create_topic",
            (
                "@forum",
                {
                    "account": "test",
                    "title": "Duyuru",
                    "icon_color": 123,
                    "icon_emoji_id": 456,
                },
            ),
            {},
        ),
        (
            "tg_get_topic",
            {"chat": "@forum", "topic_id": 2, "account": "test"},
            "topic",
            ("@forum", 2),
            {"account": "test"},
        ),
        (
            "tg_update_topic",
            {
                "chat": "@forum",
                "topic_id": 2,
                "account": "test",
                "title": "Yeni",
                "closed": False,
            },
            "update_topic",
            (
                "@forum",
                2,
                {"account": "test", "title": "Yeni", "closed": False},
            ),
            {},
        ),
        (
            "tg_pin_message",
            {
                "chat": "@forum",
                "account": "test",
                "message_id": 8,
                "unpin": True,
            },
            "pin_message",
            ("@forum", {"account": "test", "message_id": 8, "unpin": True}),
            {},
        ),
        (
            "tg_list_jobs",
            {
                "account": "test",
                "status": "failed",
                "kind": "upload",
                "limit": 10,
                "offset": 5,
            },
            "jobs",
            (),
            {
                "account": "test",
                "status": "failed",
                "kind": "upload",
                "limit": 10,
                "offset": 5,
            },
        ),
        (
            "tg_list_jobs",
            {"status": "downloading"},
            "jobs",
            (),
            {
                "account": None,
                "status": "downloading",
                "kind": None,
                "limit": None,
                "offset": None,
            },
        ),
        ("tg_cancel_job", {"job_id": "j1"}, "cancel_job", ("j1",), {}),
        ("tg_retry_job", {"job_id": "j1"}, "retry_job", ("j1",), {}),
        ("tg_list_webhooks", {}, "webhooks", (), {}),
        (
            "tg_create_webhook",
            {
                "url": "https://example.test/hook",
                "events": ["job.done"],
                "secret": "supersecret",
                "account": "test",
                "enabled": False,
            },
            "create_webhook",
            (
                {
                    "url": "https://example.test/hook",
                    "events": ["job.done"],
                    "secret": "supersecret",
                    "account": "test",
                    "enabled": False,
                },
            ),
            {},
        ),
        (
            "tg_get_webhook",
            {"webhook_id": "wh1"},
            "webhook",
            ("wh1",),
            {},
        ),
        (
            "tg_update_webhook",
            {"webhook_id": "wh1", "enabled": False, "account": None},
            "update_webhook",
            ("wh1", {"account": None, "enabled": False}),
            {},
        ),
        (
            "tg_test_webhook",
            {"webhook_id": "wh1"},
            "test_webhook",
            ("wh1",),
            {},
        ),
        (
            "tg_list_webhook_deliveries",
            {"webhook_id": "wh1", "limit": 15},
            "webhook_deliveries",
            ("wh1",),
            {"limit": 15},
        ),
    ],
)
def test_new_tool_calls_expected_client_method_with_arguments(
    tool, arguments, method, expected_args, expected_kwargs
):
    fake = FakeClient()
    result = TOOL_HANDLERS[tool](fake, arguments)
    assert result == {"method": method}
    assert len(fake.calls) == 1
    called_method, called_args, called_kwargs = fake.calls[0]
    assert called_method == method
    assert called_args == expected_args
    assert called_kwargs == expected_kwargs


# ---------------------------------------------------------------------------
# tg_job_events: SSE ayrıştırma / terminal / timeout
# ---------------------------------------------------------------------------
def test_job_events_parses_sse_and_stops_at_end():
    fake = FakeClient(
        event_lines=[
            "event: job",
            'data: {"id":"j1","status":"running"}',
            "",
            ": ping",
            "",
            "event: job",
            'data: {"id":"j1","status":"done"}',
            "",
            "event: end",
            'data: {"job_id":"j1","status":"done"}',
            "",
            "event: job",
            'data: {"id":"j1","status":"should-not-read"}',
            "",
        ]
    )
    result = TOOL_HANDLERS["tg_job_events"](
        fake, {"job_id": "j1", "timeout_seconds": 12}
    )
    assert fake.calls == [
        (
            "job_events",
            ("j1",),
            {"timeout_seconds": 12, "timeout": None},
        )
    ]
    assert fake.stream_closed is True
    assert result == {
        "events": [
            {"event": "job", "data": {"id": "j1", "status": "running"}},
            {"event": "job", "data": {"id": "j1", "status": "done"}},
            {"event": "end", "data": {"job_id": "j1", "status": "done"}},
        ]
    }


def test_job_events_default_timeout_and_multiline_data_and_timeout_event():
    fake = FakeClient(
        event_lines=[
            "event: timeout",
            'data: {"job_id":"j1","status":"running"}',
            "",
            "event: job",
            'data: {"ignored":true}',
            "",
        ]
    )
    result = TOOL_HANDLERS["tg_job_events"](fake, {"job_id": "j1"})
    assert fake.calls[0][2]["timeout_seconds"] == 30
    assert fake.stream_closed is True
    assert result == {
        "events": [
            {
                "event": "timeout",
                "data": {"job_id": "j1", "status": "running"},
            }
        ]
    }


def test_job_events_parses_non_json_data_and_trailing_event():
    fake = FakeClient(
        event_lines=[
            "data: plain text",
            "",
            "event: job",
            'data: {"a": 1,',
            'data: "b": 2}',
            "",
            "event: job",
            "data: trailing",
        ]
    )
    result = TOOL_HANDLERS["tg_job_events"](fake, {"job_id": "j1"})
    assert result == {
        "events": [
            {"event": "message", "data": "plain text"},
            {"event": "job", "data": {'a': 1, "b": 2}},
            {"event": "job", "data": "trailing"},
        ]
    }


def test_job_events_stops_when_deadline_expires(monkeypatch):
    consumed = {"count": 0}

    def infinite_lines():
        while True:
            consumed["count"] += 1
            yield "event: job"
            yield 'data: {"id":"j1","status":"running"}'
            yield ""

    class Clock:
        def __init__(self) -> None:
            self.value = 0.0

        def __call__(self) -> float:
            current = self.value
            self.value += 0.4
            return current

    fake = FakeClient()
    stream = infinite_lines()
    fake.event_lines = stream
    monkeypatch.setattr(
        jobs_tools, "time", SimpleNamespace(monotonic=Clock())
    )
    result = TOOL_HANDLERS["tg_job_events"](
        fake, {"job_id": "j1", "timeout_seconds": 1}
    )
    assert isinstance(result, dict) and "events" in result
    assert consumed["count"] <= 3
    assert fake.stream_closed is True


# ---------------------------------------------------------------------------
# Doğrulama hataları (HTTP'ye gitmez)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tool,arguments",
    [
        ("tg_get_account", {}),
        ("tg_add_account", {}),
        ("tg_remove_account", {}),
        ("tg_account_status", {}),
        ("tg_login_send_code", {}),
        ("tg_login_verify", {"account": "test"}),
        ("tg_login_qr_start", {}),
        ("tg_login_qr_status", {"account": "test"}),
        ("tg_logout", {}),
        ("tg_edit_message", {"target": "me", "message_id": 1}),
        ("tg_edit_message", {"target": "me", "message_id": 1, "text": "x", "parse_mode": "md2"}),
        ("tg_delete_message", {"target": "me"}),
        ("tg_react_message", {"target": "me"}),
        ("tg_bulk_forward", {"target": "me"}),
        ("tg_bulk_forward", {"target": "me", "messages": []}),
        (
            "tg_bulk_forward",
            {"target": "me", "messages": [{"message_link": "https://t.me/c/1/2", "chat": "me"}]},
        ),
        (
            "tg_bulk_forward",
            {"target": "me", "messages": [{"chat": "me"}]},
        ),
        (
            "tg_bulk_forward",
            {
                "target": "me",
                "messages": [{"chat": "me", "message_id": 1, "drop_media_captions": True}],
            },
        ),
        (
            "tg_bulk_forward",
            {
                "target": "me",
                "hide_author": True,
                "messages": [{"chat": "me", "message_id": 1, "hide_author": False, "drop_media_captions": True}],
            },
        ),
        ("tg_get_chat", {}),
        ("tg_join_chat", {"chat": "me"}),
        ("tg_leave_chat", {"chat": "me"}),
        ("tg_list_participants", {}),
        ("tg_list_participants", {"chat": "me", "limit": 201}),
        ("tg_create_invite", {"chat": "me"}),
        ("tg_create_topic", {"chat": "me", "account": "test"}),
        ("tg_get_topic", {"chat": "me"}),
        ("tg_update_topic", {"chat": "me", "topic_id": 1, "account": "test"}),
        ("tg_pin_message", {"chat": "me", "account": "test"}),
        ("tg_list_jobs", {"status": "bilinmeyen"}),
        ("tg_list_jobs", {"kind": "bilinmeyen"}),
        ("tg_cancel_job", {}),
        ("tg_retry_job", {}),
        ("tg_job_events", {}),
        ("tg_job_events", {"job_id": "j1", "timeout_seconds": 0}),
        ("tg_create_webhook", {}),
        ("tg_create_webhook", {"url": "http://x", "events": ["bad.event"]}),
        ("tg_create_webhook", {"url": "http://x", "secret": "kisa"}),
        ("tg_get_webhook", {}),
        ("tg_update_webhook", {"webhook_id": "wh1"}),
        ("tg_test_webhook", {}),
        ("tg_list_webhook_deliveries", {}),
    ],
)
def test_validation_errors_raise_without_calling_client(tool, arguments):
    fake = FakeClient()
    with pytest.raises(ToolValidationError):
        TOOL_HANDLERS[tool](fake, arguments)
    assert fake.calls == []


# ---------------------------------------------------------------------------
# MCP zarfı: başarı ve API hatası
# ---------------------------------------------------------------------------
def test_mcp_server_tool_call_success_envelope():
    fake = FakeClient()
    server = MCPServer(client=fake)
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "tg_account_status",
                "arguments": {"account": "test"},
            },
        }
    )
    result = response["result"]
    assert result["isError"] is False
    payload = json.loads(result["content"][0]["text"])
    assert payload == {
        "ok": True,
        "data": {"method": "account_status"},
        "request_id": "req-fake",
    }


def test_mcp_server_maps_api_error_with_hint():
    fake = FakeClient(fail_on="account")
    server = MCPServer(client=fake)
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "tg_get_account",
                "arguments": {"account": "yok"},
            },
        }
    )
    result = response["result"]
    assert result["isError"] is True
    payload = json.loads(result["content"][0]["text"])
    assert payload["ok"] is False
    assert payload["error"]["code"] == "NOT_FOUND"
    assert payload["request_id"] == "req-err"
    assert "hint" in payload


def test_mcp_server_tool_list_contains_all_46():
    server = MCPServer(client=FakeClient())
    response = server.handle_message(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}
    )
    tools = response["result"]["tools"]
    assert len(tools) == 46
    assert {tool["name"] for tool in tools} == set(ALL_TOOLS)
