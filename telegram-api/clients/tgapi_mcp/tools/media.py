"""Medya araçları: tg_download."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from clients.tgapi_client import TGAPIClient

from ..hints import (
    ToolValidationError,
    get_int,
    get_number,
    opt_str,
    require_str,
)
from .common import abs_path, wait_result


def tool_download(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    raw_dest = require_str(args, "dest_dir")
    message_link = opt_str(args, "message_link")
    chat = opt_str(args, "chat")
    message_id = get_int(args, "message_id", minimum=1)
    filename = opt_str(args, "filename")
    account = opt_str(args, "account")
    idempotency_key = opt_str(args, "idempotency_key")
    wait_seconds = get_number(args, "wait_seconds", default=0.0)

    has_link = message_link is not None
    has_pair = chat is not None or message_id is not None
    if has_link and has_pair:
        raise ToolValidationError(
            "'message_link' ile 'chat'/'message_id' birlikte kullanılamaz; "
            "kaynağı tek biçimde verin"
        )
    if not has_link:
        if chat is None or message_id is None:
            raise ToolValidationError(
                "İndirme kaynağı gerekli: 'message_link' veya 'chat' + 'message_id'"
            )

    body: Dict[str, Any] = {"dest_dir": abs_path(raw_dest)}
    if account:
        body["account"] = account
    if has_link:
        body["message_link"] = message_link
    else:
        body["chat"] = chat
        body["message_id"] = int(message_id)
    if filename is not None:
        body["filename"] = filename
    if idempotency_key is not None:
        body["idempotency_key"] = idempotency_key

    job = client.create_download(body)
    if wait_seconds > 0 and isinstance(job, Mapping):
        return wait_result(client, job, wait_seconds)
    return job
