"""Telegram hesap yöneticisi: lazy Telethon istemcisi, entity çözümleme, flood/retry.

- Hesap başına tek `TelegramClient` (lazy connect; `asyncio.Lock` ile); tüm yazma
  işlemleri aynı istemciden yapılır (tek TCP bağlantısı).
- `flood_sleep_threshold=0`: flood beklemesini kendimiz yönetiriz; upload motoru
  parça bazında, bu modül mesaj/sohbet çağrılarında `TGAPI_MAX_FLOOD_WAIT_S`'e
  kadar uyur, aşarsa `FLOOD_WAIT` (retryable) üretir.
- Sırlar (API key, session içeriği) loglanmaz; telefon numarası dönmez.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from telethon import TelegramClient, errors

from ..config.settings import Config, VERSION  # noqa: F401 (VERSION ileride kullanılabilir)
from ..domain.errors import ApiError, JobCanceled
from .chat_admin import ChatAdminMixin
from .message_actions import MessageActionsMixin
from .reading import ReadingMixin
from .sending import SendingMixin

logger = logging.getLogger("tgapi.manager")

_NUMERIC_RE = re.compile(r"^-?\d+$")


def load_accounts(path: Path) -> tuple[str, dict[str, dict[str, Any]]]:
    """`config/accounts.json` dosyasını okur: `(default_account, accounts)`."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError(f"Hesap dosyası okunamadı: {path}: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError(f"Hesap dosyası geçersiz JSON: {path}: {exc}") from exc
    accounts = payload.get("accounts")
    if not isinstance(accounts, dict) or not accounts:
        raise RuntimeError(f"Hesap dosyasında 'accounts' nesnesi yok/boş: {path}")
    cleaned: dict[str, dict[str, Any]] = {}
    for name, spec in accounts.items():
        if not isinstance(spec, dict) or not spec.get("session"):
            raise RuntimeError(f"Hesap '{name}' için 'session' alanı zorunlu: {path}")
        cleaned[str(name)] = spec
    default = str(payload.get("default_account") or next(iter(cleaned)))
    if default not in cleaned:
        default = next(iter(cleaned))
    return default, cleaned


@dataclass
class _AccountState:
    """Hesap başına çalışma zamanı durumu."""

    client: TelegramClient | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    me: Any | None = None


