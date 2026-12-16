"""Webhook (§16) istek/yanıt şemaları."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ...domain.urls import validate_webhook_url

WebhookEvent = Literal["job.done", "job.failed", "job.canceled"]
DEFAULT_WEBHOOK_EVENTS: tuple[str, ...] = ("job.done", "job.failed", "job.canceled")


class WebhookCreateRequest(BaseModel):
    """`POST /v1/webhooks` istek gövdesi (CONTRACT §16.1)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "url": "http://127.0.0.1:9000/hook",
                "events": ["job.done", "job.failed", "job.canceled"],
                "account": None,
                "enabled": True,
            }
        },
    )

    url: str = Field(..., min_length=1, max_length=2048, description="`http://` veya `https://`; host zorunlu.")
    events: list[WebhookEvent] = Field(
        default_factory=lambda: list(DEFAULT_WEBHOOK_EVENTS), description="Olay alt kümesi; varsayılan üçü."
    )
    secret: str | None = Field(
        default=None, min_length=8, max_length=512, description="HMAC-SHA256 sırrı (>=8 karakter); yoksa 24 byte hex üretilir. Yalnız oluşturmada düz döner."
    )
    account: str | None = Field(default=None, description="Hesap id'si; `null` = tüm hesaplar; bilinmeyen hesap 404 `ACCOUNT_UNKNOWN`.")
    enabled: bool = Field(default=True, description="`false` ise olay üretilmez (DELETE yok; devre dışı bırakma).")

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        return validate_webhook_url(value)


class WebhookUpdateRequest(BaseModel):
    """`PATCH /v1/webhooks/{webhook_id}` istek gövdesi; en az bir alan zorunlu (DELETE yok)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"enabled": False}},
    )

    url: str | None = Field(default=None, min_length=1, max_length=2048, description="Yeni URL (`http`/`https`).")
    events: list[WebhookEvent] | None = Field(default=None, description="Yeni olay alt kümesi.")
    secret: str | None = Field(default=None, min_length=8, max_length=512, description="Yeni sır (>=8 karakter).")
    account: str | None = Field(default=None, description="Hesap id'si; `null` = tüm hesaplar.")
    enabled: bool | None = Field(default=None, description="`false` = devre dışı; `true` = etkin.")

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return validate_webhook_url(value)


class WebhookItem(BaseModel):
    """Maskeli webhook kaydı (`secret` yok; `secret_set` her zaman true)."""

    id: str
    url: str
    events: list[WebhookEvent]
    account: str | None = None
    enabled: bool = True
    secret_set: bool = True
    created_at: str
    updated_at: str


class WebhookCreateData(WebhookItem):
    """Oluşturma yanıtı: düz `secret` yalnız burada döner."""

    secret: str = Field(description="HMAC-SHA256 sırrı (düz metin; yalnız `POST /v1/webhooks` yanıtında).")


class WebhookListData(BaseModel):
    items: list[WebhookItem]
    count: int


class WebhookEnvelope(BaseModel):
    ok: bool = True
    data: WebhookItem
    request_id: str


class WebhookCreateEnvelope(BaseModel):
    ok: bool = True
    data: WebhookCreateData
    request_id: str


class WebhookListEnvelope(BaseModel):
    ok: bool = True
    data: WebhookListData
    request_id: str


class WebhookTestData(BaseModel):
    delivered: bool
    status_code: int | None = None
    error: str | None = None
    duration_ms: int
    event: Literal["webhook.test"] = "webhook.test"
    delivery_id: str


class WebhookTestEnvelope(BaseModel):
    ok: bool = True
    data: WebhookTestData
    request_id: str


class WebhookDeliveryItem(BaseModel):
    id: str
    event: str
    job_id: str | None = None
    status: Literal["pending", "delivered", "failed"]
    attempts: int = 0
    last_status_code: int | None = None
    last_error: str | None = None
    created_at: str
    delivered_at: str | None = None


class WebhookDeliveriesData(BaseModel):
    items: list[WebhookDeliveryItem]
    count: int


class WebhookDeliveriesEnvelope(BaseModel):
    ok: bool = True
    data: WebhookDeliveriesData
    request_id: str
