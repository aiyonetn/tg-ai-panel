"""Sohbet/grup yönetimi: katılma, ayrılma, katılımcılar, davet, forum konusu ve sabitleme.

Tüm Telethon çağrıları burada toplanır; `TelegramManager` bu mixin'i devralır.
Flood/slow-mode/bağlantı yeniden denemesi manager `_run_telegram` üzerinden korunur.
Bilinen RPC hataları (yazma yasağı, sohbet bulunamadı, mesaj bulunamadı vb.)
`domain.errors` kodlarına eşlenir.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from telethon import errors, functions, types

from ..domain.errors import ApiError
from ..domain.time import iso_utc
from .mapping import chat_profile, is_forum_entity, topic_item

logger = logging.getLogger("tgapi.manager")

MAX_MESSAGE_ID = 2_147_483_647
MAX_PARTICIPANTS_LIMIT = 200

_NUMERIC_RE = re.compile(r"^-?\d+$")
_INVITE_LINK_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/(?:\+|joinchat/)([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
_TG_JOIN_RE = re.compile(r"tg://join\?invite=([A-Za-z0-9_-]+)", re.IGNORECASE)
_PLUS_HASH_RE = re.compile(r"^\+([A-Za-z0-9_-]+)$")


def invite_hash(chat: str) -> str | None:
    """Davet linkinden/`+hash` biçiminden davet hash'ini çıkarır; davet değilse `None`."""
    raw = str(chat).strip()
    if not raw:
        return None
    for pattern in (_INVITE_LINK_RE, _TG_JOIN_RE):
        match = pattern.search(raw)
        if match:
            return match.group(1)
    match = _PLUS_HASH_RE.match(raw)
    if match:
        return match.group(1)
    if raw.lower().startswith("joinchat/"):
        tail = raw[len("joinchat/") :].strip("/")
        return tail or None
    return None


def _topic_admin_item(topic: Any) -> dict[str, Any]:
    """`ForumTopic` nesnesini `TopicItem` + `icon_emoji_id` sözlüğüne çevirir."""
    item = topic_item(topic)
    raw_emoji = getattr(topic, "icon_emoji_id", None)
    item["icon_emoji_id"] = int(raw_emoji) if raw_emoji is not None else None
    return item


def _pick_topic(result: Any, topic_id: int) -> Any | None:
    """`ForumTopics` sonucundan verilen ID'li `ForumTopic`'i seçer (`ForumTopicDeleted` atlanır)."""
    for topic in getattr(result, "topics", None) or []:
        if isinstance(topic, types.ForumTopicDeleted):
            continue
        if int(getattr(topic, "id", 0) or 0) == int(topic_id):
            return topic
    return None


def _unsupported_entity(chat: str, entity: Any, *, expected: str) -> ApiError:
    """Desteklenmeyen entity türü için RPC'siz 400 `TARGET_INVALID` üretir."""
    entity_type = type(entity).__name__
    return ApiError(
        "TARGET_INVALID",
        f"Desteklenmeyen sohbet hedefi türü: {chat!r} ({entity_type}); {expected}.",
        400,
        retryable=False,
        details={"chat": str(chat), "entity_type": entity_type},
    )


