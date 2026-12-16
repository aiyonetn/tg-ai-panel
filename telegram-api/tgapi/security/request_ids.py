"""İstek kimliği üretimi ve istemci başlığı doğrulaması."""
from __future__ import annotations

import re
import secrets

_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def generate_request_id() -> str:
    """`req_<8 hex>` biçiminde istek kimliği üretir."""
    return "req_" + secrets.token_hex(4)


def sanitize_request_id(raw: str | None) -> str | None:
    """İstemciden gelen `X-Request-ID` güvenliyse döner; değilse `None`."""
    if not raw:
        return None
    value = raw.strip()
    if _SAFE_REQUEST_ID.match(value):
        return value
    return None
