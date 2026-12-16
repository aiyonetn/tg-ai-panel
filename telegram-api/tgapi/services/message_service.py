"""Metin mesajı iş akışı servisi: job oluşturma (POST) ve mesaj listeleme (GET)."""
from __future__ import annotations

from typing import Any

from ..api.schemas.message import MessageRequest
from ..domain.targets import normalize_target
from ..persistence.repositories import default_progress
from . import job_service


async def create_message(
    repos: Any,
    manager: Any,
    worker: Any,
    body: MessageRequest,
) -> tuple[dict[str, Any], bool]:
    """Mesaj job'ı oluşturur; `(public_job, replayed)` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    target = normalize_target(body.target)
    req: dict[str, Any] = {
        "account": account,
        "target": target,
        "text": str(body.text),
        "topic": int(body.topic) if body.topic is not None else None,
        "reply_to_message_id": int(body.reply_to_message_id) if body.reply_to_message_id is not None else None,
        "parse_mode": body.parse_mode,
        "silent": bool(body.silent),
    }
    req_hash = job_service.request_hash(req)
    key = body.idempotency_key

    replay = job_service.find_replay(repos, account, "send_message", key, req_hash)
    if replay is not None:
        return job_service.public_job(repos, replay), True

    # Hedefi şimdi çöz: geçersiz hedef 400 TARGET_INVALID; yetkisiz oturum 409.
    await manager.resolve_entity(account, target)

    job, replayed = job_service.create_job(
        repos,
        kind="send_message",
        account=account,
        request=req,
        request_hash=req_hash,
        idempotency_key=key,
        progress=default_progress(),
    )
    job_service.dispatch_job(worker, job, replayed)
    return job_service.public_job(repos, job), replayed


async def list_messages(
    manager: Any,
    *,
    account: str | None,
    chat: str,
    limit: int,
    offset_id: int,
    topic: int | None,
) -> dict[str, Any]:
    """Sohbet mesajlarını listeler; `{items, count}` döner."""
    account_id = job_service.read_account(manager, account)
    items = await manager.get_messages(account_id, chat, limit=limit, offset_id=offset_id, topic=topic)
    return {"items": items, "count": len(items)}
