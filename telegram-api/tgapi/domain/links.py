"""Telegram mesaj linki ayrıştırma."""
from __future__ import annotations

import re
from typing import Any

from .errors import ApiError

_LINK_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?t\.me/"
    r"(?:c/(?P<internal>\d+)/(?:(?P<topic1>\d+)/)?(?P<msg1>\d+)"
    r"|(?P<username>[A-Za-z][A-Za-z0-9_]{3,31})/(?:(?P<topic2>\d+)/)?(?P<msg2>\d+))/?$"
)


def parse_message_link(raw: str) -> dict[str, Any]:
    """`message_link` biçimlerini çözer; geçersizse 400 `LINK_INVALID`.

    Desteklenenler:
    - `https://t.me/c/<internal_id>/<msg_id>` → `chat=-100<internal_id>`
    - `https://t.me/c/<internal_id>/<topic_id>/<msg_id>` → aynı chat, `msg_id` son sayı
    - `https://t.me/<username>/<msg_id>` → `@username`
    - `https://t.me/<username>/<topic_id>/<msg_id>` → `msg_id` son sayı
    - `http://` ve şemasız `t.me/` kabul; `www.` kabul.
    """
    value = str(raw or "").strip()
    match = _LINK_RE.match(value)
    if match is None:
        raise ApiError(
            "LINK_INVALID",
            f"message_link biçimi geçersiz: {raw!r}. Örnek: https://t.me/c/<internal_id>/<msg_id> veya https://t.me/<username>/<msg_id>.",
            400,
            details={"message_link": raw},
        )
    if match.group("internal") is not None:
        internal = int(match.group("internal"))
        msg_id = int(match.group("msg1"))
        topic_raw = match.group("topic1")
        topic = int(topic_raw) if topic_raw is not None else None
        if internal <= 0:
            raise ApiError("LINK_INVALID", f"message_link içindeki internal_id geçersiz: {raw!r}.", 400, details={"message_link": raw})
        chat = f"-100{internal}"
    else:
        username = match.group("username")
        msg_id = int(match.group("msg2"))
        topic_raw = match.group("topic2")
        topic = int(topic_raw) if topic_raw is not None else None
        chat = "@" + username
    if msg_id <= 0 or (topic is not None and topic <= 0):
        raise ApiError("LINK_INVALID", f"message_link içindeki mesaj/konu ID'si geçersiz: {raw!r}.", 400, details={"message_link": raw})
    return {"chat": chat, "message_id": msg_id, "topic": topic}
