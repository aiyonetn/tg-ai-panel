"""Ortak API şemaları: zarf, hata, sağlık ve hesap modelleri."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ParseMode = Literal["html", "md"]
AsMode = Literal["auto", "video", "document"]
PartSizeKb = Literal[128, 256, 512]


# --------------------------------------------------------------------------- zarf
class Envelope(BaseModel):
    """Başarı zarfı."""

    ok: bool = True
    data: Any
    request_id: str = Field(description="İstek kimliği (`req_<8hex>` veya istemcinin güvenli `X-Request-ID`'si).")


class ErrorInfo(BaseModel):
    """Hata ayrıntısı."""

    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] | None = None


class ErrorEnvelope(BaseModel):
    """Hata zarfı."""

    ok: bool = False
    error: ErrorInfo
    request_id: str


# --------------------------------------------------------------------------- sağlık / hesap
class HealthData(BaseModel):
    name: str = Field(default="TG AI Panel", description="Ürün adı.")
    status: str = "ok"
    version: str
    time: str
    uptime_s: float
    aes_backend: Literal["cryptg", "libssl", "pyaes"]
    cryptg: bool
    default_account: str
    accounts: list[str]
    jobs: dict[str, int] = Field(description="Durum sayıları: queued, running (aktif toplam), done, failed, canceled.")


class HealthEnvelope(BaseModel):
    ok: bool = True
    data: HealthData
    request_id: str


class AccountItem(BaseModel):
    id: str
    label: str
    default: bool
    session: str = Field(description="Telethon oturum yolu (yerel; sır değil).")


class AccountsData(BaseModel):
    items: list[AccountItem]
    count: int


class AccountsEnvelope(BaseModel):
    ok: bool = True
    data: AccountsData
    request_id: str


class AccountProfile(BaseModel):
    id: str
    label: str
    user_id: int
    first_name: str
    username: str | None = None
    premium: bool
    dc_id: int | None = None
    server: str | None = None
    max_parts: int = Field(description="4000 (non-premium) veya 8000 (premium).")
    max_file_bytes: int = Field(description="max_parts * 512 * 1024.")


class AccountProfileEnvelope(BaseModel):
    ok: bool = True
    data: AccountProfile
    request_id: str


JOB_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorEnvelope, "description": "Geçersiz istek / dosya hatası"},
    401: {"model": ErrorEnvelope, "description": "API anahtarı yok veya geçersiz"},
    404: {"model": ErrorEnvelope, "description": "Kaynak/hesap bulunamadı"},
    409: {"model": ErrorEnvelope, "description": "Çakışma (idempotency, hesap, job durumu)"},
    422: {"model": ErrorEnvelope, "description": "Doğrulama hatası"},
    429: {"model": ErrorEnvelope, "description": "Telegram flood beklemesi"},
    500: {"model": ErrorEnvelope, "description": "Sunucu hatası"},
    502: {"model": ErrorEnvelope, "description": "Telegram işlemi başarısız"},
}
