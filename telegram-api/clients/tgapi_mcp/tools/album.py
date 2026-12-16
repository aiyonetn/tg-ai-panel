"""Albüm aracı: tg_send_album."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from clients.tgapi_client import TGAPIClient

from ..hints import (
    MAX_ALBUM_ITEMS,
    ToolValidationError,
    get_bool,
    get_int,
    get_number,
    opt_str,
    require_str,
)
from .common import abs_path, wait_result


def tool_send_album(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    raw_items = args.get("items")
    if raw_items is None:
        raise ToolValidationError(
            "'items' zorunlu ve 1..10 öğelik bir dizi olmalı (her öğede "
            "'file_path' zorunlu)"
        )
    if not isinstance(raw_items, list):
        raise ToolValidationError("'items' bir dizi (array) olmalı")
    if not raw_items:
        raise ToolValidationError("'items' en az 1 öğe içermeli")
    if len(raw_items) > MAX_ALBUM_ITEMS:
        raise ToolValidationError(
            f"'items' en fazla {MAX_ALBUM_ITEMS} öğe içerebilir "
            f"(verilen: {len(raw_items)})"
        )
    items_body: List[Dict[str, Any]] = []
    for index, raw_item in enumerate(raw_items):
        if not isinstance(raw_item, Mapping):
            raise ToolValidationError(f"'items[{index}]' bir nesne (object) olmalı")
        raw_path = raw_item.get("file_path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ToolValidationError(
                f"'items[{index}].file_path' zorunlu ve boş olmayan bir metin olmalı"
            )
        entry: Dict[str, Any] = {"file_path": abs_path(raw_path)}
        caption = raw_item.get("caption")
        if caption is not None:
            if not isinstance(caption, str):
                raise ToolValidationError(
                    f"'items[{index}].caption' bir metin (string) olmalı"
                )
            entry["caption"] = caption
        parse_mode = raw_item.get("parse_mode")
        if parse_mode is not None:
            if not isinstance(parse_mode, str) or parse_mode not in ("html", "md"):
                raise ToolValidationError(
                    f"'items[{index}].parse_mode' html, md veya verilmez olmalı"
                )
            entry["parse_mode"] = parse_mode
        upload_as = raw_item.get("as")
        if upload_as is not None:
            if not isinstance(upload_as, str) or upload_as not in (
                "auto",
                "video",
                "document",
            ):
                raise ToolValidationError(
                    f"'items[{index}].as' auto, video veya document olmalı"
                )
            entry["as"] = upload_as
        if raw_item.get("supports_streaming") is not None:
            entry["supports_streaming"] = get_bool(
                raw_item, "supports_streaming", default=True
            )
        thumbnail = raw_item.get("thumbnail")
        if thumbnail is not None:
            if not isinstance(thumbnail, str) or not thumbnail.strip():
                raise ToolValidationError(
                    f"'items[{index}].thumbnail' boş olmayan bir metin olmalı "
                    "(auto/none/JPG yolu)"
                )
            entry["thumbnail"] = thumbnail
        items_body.append(entry)

    target = require_str(args, "target")
    if get_bool(args, "dry_run", default=False):
        raise ToolValidationError(
            "Albüm için dry_run desteklenmez (albüm her zaman mesaj gönderir). "
            "Hız ölçmek için tg_upload_file(dry_run=true) kullanın."
        )
    topic = get_int(args, "topic", minimum=1)
    reply_to = get_int(args, "reply_to_message_id", minimum=1)
    silent = get_bool(args, "silent", default=False)
    part_size_kb = get_int(args, "part_size_kb")
    if part_size_kb is not None and part_size_kb not in (128, 256, 512):
        raise ToolValidationError("'part_size_kb' 128, 256 veya 512 olmalı")
    concurrency = get_int(args, "concurrency", minimum=1, maximum=32)
    account = opt_str(args, "account")
    idempotency_key = opt_str(args, "idempotency_key")
    wait_seconds = get_number(args, "wait_seconds", default=0.0)

    body: Dict[str, Any] = {"target": target, "items": items_body}
    if account:
        body["account"] = account
    if topic is not None:
        body["topic"] = int(topic)
    if reply_to is not None:
        body["reply_to_message_id"] = int(reply_to)
    if silent:
        body["silent"] = True
    if part_size_kb is not None:
        body["part_size_kb"] = int(part_size_kb)
    if concurrency is not None:
        body["concurrency"] = int(concurrency)
    if idempotency_key is not None:
        body["idempotency_key"] = idempotency_key

    job = client.create_album(body)
    if wait_seconds > 0 and isinstance(job, Mapping):
        return wait_result(client, job, wait_seconds)
    return job
