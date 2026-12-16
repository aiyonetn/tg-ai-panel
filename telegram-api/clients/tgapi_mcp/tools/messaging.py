"""Mesajlaşma araçları: tg_send_message ve tg_forward."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from clients.tgapi_client import TGAPIClient

from ..hints import (
    ToolValidationError,
    get_bool,
    get_int,
    get_number,
    opt_str,
    require_str,
)
from .common import wait_result


def tool_send_message(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    target = require_str(args, "target")
    text = require_str(args, "text")
    topic = get_int(args, "topic", minimum=1)
    account = opt_str(args, "account")
    parse_mode = opt_str(args, "parse_mode")
    if parse_mode is not None and parse_mode not in ("html", "md"):
        raise ToolValidationError("'parse_mode' html, md veya verilmez olmalı")
    silent = get_bool(args, "silent", default=False)
    idempotency_key = opt_str(args, "idempotency_key")
    reply_to = get_int(args, "reply_to_message_id", minimum=1)
    wait_seconds = get_number(args, "wait_seconds", default=0.0)

    body: Dict[str, Any] = {"target": target, "text": text}
    if account:
        body["account"] = account
    if topic is not None:
        body["topic"] = int(topic)
    if parse_mode is not None:
        body["parse_mode"] = parse_mode
    if silent:
        body["silent"] = True
    if idempotency_key is not None:
        body["idempotency_key"] = idempotency_key
    if reply_to is not None:
        body["reply_to_message_id"] = int(reply_to)

    job = client.create_message(body)
    if wait_seconds > 0 and isinstance(job, Mapping):
        return wait_result(client, job, wait_seconds)
    return job


def tool_forward(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    target = require_str(args, "target")
    message_link = opt_str(args, "message_link")
    chat = opt_str(args, "chat")
    message_id = get_int(args, "message_id", minimum=1)
    topic = get_int(args, "topic", minimum=1)
    hide_author = get_bool(args, "hide_author", default=False)
    drop_media_captions = get_bool(args, "drop_media_captions", default=False)
    account = opt_str(args, "account")
    idempotency_key = opt_str(args, "idempotency_key")
    wait_seconds = get_number(args, "wait_seconds", default=0.0)

    has_link = message_link is not None
    has_chat = chat is not None
    has_message_id = message_id is not None
    if has_link and (has_chat or has_message_id):
        raise ToolValidationError(
            "'message_link' ile 'chat'/'message_id' birlikte kullanılamaz; "
            "kaynağı tek biçimde verin"
        )
    if not has_link:
        if not has_chat and not has_message_id:
            raise ToolValidationError(
                "İletme kaynağı gerekli: 'message_link' veya 'chat' + 'message_id'"
            )
        if has_chat and not has_message_id:
            raise ToolValidationError(
                "'chat' verildiğinde 'message_id' de zorunludur"
            )
        if has_message_id and not has_chat:
            raise ToolValidationError(
                "'message_id' verildiğinde 'chat' de zorunludur"
            )
    if drop_media_captions and not hide_author:
        raise ToolValidationError(
            "'drop_media_captions=true' için 'hide_author=true' da verilmelidir"
        )

    body: Dict[str, Any] = {"target": target}
    if account:
        body["account"] = account
    if has_link:
        body["message_link"] = message_link
    else:
        body["chat"] = chat
        body["message_id"] = int(message_id)
    if topic is not None:
        body["topic"] = int(topic)
    if hide_author:
        body["hide_author"] = True
    if drop_media_captions:
        body["drop_media_captions"] = True
    if idempotency_key is not None:
        body["idempotency_key"] = idempotency_key

    job = client.create_forward(body)
    if wait_seconds > 0 and isinstance(job, Mapping):
        return wait_result(client, job, wait_seconds)
    return job
