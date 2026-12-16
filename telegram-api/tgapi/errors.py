"""Hata kodları, `ApiError` ve zarf (envelope) yardımcıları / FastAPI handler'ları."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

# code -> (HTTP durumu, varsayılan retryable)
ERROR_SPECS: dict[str, tuple[int, bool]] = {
    "UNAUTHORIZED": (401, False),
    "FORBIDDEN": (403, False),
    "NOT_FOUND": (404, False),
    "METHOD_NOT_ALLOWED": (405, False),
    "VALIDATION_ERROR": (422, False),
    "PATH_NOT_ALLOWED": (403, False),
    "FILE_NOT_FOUND": (400, False),
    "ACCOUNT_UNKNOWN": (404, False),
    "ACCOUNT_NOT_AUTHORIZED": (409, False),
    "FILE_TOO_LARGE": (400, False),
    "IDEMPOTENCY_CONFLICT": (409, False),
    "JOB_NOT_CANCELABLE": (409, False),
    "JOB_NOT_RETRYABLE": (409, False),
    "TARGET_INVALID": (400, False),
    "NOT_A_FORUM": (400, False),
    "TOPIC_NOT_FOUND": (404, False),
    "MESSAGE_NOT_FOUND": (404, False),
    "DUPLICATE_UPLOAD": (409, False),
    "NO_MEDIA": (400, False),
    "LINK_INVALID": (400, False),
    "DEST_INVALID": (400, False),
    "DOWNLOAD_FAILED": (502, True),
    "VIDEO_METADATA_FAILED": (400, False),
    "FLOOD_WAIT": (429, True),
    "UPLOAD_FAILED": (502, True),
    "INTERNAL": (500, True),
    "SERVER_RESTARTED": (503, True),
}

TERMINAL_STATUSES = ("done", "failed", "canceled")
ACTIVE_STATUSES = ("running", "uploading", "sending", "downloading")
ALL_STATUSES = ("queued", "running", "uploading", "sending", "downloading", "done", "failed", "canceled")

CANCELED_ERROR: dict[str, Any] = {
    "code": "CANCELED",
    "message": "İş iptal edildi.",
    "retryable": False,
}
SERVER_RESTARTED_ERROR: dict[str, Any] = {
    "code": "SERVER_RESTARTED",
    "message": "Sunucu yeniden başlatıldı; iş yarıda kaldı. 'retry' ile yeniden deneyebilirsiniz.",
    "retryable": True,
}


class ApiError(Exception):
    """API zarfına dönüştürülen kontrollü hata."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int | None = None,
        *,
        retryable: bool | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        default_status, default_retryable = ERROR_SPECS.get(code, (500, False))
        self.code = code
        self.message = message
        self.status_code = status_code if status_code is not None else default_status
        self.retryable = default_retryable if retryable is None else retryable
        self.details = details
        super().__init__(f"{code}: {message}")


class JobCanceled(Exception):
    """Worker içinde işin iptal edildiğini bildirmek için kullanılır."""


class FloodWaitExceeded(Exception):
    """`TGAPI_MAX_FLOOD_WAIT_S` sınırını aşan flood beklemesi."""

    def __init__(self, seconds: int, *, premium: bool = False) -> None:
        self.seconds = int(seconds)
        self.premium = premium
        super().__init__(f"Flood wait {self.seconds}s")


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
        body = error_envelope(
            "VALIDATION_ERROR", message, rid, details={"errors": errors}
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
