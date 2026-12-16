"""Başarı/hata zarf (envelope) gövde yardımcıları (FastAPI'siz)."""
from __future__ import annotations

from typing import Any

from .errors import ERROR_SPECS


def error_envelope(
    code: str,
    message: str,
    request_id: str,
    *,
    retryable: bool | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Hata zarfı gövdesini üretir."""
    _, default_retryable = ERROR_SPECS.get(code, (500, False))
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "retryable": default_retryable if retryable is None else retryable,
    }
    if details:
        error["details"] = details
    return {"ok": False, "error": error, "request_id": request_id}


def ok_envelope(data: Any, request_id: str) -> dict[str, Any]:
    """Başarı zarfı gövdesini üretir."""
    return {"ok": True, "data": data, "request_id": request_id}
