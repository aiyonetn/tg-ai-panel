"""Medya indirme istek şemaları."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DownloadRequest(BaseModel):
    """`POST /v1/downloads` istek gövdesi (CONTRACT §15)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "message_link": "https://t.me/c/3930719892/256",
                "dest_dir": "/tmp/indirilenler",
                "filename": None,
                "idempotency_key": None,
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    message_link: str | None = Field(
        default=None, min_length=1, max_length=2048, description="`https://t.me/c/<internal>/<msg>` / `.../<topic>/<msg>` / `https://t.me/<username>/<msg>`; `http://` ve şemasız `t.me/` kabul."
    )
    chat: str | None = Field(default=None, min_length=1, description="Kaynak sohbet (sayısal ID, `@kullanıcıadı` veya `me`); `message_id` ile birlikte.")
    message_id: int | None = Field(default=None, ge=1, description="Kaynak mesaj ID'si; `chat` ile birlikte.")
    dest_dir: str = Field(..., min_length=1, description="Hedef dizin (MUTLAK, izinli kök altında; yoksa oluşturulur).")
    filename: str | None = Field(
        default=None, min_length=1, max_length=255, description="Güvenli tek dosya adı (yol ayırıcı/`..` yok); yoksa belge adı veya `telegram_<chat>_<msg>.<uzantı>`."
    )
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, description="1..128 karakter; `(account, 'download', key)` kapsamında idempotent."
    )
