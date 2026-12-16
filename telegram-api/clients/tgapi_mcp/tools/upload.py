"""Yükleme araçları: tg_upload_file ve tg_precheck_upload."""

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
from .common import abs_path, wait_result


def tool_upload_file(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    raw_path = require_str(args, "file_path")
    target = opt_str(args, "target")
    topic = get_int(args, "topic", minimum=1)
    caption = opt_str(args, "caption", allow_empty=True)
    account = opt_str(args, "account")
    upload_as = opt_str(args, "as")
    if upload_as is not None and upload_as not in ("auto", "video", "document"):
        raise ToolValidationError("'as' değeri auto, video veya document olmalı")
    concurrency = get_int(args, "concurrency", minimum=1, maximum=32)
    part_size_kb = get_int(args, "part_size_kb")
    if part_size_kb is not None and part_size_kb not in (128, 256, 512):
        raise ToolValidationError("'part_size_kb' 128, 256 veya 512 olmalı")
    thumbnail = opt_str(args, "thumbnail")
    parse_mode = opt_str(args, "parse_mode")
    if parse_mode is not None and parse_mode not in ("html", "md"):
        raise ToolValidationError("'parse_mode' html, md veya verilmez olmalı")
    supports_streaming = (
        get_bool(args, "supports_streaming", default=True)
        if "supports_streaming" in args
        else None
    )
    dry_run = get_bool(args, "dry_run", default=False)
    idempotency_key = opt_str(args, "idempotency_key")
    precheck = get_bool(args, "precheck", default=False)
    reply_to = get_int(args, "reply_to_message_id", minimum=1)
    wait_seconds = get_number(args, "wait_seconds", default=0.0)

    if not dry_run and not target:
        raise ToolValidationError(
            "target zorunlu (dry_run=false iken). Test için target='me' kullanın "
            "veya hız ölçmek için dry_run=true verin."
        )
    if topic is not None and not target:
        raise ToolValidationError("topic verildiğinde target da zorunludur")
    if reply_to is not None and not target:
        raise ToolValidationError(
            "reply_to_message_id verildiğinde target da zorunludur"
        )

    body: Dict[str, Any] = {"file_path": abs_path(raw_path)}
    if account:
        body["account"] = account
    if target:
        body["target"] = target
    if topic is not None:
        body["topic"] = int(topic)
    if caption is not None:
        body["caption"] = caption
    if parse_mode is not None:
        body["parse_mode"] = parse_mode
    if upload_as is not None:
        body["as"] = upload_as
    if supports_streaming is not None:
        body["supports_streaming"] = supports_streaming
    if thumbnail is not None:
        body["thumbnail"] = thumbnail
    if concurrency is not None:
        body["concurrency"] = int(concurrency)
    if part_size_kb is not None:
        body["part_size_kb"] = int(part_size_kb)
    if dry_run:
        body["dry_run"] = True
    if idempotency_key is not None:
        body["idempotency_key"] = idempotency_key
    if precheck:
        body["precheck"] = True
    if reply_to is not None:
        body["reply_to_message_id"] = int(reply_to)

    job = client.create_upload(body)
    if wait_seconds > 0 and isinstance(job, Mapping):
        return wait_result(client, job, wait_seconds)
    return job


def tool_precheck_upload(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    raw_path = require_str(args, "file_path")
    target = require_str(args, "target")
    topic = get_int(args, "topic", minimum=1)
    caption = opt_str(args, "caption", allow_empty=True)
    hash_value = opt_str(args, "hash")
    if hash_value is not None:
        hash_value = hash_value.strip()
        if not hash_value:
            raise ToolValidationError("'hash' boş olamaz (64 karakter SHA-256 hex)")
    scan_limit = get_int(args, "scan_limit", minimum=1, maximum=200)
    account = opt_str(args, "account")

    body: Dict[str, Any] = {"target": target, "file_path": abs_path(raw_path)}
    if account:
        body["account"] = account
    if topic is not None:
        body["topic"] = int(topic)
    if caption is not None:
        body["caption"] = caption
    if hash_value is not None:
        body["hash"] = hash_value
    if scan_limit is not None:
        body["scan_limit"] = int(scan_limit)
    return client.precheck_upload(body)
