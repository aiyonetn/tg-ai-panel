"""Telegram'sız birim testleri: albüm mantığı (§19/§19.1) ve 32-bit mesaj ID guard'ı.

Gerçek Telegram/HTTP bağlantısı YOKTUR; mesaj gönderilmez. `build_album_result`,
`send_album`, `_album_messages_from_result`, `ensure_message_exists` ve `get_message`
fake client / minimal `TelegramManager` ile deterministik olarak sınanır.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from telethon import functions, types

from tgapi.api.schemas.album import AlbumRequest
from tgapi.telegram import sending as tm
from tgapi.domain.errors import ApiError
from tgapi.telegram.manager import TelegramManager
from tgapi.workers.results.album_result import build_album_result

pytestmark = pytest.mark.unit

USER_ENTITY = types.User(id=777, first_name="Hedef", username="hedef")
SOURCE_DATE = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
CHAT_ID = 8880571411
MAX_MESSAGE_ID = 2_147_483_647


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _manager(max_flood_wait_s: int = 5) -> TelegramManager:
    manager = object.__new__(TelegramManager)
    manager.config = SimpleNamespace(max_flood_wait_s=max_flood_wait_s)
    return manager


def _document(
    *,
    doc_id: int = 9001,
    size: int = 1024,
    name: str = "bolum.mp4",
    is_video: bool = True,
):
    attributes = []
    if is_video:
        attributes.append(types.DocumentAttributeVideo(duration=1.0, w=1280, h=720))
    if name:
        attributes.append(types.DocumentAttributeFilename(file_name=name))
    return types.Document(
        id=doc_id,
        access_hash=doc_id,
        file_reference=b"",
        date=None,
        mime_type="video/mp4" if is_video else "application/octet-stream",
        size=size,
        dc_id=2,
        attributes=attributes,
        thumbs=None,
    )


def _message(
    *,
    msg_id: int,
    document=None,
    grouped_id=None,
    include_grouped: bool = True,
    reply_to=None,
):
    payload = {
        "id": msg_id,
        "chat_id": CHAT_ID,
        "date": SOURCE_DATE,
        "document": document,
        "reply_to": reply_to,
    }
    if include_grouped:
        payload["grouped_id"] = grouped_id
    return SimpleNamespace(**payload)


def _meta(name: str, size: int, *, is_video: bool, sha256: str = "a" * 64):
    return {
        "file_name": name,
        "size": size,
        "sha256": sha256,
        "is_video": is_video,
    }


def _build_album_result(messages, items_meta, **overrides):
    kwargs = {
        "messages": messages,
        "items_meta": items_meta,
        "topic": None,
        "reply_to_message_id": None,
        "silent": False,
        "upload_seconds": 1.0,
        "send_seconds": 0.5,
        "flood_waits": 0,
        "retries": 0,
    }
    kwargs.update(overrides)
    return build_album_result(**kwargs)


# ---------------------------------------------------------------------------
# build_album_result
# ---------------------------------------------------------------------------
def test_build_album_result_homogeneous_grouped():
    first_doc = _document(doc_id=9001, size=123, name="bolum1.srt", is_video=False)
    second_doc = _document(doc_id=9002, size=456, name="bolum2.srt", is_video=False)
    reply = SimpleNamespace(reply_to_msg_id=480, reply_to_top_id=55)
    messages = [
        _message(
            msg_id=540,
            document=first_doc,
            grouped_id=9876543210123456789,
            reply_to=reply,
        ),
        _message(
            msg_id=541,
            document=second_doc,
            grouped_id=9876543210123456789,
        ),
    ]
    metas = [
        _meta("bolum1.srt", 123, is_video=False, sha256="b" * 64),
        _meta("bolum2.srt", 456, is_video=False, sha256="c" * 64),
    ]

    result = _build_album_result(
        messages,
        metas,
        topic=55,
        reply_to_message_id=480,
        silent=True,
        upload_seconds=1.0,
        send_seconds=0.5,
        flood_waits=2,
        retries=1,
    )

    assert result["chat_id"] == CHAT_ID
    assert result["topic"] == 55
    assert result["date"] == "2026-12-16T12:00:00Z"
    assert result["count"] == 2
    assert result["message_ids"] == [540, 541]
    assert result["grouped"] is True
    assert result["grouped_id"] == 9876543210123456789
    assert result["reply_to"] == {"reply_to_msg_id": 480, "reply_to_top_id": 55}
    assert result["reply_to_message_id"] == 480
    assert result["silent"] is True
    assert result["verification"] == {
        "count": 2,
        "all_size_ok": True,
        "grouped": True,
    }
    assert result["groups"] == [
        {
            "indexes": [0, 1],
            "message_ids": [540, 541],
            "grouped_id": 9876543210123456789,
            "grouped": True,
        }
    ]

    first, second = result["items"]
    assert first["index"] == 0
    assert first["message_id"] == 540
    assert first["file_name"] == "bolum1.srt"
    assert first["size"] == 123
    assert first["sha256"] == "b" * 64
    assert first["media_type"] == "document"
    assert first["subtitle"] is True
    assert first["grouped_id"] == 9876543210123456789
    assert first["document"]["id"] == 9001
    assert first["document"]["name"] == "bolum1.srt"
    assert first["document"]["has_video_attribute"] is False
    assert first["document"]["duration"] is None
    assert first["document"]["width"] is None
    assert first["document"]["height"] is None
    assert first["verification"] == {"size_ok": True, "remote_size": 123}

    assert second["index"] == 1
    assert second["message_id"] == 541
    assert second["file_name"] == "bolum2.srt"
    assert second["size"] == 456
    assert second["sha256"] == "c" * 64
    assert second["media_type"] == "document"
    assert second["subtitle"] is True
    assert second["grouped_id"] == 9876543210123456789
    assert second["document"]["id"] == 9002
    assert second["document"]["name"] == "bolum2.srt"
    assert second["document"]["has_video_attribute"] is False
    assert second["verification"] == {"size_ok": True, "remote_size": 456}

    assert result["upload_seconds"] == 1.0
    assert result["send_seconds"] == 0.5
    assert result["total_seconds"] == 1.5
    assert result["flood_waits"] == 2
    assert result["retries"] == 1


def test_build_album_result_mixed_is_not_grouped():
    messages = [
        _message(
            msg_id=540,
            document=_document(doc_id=9001, size=1024, name="bolum.mp4", is_video=True),
            grouped_id=None,
        ),
        _message(
            msg_id=541,
            document=_document(doc_id=9002, size=123, name="bolum.srt", is_video=False),
            grouped_id=None,
        ),
    ]
    metas = [
        _meta("bolum.mp4", 1024, is_video=True),
        _meta("bolum.srt", 123, is_video=False),
    ]

    result = _build_album_result(messages, metas)

    assert result["count"] == 2
    assert result["message_ids"] == [540, 541]
    assert result["grouped"] is False
    assert result["grouped_id"] is None
    assert result["verification"]["grouped"] is False
    assert result["groups"] == [
        {"indexes": [0], "message_ids": [540], "grouped_id": None, "grouped": False},
        {"indexes": [1], "message_ids": [541], "grouped_id": None, "grouped": False},
    ]
    assert [item["grouped_id"] for item in result["items"]] == [None, None]
    assert [item["media_type"] for item in result["items"]] == ["video", "document"]
    assert [item["subtitle"] for item in result["items"]] == [False, True]


def test_build_album_result_legacy_messages_without_grouped_id_attribute():
    messages = [
        _message(
            msg_id=540,
            document=_document(doc_id=9001, size=1024, name="a.bin", is_video=True),
            include_grouped=False,
        ),
        _message(
            msg_id=541,
            document=_document(doc_id=9002, size=1024, name="b.bin", is_video=True),
            include_grouped=False,
        ),
    ]
    metas = [
        _meta("a.bin", 1024, is_video=True),
        _meta("b.bin", 1024, is_video=True),
    ]

    result = _build_album_result(messages, metas)

    assert result["grouped"] is False
    assert result["grouped_id"] is None
    assert result["groups"] == [
        {"indexes": [0], "message_ids": [540], "grouped_id": None, "grouped": False},
        {"indexes": [1], "message_ids": [541], "grouped_id": None, "grouped": False},
    ]
    assert [item["grouped_id"] for item in result["items"]] == [None, None]


def test_build_album_result_single_item_is_not_grouped():
    messages = [
        _message(
            msg_id=540,
            document=_document(doc_id=9001, size=123, name="tek.srt", is_video=False),
            grouped_id=None,
        )
    ]
    metas = [_meta("tek.srt", 123, is_video=False)]

    result = _build_album_result(messages, metas, silent=True)

    assert result["count"] == 1
    assert result["message_ids"] == [540]
    assert result["grouped"] is False
    assert result["grouped_id"] is None
    assert result["silent"] is True
    assert result["groups"] == [
        {"indexes": [0], "message_ids": [540], "grouped_id": None, "grouped": False}
    ]
    assert result["verification"] == {
        "count": 1,
        "all_size_ok": True,
        "grouped": False,
    }
    item = result["items"][0]
    assert item["message_id"] == 540
    assert item["media_type"] == "document"
    assert item["subtitle"] is True


def test_build_album_result_reports_size_mismatch():
    messages = [
        _message(
            msg_id=540,
            document=_document(doc_id=9001, size=1000, name="a.mp4", is_video=True),
            grouped_id=None,
        )
    ]
    metas = [_meta("a.mp4", 1024, is_video=True)]

    result = _build_album_result(messages, metas)

    assert result["items"][0]["verification"] == {"size_ok": False, "remote_size": 1000}
    assert result["verification"]["all_size_ok"] is False


# ---------------------------------------------------------------------------
# send_album: koşu bölme, argümanlar ve caption/sıra eşlemesi
# ---------------------------------------------------------------------------
class _AlbumFakeClient:
    """`send_album` için Telethon istemcisi taklidi; RPC çağrılarını yakalar."""

    def __init__(self) -> None:
        self.requests: list[Any] = []
        self.runs_messages: list[list[Any]] = []
        self.parse_calls: list[tuple[str, str | None]] = []
        self.file_calls: list[dict[str, Any]] = []
        self.get_messages_calls: list[dict[str, Any]] = []
        self.next_message_id = 540
        self._messages_by_random_id: dict[int, Any] = {}

    async def get_input_entity(self, entity):
        return entity

    async def _parse_message_text(self, text: str, parse_mode: str | None):
        self.parse_calls.append((text, parse_mode))
        if parse_mode:
            return f"parsed:{text}", ["entity"]
        return text, None

    async def _file_to_media(
        self,
        input_file,
        *,
        force_document: bool = False,
        attributes=None,
        thumb=None,
        supports_streaming: bool = True,
        nosound_video: bool = False,
        **kwargs,
    ):
        self.file_calls.append(
            {
                "input_file": input_file,
                "force_document": force_document,
                "attributes": list(attributes or []),
                "thumb": thumb,
                "supports_streaming": supports_streaming,
                "nosound_video": nosound_video,
            }
        )
        doc_id = int(input_file.id)
        media = types.InputMediaDocument(
            types.InputDocument(id=doc_id, access_hash=doc_id, file_reference=b"")
        )
        return None, media, None

    async def __call__(self, request):
        assert isinstance(request, functions.messages.SendMultiMediaRequest), (
            f"beklenmeyen istek türü: {type(request).__name__}"
        )
        run_messages = []
        for single in request.multi_media:
            message = SimpleNamespace(id=self.next_message_id, grouped_id=None)
            self.next_message_id += 1
            self._messages_by_random_id[single.random_id] = message
            run_messages.append(message)
        self.requests.append(request)
        self.runs_messages.append(run_messages)
        return types.Updates(
            updates=[],
            users=[],
            chats=[],
            date=SOURCE_DATE,
            seq=0,
        )

    def _get_response_message(self, random_ids, result, entity):
        return [self._messages_by_random_id[int(rid)] for rid in random_ids]

    async def get_messages(self, entity, **kwargs):
        self.get_messages_calls.append({"entity": entity, "kwargs": kwargs})
        raise AssertionError("başarılı albüm yanıtında get_messages çağrılmamalı")


def _album_manager(monkeypatch, client: _AlbumFakeClient) -> TelegramManager:
    manager = _manager()

    async def get_client(account):
        return client

    monkeypatch.setattr(manager, "get_client", get_client)
    return manager


def _album_spec(
    *,
    file_id: int,
    media_class: str | None,
    caption: str,
    parse_mode: str | None = None,
    force_document: bool | None = None,
):
    if force_document is None:
        force_document = media_class == "document"
    return {
        "input_file": SimpleNamespace(id=file_id),
        "caption": caption,
        "parse_mode": parse_mode,
        "attributes": [],
        "thumb": None,
        "supports_streaming": True,
        "force_document": force_document,
        "media_class": media_class,
    }


def test_send_album_splits_mixed_classes_into_consecutive_runs(monkeypatch):
    client = _AlbumFakeClient()
    manager = _album_manager(monkeypatch, client)
    specs = [
        _album_spec(file_id=101, media_class="document", caption="D0", parse_mode="html"),
        _album_spec(file_id=102, media_class="video", caption="V1"),
        _album_spec(file_id=103, media_class="document", caption="D2"),
    ]

    messages = asyncio.run(
        manager.send_album(
            "test",
            USER_ENTITY,
            specs,
            topic=55,
            reply_to_message_id=480,
            silent=True,
        )
    )

    assert [msg.id for msg in messages] == [540, 541, 542]
    assert len(client.requests) == 3
    assert [len(req.multi_media) for req in client.requests] == [1, 1, 1]
    assert [[m.message for m in req.multi_media] for req in client.requests] == [
        ["parsed:D0"],
        ["V1"],
        ["D2"],
    ]
    assert client.requests[0].multi_media[0].entities == ["entity"]
    assert client.parse_calls == [("D0", "html"), ("V1", None), ("D2", None)]
    assert [call["input_file"].id for call in client.file_calls] == [101, 102, 103]
    assert [call["force_document"] for call in client.file_calls] == [True, False, True]

    for request in client.requests:
        assert request.peer is USER_ENTITY
        assert request.silent is True
        assert request.clear_draft is False

    first_reply = client.requests[0].reply_to
    assert isinstance(first_reply, types.InputReplyToMessage)
    assert first_reply.reply_to_msg_id == 480
    assert first_reply.top_msg_id == 55

    for request in client.requests[1:]:
        followup_reply = request.reply_to
        assert isinstance(followup_reply, types.InputReplyToMessage)
        assert followup_reply.reply_to_msg_id == 55
        assert followup_reply.top_msg_id is None

    assert client.get_messages_calls == []


def test_send_album_groups_only_adjacent_same_media_class(monkeypatch):
    client = _AlbumFakeClient()
    manager = _album_manager(monkeypatch, client)
    specs = [
        _album_spec(file_id=201, media_class="video", caption="V0"),
        _album_spec(file_id=202, media_class="video", caption="V1"),
        _album_spec(file_id=203, media_class="document", caption="D2"),
        _album_spec(file_id=204, media_class="document", caption="D3"),
        _album_spec(file_id=205, media_class="video", caption="V4"),
    ]

    messages = asyncio.run(manager.send_album("test", USER_ENTITY, specs))

    assert [msg.id for msg in messages] == [540, 541, 542, 543, 544]
    assert len(client.requests) == 3
    assert [len(req.multi_media) for req in client.requests] == [2, 2, 1]
    assert [
        caption
        for req in client.requests
        for caption in (single.message for single in req.multi_media)
    ] == ["V0", "V1", "D2", "D3", "V4"]
    assert [call["input_file"].id for call in client.file_calls] == [201, 202, 203, 204, 205]
    assert [msg.id for run in client.runs_messages for msg in run] == [
        540,
        541,
        542,
        543,
        544,
    ]

    for request in client.requests:
        assert request.reply_to is None
        assert request.silent is None
    assert client.get_messages_calls == []


def test_send_album_single_item_has_single_run(monkeypatch):
    client = _AlbumFakeClient()
    manager = _album_manager(monkeypatch, client)
    specs = [
        _album_spec(file_id=301, media_class="video", caption="solo"),
    ]

    messages = asyncio.run(manager.send_album("test", USER_ENTITY, specs))

    assert [msg.id for msg in messages] == [540]
    assert len(client.requests) == 1
    assert len(client.requests[0].multi_media) == 1
    assert client.requests[0].multi_media[0].message == "solo"
    assert client.requests[0].reply_to is None
    assert client.requests[0].silent is None
    assert client.get_messages_calls == []


def test_send_album_media_class_fallback_uses_force_document(monkeypatch):
    client = _AlbumFakeClient()
    manager = _album_manager(monkeypatch, client)
    specs = [
        _album_spec(file_id=401, media_class=None, caption="D0", force_document=True),
        _album_spec(file_id=402, media_class=None, caption="V1", force_document=False),
        _album_spec(file_id=403, media_class="document", caption="D2", force_document=False),
    ]

    asyncio.run(manager.send_album("test", USER_ENTITY, specs))

    assert [len(req.multi_media) for req in client.requests] == [1, 1, 1]
    assert [
        single.message for req in client.requests for single in req.multi_media
    ] == ["D0", "V1", "D2"]


# ---------------------------------------------------------------------------
# _album_messages_from_result: eşleme ve fallback
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("result_factory", [
    lambda: types.Updates(updates=[], users=[], chats=[], date=SOURCE_DATE, seq=0),
    lambda: types.UpdatesCombined(
        updates=[], users=[], chats=[], date=SOURCE_DATE, seq_start=0, seq=0
    ),
])
def test_album_messages_from_result_prefers_random_id_mapping(result_factory):
    multi_media = [SimpleNamespace(random_id=101), SimpleNamespace(random_id=102)]
    mapped = [SimpleNamespace(id=540), SimpleNamespace(id=541)]

    class Client:
        def __init__(self):
            self.random_ids = None
            self.get_messages_calls = 0

        def _get_response_message(self, random_ids, result, entity):
            self.random_ids = list(random_ids)
            return mapped

        async def get_messages(self, entity, **kwargs):
            self.get_messages_calls += 1
            return []

    client = Client()
    result = result_factory()

    messages = asyncio.run(
        tm._album_messages_from_result(client, USER_ENTITY, result, multi_media, None)
    )

    assert messages == mapped
    assert client.random_ids == [101, 102]
    assert client.get_messages_calls == 0


def test_album_messages_from_result_falls_back_to_recent_messages_sorted():
    multi_media = [SimpleNamespace(random_id=101), SimpleNamespace(random_id=102)]
    recent = [SimpleNamespace(id=11), SimpleNamespace(id=10), SimpleNamespace(id=12)]

    class Client:
        def __init__(self):
            self.limit = None

        def _get_response_message(self, random_ids, result, entity):
            return [SimpleNamespace(id=11), None]

        async def get_messages(self, entity, *, limit):
            self.limit = limit
            return recent

    client = Client()
    result = types.Updates(updates=[], users=[], chats=[], date=SOURCE_DATE, seq=0)

    messages = asyncio.run(
        tm._album_messages_from_result(client, USER_ENTITY, result, multi_media, None)
    )

    assert client.limit == 2
    assert [msg.id for msg in messages] == [10, 11]


def test_album_messages_from_result_fallback_returns_empty_when_too_few_recent():
    multi_media = [SimpleNamespace(random_id=101), SimpleNamespace(random_id=102)]

    class Client:
        def _get_response_message(self, random_ids, result, entity):
            raise RuntimeError("eşleme başarısız")

        async def get_messages(self, entity, *, limit):
            return [SimpleNamespace(id=10)]

    result = types.Updates(updates=[], users=[], chats=[], date=SOURCE_DATE, seq=0)

    messages = asyncio.run(
        tm._album_messages_from_result(Client(), USER_ENTITY, result, multi_media, None)
    )

    assert messages == []


def test_album_messages_from_result_update_short_sent_message_builds_single_message():
    multi_media = [SimpleNamespace(random_id=101)]
    reply_to = types.InputReplyToMessage(reply_to_msg_id=480, top_msg_id=55)
    result = types.UpdateShortSentMessage(
        id=777,
        pts=1,
        pts_count=1,
        date=SOURCE_DATE,
        out=False,
        media=None,
        entities=None,
    )

    class Client:
        _self_id = 999
        _mb_entity_cache = SimpleNamespace(get=lambda key: None)

        def __init__(self):
            self.get_messages_calls = 0

        async def _get_peer(self, entity):
            return types.PeerUser(777)

        async def get_messages(self, entity, **kwargs):
            self.get_messages_calls += 1
            return []

    client = Client()

    messages = asyncio.run(
        tm._album_messages_from_result(client, USER_ENTITY, result, multi_media, reply_to)
    )

    assert len(messages) == 1
    message = messages[0]
    assert message.id == 777
    assert isinstance(message.peer_id, types.PeerUser)
    assert message.peer_id.user_id == 777
    assert message.date == SOURCE_DATE
    assert message.out is False
    assert message.message == ""
    assert message.reply_to is reply_to
    assert client.get_messages_calls == 0


# ---------------------------------------------------------------------------
# ensure_message_exists ve get_message 32-bit sınır koruması
# ---------------------------------------------------------------------------
class _GuardFakeClient:
    def __init__(self, message: Any = None) -> None:
        self.message = message
        self.get_messages_calls: list[dict[str, Any]] = []

    async def get_messages(self, entity, *, ids):
        self.get_messages_calls.append({"entity": entity, "ids": ids})
        return self.message


@pytest.mark.parametrize("bad_id", [-1, 0, MAX_MESSAGE_ID + 1])
def test_ensure_message_exists_rejects_out_of_32bit_range_without_rpc(monkeypatch, bad_id):
    manager = _manager()
    client = _GuardFakeClient(message=SimpleNamespace(id=1))
    get_client_calls = []

    async def get_client(account):
        get_client_calls.append(account)
        return client

    monkeypatch.setattr(manager, "get_client", get_client)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.ensure_message_exists("test", USER_ENTITY, bad_id))

    err = excinfo.value
    assert err.code == "MESSAGE_NOT_FOUND"
    assert err.status_code == 404
    assert err.retryable is False
    assert err.details == {"reply_to_message_id": bad_id}
    assert get_client_calls == []
    assert client.get_messages_calls == []


def test_ensure_message_exists_accepts_32bit_max_boundary(monkeypatch):
    manager = _manager()
    message = SimpleNamespace(id=MAX_MESSAGE_ID)
    client = _GuardFakeClient(message=message)

    async def get_client(account):
        return client

    monkeypatch.setattr(manager, "get_client", get_client)

    found = asyncio.run(
        manager.ensure_message_exists("test", USER_ENTITY, MAX_MESSAGE_ID)
    )

    assert found is message
    assert client.get_messages_calls == [
        {"entity": USER_ENTITY, "ids": MAX_MESSAGE_ID}
    ]


def _manager_with_get_message_fakes(monkeypatch, client):
    manager = _manager()
    calls = {"get_client": [], "resolve_entity": []}

    async def get_client(account):
        calls["get_client"].append(account)
        return client

    async def resolve_entity(account, target):
        calls["resolve_entity"].append((account, target))
        return USER_ENTITY

    monkeypatch.setattr(manager, "get_client", get_client)
    monkeypatch.setattr(manager, "resolve_entity", resolve_entity)
    return manager, calls


@pytest.mark.parametrize("bad_id", [-1, 0, MAX_MESSAGE_ID + 1])
def test_get_message_rejects_out_of_32bit_range_without_rpc(monkeypatch, bad_id):
    client = _GuardFakeClient(message=SimpleNamespace(id=1))
    manager, calls = _manager_with_get_message_fakes(monkeypatch, client)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.get_message("test", "me", bad_id))

    err = excinfo.value
    assert err.code == "MESSAGE_NOT_FOUND"
    assert err.status_code == 404
    assert err.retryable is False
    assert err.details == {"chat": "me", "message_id": bad_id}
    assert calls == {"get_client": [], "resolve_entity": []}
    assert client.get_messages_calls == []


def test_get_message_rejects_out_of_32bit_range_even_with_forward_error_code(monkeypatch):
    client = _GuardFakeClient(message=SimpleNamespace(id=1))
    manager, calls = _manager_with_get_message_fakes(monkeypatch, client)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(
            manager.get_message(
                "test",
                "me",
                MAX_MESSAGE_ID + 1,
                error_code="FORWARD_FAILED",
            )
        )

    err = excinfo.value
    assert err.code == "MESSAGE_NOT_FOUND"
    assert err.status_code == 404
    assert err.retryable is False
    assert err.details == {"chat": "me", "message_id": MAX_MESSAGE_ID + 1}
    assert calls == {"get_client": [], "resolve_entity": []}
    assert client.get_messages_calls == []


def test_get_message_accepts_32bit_max_boundary(monkeypatch):
    message = SimpleNamespace(id=MAX_MESSAGE_ID)
    client = _GuardFakeClient(message=message)
    manager, calls = _manager_with_get_message_fakes(monkeypatch, client)

    entity, found = asyncio.run(
        manager.get_message("test", "me", MAX_MESSAGE_ID)
    )

    assert entity is USER_ENTITY
    assert found is message
    assert calls == {
        "get_client": ["test"],
        "resolve_entity": [("test", "me")],
    }
    assert client.get_messages_calls == [
        {"entity": USER_ENTITY, "ids": MAX_MESSAGE_ID}
    ]


# ---------------------------------------------------------------------------
# Ek kapsam: altyazı sonekleri, kısmi/farklı grouped_id, belgesiz öğe
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a.srt", True),
        ("a.vtt", True),
        ("a.ass", True),
        ("a.ssa", True),
        ("a.SRT", True),
        ("a.txt", False),
        ("a.mp4", False),
    ],
)
def test_build_album_result_subtitle_suffixes(name, expected):
    messages = [
        _message(
            msg_id=540,
            document=_document(doc_id=9001, size=10, name=name, is_video=False),
            grouped_id=None,
        )
    ]
    metas = [_meta(name, 10, is_video=False)]

    result = _build_album_result(messages, metas)

    assert result["items"][0]["subtitle"] is expected


@pytest.mark.parametrize(
    "grouped_ids",
    [
        [111, 222],
        [None, 111],
        [111, None],
    ],
)
def test_build_album_result_different_or_partial_grouped_ids_are_not_grouped(grouped_ids):
    messages = [
        _message(msg_id=540, document=_document(name="a.bin", is_video=True), grouped_id=grouped_ids[0]),
        _message(msg_id=541, document=_document(name="b.bin", is_video=True), grouped_id=grouped_ids[1]),
    ]
    metas = [
        _meta("a.bin", 1024, is_video=True),
        _meta("b.bin", 1024, is_video=True),
    ]

    result = _build_album_result(messages, metas)

    assert result["grouped"] is False
    assert result["grouped_id"] is None
    assert result["groups"] == [
        {"indexes": [0], "message_ids": [540], "grouped_id": grouped_ids[0], "grouped": False},
        {"indexes": [1], "message_ids": [541], "grouped_id": grouped_ids[1], "grouped": False},
    ]
    assert [item["grouped_id"] for item in result["items"]] == grouped_ids


def test_build_album_result_missing_document_marks_size_not_ok():
    messages = [_message(msg_id=540, document=None, grouped_id=None)]
    metas = [_meta("a.mp4", 1024, is_video=True)]

    result = _build_album_result(messages, metas)

    item = result["items"][0]
    assert item["document"] is None
    assert item["verification"] == {"size_ok": False, "remote_size": None}
    assert result["verification"]["all_size_ok"] is False
    assert result["verification"]["count"] == 1


# ---------------------------------------------------------------------------
# send_album: açık koşu bölme vakaları ([video, doc] → 2; [doc, doc] → 1)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("classes", "expected_run_sizes", "expected_captions"),
    [
        (["video", "document"], [1, 1], ["V0", "D1"]),
        (["document", "document"], [2], ["D0", "D1"]),
        (["video", "video"], [2], ["V0", "V1"]),
        (["document", "video", "document"], [1, 1, 1], ["D0", "V1", "D2"]),
        (["document", "document", "video"], [2, 1], ["D0", "D1", "V2"]),
    ],
)
def test_send_album_run_splitting_matrix(monkeypatch, classes, expected_run_sizes, expected_captions):
    client = _AlbumFakeClient()
    manager = _album_manager(monkeypatch, client)
    specs = [
        _album_spec(
            file_id=500 + idx,
            media_class=media_class,
            caption=f"{media_class[0].upper()}{idx}",
        )
        for idx, media_class in enumerate(classes)
    ]

    messages = asyncio.run(manager.send_album("test", USER_ENTITY, specs))

    assert len(messages) == len(classes)
    assert [len(request.multi_media) for request in client.requests] == expected_run_sizes
    assert [
        single.message
        for request in client.requests
        for single in request.multi_media
    ] == expected_captions
    assert [
        call["input_file"].id for call in client.file_calls
    ] == [500 + idx for idx in range(len(classes))]
    assert client.get_messages_calls == []


# ---------------------------------------------------------------------------
# AlbumRequest / AlbumItem pydantic doğrulamaları (Telegram'a gitmez)
# ---------------------------------------------------------------------------
def _album_body(**overrides):
    body = {
        "target": "me",
        "items": [{"file_path": "/tmp/a.bin"}],
    }
    body.update(overrides)
    return body


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"items": []}, "boş items"),
        ({"items": [{"file_path": f"/tmp/a{i}.bin"} for i in range(11)]}, "11 öğe"),
        ({"dry_run": True}, "bilinmeyen üst alan"),
        ({"items": [{"file_path": "/tmp/a.bin", "extra": 1}]}, "bilinmeyen öğe alanı"),
        ({"target": None}, "target yok"),
        ({"topic": 0}, "topic 0"),
        ({"reply_to_message_id": 0}, "reply_to 0"),
        ({"part_size_kb": 300}, "geçersiz part_size_kb"),
        ({"concurrency": 0}, "concurrency 0"),
        ({"concurrency": 33}, "concurrency 33"),
        ({"items": [{"file_path": ""}]}, "boş file_path"),
        ({"items": [{}]}, "file_path yok"),
        ({"items": [{"file_path": "/tmp/a.bin", "caption": "x" * 1025}]}, "caption >1024"),
        ({"items": [{"file_path": "/tmp/a.bin", "as": "audio"}]}, "geçersiz as"),
        ({"items": [{"file_path": "/tmp/a.bin", "parse_mode": "markdown"}]}, "geçersiz parse_mode"),
    ],
)
def test_album_request_validation_errors(overrides, reason):
    data = _album_body(**overrides)
    with pytest.raises(ValidationError):
        AlbumRequest.model_validate(data)


def test_album_request_valid_defaults_and_aliases():
    request = AlbumRequest.model_validate(
        _album_body(
            items=[
                {
                    "file_path": "/tmp/bolum.mp4",
                    "caption": "başlık",
                    "parse_mode": "html",
                    "as": "video",
                    "supports_streaming": False,
                    "thumbnail": "none",
                },
                {"file_path": "/tmp/bolum.srt"},
            ],
            topic=55,
            reply_to_message_id=480,
            silent=True,
            part_size_kb=128,
            concurrency=32,
            idempotency_key="k",
        )
    )
    assert request.target == "me"
    assert request.topic == 55
    assert request.reply_to_message_id == 480
    assert request.silent is True
    assert request.part_size_kb == 128
    assert request.concurrency == 32
    assert request.idempotency_key == "k"
    first, second = request.items
    assert first.as_mode == "video"
    assert first.supports_streaming is False
    assert first.thumbnail == "none"
    assert first.caption == "başlık"
    assert first.parse_mode == "html"
    assert second.as_mode == "auto"
    assert second.supports_streaming is True
    assert second.thumbnail == "auto"
    assert second.caption == ""
    assert second.parse_mode is None
