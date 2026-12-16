"""Telegram hesap yöneticisi: lazy Telethon istemcisi, entity çözümleme, mesaj/sohbet işlemleri.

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

from telethon import TelegramClient, errors, utils
from telethon.tl import types

from .config import Config, VERSION  # noqa: F401 (VERSION ileride kullanılabilir)
from .db import iso_utc
from .errors import ApiError, JobCanceled

logger = logging.getLogger("tgapi.manager")

MAX_DIALOG_LIMIT = 100
_NUMERIC_RE = re.compile(r"^-?\d+$")
_VIDEO_ATTR_TYPES = (types.DocumentAttributeVideo,)
_FILENAME_ATTR_TYPES = (types.DocumentAttributeFilename,)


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


# --------------------------------------------------------------------------- güvenli alan dönüşümleri
def chat_type(entity: Any) -> str:
    """Telegram entity'sini `user|bot|group|supergroup|channel` türüne çevirir."""
    if isinstance(entity, types.User):
        return "bot" if bool(getattr(entity, "bot", False)) else "user"
    if isinstance(entity, types.Chat):
        return "group"
    if isinstance(entity, types.Channel):
        return "supergroup" if bool(getattr(entity, "megagroup", False)) else "channel"
    return "user"


def reply_to_fields(message: Any) -> dict[str, int | None] | None:
    """Mesajın `reply_to` bilgisini güvenli sözlüğe çevirir (`yoksa None`)."""
    reply = getattr(message, "reply_to", None)
    if reply is None:
        return None
    return {
        "reply_to_msg_id": getattr(reply, "reply_to_msg_id", None),
        "reply_to_top_id": getattr(reply, "reply_to_top_id", None),
    }


def document_name(document: Any) -> str:
    """Dokümanın dosya adını (`DocumentAttributeFilename`) döner; yoksa boş string."""
    for attr in getattr(document, "attributes", None) or []:
        if isinstance(attr, _FILENAME_ATTR_TYPES):
            name = getattr(attr, "file_name", None)
            if name:
                return str(name)
    return ""


def document_info(document: Any) -> dict[str, Any] | None:
    """`result.document` alanı için güvenli doküman özeti."""
    if document is None:
        return None
    attributes = getattr(document, "attributes", None) or []
    return {
        "id": int(getattr(document, "id", 0) or 0),
        "size": int(getattr(document, "size", 0) or 0),
        "mime_type": getattr(document, "mime_type", None) or "application/octet-stream",
        "name": document_name(document),
        "has_video_attribute": any(isinstance(a, _VIDEO_ATTR_TYPES) for a in attributes),
        "has_thumbnail": bool(getattr(document, "thumbs", None)),
    }


def media_info(message: Any) -> dict[str, Any]:
    """`GET /v1/messages` öğesindeki `media` alanını üretir.

    Sözleşme gereği her öğede `media` bir nesnedir: `{type, document, has_photo}`;
    medya yoksa `{"type": null, "document": null, "has_photo": false}`.
    Doküman alanları: `{id, size, name, mime}` (+ geriye dönük `mime_type`).
    """
    media = getattr(message, "media", None)
    if media is None:
        return {"type": None, "document": None, "has_photo": False}
    if isinstance(media, types.MessageMediaPhoto):
        return {"type": "photo", "document": None, "has_photo": True}
    if isinstance(media, types.MessageMediaDocument):
        document = getattr(media, "document", None)
        if isinstance(document, types.Document):
            is_video = any(isinstance(a, _VIDEO_ATTR_TYPES) for a in (getattr(document, "attributes", None) or []))
            mime = getattr(document, "mime_type", None) or "application/octet-stream"
            return {
                "type": "video" if is_video else "document",
                "document": {
                    "id": int(getattr(document, "id", 0) or 0),
                    "size": int(getattr(document, "size", 0) or 0),
                    "name": document_name(document),
                    "mime": mime,
                    "mime_type": mime,
                },
                "has_photo": False,
            }
        return {"type": "document", "document": None, "has_photo": False}
    if isinstance(media, types.MessageMediaWebPage):
        return {"type": "webpage", "document": None, "has_photo": False}
    raw = type(media).__name__.replace("MessageMedia", "").lower() or "other"
    return {"type": raw, "document": None, "has_photo": False}


def message_item(message: Any) -> dict[str, Any]:
    """`GET /v1/messages` öğesini güvenli sözlüğe çevirir."""
    date = getattr(message, "date", None)
    return {
        "id": int(getattr(message, "id", 0) or 0),
        "date": iso_utc(date),
        "sender_id": getattr(message, "sender_id", None),
        "text": getattr(message, "message", None) or "",
        "reply_to": reply_to_fields(message),
        "media": media_info(message),
    }


