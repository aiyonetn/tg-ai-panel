"""Hesap servisi: tanımlı hesapların listesi ve profil okuma."""
from __future__ import annotations

from typing import Any


def list_accounts(manager: Any) -> dict[str, Any]:
    """Tanımlı hesapları `{items, count}` olarak döner."""
    items = manager.accounts_info()
    return {"items": items, "count": len(items)}


async def get_profile(manager: Any, account: str) -> dict[str, Any]:
    """Hesap profilini (`get_me`) döner."""
    return await manager.profile(account)
