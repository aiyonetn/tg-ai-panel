"""`done` upload job'ı sonuç nesnesi üreticisi."""
from __future__ import annotations

from typing import Any

from telethon import utils

from ...telegram.mapping import document_info, document_media_fields, reply_to_fields
from ...uploads.engine import UploadOutcome


def build_upload_result(
    *,
    msg: Any,
    local_size: int,
    topic: int | None,
    outcome: UploadOutcome,
    send_seconds: float,
    local_sha256: str | None = None,
    reply_to_message_id: int | None = None,
) -> dict[str, Any]:
    """`done` upload job'ı için doğrulamalı `result` nesnesini üretir.

    §11: `document` + `verification` medya meta verisi (`duration`/`width`/`height`),
    `file_sha256` + `verification.local_sha256`. §12: `reply_to`/`reply_to_message_id`,
    `verification.reply_to_ok`.
    """
    document = getattr(msg, "document", None)
    remote_size: int | None = int(getattr(document, "size", 0) or 0) if document is not None else None
    size_ok = bool(remote_size == local_size) if remote_size is not None else False
    reply_to = reply_to_fields(msg)
    media_fields = document_media_fields(document) if document is not None else {"duration": None, "width": None, "height": None}
    topic_ok: bool | None = None
    topic_warning: str | None = None
    if topic is not None:
        if reply_to is not None and (reply_to.get("reply_to_msg_id") is not None or reply_to.get("reply_to_top_id") is not None):
            topic_ok = bool(reply_to.get("reply_to_top_id") == topic or reply_to.get("reply_to_msg_id") == topic)
            if not topic_ok:
                topic_warning = f"topic {topic} reply_to alanlarıyla eşleşmiyor: {reply_to}"
        else:
            topic_ok = None
    reply_to_ok: bool | None = None
    if reply_to_message_id is not None:
        want = int(reply_to_message_id)
        reply_to_ok = bool(
            reply_to is not None
            and (reply_to.get("reply_to_msg_id") == want or reply_to.get("reply_to_top_id") == want)
        )
    verification: dict[str, Any] = {
        "size_ok": size_ok,
        "remote_size": remote_size,
        "topic_ok": topic_ok,
        "reply_to": reply_to,
        "duration": media_fields["duration"],
        "width": media_fields["width"],
        "height": media_fields["height"],
        "local_sha256": local_sha256,
        "reply_to_ok": reply_to_ok,
    }
    if topic_warning:
        verification["topic_warning"] = topic_warning
    chat_id = getattr(msg, "chat_id", None)
    if chat_id is None:
        peer_id = getattr(msg, "peer_id", None)
        if peer_id is not None:
            try:
                chat_id = utils.get_peer_id(peer_id)
            except Exception:  # noqa: BLE001
                chat_id = None
    upload_seconds = float(outcome.upload_seconds)
    avg_mb_s = local_size / 1048576.0 / max(upload_seconds, 1e-9)
    return {
        "message_id": int(getattr(msg, "id", 0) or 0),
        "chat_id": int(chat_id) if chat_id is not None else None,
        "topic": topic,
        "document": document_info(document),
        "file_sha256": local_sha256,
        "local_size": int(local_size),
        "reply_to": reply_to,
        "reply_to_message_id": int(reply_to_message_id) if reply_to_message_id is not None else None,
        "verification": verification,
        "upload_seconds": round(upload_seconds, 3),
        "send_seconds": round(float(send_seconds), 3),
        "total_seconds": round(upload_seconds + float(send_seconds), 3),
        "avg_mb_s": round(avg_mb_s, 2),
        "flood_waits": int(outcome.flood_waits),
        "retries": int(outcome.retries),
    }
