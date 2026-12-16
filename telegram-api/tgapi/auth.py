"""API anahtarı doğrulaması: `X-API-Key` veya `Authorization: Bearer`; sabit zamanlı karşılaştırma."""
from __future__ import annotations

import hmac
import re
import secrets
from typing import Any, Mapping

from fastapi import Request
from fastapi.security import APIKeyHeader, HTTPBearer

from .errors import ApiError

_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

# OpenAPI güvenlik şemaları (`components.securitySchemes`): X-API-Key veya Bearer.
# `auto_error=False`: doğrulamayı `require_api_key` yapar; bu nesneler şema/parametre
# dokümantasyonu ve "Authorize" düğmesi içindir.
api_key_scheme = APIKeyHeader(
    name="X-API-Key",
    scheme_name="ApiKeyAuth",
    description="`telegram-api/.env` içindeki `TGAPI_API_KEY` değeri.",
    auto_error=False,
)
bearer_scheme = HTTPBearer(
    scheme_name="BearerAuth",
    description="`Authorization: Bearer <TGAPI_API_KEY>` biçiminde alternatif.",
    auto_error=False,
)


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


def _header(headers: Any, name: str) -> str | None:
    """Case-insensitive başlık okur (Starlette Headers ve düz dict ile çalışır)."""
    if headers is None:
        return None
    try:
        value = headers.get(name)
        if value is not None:
            return str(value)
    except Exception:  # noqa: BLE001
        pass
    target = name.lower()
    try:
        items = headers.items()
    except Exception:  # noqa: BLE001
        return None
    for key, value in items:
        if str(key).lower() == target:
            return str(value)
    return None


def extract_api_keys(headers: Any) -> list[str]:
    """İstekten aday API anahtarlarını çıkarır (`X-API-Key` ve/veya Bearer)."""
    candidates: list[str] = []
    x_key = _header(headers, "X-API-Key")
    if x_key and x_key.strip():
        candidates.append(x_key.strip())
    auth = _header(headers, "Authorization")
    if auth:
        scheme, _, token = auth.strip().partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            candidates.append(token.strip())
    return candidates


def verify_api_key(config: Any, provided: str | None) -> bool:
    """`provided` anahtarı yapılandırılmış anahtarla sabit zamanlı karşılaştırır."""
    expected = config.api_key if hasattr(config, "api_key") else str(config)
    if not expected or not provided:
        return False
    return hmac.compare_digest(str(provided).encode("utf-8"), str(expected).encode("utf-8"))


def require_api_key(request: Request) -> None:
    """FastAPI dependency: geçerli `X-API-Key` veya Bearer yoksa 401 `UNAUTHORIZED`."""
    config = request.app.state.config
    candidates = extract_api_keys(request.headers)
    if not candidates:
        raise ApiError(
            "UNAUTHORIZED",
            "API anahtarı gerekli: 'X-API-Key' başlığı veya 'Authorization: Bearer <key>'.",
            401,
        )
    if not any(verify_api_key(config, candidate) for candidate in candidates):
        raise ApiError("UNAUTHORIZED", "Geçersiz API anahtarı.", 401)
