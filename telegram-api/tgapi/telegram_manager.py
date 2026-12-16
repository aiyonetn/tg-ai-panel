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
from telethon.tl import functions, types

from .config.settings import Config, VERSION  # noqa: F401 (VERSION ileride kullanılabilir)
from .domain.errors import ApiError, JobCanceled
from .domain.time import iso_utc

logger = logging.getLogger("tgapi.manager")

MAX_DIALOG_LIMIT = 100
_NUMERIC_RE = re.compile(r"^-?\d+$")
_VIDEO_ATTR_TYPES = (types.DocumentAttributeVideo,)
_FILENAME_ATTR_TYPES = (types.DocumentAttributeFilename,)
_AUDIO_ATTR_TYPES = (types.DocumentAttributeAudio,)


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


def build_reply_to(topic: int | None, reply_to_message_id: int | None) -> Any:
    """`reply_to` parametresini kurar (§12): yalnız topic → int; reply varsa `InputReplyToMessage`.

    - `reply_to_message_id` + `topic`: `InputReplyToMessage(reply_to_msg_id=..., top_msg_id=topic)`
    - yalnız `reply_to_message_id`: `InputReplyToMessage(reply_to_msg_id=..., top_msg_id=None)`
    - yalnız `topic`: mevcut davranış (`reply_to=topic` int)
    - ikisi de yoksa `None`.
    """
    if reply_to_message_id is not None:
        return types.InputReplyToMessage(
            reply_to_msg_id=int(reply_to_message_id),
            top_msg_id=int(topic) if topic is not None else None,
        )
    if topic is not None:
        return int(topic)
    return None


async def _extract_sent_message(client: Any, request: Any, result: Any, entity: Any) -> Any:
    """Ham TL gönderim yanıtından `Message` nesnesini çıkarır (Telethon high-level ile aynı)."""
    if isinstance(result, types.UpdateShortSentMessage):
        peer = await client._get_peer(entity)
        message = types.Message(
            id=result.id,
            peer_id=peer,
            message=getattr(request, "message", None) or "",
            date=result.date,
            out=result.out,
            media=getattr(result, "media", None),
            entities=getattr(result, "entities", None),
            reply_markup=getattr(request, "reply_markup", None),
            ttl_period=getattr(result, "ttl_period", None),
            reply_to=getattr(request, "reply_to", None),
        )
        message._finish_init(client, {}, entity)
        return message
    return client._get_response_message(request, result, entity)


async def _album_messages_from_result(
    client: Any,
    entity: Any,
    result: Any,
    multi_media: list[Any],
    reply_to: Any,
) -> list[Any]:
    """`SendMultiMediaRequest` yanıtından albüm mesajlarını öğe sırasıyla çıkarır (§19).

    - `Updates`/`UpdatesCombined`: Telethon'un `_get_response_message` eşlemesi
      `InputSingleMedia.random_id` sırasına göre yapılır; eksik/None varsa son N mesaja düşer.
    - `UpdateShortSentMessage` (tek öğe): id'den sentetik `Message` kurulur.
    - Hiçbiri olmazsa hedef sohbetin son `len(multi_media)` mesajı (id artan) kullanılır.
    """
    expected = len(multi_media)
    extracted: list[Any] | None = None
    if isinstance(result, (types.Updates, types.UpdatesCombined)):
        random_ids = [m.random_id for m in multi_media]
        try:
            mapped = client._get_response_message(random_ids, result, entity)
        except Exception:  # noqa: BLE001 - eşleme başarısızsa aşağıdaki yedeğe düş
            mapped = None
        if isinstance(mapped, list) and len(mapped) == expected and all(m is not None for m in mapped):
            extracted = list(mapped)
    if extracted is None:
        if isinstance(result, types.UpdateShortSentMessage) and expected == 1:
            try:
                peer = await client._get_peer(entity)
                message = types.Message(
                    id=result.id,
                    peer_id=peer,
                    message="",
                    date=result.date,
                    out=result.out,
                    media=getattr(result, "media", None),
                    entities=getattr(result, "entities", None),
                    reply_to=reply_to,
                )
                message._finish_init(client, {}, entity)
                return [message]
            except Exception:  # noqa: BLE001 - sentetik mesaj kurulamazsa yedeğe düş
                pass
        try:
            recent = await client.get_messages(entity, limit=expected)
        except Exception:  # noqa: BLE001
            return []
        try:
            recent_list = list(recent) if recent is not None else []
        except TypeError:
            return []
        if len(recent_list) < expected:
            return []
        extracted = sorted(recent_list[:expected], key=lambda m: int(getattr(m, "id", 0) or 0))
    return extracted


