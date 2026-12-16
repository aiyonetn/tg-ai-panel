"""Hedef/metin normalizasyonu."""
from __future__ import annotations

import re

from .errors import ApiError

_TARGET_NUMERIC = re.compile(r"^-?\d+$")
_TARGET_USERNAME = re.compile(r"^@?[A-Za-z][A-Za-z0-9_]{2,31}$")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_text(value: str | None) -> str:
    """Caption/metin karşılaştırması için trim + çoklu boşluk/satır sonu normalizasyonu."""
    return _WHITESPACE_RE.sub(" ", str(value or "")).strip()


def normalize_target(raw: str) -> str:
    """Hedefi normalize eder: `me`, sayısal ID veya `@kullanıcıadı`; geçersizse `TARGET_INVALID`."""
    value = str(raw).strip()
    if value.lower() in ("me", "self"):
        return "me"
    if _TARGET_NUMERIC.match(value):
        return str(int(value))
    if _TARGET_USERNAME.match(value):
        return value if value.startswith("@") else "@" + value
    raise ApiError(
        "TARGET_INVALID",
        f"target biçimi geçersiz: {raw!r}. Sayısal ID (ör. -100...), @kullanıcıadı veya 'me' kullanın.",
        400,
        details={"field": "target"},
    )
