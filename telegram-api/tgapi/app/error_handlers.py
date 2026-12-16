"""FastAPI hata handler'ları: `ApiError`, doğrulama ve HTTP hatalarını zarfa çevirir."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..domain.envelopes import error_envelope
from ..domain.errors import ApiError


def request_id_of(request: Request) -> str:
    """Middleware'in atadığı request_id'yi döner (yoksa yedek üretir)."""
    rid = getattr(request.state, "request_id", None)
    if rid:
        return str(rid)
    return "req_unknown"


def _json(status_code: int, payload: dict[str, Any], headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=jsonable_encoder(payload), headers=headers)


def _validated_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for err in exc.errors():
        loc = [str(part) for part in err.get("loc", [])]
        details.append(
            {
                "loc": loc,
                "msg": str(err.get("msg", "geçersiz değer")),
                "type": str(err.get("type", "value_error")),
            }
        )
    return details


# Model doğrulama hatalarından `details.field` çıkarımı (§18).
_CUSTOM_ERROR_FIELDS = {
    "drop_media_captions_requires_hide_author": "drop_media_captions",
}


def _validation_field(errors: list[dict[str, Any]]) -> str | None:
    """Bilinen model düzeyi doğrulama hataları için ilgili alan adını döner."""
    for err in errors:
        field = _CUSTOM_ERROR_FIELDS.get(str(err.get("type", "")))
        if field:
            return field
    return None


def register_exception_handlers(app: FastAPI, logger: logging.Logger | None = None) -> None:
    """FastAPI varsayılan `detail` gövdesi yerine zarf dönen handler'ları kaydeder."""
    log = logger or logging.getLogger("tgapi")

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        rid = request_id_of(request)
        body = error_envelope(
            exc.code, exc.message, rid, retryable=exc.retryable, details=exc.details
        )
        return _json(exc.status_code, body)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        rid = request_id_of(request)
        errors = _validated_details(exc)
        first = errors[0] if errors else {"loc": [], "msg": "geçersiz istek"}
        message = f"İstek doğrulaması başarısız: {'.'.join(first['loc'])}: {first['msg']}" if first["loc"] else "İstek doğrulaması başarısız"
        details: dict[str, Any] = {"errors": errors}
        field = _validation_field(errors)
        if field is not None:
            details["field"] = field
        body = error_envelope(
            "VALIDATION_ERROR", message, rid, details=details
        )
        return _json(422, body)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        rid = request_id_of(request)
        status = exc.status_code
        if status == 404:
            code, message = "NOT_FOUND", "İstenen kaynak bulunamadı."
        elif status == 405:
            code, message = "METHOD_NOT_ALLOWED", "Bu yol için metot desteklenmiyor."
        elif status == 401:
            code, message = "UNAUTHORIZED", "Kimlik doğrulama gerekli."
        elif status == 403:
            code, message = "FORBIDDEN", "Bu işlem için yetkiniz yok."
        else:
            code, message = "INTERNAL", "Beklenmedik bir hata oluştu."
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail else None
        if status == 404 and detail and detail.lower() not in ("not found", "not found."):
            message = detail
        headers = dict(exc.headers) if exc.headers else None
        return _json(status, error_envelope(code, message, rid), headers=headers)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        rid = request_id_of(request)
        log.error("Beklenmedik hata [request_id=%s]: %s: %s", rid, type(exc).__name__, exc, exc_info=True)
        return _json(500, error_envelope("INTERNAL", "Beklenmedik sunucu hatası.", rid))
