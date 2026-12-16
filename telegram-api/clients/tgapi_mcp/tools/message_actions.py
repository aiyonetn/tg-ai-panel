"""Mesaj eylem araçları: tg_edit_message, tg_delete_message, tg_react_message."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from clients.tgapi_client import TGAPIClient

from ..hints import (
    ToolValidationError,
    get_bool,
    get_int,
    opt_str,
    require_str,
)


def tool_edit_message(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = opt_str(args, "account")
    target = require_str(args, "target")
    message_id = get_int(args, "message_id", required=True, minimum=1)
    text = require_str(args, "text")
    if len(text) > 4096:
        raise ToolValidationError("'text' en fazla 4096 karakter olabilir")
    parse_mode = opt_str(args, "parse_mode")
    if parse_mode is not None and parse_mode not in ("html", "md"):
        raise ToolValidationError("'parse_mode' html, md veya verilmez olmalı")

    body: Dict[str, Any] = {
        "target": target,
        "message_id": int(message_id),
        "text": text,
    }
    if account:
        body["account"] = account
    if parse_mode is not None:
        body["parse_mode"] = parse_mode
    return client.edit_message(body)


def tool_delete_message(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = opt_str(args, "account")
    target = require_str(args, "target")
    message_id = get_int(args, "message_id", required=True, minimum=1)
    revoke = get_bool(args, "revoke", default=True)

    body: Dict[str, Any] = {
        "target": target,
        "message_id": int(message_id),
        "revoke": revoke,
    }
    if account:
        body["account"] = account
    return client.delete_message(body)


def tool_react_message(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = opt_str(args, "account")
    target = require_str(args, "target")
    message_id = get_int(args, "message_id", required=True, minimum=1)
    emoji_present = "emoji" in args and args.get("emoji") is not None
    emoji = opt_str(args, "emoji", allow_empty=True) if emoji_present else None
    big = get_bool(args, "big", default=False)

    body: Dict[str, Any] = {
        "target": target,
        "message_id": int(message_id),
    }
    if account:
        body["account"] = account
    if emoji_present:
        body["emoji"] = emoji
    if big:
        body["big"] = True
    return client.react_message(body)
