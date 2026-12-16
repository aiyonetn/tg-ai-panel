"""Metin mesajı iş akışı servisi: job oluşturma (POST) ve mesaj listeleme (GET)."""
from __future__ import annotations

from typing import Any

from ..api.schemas.message import MessageRequest
from ..api.schemas.message_actions import (
    DeleteMessageRequest,
    EditMessageRequest,
    ReactMessageRequest,
    normalize_reaction_emoji,
)
from ..domain.errors import ApiError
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


async def edit_message(manager: Any, body: EditMessageRequest) -> dict[str, Any]:
    """Senkron mesaj düzenleme; `{account, chat, message_id, edited}` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    target = normalize_target(body.target)
    result = await manager.edit_message(
        account,
        target,
        int(body.message_id),
        text=str(body.text),
        parse_mode=body.parse_mode,
    )
    return {
        "account": account,
        "chat": result["chat"],
        "message_id": int(result["message_id"]),
        "edited": True,
    }


async def delete_message(manager: Any, body: DeleteMessageRequest) -> dict[str, Any]:
    """Senkron mesaj silme (POST; HTTP DELETE yok); `{account, chat, message_id, deleted, revoke}` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    target = normalize_target(body.target)
    result = await manager.delete_message(
        account,
        target,
        int(body.message_id),
        revoke=bool(body.revoke),
    )
    return {
        "account": account,
        "chat": result["chat"],
        "message_id": int(result["message_id"]),
        "deleted": True,
        "revoke": bool(result.get("revoke", body.revoke)),
    }


async def react_message(manager: Any, body: ReactMessageRequest) -> dict[str, Any]:
    """Senkron reaction ekleme/temizleme; `{account, chat, message_id, reacted, emoji}` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    target = normalize_target(body.target)
    try:
        emoji = normalize_reaction_emoji(body.emoji)
    except ValueError as exc:
        raise ApiError(
            "VALIDATION_ERROR",
            f"Geçersiz reaction emoji'si: {exc}",
            422,
            retryable=False,
            details={"field": "emoji"},
        ) from exc
    result = await manager.react_message(
        account,
        target,
        int(body.message_id),
        emoji=emoji,
        big=bool(body.big),
    )
    return {
        "account": account,
        "chat": result["chat"],
        "message_id": int(result["message_id"]),
        "reacted": emoji is not None,
        "emoji": emoji,
    }
