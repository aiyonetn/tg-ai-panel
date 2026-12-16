"""Webhook HMAC-SHA256 imzalama."""
from __future__ import annotations

import hashlib
import hmac


def sign_payload(secret: str, raw_body: bytes) -> str:
    """`sha256=<hex>` biçiminde HMAC-SHA256 imzası."""
    digest = hmac.new(str(secret).encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return "sha256=" + digest
