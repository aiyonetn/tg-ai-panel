"""Sohbet ve forum konusu (topic) okuma servisi."""
from __future__ import annotations

from typing import Any

from . import job_service


async def list_chats(
    manager: Any,
    *,
    account: str | None,
    limit: int,
    query: str | None,
) -> dict[str, Any]:
    """Diyalog listesini `{items, count}` olarak döner."""
    account_id = job_service.read_account(manager, account)
    items = await manager.get_dialogs(account_id, limit=limit, query=query)
    return {"items": items, "count": len(items)}


async def get_chat(manager: Any, *, account: str | None, chat: str) -> dict[str, Any]:
    """Tek sohbeti çözümleyip profilini döner."""
    account_id = job_service.read_account(manager, account)
    return await manager.get_chat(account_id, chat)


async def list_topics(
    manager: Any,
    *,
    account: str | None,
    chat: str,
    limit: int,
    q: str | None,
) -> dict[str, Any]:
    """Forum grubunun konularını döner."""
    account_id = job_service.read_account(manager, account)
    return await manager.get_forum_topics(account_id, chat, limit=limit, q=q)


async def get_topic(manager: Any, *, account: str | None, chat: str, topic_id: int) -> dict[str, Any]:
    """Forum grubunda tek konuyu döner."""
    account_id = job_service.read_account(manager, account)
    return await manager.get_forum_topic(account_id, chat, topic_id)