async def _send_uploaded_reply(
    client: Any,
    entity: Any,
    input_file: Any,
    *,
    caption: str,
    parse_mode: str | None,
    topic: int | None,
    reply_to_message_id: int,
    attributes: list[Any] | None,
    thumb: Any | None,
    supports_streaming: bool,
    force_document: bool,
    silent: bool,
) -> Any:
    """Yüklenmiş dosyayı `InputReplyToMessage` ile gönderir (topic ile `top_msg_id`).

    Telethon `send_file(reply_to=...)` yalnız int/Message kabul edip `top_msg_id`
    kuramadığından ham `SendMediaRequest` kullanılır; medya dönüşümü Telethon'un
    `_file_to_media` yardımcısıyla yapılır.
    """
    peer = await client.get_input_entity(entity)
    parsed_caption, entities = await client._parse_message_text(caption or "", parse_mode)
    _handle, media, _image = await client._file_to_media(
        input_file,
        force_document=bool(force_document),
        attributes=list(attributes or []),
        thumb=thumb,
        supports_streaming=bool(supports_streaming),
    )
    if not media:
        raise ValueError("Yüklenen dosya medyaya dönüştürülemedi")
    reply = types.InputReplyToMessage(
        reply_to_msg_id=int(reply_to_message_id),
        top_msg_id=int(topic) if topic is not None else None,
    )
    request = functions.messages.SendMediaRequest(
        peer=peer,
        media=media,
        message=parsed_caption or "",
        entities=entities,
        reply_to=reply,
        silent=True if silent else None,
        clear_draft=False,
    )
    result = await client(request)
    return await _extract_sent_message(client, request, result, entity)


def document_name(document: Any) -> str:
    """Dokümanın dosya adını (`DocumentAttributeFilename`) döner; yoksa boş string."""
    for attr in getattr(document, "attributes", None) or []:
        if isinstance(attr, _FILENAME_ATTR_TYPES):
            name = getattr(attr, "file_name", None)
            if name:
                return str(name)
    return ""


def media_document_of(message: Any) -> Any | None:
    """Mesajın `Document` nesnesini döner (medya doküman değilse `None`)."""
    media = getattr(message, "media", None)
    if isinstance(media, types.MessageMediaDocument):
        document = getattr(media, "document", None)
        if isinstance(document, types.Document):
            return document
    return None


def document_media_fields(document: Any) -> dict[str, Any]:
    """Belge attribute'larından `{duration, width, height}` çıkarır (yoksa null).

    Video: `DocumentAttributeVideo` (duration saniye, w/h); ses: `DocumentAttributeAudio.duration`.
    """
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    if document is None:
        return {"duration": None, "width": None, "height": None}
    attributes = getattr(document, "attributes", None) or []
    for attr in attributes:
        if isinstance(attr, _VIDEO_ATTR_TYPES):
            raw_d = getattr(attr, "duration", None)
            if raw_d is not None:
                try:
                    duration = float(raw_d)
                except (TypeError, ValueError):
                    duration = None
            raw_w = getattr(attr, "w", None)
            raw_h = getattr(attr, "h", None)
            try:
                if raw_w is not None:
                    width = int(raw_w)
                if raw_h is not None:
                    height = int(raw_h)
            except (TypeError, ValueError):
                pass
            break
    if duration is None:
        for attr in attributes:
            if isinstance(attr, _AUDIO_ATTR_TYPES):
                raw_d = getattr(attr, "duration", None)
                if raw_d is not None:
                    try:
                        duration = float(raw_d)
                    except (TypeError, ValueError):
                        duration = None
                break
    return {"duration": duration, "width": width, "height": height}


