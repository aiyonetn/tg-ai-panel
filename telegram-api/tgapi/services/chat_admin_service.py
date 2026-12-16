"""Sohbet/grup yönetimi servisi (synchron HTTP uçları)."""
from __future__ import annotations

from typing import Any

from . import job_service


async def join_chat(manager: Any, *, account: str | None, chat: str) -> dict[str, Any]:
    account_id = job_service.ensure_known_account(manager, account)
    return await manager.join_chat(account_id, chat)


async def leave_chat(manager: Any, *, account: str | None, chat: str) -> dict[str, Any]:
    account_id = job_service.ensure_known_account(manager, account)
    return await manager.leave_chat(account_id, chat)


async def get_participants(
    manager: Any,
    *,
    account: str | None,
    chat: str,
    limit: int,
    search: str | None,
) -> dict[str, Any]:
    account_id = job_service.read_account(manager, account)
    return await manager.get_participants(account_id, chat, limit=limit, search=search)


async def create_invite(
    manager: Any,
    *,
    account: str | None,
    chat: str,
    expire_seconds: int | None,
    usage_limit: int | None,
    request_needed: bool,
) -> dict[str, Any]:
    account_id = job_service.ensure_known_account(manager, account)
    return await manager.create_chat_invite(
        account_id,
        chat,
        expire_seconds=expire_seconds,
        usage_limit=usage_limit,
        request_needed=request_needed,
    )


async def create_topic(
    manager: Any,
    *,
    account: str | None,
    chat: str,
    title: str,
    icon_color: int | None,
    icon_emoji_id: int | None,
) -> dict[str, Any]:
    account_id = job_service.ensure_known_account(manager, account)
    return await manager.create_forum_topic(
        account_id,
        chat,
        title=title,
        icon_color=icon_color,
        icon_emoji_id=icon_emoji_id,
    )


async def update_topic(
    manager: Any,
    *,
    account: str | None,
    chat: str,
    topic_id: int,
    title: str | None,
    closed: bool | None,
) -> dict[str, Any]:
    account_id = job_service.ensure_known_account(manager, account)
    return await manager.edit_forum_topic(account_id, chat, topic_id, title=title, closed=closed)


async def pin_message(
    manager: Any,
    *,
    account: str | None,
    chat: str,
    message_id: int,
    unpin: bool,
) -> dict[str, Any]:
    account_id = job_service.ensure_known_account(manager, account)
    return await manager.pin_message(account_id, chat, message_id, unpin=unpin)
