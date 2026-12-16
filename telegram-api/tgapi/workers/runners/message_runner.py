"""Metin mesajı job'ı yürütücüsü: running → (hedef çözümle) → send_message → done."""
from __future__ import annotations

import asyncio
from typing import Any

from ...domain.errors import JobCanceled
from ..results.message_result import build_message_result


async def run_send_message(worker: Any, job: dict[str, Any], cancel_event: asyncio.Event) -> None:
    """Metin mesajı job'ı: running → (hedef çözümle) → send_message → done."""
    job_id = str(job["id"])
    account = str(job["account"])
    req = job["request"]
    entity = await worker.manager.resolve_entity(account, req["target"])
    if cancel_event.is_set():
        raise JobCanceled()
    reply_to_id = int(req["reply_to_message_id"]) if req.get("reply_to_message_id") is not None else None
    if reply_to_id is not None:
        # Geçersiz yanıt hedefi mesaj göndermeden failed olsun (§12).
        await worker.manager.ensure_message_exists(account, entity, reply_to_id)
    msg = await worker.manager.send_text(
        account,
        entity,
        text=str(req["text"]),
        topic=int(req["topic"]) if req.get("topic") is not None else None,
        reply_to_message_id=int(req["reply_to_message_id"]) if req.get("reply_to_message_id") is not None else None,
        parse_mode=req.get("parse_mode"),
        silent=bool(req.get("silent", False)),
        cancel_event=cancel_event,
    )
    topic = int(req["topic"]) if req.get("topic") is not None else None
    worker.jobs.finish_job(
        job_id, "done", result=build_message_result(msg=msg, topic=topic, reply_to_message_id=reply_to_id)
    )
