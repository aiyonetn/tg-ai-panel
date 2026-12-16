"""Arama servisi (§13): global, sohbet içi veya forum konusu içi salt okunur arama."""
from __future__ import annotations

from typing import Any

from ..domain.errors import ApiError
from . import job_service


async def search_messages(
    manager: Any,
    *,
    q: str,
    account: str | None,
    chat: str | None,
    topic: int | None,
    limit: int,
    offset_id: int,
) -> dict[str, Any]:
    """Arama parametrelerini doğrulayıp `manager.search_messages` sonucunu döner."""
    account_id = job_service.read_account(manager, account)
    query = q.strip()
    if not query:
        raise ApiError("VALIDATION_ERROR", "q boş olamaz (1..200 karakter).", 422, details={"field": "q"})
    chat_target = (chat or "").strip() or None
    if topic is not None and chat_target is None:
        raise ApiError(
            "VALIDATION_ERROR",
            "`topic` yalnızca `chat` parametresiyle birlikte kullanılabilir.",
            422,
            details={"field": "topic"},
        )
    return await manager.search_messages(
        account_id,
        query,
        chat=chat_target,
        topic=int(topic) if topic is not None else None,
        limit=limit,
        offset_id=offset_id,
    )
