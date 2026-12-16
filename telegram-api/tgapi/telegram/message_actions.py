"""Mesaj düzenleme, silme ve reaction Telegram işlemleri (senkron uçlar)."""
from __future__ import annotations

from typing import Any

from telethon import errors, functions, types

from ..domain.errors import ApiError
from .mapping import chat_profile

MAX_MESSAGE_ID = 2_147_483_647


def _ensure_valid_message_id(message_id: Any, chat: str) -> int:
    """32-bit işaretli mesaj ID aralığını RPC'siz doğrular; dışı 404 `MESSAGE_NOT_FOUND`."""
    value = int(message_id)
    if not (1 <= value <= MAX_MESSAGE_ID):
        raise ApiError(
            "MESSAGE_NOT_FOUND",
            f"Mesaj bulunamadı: chat={chat!r} message_id={value}",
            404,
            retryable=False,
            details={"chat": str(chat), "message_id": value},
        )
    return value


def _map_action_rpc_error(
    exc: Exception,
    *,
    operation: str,
    chat: str,
    message_id: int,
) -> ApiError | None:
    """Bilinen Telegram RPC hatalarını domain hata kodlarına çevirir; bilinmeyen `None`."""
    details = {"operation": operation, "chat": str(chat), "message_id": message_id}
    if isinstance(exc, errors.MessageIdInvalidError):
        return ApiError(
            "MESSAGE_ID_INVALID",
            f"Mesaj ID'si geçersiz ({operation}): {message_id}",
            400,
            retryable=False,
            details=details,
        )
    if isinstance(
        exc,
        (
            errors.ChatWriteForbiddenError,
            errors.ChatAdminRequiredError,
            errors.MessageDeleteForbiddenError,
            errors.UserBannedInChannelError,
        ),
    ):
        return ApiError(
            "CHAT_WRITE_FORBIDDEN",
            f"Sohbette işlem yapma izni yok ({operation}): {type(exc).__name__}",
            403,
            retryable=False,
            details=details,
        )
    if isinstance(exc, errors.MessageAuthorRequiredError):
        return ApiError(
            "FORBIDDEN",
            f"Yalnızca kendi mesajınız üzerinde işlem yapabilirsiniz ({operation}).",
            403,
            retryable=False,
            details=details,
        )
    if isinstance(exc, errors.ReactionInvalidError):
        return ApiError(
            "VALIDATION_ERROR",
            "Telegram bu reaction emoji'sini kabul etmedi.",
            422,
            retryable=False,
            details={"field": "emoji", **details},
        )
    if isinstance(exc, errors.MessageEmptyError):
        return ApiError(
            "VALIDATION_ERROR",
            "Mesaj metni boş olamaz.",
            422,
            retryable=False,
            details={"field": "text", **details},
        )
    return None


class MessageActionsMixin:
    """`TelegramManager` için mesaj düzenleme, silme ve reaction işlemleri."""

    async def edit_message(
        self,
        account: str,
        chat: str,
        message_id: int,
        *,
        text: str,
        parse_mode: str | None = None,
    ) -> dict[str, Any]:
        """Mesaj metnini düzenler; `{chat, message_id}` döner.

        Aynı metinle düzenleme (`MessageNotModifiedError`) idempotent başarı sayılır.
        """
        msg_id = _ensure_valid_message_id(message_id, chat)
        client = await self.get_client(account)
        entity = await self.resolve_entity(account, chat)

        async def _do() -> bool:
            try:
                result = await client.edit_message(entity, msg_id, text, parse_mode=parse_mode)
            except (errors.FloodWaitError, errors.FloodPremiumWaitError, errors.SlowModeWaitError):
                raise
            except errors.MessageNotModifiedError:
                return True
            except ValueError as exc:
                # Telethon `_parse_message_text` (ör. geçersiz HTML/Markdown) RPC öncesi
                # `ValueError` fırlatır; kullanıcı girdisi hatası olarak 422'ye çevir.
                raise ApiError(
                    "VALIDATION_ERROR",
                    f"Mesaj metni/parse_mode geçersiz: {exc}",
                    422,
                    retryable=False,
                    details={"field": "text", "operation": "mesaj düzenleme"},
                ) from exc
            except errors.RPCError as exc:
                mapped = _map_action_rpc_error(
                    exc, operation="mesaj düzenleme", chat=chat, message_id=msg_id
                )
                if mapped is None:
                    raise
                raise mapped from exc
            if result is None:
                raise ApiError(
                    "MESSAGE_NOT_FOUND",
                    f"Mesaj bulunamadı: chat={chat!r} message_id={msg_id}",
                    404,
                    retryable=False,
                    details={"chat": str(chat), "message_id": msg_id},
                )
            return True

        await self._run_telegram(_do, operation="mesaj düzenleme", error_code="MESSAGE_ACTION_FAILED")
        return {"chat": chat_profile(entity), "message_id": msg_id}

    async def delete_message(
        self,
        account: str,
        chat: str,
        message_id: int,
        *,
        revoke: bool = True,
    ) -> dict[str, Any]:
        """Mesajı siler (HTTP DELETE değil; `POST /v1/messages/delete`); `{chat, message_id, revoke}` döner."""
        msg_id = _ensure_valid_message_id(message_id, chat)
        client = await self.get_client(account)
        entity = await self.resolve_entity(account, chat)
        do_revoke = bool(revoke)

        async def _do() -> bool:
            try:
                await client.delete_messages(entity, [msg_id], revoke=do_revoke)
            except (errors.FloodWaitError, errors.FloodPremiumWaitError, errors.SlowModeWaitError):
                raise
            except errors.RPCError as exc:
                mapped = _map_action_rpc_error(
                    exc, operation="mesaj silme", chat=chat, message_id=msg_id
                )
                if mapped is None:
                    raise
                raise mapped from exc
            return True

        await self._run_telegram(_do, operation="mesaj silme", error_code="MESSAGE_ACTION_FAILED")
        return {"chat": chat_profile(entity), "message_id": msg_id, "revoke": do_revoke}

    async def react_message(
        self,
        account: str,
        chat: str,
        message_id: int,
        *,
        emoji: str | None = None,
        big: bool = False,
    ) -> dict[str, Any]:
        """Mesaja reaction ekler; `emoji` boş/`None` ise reaction'ı temizler.

        `{chat, message_id, reacted, emoji}` döner.
        """
        msg_id = _ensure_valid_message_id(message_id, chat)
        normalized = str(emoji).strip() if emoji is not None else ""
        emoji_value = normalized or None
        reaction = [types.ReactionEmoji(emoticon=emoji_value)] if emoji_value else []
        client = await self.get_client(account)
        entity = await self.resolve_entity(account, chat)

        async def _do() -> Any:
            try:
                peer = await client.get_input_entity(entity)
                return await client(
                    functions.messages.SendReactionRequest(
                        peer=peer,
                        msg_id=msg_id,
                        big=bool(big),
                        reaction=reaction,
                    )
                )
            except (errors.FloodWaitError, errors.FloodPremiumWaitError, errors.SlowModeWaitError):
                raise
            except errors.RPCError as exc:
                mapped = _map_action_rpc_error(
                    exc, operation="mesaj reaction", chat=chat, message_id=msg_id
                )
                if mapped is None:
                    raise
                raise mapped from exc

        await self._run_telegram(_do, operation="mesaj reaction", error_code="MESSAGE_ACTION_FAILED")
        return {
            "chat": chat_profile(entity),
            "message_id": msg_id,
            "reacted": emoji_value is not None,
            "emoji": emoji_value,
        }
