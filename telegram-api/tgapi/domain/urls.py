"""Webhook URL doğrulaması."""
from __future__ import annotations

from urllib.parse import urlsplit


def validate_webhook_url(raw: str) -> str:
    """Webhook URL'sini doğrular: `http`/`https`, host zorunlu, <=2048; geçersizse `ValueError` (→422)."""
    value = str(raw or "").strip()
    if not value or len(value) > 2048:
        raise ValueError("url 1..2048 karakter olmalı")
    if any(ch.isspace() or ord(ch) < 0x20 for ch in value):
        raise ValueError("url boşluk/kontrol karakteri içeremez")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("url http:// veya https:// ile başlamalı")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("url host içermeli")
    return value
