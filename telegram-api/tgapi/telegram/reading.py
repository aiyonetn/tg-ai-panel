"""Sohbet, forum konusu, mesaj ve arama okuma işlemleri."""
from __future__ import annotations

import logging
from typing import Any

from telethon import TelegramClient, functions, types, utils

from ..domain.errors import ApiError
from ..domain.time import iso_utc
from .mapping import (
    chat_brief,
    chat_profile,
    chat_type,
    is_forum_entity,
    message_item,
    topic_item,
)

logger = logging.getLogger("tgapi.manager")

MAX_DIALOG_LIMIT = 100


def _pick_topic(result: Any, topic_id: int) -> Any | None:
    """`messages.ForumTopics` sonucundan verilen ID'li `ForumTopic`'i seçer; yoksa `None`."""
    for topic in getattr(result, "topics", None) or []:
        if isinstance(topic, types.ForumTopicDeleted):
            continue
        if int(getattr(topic, "id", 0) or 0) == int(topic_id):
            return topic
    return None


class ReadingMixin:
    """`TelegramManager` için salt okunur okuma işlemleri."""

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
