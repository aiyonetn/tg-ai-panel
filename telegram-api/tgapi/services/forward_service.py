"""Mesaj iletme (forward) iş akışı servisi (§18)."""
from __future__ import annotations

from typing import Any

from ..api.schemas.forward import ForwardRequest
from ..domain.targets import normalize_target
from ..persistence.repositories import default_progress
from . import download_service, job_service


async def create_forward(
    repos: Any,
    manager: Any,
    worker: Any,
    body: ForwardRequest,
) -> tuple[dict[str, Any], bool]:
    """Forward job'ı oluşturur; `(public_job, replayed)` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    link, chat_target, source_msg, source_topic = download_service.resolve_download_source(
        body.message_link, body.chat, body.message_id
    )
    target = normalize_target(body.target)
    req: dict[str, Any] = {
        "account": account,
        "message_link": link,
        "chat": chat_target,
        "message_id": source_msg,
        "source_topic": source_topic,
        "target": target,
        "topic": int(body.topic) if body.topic is not None else None,
        "hide_author": bool(body.hide_author),
        "drop_media_captions": bool(body.drop_media_captions),
    }
    req_hash = job_service.request_hash(req)
    key = body.idempotency_key

    replay = job_service.find_replay(repos, account, "forward", key, req_hash)
    if replay is not None:
        return job_service.public_job(repos, replay), True

    # Hedefi şimdi çöz: geçersiz hedef 400 TARGET_INVALID; yetkisiz oturum 409.
    await manager.resolve_entity(account, target)

    job, replayed = job_service.create_job(
        repos,
        kind="forward",
        account=account,
        request=req,
        request_hash=req_hash,
        idempotency_key=key,
        progress=default_progress(),
    )
    job_service.dispatch_job(worker, job, replayed)
    return job_service.public_job(repos, job), replayed