class TelegramManager:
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
    ) -> Any:
        """Flood/bağlantı hatalarını yöneten çağrı sarmalayıcısı.

        Kısa flood'da (`<= TGAPI_MAX_FLOOD_WAIT_S`) uyur ve tekrar dener; uzun
        flood'da `FLOOD_WAIT` (429, retryable). Diğer RPC hataları `UPLOAD_FAILED`.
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
                raise ApiError(
                    "UPLOAD_FAILED",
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
            "UPLOAD_FAILED",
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

    # ------------------------------------------------------------------ gönderme
    async def send_text(
        self,
        account: str,
        entity: Any,
        *,
        text: str,
        topic: int | None = None,
        parse_mode: str | None = None,
        silent: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> Any:
        """Metin mesajı gönderir (`send_message`); `Message` döner."""
        client = await self.get_client(account)
        kwargs: dict[str, Any] = {}
        if topic is not None:
            kwargs["reply_to"] = int(topic)
        if parse_mode:
            kwargs["parse_mode"] = parse_mode
        if silent:
            kwargs["silent"] = True

        async def _do() -> Any:
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            return await client.send_message(entity, text, **kwargs)

        return await self._run_telegram(_do, operation="mesaj gönderme", cancel_event=cancel_event)

    async def send_upload(
        self,
        account: str,
        entity: Any,
        input_file: Any,
        *,
        caption: str = "",
        parse_mode: str | None = None,
        topic: int | None = None,
        attributes: list[Any] | None = None,
        thumb: Any | None = None,
        supports_streaming: bool = True,
        force_document: bool = False,
        silent: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> Any:
        """Yüklenmiş `InputFile`/`InputFileBig`'i `send_file` ile gönderir (`Message` döner)."""
        client = await self.get_client(account)
        from . import upload_engine  # döngüsel importu önlemek için yerel

        async def _do() -> Any:
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            return await upload_engine.send_uploaded(
                client,
                entity,
                input_file,
                caption=caption,
                parse_mode=parse_mode,
                topic=topic,
                attributes=attributes,
                thumb=thumb,
                supports_streaming=supports_streaming,
                force_document=force_document,
                silent=silent,
            )

        return await self._run_telegram(_do, operation="dosya gönderme", cancel_event=cancel_event)

    # ------------------------------------------------------------------ okuma
    async def get_dialogs(self, account: str, *, limit: int = 30, query: str | None = None) -> list[dict[str, Any]]:
        """Diyalog listesi (opsiyonel başlık/kullanıcıadı filtresiyle)."""
        client = await self.get_client(account)
        limit = max(1, min(int(limit), MAX_DIALOG_LIMIT))
        q = (query or "").strip().lower()

        async def _fetch() -> Any:
            if q:
                return await client.get_dialogs(limit=min(max(limit * 5, 100), 300))
            return await client.get_dialogs(limit=limit)

        try:
            dialogs = await self._run_telegram(_fetch, operation="diyalog listesi")
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Diyaloglar alınamadı [account=%s]", account)
            raise ApiError("UPLOAD_FAILED", f"Diyaloglar alınamadı: {type(exc).__name__}", 502, retryable=True) from exc
        items: list[dict[str, Any]] = []
        for dialog in dialogs:
            entity = getattr(dialog, "entity", None)
            title = getattr(dialog, "name", None) or utils.get_display_name(entity) or ""
            username = getattr(entity, "username", None)
            if q and q not in str(title).lower() and q not in str(username or "").lower():
                continue
            last_msg = getattr(dialog, "message", None)
            last_date = getattr(last_msg, "date", None) if last_msg is not None else None
            items.append(
                {
                    "id": int(getattr(dialog, "id", 0) or 0),
                    "title": str(title),
                    "type": chat_type(entity),
                    "username": username,
                    "unread": int(getattr(dialog, "unread_count", 0) or 0),
                    "last_message_date": iso_utc(last_date),
                }
            )
            if len(items) >= limit:
                break
        return items

    async def get_chat(self, account: str, chat: str) -> dict[str, Any]:
        """Tek sohbeti çözümler: `{id,title,type,username,is_forum}`."""
        entity = await self.resolve_entity(account, chat)
        title = utils.get_display_name(entity) or getattr(entity, "title", None) or ""
        return {
            "id": int(utils.get_peer_id(entity)),
            "title": str(title),
            "type": chat_type(entity),
            "username": getattr(entity, "username", None),
            "is_forum": bool(getattr(entity, "forum", False)),
        }

    async def get_messages(self, account: str, chat: str, *, limit: int = 20, offset_id: int = 0) -> list[dict[str, Any]]:
        """Bir sohbetin son mesajlarını salt okunur listeler."""
        client = await self.get_client(account)
        entity = await self.resolve_entity(account, chat)
        limit = max(1, min(int(limit), 100))

        async def _fetch() -> Any:
            return await client.get_messages(entity, limit=limit, offset_id=int(offset_id or 0))

        try:
            messages = await self._run_telegram(_fetch, operation="mesaj listesi")
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Mesajlar alınamadı [account=%s]", account)
            raise ApiError("UPLOAD_FAILED", f"Mesajlar alınamadı: {type(exc).__name__}", 502, retryable=True) from exc
        return [message_item(message) for message in messages if message is not None]