def _map_rpc_error(exc: Exception, *, operation: str) -> ApiError | None:
    """Bilinen Telegram RPC hatalarını API hata kodlarına çevirir; bilinmiyorsa `None`."""
    write_forbidden = (errors.ChatWriteForbiddenError,)
    forbidden = (
        errors.ChatAdminRequiredError,
        errors.ChatAdminInviteRequiredError,
        errors.ChatRestrictedError,
        errors.MessageAuthorRequiredError,
        errors.PinRestrictedError,
        errors.UserBannedInChannelError,
        errors.ChannelsTooMuchError,
        errors.UserChannelsTooMuchError,
        errors.UserNotParticipantError,
    )
    not_found = (
        errors.PeerIdInvalidError,
        errors.ChatIdInvalidError,
        errors.ChatInvalidError,
        errors.ChannelInvalidError,
        errors.ChannelPrivateError,
        errors.UsernameInvalidError,
        errors.UsernameNotOccupiedError,
    )
    message_not_found = (errors.MessageIdInvalidError, errors.MessageEmptyError)
    invite_invalid = (
        errors.InviteHashExpiredError,
        errors.InviteHashInvalidError,
        errors.InviteHashEmptyError,
    )
    if isinstance(exc, write_forbidden):
        return ApiError(
            "CHAT_WRITE_FORBIDDEN",
            f"Sohbete yazma izni yok: {type(exc).__name__}.",
            403,
            retryable=False,
            details={"operation": operation},
        )
    if isinstance(exc, forbidden):
        return ApiError(
            "FORBIDDEN",
            f"Bu işlem için yetki yok: {type(exc).__name__}.",
            403,
            retryable=False,
            details={"operation": operation},
        )
    if isinstance(exc, not_found):
        return ApiError(
            "CHAT_NOT_FOUND",
            f"Sohbet bulunamadı veya erişilemiyor: {type(exc).__name__}.",
            404,
            retryable=False,
            details={"operation": operation},
        )
    if isinstance(exc, message_not_found):
        return ApiError(
            "MESSAGE_NOT_FOUND",
            f"Mesaj bulunamadı: {type(exc).__name__}.",
            404,
            retryable=False,
            details={"operation": operation},
        )
    if isinstance(exc, errors.TopicDeletedError):
        return ApiError(
            "TOPIC_NOT_FOUND",
            "Forum konusu bulunamadı veya silinmiş.",
            404,
            retryable=False,
            details={"operation": operation},
        )
    if isinstance(exc, invite_invalid):
        return ApiError(
            "TARGET_INVALID",
            f"Davet linki geçersiz veya süresi dolmuş: {type(exc).__name__}.",
            400,
            retryable=False,
            details={"operation": operation},
        )
    return None


def _chat_from_join_result(result: Any) -> dict[str, Any] | None:
    """Katılım sonucundaki (`Updates` / `ChatInviteJoinResult`) ilk sohbeti özetler."""
    chats = getattr(result, "chats", None) or []
    if not chats:
        nested = getattr(result, "updates", None)
        if nested is not None and not isinstance(nested, (list, tuple)):
            chats = getattr(nested, "chats", None) or []
    if not chats:
        return None
    try:
        return chat_profile(chats[0])
    except Exception:  # noqa: BLE001 - özet çıkarılamazsa chat null döner
        return None


def _extract_created_topic(result: Any) -> tuple[int | None, Any, int | None, int | None]:
    """`CreateForumTopicRequest` yanıtından `(topic_id, date, icon_color, icon_emoji_id)` çıkarır."""
    raw_updates = getattr(result, "updates", None)
    if raw_updates is not None and not isinstance(raw_updates, (list, tuple)):
        raw_updates = getattr(raw_updates, "updates", None)
    updates = raw_updates if isinstance(raw_updates, (list, tuple)) else []
    topic_id: int | None = None
    date: Any = None
    icon_color: int | None = None
    icon_emoji_id: int | None = None
    for update in updates:
        if isinstance(update, types.UpdateMessageID):
            raw_id = getattr(update, "id", None)
            if raw_id:
                topic_id = int(raw_id)
            continue
        message = getattr(update, "message", None)
        action = getattr(message, "action", None) if message is not None else None
        if isinstance(action, types.MessageActionTopicCreate):
            raw_id = getattr(message, "id", None)
            if raw_id:
                topic_id = int(raw_id)
            date = getattr(message, "date", None)
            color = getattr(action, "icon_color", None)
            if color is not None:
                icon_color = int(color)
            emoji = getattr(action, "icon_emoji_id", None)
            if emoji is not None:
                icon_emoji_id = int(emoji)
    return topic_id, date, icon_color, icon_emoji_id


