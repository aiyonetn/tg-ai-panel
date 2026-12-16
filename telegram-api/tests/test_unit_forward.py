"""Telegram'sız birim testleri: forward sonucu ve `_run_telegram` hata eşlemesi (CONTRACT §18).

Gerçek Telegram bağlantısı YOKTUR; Telegram'a mesaj yazılmaz. `TelegramManager` ve
`JobWorker` `object.__new__` ile minimal kurulur, `_run_telegram` sahte `fn` ile sınanır.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from telethon import errors
from telethon.tl import types

from tgapi.telegram import manager as tm
from tgapi.domain.errors import ApiError, JobCanceled
from tgapi.telegram.manager import TelegramManager
from tgapi.workers.worker import JobWorker
from tgapi.workers.results.forward_result import build_forward_result, forwarded_from_summary

pytestmark = [pytest.mark.unit]

USER_ENTITY = types.User(id=777, first_name="Kaynak", username="kaynak")
CHANNEL_ENTITY = types.Channel(
    id=1234,
    title="Kanal",
    photo=None,
    date=None,
    username="kanal",
)
SOURCE_DATE = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _manager(max_flood_wait_s: int = 5) -> TelegramManager:
    """Tam kurulum gerektirmeyen TelegramManager (`config` yalnız flood sınırı)."""
    manager = object.__new__(TelegramManager)
    manager.config = SimpleNamespace(max_flood_wait_s=max_flood_wait_s)
    return manager


def _fwd(
    *,
    from_id=None,
    from_name=None,
    date=None,
    channel_post=None,
    post_author=None,
):
    return SimpleNamespace(
        from_id=from_id,
        from_name=from_name,
        date=date,
        channel_post=channel_post,
        post_author=post_author,
    )


def _msg(
    *,
    msg_id: int = 540,
    chat_id: int | None = 8880571411,
    date: datetime | None = SOURCE_DATE,
    raw_text: str | None = "caption",
    fwd_from=None,
    **extra,
):
    payload = {
        "id": msg_id,
        "chat_id": chat_id,
        "date": date,
        "raw_text": raw_text,
        "fwd_from": fwd_from,
    }
    payload.update(extra)
    return SimpleNamespace(**payload)


def _result(msg=None, **overrides):
    kwargs = {
        "msg": msg if msg is not None else _msg(),
        "source_entity": USER_ENTITY,
        "source_message_id": 480,
        "source_message_link": None,
        "source_topic": None,
        "topic": None,
        "hide_author": False,
        "drop_media_captions": False,
    }
    kwargs.update(overrides)
    return build_forward_result(**kwargs)


def _fast_sleep(monkeypatch) -> list[float]:
    """`_run_telegram` flood uykusunu kaydedip beklemeden döndürür."""
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(float(seconds))

    monkeypatch.setattr(tm.asyncio, "sleep", fake_sleep)
    return sleeps


# ---------------------------------------------------------------------------
# forwarded_from_summary
# ---------------------------------------------------------------------------
def test_forwarded_from_summary_no_fwd_from_returns_none():
    assert forwarded_from_summary(_msg(fwd_from=None)) is None
    assert forwarded_from_summary(SimpleNamespace()) is None


def test_forwarded_from_summary_peer_user_full():
    msg = _msg(
        fwd_from=_fwd(
            from_id=types.PeerUser(user_id=123456),
            from_name="Gönderen",
            date=None,
            channel_post=42,
            post_author="Yazar",
        )
    )
    summary = forwarded_from_summary(msg)
    assert summary == {
        "from_id": 123456,
        "from_name": "Gönderen",
        "date": None,
        "channel_post": 42,
        "post_author": "Yazar",
    }


def test_forwarded_from_summary_peer_channel_numeric_from_id():
    msg = _msg(
        fwd_from=_fwd(
            from_id=types.PeerChannel(channel_id=555),
            date=SOURCE_DATE,
        )
    )
    summary = forwarded_from_summary(msg)
    assert summary["from_id"] == -1000000000555
    assert summary["date"] == "2026-12-16T12:00:00Z"
    assert summary["from_name"] is None
    assert summary["channel_post"] is None
    assert summary["post_author"] is None


def test_forwarded_from_summary_date_null_and_unparseable_peer_id():
    msg = _msg(fwd_from=_fwd(from_id=None, date=None))
    summary = forwarded_from_summary(msg)
    assert summary["from_id"] is None
    assert summary["date"] is None


# ---------------------------------------------------------------------------
# build_forward_result
# ---------------------------------------------------------------------------
def test_build_forward_result_defaults_and_source_echo():
    result = _result()
    assert result["message_id"] == 540
    assert result["chat_id"] == 8880571411
    assert result["topic"] is None
    assert result["date"] == "2026-12-16T12:00:00Z"
    assert result["hide_author"] is False
    assert result["drop_media_captions"] is False
    assert result["forwarded_from"] is None
    assert result["verification"] == {"author_hidden": None, "caption_dropped": None}
    assert result["source"] == {
        "chat": {
            "id": 777,
            "title": "Kaynak",
            "type": "user",
            "username": "kaynak",
            "is_forum": False,
        },
        "message_id": 480,
        "message_link": None,
        "topic": None,
    }


def test_build_forward_result_echoes_link_topic_and_channel_chat_profile():
    result = _result(
        source_entity=CHANNEL_ENTITY,
        source_message_id=321,
        source_message_link="https://t.me/c/3930719892/256",
        source_topic=7,
        topic=9,
    )
    assert result["topic"] == 9
    assert result["source"]["message_id"] == 321
    assert result["source"]["message_link"] == "https://t.me/c/3930719892/256"
    assert result["source"]["topic"] == 7
    assert result["source"]["chat"] == {
        "id": -1000000001234,
        "title": "Kanal",
        "type": "channel",
        "username": "kanal",
        "is_forum": False,
    }


def test_build_forward_result_chat_id_falls_back_to_peer_id():
    msg = _msg(chat_id=None, peer_id=types.PeerUser(user_id=4242))
    result = _result(msg=msg)
    assert result["chat_id"] == 4242


def test_hide_author_false_keeps_author_hidden_null_even_with_fwd_from():
    result = _result(
        msg=_msg(fwd_from=_fwd(from_id=types.PeerUser(user_id=123456))),
        hide_author=False,
    )
    assert result["forwarded_from"]["from_id"] == 123456
    assert result["verification"]["author_hidden"] is None


def test_hide_author_true_with_remaining_fwd_from_is_false():
    result = _result(
        msg=_msg(fwd_from=_fwd(from_id=types.PeerUser(user_id=123456))),
        hide_author=True,
    )
    assert result["verification"]["author_hidden"] is False


@pytest.mark.parametrize(
    "fwd_from",
    [
        None,
        _fwd(),
        _fwd(date=SOURCE_DATE),
    ],
)
def test_hide_author_true_without_identity_fields_is_true(fwd_from):
    result = _result(msg=_msg(fwd_from=fwd_from), hide_author=True)
    assert result["verification"]["author_hidden"] is True


@pytest.mark.parametrize(
    "fwd_from, expected",
    [
        (_fwd(from_id=types.PeerUser(user_id=1)), False),
        (_fwd(from_name="Yazar"), False),
        (_fwd(channel_post=9), False),
        (_fwd(post_author="İmza"), False),
    ],
)
def test_author_hidden_considers_all_identity_fields(fwd_from, expected):
    result = _result(msg=_msg(fwd_from=fwd_from), hide_author=True)
    assert result["verification"]["author_hidden"] is expected
    # hide_author=False her zaman null döner.
    assert _result(msg=_msg(fwd_from=fwd_from), hide_author=False)["verification"]["author_hidden"] is None


@pytest.mark.parametrize(
    "msg, expected",
    [
        (_msg(raw_text=""), True),
        (_msg(raw_text="   \n\t "), True),
        (_msg(raw_text="caption"), False),
        (_msg(raw_text=None, message="  "), True),
        (_msg(raw_text=None, message="metin"), False),
    ],
)
def test_drop_media_captions_caption_dropped(msg, expected):
    result = _result(msg=msg, hide_author=True, drop_media_captions=True)
    assert result["verification"]["caption_dropped"] is expected


def test_drop_media_captions_false_keeps_caption_dropped_null():
    result = _result(msg=_msg(raw_text=""), hide_author=True, drop_media_captions=False)
    assert result["verification"]["caption_dropped"] is None
    assert result["drop_media_captions"] is False


def test_build_forward_result_forwarded_from_full_roundtrip():
    msg = _msg(
        msg_id=541,
        fwd_from=_fwd(
            from_id=types.PeerChannel(channel_id=555),
            from_name="Kanal İmzası",
            date=None,
            channel_post=12,
            post_author="Editör",
        ),
    )
    result = _result(
        msg=msg,
        hide_author=True,
        drop_media_captions=True,
    )
    assert result["forwarded_from"] == {
        "from_id": -1000000000555,
        "from_name": "Kanal İmzası",
        "date": None,
        "channel_post": 12,
        "post_author": "Editör",
    }
    assert result["verification"]["author_hidden"] is False
    assert result["verification"]["caption_dropped"] is False
    assert result["message_id"] == 541


# ---------------------------------------------------------------------------
# TelegramManager._run_telegram hata eşlemesi (sahte fn)
# ---------------------------------------------------------------------------
def test_run_telegram_forward_restricted_maps_to_forbidden(monkeypatch):
    manager = _manager()

    async def fn():
        raise errors.ChatForwardsRestrictedError(request=None)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager._run_telegram(fn, operation="iletme", error_code="FORWARD_FAILED"))
    err = excinfo.value
    assert err.code == "FORWARD_NOT_ALLOWED"
    assert err.status_code == 403
    assert err.retryable is False


def test_run_telegram_forward_restricted_with_default_code_stays_upload_failed():
    manager = _manager()

    async def fn():
        raise errors.ChatForwardsRestrictedError(request=None)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager._run_telegram(fn, operation="iletme"))
    err = excinfo.value
    assert err.code == "UPLOAD_FAILED"
    assert err.status_code == 502
    assert err.retryable is True


def test_run_telegram_bad_request_maps_to_forward_failed():
    manager = _manager()

    async def fn():
        raise errors.BadRequestError(request=None, message="CHANNEL_INVALID")

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager._run_telegram(fn, operation="iletme", error_code="FORWARD_FAILED"))
    err = excinfo.value
    assert err.code == "FORWARD_FAILED"
    assert err.status_code == 502
    assert err.retryable is True


def test_run_telegram_default_error_code_is_upload_failed():
    manager = _manager()

    async def fn():
        raise errors.BadRequestError(request=None, message="CHANNEL_INVALID")

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager._run_telegram(fn, operation="mesaj getirme"))
    err = excinfo.value
    assert err.code == "UPLOAD_FAILED"
    assert err.status_code == 502
    assert err.retryable is True


def test_run_telegram_short_flood_retries_then_returns(monkeypatch):
    sleeps = _fast_sleep(monkeypatch)
    manager = _manager(max_flood_wait_s=5)
    calls = 0

    async def fn():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise errors.FloodWaitError(request=None, capture=1)
        return "ok"

    result = asyncio.run(
        manager._run_telegram(fn, operation="iletme", error_code="FORWARD_FAILED")
    )
    assert result == "ok"
    assert calls == 2
    assert sleeps == [2.0]


def test_run_telegram_long_flood_maps_to_flood_wait(monkeypatch):
    sleeps = _fast_sleep(monkeypatch)
    manager = _manager(max_flood_wait_s=5)
    calls = 0

    async def fn():
        nonlocal calls
        calls += 1
        raise errors.FloodWaitError(request=None, capture=10)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager._run_telegram(fn, operation="iletme", error_code="FORWARD_FAILED"))
    err = excinfo.value
    assert err.code == "FLOOD_WAIT"
    assert err.status_code == 429
    assert err.retryable is True
    assert err.details == {"seconds": 10, "premium": False}
    assert calls == 1
    assert sleeps == []


def test_run_telegram_job_canceled_is_reraised():
    manager = _manager()

    async def fn():
        raise JobCanceled()

    with pytest.raises(JobCanceled):
        asyncio.run(manager._run_telegram(fn, operation="iletme", error_code="FORWARD_FAILED"))


def test_run_telegram_preset_cancel_event_skips_fn():
    manager = _manager()
    cancel_event = asyncio.Event()
    cancel_event.set()
    calls = 0

    async def fn():
        nonlocal calls
        calls += 1
        return "ok"

    with pytest.raises(JobCanceled):
        asyncio.run(
            manager._run_telegram(
                fn,
                operation="iletme",
                cancel_event=cancel_event,
                error_code="FORWARD_FAILED",
            )
        )
    assert calls == 0


# ---------------------------------------------------------------------------
# get_message error_code (Minor 2) ve worker kaynak çağrısı
# ---------------------------------------------------------------------------
def _manager_with_fake_rpc(monkeypatch):
    """`get_client`/`resolve_entity` sahtelenmiş, gerçek `_run_telegram` kullanan manager."""
    manager = _manager()

    async def get_client(account):
        return SimpleNamespace()

    async def resolve_entity(account, target):
        return USER_ENTITY

    monkeypatch.setattr(manager, "get_client", get_client)
    monkeypatch.setattr(manager, "resolve_entity", resolve_entity)
    return manager


def test_get_message_default_error_code_is_upload_failed(monkeypatch):
    manager = _manager_with_fake_rpc(monkeypatch)

    class FakeClient:
        async def get_messages(self, entity, ids):
            raise errors.BadRequestError(request=None, message="CHAT_INVALID")

    async def get_client(account):
        return FakeClient()

    monkeypatch.setattr(manager, "get_client", get_client)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.get_message("test", "me", 483))
    err = excinfo.value
    assert err.code == "UPLOAD_FAILED"
    assert err.status_code == 502
    assert err.retryable is True


def test_get_message_forward_error_code_is_forward_failed(monkeypatch):
    manager = _manager_with_fake_rpc(monkeypatch)

    class FakeClient:
        async def get_messages(self, entity, ids):
            raise errors.BadRequestError(request=None, message="CHAT_INVALID")

    async def get_client(account):
        return FakeClient()

    monkeypatch.setattr(manager, "get_client", get_client)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.get_message("test", "me", 483, error_code="FORWARD_FAILED"))
    err = excinfo.value
    assert err.code == "FORWARD_FAILED"
    assert err.status_code == 502
    assert err.retryable is True


def test_get_message_missing_message_is_message_not_found(monkeypatch):
    manager = _manager_with_fake_rpc(monkeypatch)

    class FakeClient:
        async def get_messages(self, entity, ids):
            return None

    async def get_client(account):
        return FakeClient()

    monkeypatch.setattr(manager, "get_client", get_client)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.get_message("test", "me", 999999999, error_code="FORWARD_FAILED"))
    err = excinfo.value
    assert err.code == "MESSAGE_NOT_FOUND"
    assert err.status_code == 404
    assert err.retryable is False


def test_run_forward_passes_forward_failed_error_code_to_source_get_message():
    """`_run_forward` kaynak çağrısında `error_code="FORWARD_FAILED"` geçer ve sonucu yazar."""
    calls: dict[str, object] = {}
    source_msg = SimpleNamespace(id=481)
    forwarded_msg = _msg(msg_id=542)

    class FakeManager:
        async def get_message(self, account, chat, message_id, **kwargs):
            calls["get_message"] = {
                "account": account,
                "chat": chat,
                "message_id": message_id,
                "kwargs": kwargs,
            }
            return USER_ENTITY, source_msg

        async def resolve_entity(self, account, target):
            calls["resolve_entity"] = {"account": account, "target": target}
            return USER_ENTITY

        async def forward_messages(self, account, entity, message_id, **kwargs):
            calls["forward_messages"] = {
                "account": account,
                "message_id": message_id,
                "kwargs": kwargs,
            }
            return forwarded_msg

    class FakeDB:
        def finish_job(self, job_id, status, result=None, error=None):
            calls["finish_job"] = {
                "job_id": job_id,
                "status": status,
                "result": result,
                "error": error,
            }

    worker = object.__new__(JobWorker)
    worker.manager = FakeManager()
    worker.jobs = FakeDB()
    job = {
        "id": "job_test_forward",
        "account": "test",
        "request": {
            "chat": "me",
            "message_id": 481,
            "target": "me",
            "source_topic": None,
            "message_link": None,
            "hide_author": False,
            "drop_media_captions": False,
        },
    }
    asyncio.run(worker._run_forward(job, asyncio.Event()))

    assert calls["get_message"] == {
        "account": "test",
        "chat": "me",
        "message_id": 481,
        "kwargs": {"error_code": "FORWARD_FAILED"},
    }
    assert calls["resolve_entity"] == {"account": "test", "target": "me"}
    fwd_kwargs = dict(calls["forward_messages"]["kwargs"])
    assert isinstance(fwd_kwargs.pop("cancel_event"), asyncio.Event)
    assert fwd_kwargs == {
        "from_peer": USER_ENTITY,
        "topic": None,
        "hide_author": False,
        "drop_media_captions": False,
    }
    assert calls["finish_job"]["job_id"] == "job_test_forward"
    assert calls["finish_job"]["status"] == "done"
    done_result = calls["finish_job"]["result"]
    assert done_result["message_id"] == 542
    assert done_result["source"]["message_id"] == 481
    assert done_result["verification"] == {"author_hidden": None, "caption_dropped": None}
