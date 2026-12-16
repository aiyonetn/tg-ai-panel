"""Toplu iletme aracı: tg_bulk_forward."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from clients.tgapi_client import TGAPIClient

from ..hints import (
    MAX_BULK_FORWARD_ITEMS,
    ToolValidationError,
    get_bool,
    get_int,
    opt_str,
    require_str,
)


def tool_bulk_forward(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    target = require_str(args, "target")
    account = opt_str(args, "account")
    topic = get_int(args, "topic", minimum=1)
    hide_author = get_bool(args, "hide_author", default=False)
    drop_media_captions = get_bool(args, "drop_media_captions", default=False)

    raw_messages = args.get("messages")
    if raw_messages is None:
        raise ToolValidationError(
            "'messages' zorunlu ve 1..50 öğelik bir dizi olmalı"
        )
    if not isinstance(raw_messages, list):
        raise ToolValidationError("'messages' bir dizi (array) olmalı")
    if not raw_messages:
        raise ToolValidationError("'messages' en az 1 öğe içermeli")
    if len(raw_messages) > MAX_BULK_FORWARD_ITEMS:
        raise ToolValidationError(
            f"'messages' en fazla {MAX_BULK_FORWARD_ITEMS} öğe içerebilir "
            f"(verilen: {len(raw_messages)})"
        )

    messages_body: List[Dict[str, Any]] = []
    for index, raw_item in enumerate(raw_messages):
        prefix = f"messages[{index}]"
        if not isinstance(raw_item, Mapping):
            raise ToolValidationError(f"'{prefix}' bir nesne (object) olmalı")
        message_link = opt_str(raw_item, "message_link")
        chat = opt_str(raw_item, "chat")
        message_id = get_int(raw_item, "message_id", minimum=1)

        has_link = message_link is not None
        has_chat = chat is not None
        has_message_id = message_id is not None
        if has_link and (has_chat or has_message_id):
            raise ToolValidationError(
                f"'{prefix}': 'message_link' ile 'chat'/'message_id' birlikte "
                "kullanılamaz"
            )
        if not has_link:
            if not has_chat and not has_message_id:
                raise ToolValidationError(
                    f"'{prefix}': kaynak gerekli: 'message_link' veya "
                    "'chat' + 'message_id'"
                )
            if not has_chat:
                raise ToolValidationError(
                    f"'{prefix}': 'message_id' verildiğinde 'chat' de zorunludur"
                )
            if not has_message_id:
                raise ToolValidationError(
                    f"'{prefix}': 'chat' verildiğinde 'message_id' de zorunludur"
                )

        idempotency_key = opt_str(raw_item, "idempotency_key")
        item_hide: Any = None
        if "hide_author" in raw_item and raw_item.get("hide_author") is not None:
            item_hide = get_bool(raw_item, "hide_author", default=False)
        item_drop: Any = None
        if (
            "drop_media_captions" in raw_item
            and raw_item.get("drop_media_captions") is not None
        ):
            item_drop = get_bool(raw_item, "drop_media_captions", default=False)
        item_topic = get_int(raw_item, "topic", minimum=1)

        effective_hide = hide_author if item_hide is None else bool(item_hide)
        effective_drop = (
            drop_media_captions if item_drop is None else bool(item_drop)
        )
        if effective_drop and not effective_hide:
            raise ToolValidationError(
                f"'{prefix}': etkin 'drop_media_captions=true' için etkin "
                "'hide_author=true' gerekli"
            )

        entry: Dict[str, Any] = {}
        if has_link:
            entry["message_link"] = message_link
        else:
            entry["chat"] = chat
            entry["message_id"] = int(message_id)
        if idempotency_key is not None:
            entry["idempotency_key"] = idempotency_key
        if item_hide is not None:
            entry["hide_author"] = bool(item_hide)
        if item_drop is not None:
            entry["drop_media_captions"] = bool(item_drop)
        if item_topic is not None:
            entry["topic"] = int(item_topic)
        messages_body.append(entry)

    body: Dict[str, Any] = {"target": target, "messages": messages_body}
    if account:
        body["account"] = account
    if topic is not None:
        body["topic"] = int(topic)
    if hide_author:
        body["hide_author"] = True
    if drop_media_captions:
        body["drop_media_captions"] = True
    return client.bulk_forward(body)
