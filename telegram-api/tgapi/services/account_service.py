"""Hesap servisi: tanımlı hesaplar, CRUD, login/QR/logout ve canlı durum."""
from __future__ import annotations

from typing import Any


def list_accounts(manager: Any) -> dict[str, Any]:
    """Tanımlı hesapları `{items, count}` olarak döner."""
    items = manager.accounts_info()
    return {"items": items, "count": len(items)}


async def get_profile(manager: Any, account: str) -> dict[str, Any]:
    """Hesap profilini (`get_me`) döner."""
    return await manager.profile(account)


def add_account(
    manager: Any,
    *,
    account_id: str,
    label: str | None = None,
    session: str | None = None,
    api_id: Any | None = None,
    api_hash: str | None = None,
) -> dict[str, Any]:
    """Config'e yeni hesap ekler (sır döndürmez)."""
    return manager.add_account(
        account_id,
        label=label,
        session=session,
        api_id=api_id,
        api_hash=api_hash,
    )


async def remove_account(manager: Any, account: str, *, delete_session: bool = False) -> dict[str, Any]:
    """Hesabı config'den kaldırır; gerekiyorsa session dosyasını siler."""
    return await manager.remove_account(account, delete_session=delete_session)


async def send_code(manager: Any, account: str, phone: str | None) -> dict[str, Any]:
    """Login kodu gönderir; hash sunucu tarafında saklanır, yanıtta dönmez."""
    return await manager.auth.send_code(account, phone)


async def verify_code(manager: Any, account: str, code: str, password: str | None = None) -> dict[str, Any]:
    """Login kodunu (ve gerekirse 2FA şifresini) doğrular."""
    return await manager.auth.verify_code(account, code, password)


async def start_qr(manager: Any, account: str) -> dict[str, Any]:
    """QR login başlatır."""
    return await manager.auth.start_qr(account)


def qr_status(manager: Any, account: str, login_id: str) -> dict[str, Any]:
    """QR login durumunu döner."""
    return manager.auth.qr_status(account, login_id)


async def logout(manager: Any, account: str) -> dict[str, Any]:
    """Hesabı Telegram'dan çıkarır."""
    return await manager.auth.logout(account)


async def status(manager: Any, account: str) -> dict[str, Any]:
    """Canlı hesap durumunu döner (500 üretmez)."""
    return await manager.auth.status(account)