def document_info(document: Any) -> dict[str, Any] | None:
    """`result.document` alanı için güvenli doküman özeti."""
    if document is None:
        return None
    attributes = getattr(document, "attributes", None) or []
    media_fields = document_media_fields(document)
    return {
        "id": int(getattr(document, "id", 0) or 0),
        "size": int(getattr(document, "size", 0) or 0),
        "mime_type": getattr(document, "mime_type", None) or "application/octet-stream",
        "mime": getattr(document, "mime_type", None) or "application/octet-stream",
        "name": document_name(document),
        "has_video_attribute": any(isinstance(a, _VIDEO_ATTR_TYPES) for a in attributes),
        "has_thumbnail": bool(getattr(document, "thumbs", None)),
        "duration": media_fields["duration"],
        "width": media_fields["width"],
        "height": media_fields["height"],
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
            media_fields = document_media_fields(document)
            return {
                "type": "video" if is_video else "document",
                "document": {
                    "id": int(getattr(document, "id", 0) or 0),
                    "size": int(getattr(document, "size", 0) or 0),
                    "name": document_name(document),
                    "mime": mime,
                    "mime_type": mime,
                    "duration": media_fields["duration"],
                    "width": media_fields["width"],
                    "height": media_fields["height"],
                    "has_video_attribute": bool(is_video),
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


def is_forum_entity(entity: Any) -> bool:
    """Sohbet forum grubu mu? (`entity.forum`; kanal/kullanıcıda alan yoksa `False`)."""
    return bool(getattr(entity, "forum", False))


def chat_profile(entity: Any) -> dict[str, Any]:
    """Entity'yi `ChatProfile` sözlüğüne çevirir: `{id,title,type,username,is_forum}`."""
    title = utils.get_display_name(entity) or getattr(entity, "title", None) or ""
    return {
        "id": int(utils.get_peer_id(entity)),
        "title": str(title),
        "type": chat_type(entity),
        "username": getattr(entity, "username", None),
        "is_forum": is_forum_entity(entity),
    }


def chat_brief(profile: dict[str, Any]) -> dict[str, Any]:
    """Arama öğelerindeki sohbet özeti (`{id, title, type, username}`)."""
    return {
        "id": int(profile["id"]),
        "title": str(profile.get("title") or ""),
        "type": str(profile.get("type") or "user"),
        "username": profile.get("username"),
    }


def topic_item(topic: Any) -> dict[str, Any]:
    """`ForumTopic` nesnesini güvenli `TopicItem` sözlüğüne çevirir (`ForumTopicDeleted` için çağrılmaz)."""
    return {
        "id": int(getattr(topic, "id", 0) or 0),
        "title": str(getattr(topic, "title", None) or ""),
        "top_message": int(getattr(topic, "top_message", 0) or 0),
        "unread_count": int(getattr(topic, "unread_count", 0) or 0),
        "closed": bool(getattr(topic, "closed", False)),
        "pinned": bool(getattr(topic, "pinned", False)),
        "hidden": bool(getattr(topic, "hidden", False)),
        "date": iso_utc(getattr(topic, "date", None)),
        "icon_color": int(getattr(topic, "icon_color", 0) or 0),
    }


def _pick_topic(result: Any, topic_id: int) -> Any | None:
    """`messages.ForumTopics` sonucundan verilen ID'li `ForumTopic`'i seçer; yoksa `None`."""
    for topic in getattr(result, "topics", None) or []:
        if isinstance(topic, types.ForumTopicDeleted):
            continue
        if int(getattr(topic, "id", 0) or 0) == int(topic_id):
            return topic
    return None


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

    # ------------------------------------------------------------------ gönderme
    async def send_text(
        self,
        account: str,
        entity: Any,
        *,
        text: str,
        topic: int | None = None,
        reply_to_message_id: int | None = None,
        parse_mode: str | None = None,
        silent: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> Any:
        """Metin mesajı gönderir (`send_message`); `Message` döner.

        `reply_to_message_id` verilirse `InputReplyToMessage` (topic ile `top_msg_id`) kullanılır.
        """
        client = await self.get_client(account)
        kwargs: dict[str, Any] = {}
        reply_to = build_reply_to(topic, reply_to_message_id)
        if reply_to is not None:
            kwargs["reply_to"] = reply_to
        if parse_mode:
            kwargs["parse_mode"] = parse_mode
        if silent:
            kwargs["silent"] = True

        async def _do() -> Any:
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            if reply_to_message_id is not None:
                peer = await client.get_input_entity(entity)
                parsed_text, entities = await client._parse_message_text(text, parse_mode)
                reply = types.InputReplyToMessage(
                    reply_to_msg_id=int(reply_to_message_id),
                    top_msg_id=int(topic) if topic is not None else None,
                )
                request = functions.messages.SendMessageRequest(
                    peer=peer,
                    message=parsed_text,
                    entities=entities,
                    no_webpage=False,
                    reply_to=reply,
                    silent=True if silent else None,
                    clear_draft=False,
                )
                result = await client(request)
                return await _extract_sent_message(client, request, result, entity)
            return await client.send_message(entity, text, **kwargs)

        return await self._run_telegram(_do, operation="mesaj gönderme", cancel_event=cancel_event)

    async def forward_messages(
        self,
        account: str,
        entity: Any,
        message_id: int,
        *,
        from_peer: Any,
        topic: int | None = None,
        hide_author: bool = False,
        drop_media_captions: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> Any:
        """Tek mesajı Telegram forward'ı olarak iletir (`Message` döner).

        `drop_author=hide_author`; `drop_media_captions` yalnızca `hide_author=True`
        ile geçirilir. `topic` verilirse `top_msg_id` olarak gider.
        `ChatForwardsRestrictedError` → 403 `FORWARD_NOT_ALLOWED` (retryable=False);
        diğer RPC hataları → 502 `FORWARD_FAILED` (retryable=True); flood →
        `_run_telegram` politikası (`FLOOD_WAIT` 429).
        """
        client = await self.get_client(account)

        async def _do() -> Any:
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            kwargs: dict[str, Any] = {
                "from_peer": from_peer,
                "drop_author": bool(hide_author),
            }
            if topic is not None:
                kwargs["top_msg_id"] = int(topic)
            if drop_media_captions:
                kwargs["drop_media_captions"] = True
            result = await client.forward_messages(entity, int(message_id), **kwargs)
            if isinstance(result, (list, tuple)):
                return result[0] if result else None
            return result

        message = await self._run_telegram(
            _do,
            operation="iletme",
            cancel_event=cancel_event,
            error_code="FORWARD_FAILED",
        )
        if message is None:
            raise ApiError(
                "FORWARD_FAILED",
                f"Telegram iletme sonucu mesaj döndürmedi: message_id={int(message_id)}",
                502,
                retryable=True,
                details={"operation": "iletme", "message_id": int(message_id)},
            )
        return message

    async def send_upload(
        self,
        account: str,
        entity: Any,
        input_file: Any,
        *,
        caption: str = "",
        parse_mode: str | None = None,
        topic: int | None = None,
        reply_to_message_id: int | None = None,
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
        reply_to = build_reply_to(topic, reply_to_message_id)

        async def _do() -> Any:
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            if reply_to_message_id is not None:
                return await _send_uploaded_reply(
                    client,
                    entity,
                    input_file,
                    caption=caption,
                    parse_mode=parse_mode,
                    topic=int(topic) if topic is not None else None,
                    reply_to_message_id=int(reply_to_message_id),
                    attributes=attributes,
                    thumb=thumb,
                    supports_streaming=bool(supports_streaming),
                    force_document=bool(force_document),
                    silent=bool(silent),
                )
            return await upload_engine.send_uploaded(
                client,
                entity,
                input_file,
                caption=caption,
                parse_mode=parse_mode,
                reply_to=reply_to,
                attributes=attributes,
                thumb=thumb,
                supports_streaming=supports_streaming,
                force_document=force_document,
                silent=silent,
            )

        return await self._run_telegram(_do, operation="dosya gönderme", cancel_event=cancel_event)

    async def send_album(
        self,
        account: str,
        entity: Any,
        items: list[dict[str, Any]],
        *,
        topic: int | None = None,
        reply_to_message_id: int | None = None,
        silent: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> list[Any]:
        """Yüklenmiş dosyaları medya grubu olarak gönderir (§19); mesajları öğe sırasıyla döner.

        Her öğe sözlüğü: `{input_file, caption, parse_mode, attributes, thumb,
        supports_streaming, force_document, media_class}`. Öğeler `media_class`
        (`video` | `document`) sınıfına göre ardışık koşulara ayrılır ve her koşu
        `messages.sendMultiMedia` ile gönderilir; sonuçta dönen mesajlar öğe sırasıyla
        birleştirilir. Canlı doğrulama: Telegram sunucusu `video` ile `document`
        medyasını **aynı** `sendMultiMedia` grubunda reddeder (`MEDIA_INVALID`);
        yalnız aynı sınıf öğeler (tümü video veya tümü belge; ör. `.srt` + `.srt`)
        tek grupta birleşir (TDLib `is_homogenous_media_group_content`: Document/Audio
        homojen içeriktir). Bu yüzden video + `.srt` pratiğinde ilk koşu video,
        ikinci koşu `.srt` mesajını ayrı grup (yalnız 1 öğe) olarak alır; gönderim
        tek `sending` adımında, tek job içinde ve öğe sırası korunarak yapılır.

        - Her koşu `sendMultiMedia` öncesi öğe başına `InputSingleMedia` kurar:
          caption `_parse_message_text` ile (parse_mode + entities), medya
          `_file_to_media` -> `InputMediaUploadedDocument` -> `messages.uploadMedia`
          -> `InputMediaDocument`. (`sendMultiMedia` ham `inputMediaUploaded*`
          kabul etmez: `MediaInvalidError`; Telethon `_send_album` ile aynı yol.)
        - `random_id` öğe başına `InputSingleMedia` tarafından otomatik üretilir.
        - `reply_to` `build_reply_to` sonucudur (`InputReplyToMessage`); birden fazla
          koşuda yalnız ilk koşu `reply_to_message_id`'yi taşır, sonraki koşular
          yalnız `topic` (`top_msg_id`/`reply_to_msg_id`) ile forum konusuna gider.
        - `silent=True` her koşu `SendMultiMediaRequest.silent=True` ile gönderilir.
        - Koşu yanıtından mesajlar çıkarılamazsa `UPLOAD_FAILED` (502, retryable).
        """
        if not items:
            raise ApiError("VALIDATION_ERROR", "Albüm öğeleri boş olamaz.", 422, details={"field": "items"})
        client = await self.get_client(account)

        def _tl_reply_to(include_reply_to: bool) -> Any:
            if include_reply_to:
                raw = build_reply_to(topic, reply_to_message_id)
            else:
                # Sonraki koşular: yalnız topic varsa forum konusuna bağla.
                raw = build_reply_to(topic, None)
            if raw is None:
                return None
            if isinstance(raw, int):
                # `SendMultiMediaRequest.reply_to` int kabul etmez → InputReplyToMessage.
                return types.InputReplyToMessage(reply_to_msg_id=int(raw))
            return raw

        def _media_class(spec: dict[str, Any]) -> str:
            raw_class = spec.get("media_class")
            if raw_class in ("video", "document"):
                return str(raw_class)
            return "document" if bool(spec.get("force_document", False)) else "video"

        runs: list[list[dict[str, Any]]] = []
        for spec in items:
            if runs and _media_class(runs[-1][0]) == _media_class(spec):
                runs[-1].append(spec)
            else:
                runs.append([spec])

        all_messages: list[Any] = []
        for run_index, run in enumerate(runs):
            run_reply_to = _tl_reply_to(run_index == 0)

            async def _do(
                run: list[dict[str, Any]] = run, run_reply_to: Any = run_reply_to
            ) -> list[Any]:
                if cancel_event is not None and cancel_event.is_set():
                    raise JobCanceled()
                peer = await client.get_input_entity(entity)
                multi_media: list[Any] = []
                for spec in run:
                    caption = str(spec.get("caption") or "")
                    try:
                        parsed_caption, entities = await client._parse_message_text(
                            caption, spec.get("parse_mode")
                        )
                    except ValueError as exc:
                        raise ApiError(
                            "VALIDATION_ERROR",
                            f"Albüm öğesi caption'ı parse_mode ile çözümlenemedi: {exc}",
                            422,
                            retryable=False,
                            details={"operation": "albüm gönderme", "parse_mode": spec.get("parse_mode")},
                        ) from exc
                    _handle, media, _image = await client._file_to_media(
                        spec["input_file"],
                        force_document=bool(spec.get("force_document", False)),
                        attributes=list(spec.get("attributes") or []),
                        thumb=spec.get("thumb"),
                        supports_streaming=bool(spec.get("supports_streaming", True)),
                        # Telethon `_send_album` gibi: sesi olmayan kısa videoların GIF
                        # (`DocumentAttributeAnimated`) olarak sınıflandırılmasını engeller;
                        # animasyonlu belge medya grubunda `MediaEmptyError` ürettiği için zorunlu.
                        nosound_video=True,
                    )
                    if not media:
                        raise ApiError(
                            "UPLOAD_FAILED",
                            "Yüklenen dosya albüm medyasına dönüştürülemedi.",
                            502,
                            retryable=True,
                            details={"operation": "albüm gönderme"},
                        )
                    # `messages.sendMultiMedia` ham `inputMediaUploaded*` kabul etmez
                    # (`MediaInvalidError`); Telethon'un `_send_album`'u gibi önce
                    # `uploadMedia` ile belgeye çevrilir (InputFile/InputFileBig zaten yüklü).
                    if isinstance(
                        media,
                        (types.InputMediaUploadedDocument, types.InputMediaDocumentExternal),
                    ):
                        uploaded = await client(functions.messages.UploadMediaRequest(peer, media=media))
                        media = utils.get_input_media(
                            uploaded.document,
                            supports_streaming=bool(spec.get("supports_streaming", True)),
                        )
                    elif isinstance(media, (types.InputMediaUploadedPhoto, types.InputMediaPhotoExternal)):
                        uploaded = await client(functions.messages.UploadMediaRequest(peer, media=media))
                        media = utils.get_input_media(uploaded.photo)
                    multi_media.append(
                        types.InputSingleMedia(media, message=parsed_caption or "", entities=entities)
                    )
                request = functions.messages.SendMultiMediaRequest(
                    peer=peer,
                    multi_media=multi_media,
                    reply_to=run_reply_to,
                    silent=True if silent else None,
                    clear_draft=False,
                )
                result = await client(request)
                messages = await _album_messages_from_result(client, entity, result, multi_media, run_reply_to)
                if len(messages) != len(run):
                    raise ApiError(
                        "UPLOAD_FAILED",
                        f"Albüm gönderimi yanıtından {len(run)} öğenin {len(messages)} mesajı çıkarılabildi.",
                        502,
                        retryable=True,
                        details={"operation": "albüm gönderme", "expected": len(run), "got": len(messages)},
                    )
                return messages

            all_messages.extend(
                await self._run_telegram(_do, operation="albüm gönderme", cancel_event=cancel_event)
            )
        return all_messages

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
        return chat_profile(entity)

    # ------------------------------------------------------------------ forum konuları (topic)
    async def _resolve_forum(self, account: str, chat: str) -> tuple[TelegramClient, Any]:
        """Sohbeti çözer ve forum grubu olduğunu doğrular; değilse `NOT_A_FORUM` (400)."""
        client = await self.get_client(account)
        entity = await self.resolve_entity(account, chat)
        if not is_forum_entity(entity):
            raise ApiError(
                "NOT_A_FORUM",
                f"Sohbet forum grubu değil: {chat!r}. Topic uçları yalnızca forum gruplarında kullanılabilir.",
                400,
                details={"chat": str(chat)},
            )
        return client, entity

    async def get_forum_topics(
        self,
        account: str,
        chat: str,
        *,
        limit: int = 50,
        q: str | None = None,
    ) -> dict[str, Any]:
        """Forum grubunun konularını salt okunur listeler: `{chat, items, count}`.

        `ForumTopicDeleted` öğeleri atlanır; `count` Telegram'ın toplam sayısıdır
        (`items` General id=1 dahil olabildiğinden `len(items)` farklı olabilir).
        """
        client, entity = await self._resolve_forum(account, chat)
        limit = max(1, min(int(limit), 100))
        query = (q or "").strip() or None

        async def _fetch() -> Any:
            return await client(
                functions.messages.GetForumTopicsRequest(
                    peer=entity,
                    offset_date=None,
                    offset_id=0,
                    offset_topic=0,
                    limit=limit,
                    q=query,
                )
            )

        try:
            result = await self._run_telegram(_fetch, operation="forum konusu listesi")
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Forum konuları alınamadı [account=%s]", account)
            raise ApiError(
                "UPLOAD_FAILED", f"Forum konuları alınamadı: {type(exc).__name__}", 502, retryable=True
            ) from exc
        topics = getattr(result, "topics", None) or []
        items = [topic_item(topic) for topic in topics if not isinstance(topic, types.ForumTopicDeleted)]
        raw_count = getattr(result, "count", None)
        count = int(raw_count) if raw_count is not None else len(items)
        return {"chat": chat_profile(entity), "items": items, "count": count}

    async def get_forum_topic(self, account: str, chat: str, topic_id: int) -> dict[str, Any]:
        """Forum grubunda tek konuyu salt okunur getirir: `{chat, topic}`.

        Önce `GetForumTopicsByIDRequest`; bulunamazsa/`ForumTopicDeleted` ise
        limit=100 listesinde ID eşleştirme yedeği denenir; yine yoksa `TOPIC_NOT_FOUND` (404).
        """
        tid = int(topic_id)
        client, entity = await self._resolve_forum(account, chat)

        async def _fetch_by_id() -> Any:
            return await client(
                functions.messages.GetForumTopicsByIDRequest(peer=entity, topics=[tid])
            )

        async def _fetch_list() -> Any:
            return await client(
                functions.messages.GetForumTopicsRequest(
                    peer=entity,
                    offset_date=None,
                    offset_id=0,
                    offset_topic=0,
                    limit=100,
                    q=None,
                )
            )

        direct_error: ApiError | None = None
        result: Any = None
        try:
            result = await self._run_telegram(_fetch_by_id, operation="forum konusu")
        except ApiError as exc:
            if exc.code == "FLOOD_WAIT":
                raise
            direct_error = exc
        found = _pick_topic(result, tid)
        if found is None:
            # Yedek: limit=100 listesinde eşleştir (getByID bazı sürümlerde/ID'lerde boş dönebilir).
            listed: Any = None
            try:
                listed = await self._run_telegram(_fetch_list, operation="forum konusu listesi")
            except ApiError:
                if direct_error is not None:
                    raise
                # Doğrudan çağrı başarılıydı (konu yok); liste hatası 404'ü engellemesin.
            found = _pick_topic(listed, tid)
        if found is None:
            raise ApiError(
                "TOPIC_NOT_FOUND",
                f"Forum konusu bulunamadı: {tid}",
                404,
                details={"chat": str(chat), "topic_id": tid},
            )
        return {"chat": chat_profile(entity), "topic": topic_item(found)}

    async def get_messages(
        self,
        account: str,
        chat: str,
        *,
        limit: int = 20,
        offset_id: int = 0,
        topic: int | None = None,
    ) -> list[dict[str, Any]]:
        """Bir sohbetin son mesajlarını salt okunur listeler; `topic` verilirse yalnız o konu."""
        client = await self.get_client(account)
        entity = await self.resolve_entity(account, chat)
        limit = max(1, min(int(limit), 100))
        topic_id: int | None = None
        if topic is not None:
            if not is_forum_entity(entity):
                raise ApiError(
                    "NOT_A_FORUM",
                    f"Sohbet forum grubu değil: {chat!r}. `topic` filtresi yalnızca forum gruplarında kullanılabilir.",
                    400,
                    details={"chat": str(chat)},
                )
            topic_id = int(topic)

        async def _fetch() -> Any:
            kwargs: dict[str, Any] = {"limit": limit, "offset_id": int(offset_id or 0)}
            if topic_id is not None:
                kwargs["reply_to"] = topic_id
            return await client.get_messages(entity, **kwargs)

        try:
            messages = await self._run_telegram(_fetch, operation="mesaj listesi")
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Mesajlar alınamadı [account=%s]", account)
            raise ApiError("UPLOAD_FAILED", f"Mesajlar alınamadı: {type(exc).__name__}", 502, retryable=True) from exc
        return [message_item(message) for message in messages if message is not None]

    # ------------------------------------------------------------------ son mesaj taraması (§14)
    async def get_recent_messages(
        self,
        account: str,
        target: str,
        *,
        entity: Any | None = None,
        topic: int | None = None,
        limit: int = 100,
    ) -> list[Any]:
        """Hedefin (forum'da `topic` varsa o konunun) son `limit` mesajını salt okunur getirir.

        `precheck` taraması içindir; `limit` 1..200 aralığına kısılır. Forum olmayan
        sohbette `topic` verilirse 400 `NOT_A_FORUM`.
        """
        client = await self.get_client(account)
        if entity is None:
            entity = await self.resolve_entity(account, target)
        scan_limit = max(1, min(int(limit), 200))
        if topic is not None:
            if not is_forum_entity(entity):
                raise ApiError(
                    "NOT_A_FORUM",
                    f"Sohbet forum grubu değil: {target!r}. `topic` yalnızca forum gruplarında kullanılabilir.",
                    400,
                    details={"chat": str(target)},
                )

            async def _fetch_topic() -> Any:
                return await client.get_messages(entity, limit=scan_limit, reply_to=int(topic))

            messages = await self._run_telegram(_fetch_topic, operation="konu mesaj taraması")
        else:

            async def _fetch_plain() -> Any:
                return await client.get_messages(entity, limit=scan_limit)

            messages = await self._run_telegram(_fetch_plain, operation="mesaj taraması")
        return [message for message in (messages or []) if message is not None]

    # ------------------------------------------------------------------ arama (§13)
    async def search_messages(
        self,
        account: str,
        q: str,
        *,
        chat: str | None = None,
        topic: int | None = None,
        limit: int = 20,
        offset_id: int = 0,
    ) -> dict[str, Any]:
        """`GET /v1/search` verisini üretir (salt okunur; mesaj göndermez).

        - `chat` yok: Telethon global araması (`get_messages(None, search=q)`), her öğe için sohbet çözülür.
        - `chat` var, `topic` yok: sohbet içi Telegram araması (`search=q`; `offset_id` destekli).
        - `chat`+`topic`: forum grubu doğrulanır; son 200 konu mesajı üzerinde yerel `q` filtresi
          (Telethon `reply_to` parametresi `GetReplies`'e gittiği için sunucu araması kullanılmaz).
        """
        client = await self.get_client(account)
        query = str(q).strip()
        page_limit = max(1, min(int(limit), 100))
        if chat is None:

            async def _global() -> Any:
                return await client.get_messages(None, limit=page_limit, search=query)

            messages = await self._run_telegram(_global, operation="global arama")
            chat_cache: dict[int, dict[str, Any]] = {}
            items: list[dict[str, Any]] = []
            for message in messages or []:
                if message is None:
                    continue
                chat_id = getattr(message, "chat_id", None)
                profile: dict[str, Any]
                if chat_id is None:
                    profile = {"id": 0, "title": "", "type": "user", "username": None}
                else:
                    cached = chat_cache.get(int(chat_id))
                    if cached is not None:
                        profile = cached
                    else:
                        entity: Any = None
                        try:
                            entity = await client.get_entity(int(chat_id))
                        except Exception:  # noqa: BLE001 - sohbet çözülemezse mesajın kendi bilgisi
                            entity = getattr(message, "chat", None)
                        if entity is not None:
                            profile = chat_brief(chat_profile(entity))
                        else:
                            profile = {"id": int(chat_id), "title": "", "type": "supergroup", "username": None}
                        chat_cache[int(chat_id)] = profile
                items.append({"chat": profile, "message": message_item(message)})
            return {
                "query": query,
                "scope": {"global": True, "chat": None, "topic": None},
                "items": items,
                "count": len(items),
            }

        entity = await self.resolve_entity(account, chat)
        if topic is not None:
            if not is_forum_entity(entity):
                raise ApiError(
                    "NOT_A_FORUM",
                    f"Sohbet forum grubu değil: {chat!r}. `topic` yalnızca forum gruplarında kullanılabilir.",
                    400,
                    details={"chat": str(chat)},
                )

            async def _topic_search() -> Any:
                # Telethon `reply_to` ile `GetReplies` kullanır (arama parametresi yok);
                # bu yüzden son 200 konu mesajı çekilip yerel `q` filtresi uygulanır.
                return await client.get_messages(entity, limit=200, reply_to=int(topic))

            raw = await self._run_telegram(_topic_search, operation="konu araması")
            needle = query.lower()
            messages = [
                message
                for message in (raw or [])
                if message is not None and needle in str(getattr(message, "message", None) or "").lower()
            ][:page_limit]
            scope: dict[str, Any] = {"global": False, "chat": chat_profile(entity), "topic": int(topic)}
        else:

            async def _chat_search() -> Any:
                return await client.get_messages(
                    entity, limit=page_limit, search=query, offset_id=int(offset_id or 0)
                )

            messages = await self._run_telegram(_chat_search, operation="sohbet araması")
            scope = {"global": False, "chat": chat_profile(entity), "topic": None}
        brief = chat_brief(chat_profile(entity))
        items = [
            {"chat": brief, "message": message_item(message)}
            for message in (messages or [])
            if message is not None
        ]
        return {"query": query, "scope": scope, "items": items, "count": len(items)}

    # ------------------------------------------------------------------ indirme kaynağı (§15)
    async def get_message(
        self,
        account: str,
        chat: str,
        message_id: int,
        *,
        error_code: str = "UPLOAD_FAILED",
    ) -> tuple[Any, Any]:
        """`(entity, message)` döner; mesaj yoksa 404 `MESSAGE_NOT_FOUND`.

        RPC/bağlantı hataları `error_code` ile raporlanır (vars. `UPLOAD_FAILED`;
        forward kaynağı için `FORWARD_FAILED`). Çağıranlar varsayılanla aynı davranır.
        Telegram mesaj ID'leri 32-bit işaretli tamsayıdır; aralık dışı bir değer RPC'ye
        gitmeden `MESSAGE_NOT_FOUND` olarak reddedilir (aksi halde `struct.error` → `INTERNAL`).
        """
        if not (1 <= int(message_id) <= 2_147_483_647):
            raise ApiError(
                "MESSAGE_NOT_FOUND",
                f"Mesaj bulunamadı: chat={chat!r} message_id={int(message_id)}",
                404,
                retryable=False,
                details={"chat": str(chat), "message_id": int(message_id)},
            )
        client = await self.get_client(account)
        entity = await self.resolve_entity(account, chat)

        async def _fetch() -> Any:
            return await client.get_messages(entity, ids=int(message_id))

        message = await self._run_telegram(_fetch, operation="mesaj getirme", error_code=error_code)
        if message is None:
            raise ApiError(
                "MESSAGE_NOT_FOUND",
                f"Mesaj bulunamadı: chat={chat!r} message_id={message_id}",
                404,
                details={"chat": str(chat), "message_id": int(message_id)},
            )
        return entity, message

    async def ensure_message_exists(self, account: str, entity: Any, message_id: int) -> Any:
        """Yanıtlanacak mesajın hedef sohbette var olduğunu doğrular; yoksa 404 `MESSAGE_NOT_FOUND`.

        Telegram kendi kendine sohbette (`me`) geçersiz `reply_to_message_id` değerini
        sessizce yok sayabildiğinden (§12 "geçersiz mesaj ID'si job failed") gönderim
        öncesi bu doğrulama yapılır; mesaj gönderilmez. Telegram mesaj ID'leri 32-bit
        işaretli tamsayıdır; aralık dışı bir değer RPC'ye gitmeden `MESSAGE_NOT_FOUND`
        olarak reddedilir (aksi halde `struct.error` → `INTERNAL`).
        """
        if not (1 <= int(message_id) <= 2_147_483_647):
            raise ApiError(
                "MESSAGE_NOT_FOUND",
                f"Yanıtlanacak mesaj bulunamadı: reply_to_message_id={int(message_id)}",
                404,
                retryable=False,
                details={"reply_to_message_id": int(message_id)},
            )
        client = await self.get_client(account)

        async def _fetch() -> Any:
            return await client.get_messages(entity, ids=int(message_id))

        message = await self._run_telegram(_fetch, operation="yanıt hedefi doğrulama")
        if message is None:
            raise ApiError(
                "MESSAGE_NOT_FOUND",
                f"Yanıtlanacak mesaj bulunamadı: reply_to_message_id={int(message_id)}",
                404,
                retryable=False,
                details={"reply_to_message_id": int(message_id)},
            )
        return message


def downloadable_media(message: Any) -> dict[str, Any] | None:
    """İndirilebilir medya bilgisini çıkarır; medya yoksa `None` (→ `NO_MEDIA`).

    Dönen sözlük: `{media, media_type, expected_size, duration, width, height, doc_name, mime}`.
    """
    media = getattr(message, "media", None)
    if isinstance(media, types.MessageMediaDocument):
        document = getattr(media, "document", None)
        if isinstance(document, types.Document):
            attributes = getattr(document, "attributes", None) or []
            is_video = any(isinstance(a, _VIDEO_ATTR_TYPES) for a in attributes)
            fields = document_media_fields(document)
            raw_size = int(getattr(document, "size", 0) or 0)
            return {
                "media": document,
                "media_type": "video" if is_video else "document",
                "expected_size": raw_size if raw_size > 0 else None,
                "duration": fields["duration"],
                "width": fields["width"],
                "height": fields["height"],
                "doc_name": document_name(document) or None,
                "mime": getattr(document, "mime_type", None),
            }
    if isinstance(media, types.MessageMediaPhoto):
        photo = getattr(media, "photo", None)
        if isinstance(photo, types.Photo):
            best: Any | None = None
            best_area = -1
            for size in getattr(photo, "sizes", None) or []:
                w = int(getattr(size, "w", 0) or 0)
                h = int(getattr(size, "h", 0) or 0)
                if w > 0 and h > 0 and w * h > best_area:
                    best = size
                    best_area = w * h
            raw_size = getattr(best, "size", None) if best is not None else None
            try:
                expected = int(raw_size) if raw_size is not None else None
            except (TypeError, ValueError):
                expected = None
            if expected is not None and expected <= 0:
                expected = None
            return {
                "media": photo,
                "media_type": "photo",
                "expected_size": expected,
                "duration": None,
                "width": int(getattr(best, "w", 0) or 0) if best is not None and getattr(best, "w", None) else None,
                "height": int(getattr(best, "h", 0) or 0) if best is not None and getattr(best, "h", None) else None,
                "doc_name": None,
                "mime": "image/jpeg",
            }
    return None