class ChatAdminMixin:
    """`TelegramManager` için sohbet/grup yönetimi işlemleri."""

    # ------------------------------------------------------------------ iç yardımcılar
    async def _admin_call(self, fn: Any, *, operation: str) -> Any:
        """Telegram çağrısını flood/retry sarmalayıcısıyla çalıştırır ve RPC hatalarını eşler."""

        async def _invoke() -> Any:
            try:
                return await fn()
            except (errors.FloodWaitError, errors.FloodPremiumWaitError, errors.SlowModeWaitError):
                raise
            except errors.RPCError as exc:
                mapped = _map_rpc_error(exc, operation=operation)
                if mapped is not None:
                    raise mapped from exc
                raise

        return await self._run_telegram(_invoke, operation=operation)

    async def _resolve_admin_entity(self, account: str, chat: str) -> tuple[Any, Any]:
        """Sohbet hedefini (`id`, `@kullanıcıadı`) entity'ye çevirir; yoksa 404 `CHAT_NOT_FOUND`."""
        raw = str(chat).strip()
        if not raw:
            raise ApiError(
                "CHAT_NOT_FOUND",
                "Sohbet hedefi boş olamaz.",
                404,
                retryable=False,
                details={"chat": raw},
            )
        if raw.lower() in ("me", "self"):
            raise ApiError(
                "TARGET_INVALID",
                f"Bu işlem için sohbet/kanal hedefi gerekli; 'me' desteklenmiyor: {raw!r}.",
                400,
                retryable=False,
                details={"chat": raw},
            )
        client = await self.get_client(account)
        if _NUMERIC_RE.match(raw):
            peer: Any = int(raw)
        elif raw.startswith("@"):
            peer = raw[1:]
        else:
            peer = raw
        try:
            entity = await self._admin_call(lambda: client.get_entity(peer), operation="sohbet çözümleme")
        except ApiError:
            raise
        except (ValueError, TypeError) as exc:
            raise ApiError(
                "CHAT_NOT_FOUND",
                f"Sohbet bulunamadı: {raw!r} ({type(exc).__name__}).",
                404,
                retryable=False,
                details={"chat": raw},
            ) from exc
        if entity is None:
            raise ApiError(
                "CHAT_NOT_FOUND",
                f"Sohbet bulunamadı: {raw!r}.",
                404,
                retryable=False,
                details={"chat": raw},
            )
        return client, entity

    async def _resolve_admin_forum(self, account: str, chat: str) -> tuple[Any, Any]:
        """Sohbeti çözer ve forum grubu olduğunu doğrular; değilse 400 `NOT_A_FORUM`."""
        client, entity = await self._resolve_admin_entity(account, chat)
        if not is_forum_entity(entity):
            raise ApiError(
                "NOT_A_FORUM",
                f"Sohbet forum grubu değil: {chat!r}. Topic uçları yalnızca forum gruplarında kullanılabilir.",
                400,
                details={"chat": str(chat)},
            )
        return client, entity

    # ------------------------------------------------------------------ katılım / ayrılma
    async def join_chat(self, account: str, chat: str) -> dict[str, Any]:
        """Sohbete davet linki veya kullanıcıadı/ID ile katılır: `{joined, chat}`."""
        raw = str(chat).strip()
        hash_value = invite_hash(raw)
        if hash_value:
            client = await self.get_client(account)

            async def _import_invite() -> Any:
                try:
                    return await client(functions.messages.ImportChatInviteRequest(hash=hash_value))
                except errors.UserAlreadyParticipantError:
                    return None

            result = await self._admin_call(_import_invite, operation="davet linkiyle katılma")
            if result is None:
                return {"joined": True, "chat": None}
            return {"joined": True, "chat": _chat_from_join_result(result)}

        client, entity = await self._resolve_admin_entity(account, raw)
        if not isinstance(entity, types.Channel):
            raise _unsupported_entity(
                raw,
                entity,
                expected="kullanıcıadı/ID ile katılım yalnızca kanal/süper grup için desteklenir",
            )

        async def _join_channel() -> Any:
            try:
                return await client(functions.channels.JoinChannelRequest(channel=entity))
            except errors.UserAlreadyParticipantError:
                return None

        result = await self._admin_call(_join_channel, operation="sohbete katılma")
        profile = _chat_from_join_result(result) if result is not None else None
        return {"joined": True, "chat": profile or chat_profile(entity)}

    async def leave_chat(self, account: str, chat: str) -> dict[str, Any]:
        """Sohbetten/kanaldan ayrılır: `{left, chat}` (kanal/süper grup ve legacy grup)."""
        client, entity = await self._resolve_admin_entity(account, chat)
        if isinstance(entity, types.Chat):
            await self._admin_call(
                lambda: client(
                    functions.messages.DeleteChatUserRequest(
                        chat_id=int(entity.id),
                        user_id=types.InputUserSelf(),
                    )
                ),
                operation="sohbetten ayrılma",
            )
        elif isinstance(entity, types.Channel):
            await self._admin_call(
                lambda: client(functions.channels.LeaveChannelRequest(channel=entity)),
                operation="sohbetten ayrılma",
            )
        else:
            raise _unsupported_entity(
                chat,
                entity,
                expected="ayrılma yalnızca kanal, süper grup veya grup için desteklenir",
            )
        return {"left": True, "chat": chat_profile(entity)}

    # ------------------------------------------------------------------ katılımcılar
    async def get_participants(
        self,
        account: str,
        chat: str,
        *,
        limit: int = 50,
        search: str | None = None,
    ) -> dict[str, Any]:
        """Sohbet katılımcılarını arar/listeler: `{participants, count, total}`."""
        client, entity = await self._resolve_admin_entity(account, chat)
        page_limit = max(1, min(int(limit), MAX_PARTICIPANTS_LIMIT))
        query = (search or "").strip()
        if isinstance(entity, types.Chat):
            return await self._get_legacy_chat_participants(
                client, entity, limit=page_limit, query=query
            )
        if not isinstance(entity, types.Channel):
            raise _unsupported_entity(
                chat,
                entity,
                expected="katılımcı listesi yalnızca kanal, süper grup veya grup için desteklenir",
            )

        async def _fetch() -> Any:
            return await client(
                functions.channels.GetParticipantsRequest(
                    channel=entity,
                    filter=types.ChannelParticipantsSearch(q=query),
                    offset=0,
                    limit=page_limit,
                    hash=0,
                )
            )

        result = await self._admin_call(_fetch, operation="katılımcı listesi")
        raw_participants = getattr(result, "participants", None) or []
        users = getattr(result, "users", None) or []
        user_map: dict[int, Any] = {}
        for user in users:
            raw_id = getattr(user, "id", None)
            if raw_id is not None:
                user_map[int(raw_id)] = user

        items: list[dict[str, Any]] = []
        for participant in raw_participants:
            raw_uid = getattr(participant, "user_id", None)
            if raw_uid is None:
                continue
            uid = int(raw_uid)
            user = user_map.get(uid)
            if user is None:
                continue
            admin = isinstance(participant, (types.ChannelParticipantCreator, types.ChannelParticipantAdmin))
            items.append(
                {
                    "id": uid,
                    "username": getattr(user, "username", None),
                    "first_name": str(getattr(user, "first_name", None) or ""),
                    "last_name": getattr(user, "last_name", None),
                    "bot": bool(getattr(user, "bot", False)),
                    "admin": bool(admin),
                }
            )
        raw_total = getattr(result, "count", None)
        total = int(raw_total) if raw_total is not None else len(items)
        return {"participants": items, "count": len(items), "total": total}

    async def _get_legacy_chat_participants(
        self,
        client: Any,
        entity: Any,
        *,
        limit: int,
        query: str,
    ) -> dict[str, Any]:
        """Legacy `Chat` katılımcılarını `GetFullChatRequest` ile listeler/arar."""

        async def _fetch() -> Any:
            return await client(functions.messages.GetFullChatRequest(chat_id=int(entity.id)))

        result = await self._admin_call(_fetch, operation="katılımcı listesi")
        full_chat = getattr(result, "full_chat", None)
        participants_obj = getattr(full_chat, "participants", None)
        raw_participants = (
            list(getattr(participants_obj, "participants", None) or [])
            if isinstance(participants_obj, types.ChatParticipants)
            else []
        )
        users = getattr(result, "users", None) or []
        user_map: dict[int, Any] = {}
        for user in users:
            raw_id = getattr(user, "id", None)
            if raw_id is not None:
                user_map[int(raw_id)] = user

        needle = query.casefold()
        matched: list[dict[str, Any]] = []
        for participant in raw_participants:
            raw_uid = getattr(participant, "user_id", None)
            if raw_uid is None:
                continue
            uid = int(raw_uid)
            user = user_map.get(uid)
            if user is None:
                continue
            if needle:
                haystack = " ".join(
                    str(getattr(user, field, None) or "")
                    for field in ("first_name", "last_name", "username")
                ).casefold()
                if needle not in haystack:
                    continue
            admin = isinstance(participant, (types.ChatParticipantCreator, types.ChatParticipantAdmin))
            matched.append(
                {
                    "id": uid,
                    "username": getattr(user, "username", None),
                    "first_name": str(getattr(user, "first_name", None) or ""),
                    "last_name": getattr(user, "last_name", None),
                    "bot": bool(getattr(user, "bot", False)),
                    "admin": bool(admin),
                }
            )
        page = matched[:limit]
        return {"participants": page, "count": len(page), "total": len(matched)}

    # ------------------------------------------------------------------ davet linki
    async def create_chat_invite(
        self,
        account: str,
        chat: str,
        *,
        expire_seconds: int | None = None,
        usage_limit: int | None = None,
        request_needed: bool = False,
    ) -> dict[str, Any]:
        """Sohbet için davet linki üretir: `{invite_link, expire_date, usage_limit, request_needed}`."""
        client, entity = await self._resolve_admin_entity(account, chat)
        expire_date = (
            datetime.now(timezone.utc) + timedelta(seconds=int(expire_seconds))
            if expire_seconds is not None
            else None
        )

        async def _export() -> Any:
            return await client(
                functions.messages.ExportChatInviteRequest(
                    peer=entity,
                    request_needed=True if request_needed else None,
                    expire_date=expire_date,
                    usage_limit=int(usage_limit) if usage_limit is not None else None,
                )
            )

        result = await self._admin_call(_export, operation="davet linki oluşturma")
        link = getattr(result, "link", None)
        if not link:
            raise ApiError(
                "UPLOAD_FAILED",
                "Telegram davet linki döndürmedi.",
                502,
                retryable=True,
                details={"operation": "davet linki oluşturma"},
            )
        raw_limit = getattr(result, "usage_limit", None)
        return {
            "invite_link": str(link),
            "expire_date": iso_utc(getattr(result, "expire_date", None)),
            "usage_limit": int(raw_limit) if raw_limit is not None else None,
            "request_needed": bool(getattr(result, "request_needed", False)),
        }

    # ------------------------------------------------------------------ forum konuları
    async def _fetch_topic_admin(self, client: Any, entity: Any, topic_id: int, chat: str) -> dict[str, Any]:
        """Tek forum konusunu getirir; getByID boşsa limit=100 listesinde ID arar."""

        async def _fetch_by_id() -> Any:
            return await client(
                functions.messages.GetForumTopicsByIDRequest(peer=entity, topics=[topic_id])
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
            result = await self._admin_call(_fetch_by_id, operation="forum konusu")
        except ApiError as exc:
            if exc.code == "FLOOD_WAIT":
                raise
            direct_error = exc
        found = _pick_topic(result, topic_id)
        if found is None:
            listed: Any = None
            try:
                listed = await self._admin_call(_fetch_list, operation="forum konusu listesi")
            except ApiError as exc:
                if exc.code == "FLOOD_WAIT":
                    raise
                if direct_error is not None:
                    raise direct_error
                listed = None
            found = _pick_topic(listed, topic_id)
        if found is None:
            raise ApiError(
                "TOPIC_NOT_FOUND",
                f"Forum konusu bulunamadı: {topic_id}",
                404,
                retryable=False,
                details={"chat": str(chat), "topic_id": topic_id},
            )
        return _topic_admin_item(found)

    async def create_forum_topic(
        self,
        account: str,
        chat: str,
        *,
        title: str,
        icon_color: int | None = None,
        icon_emoji_id: int | None = None,
    ) -> dict[str, Any]:
        """Forum grubunda yeni konu açar; `TopicItem` + `icon_emoji_id` özetini döner."""
        clean_title = str(title).strip()
        if not clean_title:
            raise ApiError(
                "VALIDATION_ERROR",
                "Konu başlığı boş olamaz.",
                422,
                retryable=False,
                details={"field": "title"},
            )
        client, entity = await self._resolve_admin_forum(account, chat)

        async def _create() -> Any:
            return await client(
                functions.messages.CreateForumTopicRequest(
                    peer=entity,
                    title=clean_title,
                    icon_color=int(icon_color) if icon_color is not None else None,
                    icon_emoji_id=int(icon_emoji_id) if icon_emoji_id is not None else None,
                )
            )

        result = await self._admin_call(_create, operation="forum konusu oluşturma")
        topic_id, date, action_color, action_emoji = _extract_created_topic(result)
        if topic_id is None:
            raise ApiError(
                "UPLOAD_FAILED",
                "Telegram oluşturulan forum konusunun ID'sini döndürmedi.",
                502,
                retryable=True,
                details={"operation": "forum konusu oluşturma"},
            )
        return {
            "id": int(topic_id),
            "title": clean_title,
            "top_message": int(topic_id),
            "unread_count": 0,
            "closed": False,
            "pinned": False,
            "hidden": False,
            "date": iso_utc(date),
            "icon_color": action_color if action_color is not None else (int(icon_color) if icon_color is not None else 0),
            "icon_emoji_id": (
                action_emoji
                if action_emoji is not None
                else (int(icon_emoji_id) if icon_emoji_id is not None else None)
            ),
        }

    async def edit_forum_topic(
        self,
        account: str,
        chat: str,
        topic_id: int,
        *,
        title: str | None = None,
        closed: bool | None = None,
    ) -> dict[str, Any]:
        """Forum konusunun başlığını/kapalı durumunu günceller; güncel konu özetini döner."""
        tid = int(topic_id)
        if title is None and closed is None:
            raise ApiError(
                "VALIDATION_ERROR",
                "En az bir alan (`title` veya `closed`) zorunlu.",
                422,
                retryable=False,
            )
        clean_title: str | None = None
        if title is not None:
            clean_title = str(title).strip()
            if not clean_title:
                raise ApiError(
                    "VALIDATION_ERROR",
                    "Konu başlığı boş olamaz.",
                    422,
                    retryable=False,
                    details={"field": "title"},
                )
        client, entity = await self._resolve_admin_forum(account, chat)

        async def _edit() -> Any:
            return await client(
                functions.messages.EditForumTopicRequest(
                    peer=entity,
                    topic_id=tid,
                    title=clean_title,
                    closed=None if closed is None else bool(closed),
                )
            )

        await self._admin_call(_edit, operation="forum konusu güncelleme")
        return await self._fetch_topic_admin(client, entity, tid, str(chat))

    # ------------------------------------------------------------------ mesaj sabitleme
    async def pin_message(
        self,
        account: str,
        chat: str,
        message_id: int,
        *,
        unpin: bool = False,
    ) -> dict[str, Any]:
        """Mesajı sabitler/sabitten kaldırır: `{chat, message_id, pinned}`."""
        mid = int(message_id)
        if not (1 <= mid <= MAX_MESSAGE_ID):
            raise ApiError(
                "MESSAGE_NOT_FOUND",
                f"Mesaj bulunamadı: chat={chat!r} message_id={mid}",
                404,
                retryable=False,
                details={"chat": str(chat), "message_id": mid},
            )
        client, entity = await self._resolve_admin_entity(account, chat)

        async def _pin() -> Any:
            return await client(
                functions.messages.UpdatePinnedMessageRequest(
                    peer=entity,
                    id=mid,
                    silent=True,
                    unpin=bool(unpin),
                )
            )

        await self._admin_call(_pin, operation="mesaj sabitleme")
        return {
            "chat": chat_profile(entity),
            "message_id": mid,
            "pinned": not bool(unpin),
        }
