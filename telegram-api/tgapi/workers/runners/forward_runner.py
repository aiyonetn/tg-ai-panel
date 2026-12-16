"""Forward job'ı yürütücüsü (CONTRACT §18)."""
from __future__ import annotations

import asyncio
from typing import Any

from ...domain.errors import JobCanceled
from ..results.forward_result import build_forward_result


async def run_forward(worker: Any, job: dict[str, Any], cancel_event: asyncio.Event) -> None:
    """İletme job'ı: kaynağı doğrula → hedefi çöz → `forward_messages` → done.

    Tek RPC; `sending` durumu kullanılmaz. Hatalar:
    - Kaynak/hedef mesaj yoksa `MESSAGE_NOT_FOUND` (404, retryable=False).
    - Kaynak `chat` veya `target` çözülemezse `resolve_entity` → `TARGET_INVALID`
      (400, retryable=False); hedef eager çözümü istek katmanında yapıldığı için
      normalde burada yalnızca kaynak sohbet için görülür.
    - Flood/slow-mode → `FLOOD_WAIT` (429, retryable=True, `_run_telegram` politikası).
    - `ChatForwardsRestrictedError` → `FORWARD_NOT_ALLOWED` (403, retryable=False).
    - Kaynak `get_message` + `forward_messages` RPC/bağlantı hataları → `FORWARD_FAILED`
      (502, retryable=True; kaynak çağrısı `error_code="FORWARD_FAILED"` geçirir).
    - Bilinmeyen/yetkisiz hesap → `ACCOUNT_UNKNOWN` (404) / `ACCOUNT_NOT_AUTHORIZED` (409).
    - `cancel_event` set edilirse `JobCanceled`.
    """
    job_id = str(job["id"])
    account = str(job["account"])
    req = job["request"]
    chat_raw = str(req.get("chat") or "")
    message_id = int(req.get("message_id") or 0)
    target = str(req.get("target") or "")
    topic = int(req["topic"]) if req.get("topic") is not None else None
    source_topic = int(req["source_topic"]) if req.get("source_topic") is not None else None
    source_link = req.get("message_link")
    hide_author = bool(req.get("hide_author", False))
    drop_media_captions = bool(req.get("drop_media_captions", False))

    if cancel_event.is_set():
        raise JobCanceled()
    source_entity, source_message = await worker.manager.get_message(
        account, chat_raw, message_id, error_code="FORWARD_FAILED"
    )
    actual_source_id = int(getattr(source_message, "id", message_id) or message_id)
    if cancel_event.is_set():
        raise JobCanceled()
    entity = await worker.manager.resolve_entity(account, target)
    if cancel_event.is_set():
        raise JobCanceled()
    msg = await worker.manager.forward_messages(
        account,
        entity,
        actual_source_id,
        from_peer=source_entity,
        topic=topic,
        hide_author=hide_author,
        drop_media_captions=drop_media_captions,
        cancel_event=cancel_event,
    )
    result = build_forward_result(
        msg=msg,
        source_entity=source_entity,
        source_message_id=actual_source_id,
        source_message_link=source_link,
        source_topic=source_topic,
        topic=topic,
        hide_author=hide_author,
        drop_media_captions=drop_media_captions,
    )
    worker.jobs.finish_job(job_id, "done", result=result)