class TelegramManager(SendingMixin, ReadingMixin, ChatAdminMixin, MessageActionsMixin):
    """Hesap tanımları + lazy Telethon bağlantıları + güvenli Telegram işlemleri."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.default_account, self._accounts = load_accounts(config.accounts_file)
        self._states: dict[str, _AccountState] = {name: _AccountState() for name in self._accounts}

    # ------------------------------------------------------------------ hesap bilgisi
    def account_ids(self) -> list[str]:
        """Tanımlı hesap id'leri (config sırasıyla)."""
        return list(self._accounts)

    def is_known(self, account: str) -> bool:
        """Hesap config'de tanımlı mı?"""
        return account in self._accounts

    def accounts_info(self) -> list[dict[str, Any]]:
        """`GET /v1/accounts` için hesap listesi (session yolu dahil, sır değil)."""
        items: list[dict[str, Any]] = []
        for name, spec in self._accounts.items():
            items.append(
                {
                    "id": name,
                    "label": str(spec.get("label", name)),
                    "default": name == self.default_account,
                    "session": str(spec.get("session", "")),
                }
            )
        return items

    def _state(self, account: str) -> _AccountState:
        if account not in self._states:
            raise ApiError(
                "ACCOUNT_UNKNOWN",
                f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(self.account_ids())}",
                404,
                details={"accounts": self.account_ids()},
            )
        return self._states[account]

    def _credentials(self, account: str) -> tuple[int, str]:
        spec = self._accounts[account]
        raw_id = spec.get("api_id") or self.config.tg_api_id
        raw_hash = spec.get("api_hash") or self.config.tg_api_hash
        if not raw_id or not raw_hash:
            raise ApiError(
                "ACCOUNT_NOT_AUTHORIZED",
                f"'{account}' hesabı için TG_API_ID/TG_API_HASH bulunamadı "
                f"(TGAPI_ENV_FILE={self.config.env_file} veya ortam değişkenleri).",
                409,
            )
        try:
            api_id = int(str(raw_id).strip())
        except (TypeError, ValueError) as exc:
            raise ApiError("ACCOUNT_NOT_AUTHORIZED", f"'{account}' hesabı için TG_API_ID sayısal değil.", 409) from exc
        return api_id, str(raw_hash).strip()

    # ------------------------------------------------------------------ istemci yaşam döngüsü
    async def get_client(self, account: str) -> TelegramClient:
        """Hesabın tek `TelegramClient`'ını döner; gerekirse bağlanır ve yetkiyi doğrular."""
        state = self._state(account)
        async with state.lock:
            if state.client is None:
                api_id, api_hash = self._credentials(account)
                session = str(Path(self._accounts[account]["session"]).expanduser())
                state.client = TelegramClient(
                    session,
                    api_id,
                    api_hash,
                    flood_sleep_threshold=0,
                    connection_retries=3,
                    request_retries=2,
                    retry_delay=1,
                    timeout=15,
                    auto_reconnect=True,
                )
            client = state.client
            if not client.is_connected():
                try:
                    await client.connect()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Telegram bağlantısı kurulamadı [account=%s]: %s: %s", account, type(exc).__name__, exc)
                    raise ApiError(
                        "UPLOAD_FAILED",
                        f"Telegram'a bağlanılamadı ({account}): {type(exc).__name__}. Ağ bağlantısını kontrol edip tekrar deneyin.",
                        502,
                        retryable=True,
                    ) from exc
            try:
                authorized = await client.is_user_authorized()
            except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                raise ApiError(
                    "FLOOD_WAIT",
                    f"Telegram flood beklemesi {seconds} sn; oturum doğrulanamadı.",
                    429,
                    retryable=True,
                    details={"seconds": seconds},
                ) from exc
            except Exception as exc:  # noqa: BLE001
                logger.warning("Oturum doğrulanamadı [account=%s]: %s: %s", account, type(exc).__name__, exc)
                raise ApiError(
                    "ACCOUNT_NOT_AUTHORIZED",
                    f"'{account}' hesabının oturumu doğrulanamadı: {type(exc).__name__}.",
                    409,
                ) from exc
            if not authorized:
                state.me = None
                raise ApiError(
                    "ACCOUNT_NOT_AUTHORIZED",
                    f"'{account}' hesabı yetkili değil (session geçersiz veya çıkış yapılmış).",
                    409,
                )
        return client

    async def get_me(self, account: str, *, refresh: bool = False) -> Any:
        """Hesabın `get_me()` sonucunu döner (önbellekli; `refresh=True` ile yeniler)."""
        state = self._state(account)
        client = await self.get_client(account)
        if state.me is not None and not refresh:
            return state.me
        async with state.lock:
            if state.me is not None and not refresh:
                return state.me
            me = await self._run_telegram(lambda: client.get_me(), operation="get_me")
            if me is None:
                raise ApiError("ACCOUNT_NOT_AUTHORIZED", f"'{account}' hesabı için kullanıcı bilgisi alınamadı.", 409)
            state.me = me
            return me

    async def profile(self, account: str) -> dict[str, Any]:
        """`GET /v1/accounts/{account}` yanıtı: profil + limitler (telefon dönmez)."""
        state = self._state(account)
        me = await self.get_me(account)
        client = state.client
        session = getattr(client, "session", None) if client is not None else None
        dc_id = getattr(session, "dc_id", None) if session is not None else None
        server = getattr(session, "server_address", None) if session is not None else None
        premium = bool(getattr(me, "premium", False))
        max_parts = 8000 if premium else 4000
        return {
            "id": account,
            "label": str(self._accounts[account].get("label", account)),
            "user_id": int(getattr(me, "id", 0) or 0),
            "first_name": str(getattr(me, "first_name", None) or ""),
            "username": getattr(me, "username", None),
            "premium": premium,
            "dc_id": int(dc_id) if dc_id is not None else None,
            "server": str(server) if server else None,
            "max_parts": max_parts,
            "max_file_bytes": max_parts * 512 * 1024,
        }

    async def close_all(self) -> None:
        """Tüm istemcileri kapatır (shutdown)."""
        for account, state in self._states.items():
            client = state.client
            state.client = None
            state.me = None
            if client is not None:
                try:
                    if client.is_connected():
                        await client.disconnect()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("İstemci kapatılamadı [account=%s]: %s: %s", account, type(exc).__name__, exc)

    # ------------------------------------------------------------------ Telegram çağrı sarmalayıcı
    async def _run_telegram(
        self,
        fn: Any,
        *,
        operation: str = "Telegram isteği",
        attempts: int = 6,
        cancel_event: asyncio.Event | None = None,
        error_code: str = "UPLOAD_FAILED",
    ) -> Any:
        """Flood/bağlantı hatalarını yöneten çağrı sarmalayıcısı.

        Kısa flood'da (`<= TGAPI_MAX_FLOOD_WAIT_S`) uyur ve tekrar dener; uzun
        flood'da `FLOOD_WAIT` (429, retryable). Diğer RPC hataları varsayılan olarak
        `UPLOAD_FAILED`, `error_code` verilirse o kod (ör. forward için `FORWARD_FAILED`).
        Forward'da `ChatForwardsRestrictedError` → `FORWARD_NOT_ALLOWED` (403, false).
        `cancel_event` set edilirse uyku sırasında `JobCanceled` fırlatır.
        """
        last_exc: Exception | None = None
        max_wait = int(self.config.max_flood_wait_s)
        for attempt in range(1, attempts + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            try:
                return await fn()
            except JobCanceled:
                raise
            except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                premium = isinstance(exc, errors.FloodPremiumWaitError)
                last_exc = exc
                details = {"seconds": seconds, "premium": premium}
                if seconds > max_wait:
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Telegram flood beklemesi {seconds} sn; TGAPI_MAX_FLOOD_WAIT_S={max_wait} sn sınırını aştı. Daha sonra tekrar deneyin.",
                        429,
                        retryable=True,
                        details=details,
                    ) from exc
                if attempt >= attempts:
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Telegram flood beklemesi {seconds} sn; {attempts} denemede tamamlanamadı.",
                        429,
                        retryable=True,
                        details=details,
                    ) from exc
                logger.info("Flood beklemesi: %ss (%s, deneme %s/%s)", seconds, operation, attempt, attempts)
                wait_s = seconds + 1
                if cancel_event is not None:
                    try:
                        await asyncio.wait_for(cancel_event.wait(), timeout=wait_s)
                        raise JobCanceled()
                    except asyncio.TimeoutError:
                        pass
                else:
                    await asyncio.sleep(wait_s)
            except errors.SlowModeWaitError as exc:
                seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                last_exc = exc
                if seconds > max_wait or attempt >= attempts:
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Yavaş mod (slow mode) beklemesi {seconds} sn; işlem tamamlanamadı.",
                        429,
                        retryable=True,
                        details={"seconds": seconds},
                    ) from exc
                await asyncio.sleep(seconds + 1)
            except errors.RPCError as exc:
                if isinstance(exc, errors.ChatForwardsRestrictedError) and error_code == "FORWARD_FAILED":
                    raise ApiError(
                        "FORWARD_NOT_ALLOWED",
                        f"İletme izin verilmiyor: kaynak sohbet içeriğinin iletilmesine izin vermiyor ({type(exc).__name__}).",
                        403,
                        retryable=False,
                        details={"operation": operation},
                    ) from exc
                raise ApiError(
                    error_code,
                    f"Telegram {operation} başarısız: {type(exc).__name__}: {exc}",
                    502,
                    retryable=True,
                    details={"operation": operation},
                ) from exc
            except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt >= attempts:
                    break
                await asyncio.sleep(min(2 ** attempt, 8))
        raise ApiError(
            error_code,
            f"Telegram {operation} {attempts} denemede başarısız: {type(last_exc).__name__ if last_exc else 'bilinmeyen hata'}",
            502,
            retryable=True,
            details={"operation": operation},
        ) from last_exc

    # ------------------------------------------------------------------ entity çözümleme
    async def resolve_entity(self, account: str, target: Any) -> Any:
        """Hedefi (`me`, sayısal ID, `@kullanıcıadı`) Telegram entity'sine çevirir.

        Çözümlenemeyen hedef → `TARGET_INVALID` (400).
        """
        client = await self.get_client(account)
        raw = str(target).strip()
        if raw.lower() in ("me", "self"):
            return await self.get_me(account)
        if _NUMERIC_RE.match(raw):
            peer: Any = int(raw)
        elif raw.startswith("@"):
            peer = raw[1:]
        else:
            peer = raw
        max_wait = int(self.config.max_flood_wait_s)
        last_exc: Exception | None = None
        for attempt in range(1, 7):
            try:
                entity = await client.get_entity(peer)
                if entity is None:
                    raise ValueError("entity bulunamadı")
                return entity
            except ApiError:
                raise
            except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                last_exc = exc
                if seconds > max_wait or attempt >= 6:
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Telegram flood beklemesi {seconds} sn; hedef çözümlenemedi.",
                        429,
                        retryable=True,
                        details={"seconds": seconds},
                    ) from exc
                await asyncio.sleep(seconds + 1)
            except (ValueError, TypeError, errors.RPCError) as exc:
                raise ApiError(
                    "TARGET_INVALID",
                    f"Hedef çözümlenemedi: {raw!r} ({type(exc).__name__}). Sayısal ID, @kullanıcıadı veya 'me' kullanın.",
                    400,
                    details={"target": raw},
                ) from exc
            except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt >= 6:
                    break
                await asyncio.sleep(min(2 ** attempt, 8))
        raise ApiError(
            "TARGET_INVALID",
            f"Hedef çözümlenemedi: {raw!r}.",
            400,
            details={"target": raw},
        ) from last_exc
