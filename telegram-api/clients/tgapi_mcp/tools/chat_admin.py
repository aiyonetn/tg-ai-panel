"""Sohbet/grup yönetimi araçları: katıl/ayrıl, katılımcılar, davet, konu, sabitle."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from clients.tgapi_client import TGAPIClient

from ..hints import (
    ToolValidationError,
    get_bool,
    get_int,
    opt_str,
    require_str,
)


def tool_join_chat(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    chat = require_str(args, "chat")
    return client.join_chat({"account": account, "chat": chat})


def tool_leave_chat(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = require_str(args, "account")
    chat = require_str(args, "chat")
    return client.leave_chat({"account": account, "chat": chat})


def tool_list_participants(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    account = opt_str(args, "account")
    limit = get_int(args, "limit", minimum=1, maximum=200)
    search = opt_str(args, "search", allow_empty=True)
    return client.chat_participants(
        chat, account=account, limit=limit, search=search
    )


def tool_create_invite(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    account = require_str(args, "account")
    expire_seconds = get_int(
        args, "expire_seconds", minimum=1, maximum=31536000
    )
    usage_limit = get_int(args, "usage_limit", minimum=1, maximum=1000000)
    request_needed = get_bool(args, "request_needed", default=False)

    body: Dict[str, Any] = {"account": account}
    if expire_seconds is not None:
        body["expire_seconds"] = int(expire_seconds)
    if usage_limit is not None:
        body["usage_limit"] = int(usage_limit)
    if request_needed:
        body["request_needed"] = True
    return client.create_chat_invite(chat, body)


def tool_create_topic(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    account = require_str(args, "account")
    title = require_str(args, "title")
    if len(title) > 128:
        raise ToolValidationError("'title' en fazla 128 karakter olabilir")
    icon_color = get_int(args, "icon_color", minimum=0, maximum=16777215)
    icon_emoji_id = get_int(args, "icon_emoji_id", minimum=1)

    body: Dict[str, Any] = {"account": account, "title": title}
    if icon_color is not None:
        body["icon_color"] = int(icon_color)
    if icon_emoji_id is not None:
        body["icon_emoji_id"] = int(icon_emoji_id)
    return client.create_topic(chat, body)


def tool_update_topic(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    topic_id = get_int(args, "topic_id", required=True, minimum=1)
    account = require_str(args, "account")
    title = opt_str(args, "title")
    if title is not None and len(title) > 128:
        raise ToolValidationError("'title' en fazla 128 karakter olabilir")
    closed: Optional[bool] = None
    if "closed" in args and args.get("closed") is not None:
        closed = get_bool(args, "closed", default=False)
    if title is None and closed is None:
        raise ToolValidationError(
            "Güncelleme için en az bir alan ('title' veya 'closed') zorunlu"
        )

    body: Dict[str, Any] = {"account": account}
    if title is not None:
        body["title"] = title
    if closed is not None:
        body["closed"] = closed
    return client.update_topic(chat, int(topic_id), body)


def tool_pin_message(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = require_str(args, "chat")
    account = require_str(args, "account")
    message_id = get_int(args, "message_id", required=True, minimum=1)
    unpin = get_bool(args, "unpin", default=False)

    body: Dict[str, Any] = {
        "account": account,
        "message_id": int(message_id),
    }
    if unpin:
        body["unpin"] = True
    return client.pin_message(chat, body)
