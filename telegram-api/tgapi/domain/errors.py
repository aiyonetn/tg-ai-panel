"""Hata kodları, durum sabitleri ve hata sınıfları."""
from __future__ import annotations

from typing import Any

from .constants import ACTIVE_STATUSES, ALL_STATUSES, TERMINAL_STATUSES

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
    "CHAT_NOT_FOUND": (404, False),
    "CHAT_WRITE_FORBIDDEN": (403, False),
    "MESSAGE_NOT_FOUND": (404, False),
    "DUPLICATE_UPLOAD": (409, False),
    "NO_MEDIA": (400, False),
    "LINK_INVALID": (400, False),
    "DEST_INVALID": (400, False),
    "DOWNLOAD_FAILED": (502, True),
    "FORWARD_FAILED": (502, True),
    "FORWARD_NOT_ALLOWED": (403, False),
    "CHAT_WRITE_FORBIDDEN": (403, False),
    "MESSAGE_ID_INVALID": (400, False),
    "MESSAGE_ACTION_FAILED": (502, True),
    "VIDEO_METADATA_FAILED": (400, False),
    "FLOOD_WAIT": (429, True),
    "UPLOAD_FAILED": (502, True),
    "INTERNAL": (500, True),
    "SERVER_RESTARTED": (503, True),
    # Hesap yaşam döngüsü / oturum kilidi (T1)
    "ACCOUNT_EXISTS": (409, False),
    "ACCOUNT_DEFAULT": (409, False),
    "ACCOUNT_BUSY": (409, False),
    "SESSION_LOCKED": (409, False),
    "SERVER_ALREADY_RUNNING": (409, False),
    "LOGIN_FAILED": (400, False),
    "PASSWORD_REQUIRED": (400, False),
    "RATE_LIMITED": (429, True),
    # İlk kurulum web ekranı (setup) hataları
    "SETUP_WRITE_FAILED": (503, False),
    "SETUP_CLOSED": (404, False),
    "SETUP_TOKEN_INVALID": (403, False),
}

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
