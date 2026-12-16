"""`done` send_message job'ı sonuç nesnesi üreticisi."""
from __future__ import annotations

from typing import Any

from ...domain.time import iso_utc
from ...telegram.mapping import reply_to_fields


def build_message_result(*, msg: Any, topic: int | None, reply_to_message_id: int | None = None) -> dict[str, Any]:
    """`done` send_message job'ı için `result` nesnesini üretir (§12 reply echo dahil)."""
    chat_id = getattr(msg, "chat_id", None)
    return {
        "message_id": int(getattr(msg, "id", 0) or 0),
        "chat_id": int(chat_id) if chat_id is not None else None,
        "topic": topic,
        "date": iso_utc(getattr(msg, "date", None)),
        "reply_to": reply_to_fields(msg),
        "reply_to_message_id": int(reply_to_message_id) if reply_to_message_id is not None else None,
    }
