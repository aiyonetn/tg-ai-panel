"""Metin mesajı istek şemaları."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .common import ParseMode


class MessageRequest(BaseModel):
    """`POST /v1/messages` istek gövdesi (metin mesajı job'ı)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "target": "me",
                "text": "TGAPI smoke test",
                "parse_mode": None,
                "silent": False,
                "idempotency_key": "msg-1",
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    target: str = Field(..., min_length=1, description="Hedef: sayısal ID, `@kullaniciadi` veya `me`.")
    text: str = Field(..., min_length=1, max_length=4096, description="Mesaj metni (1..4096 karakter).")
    topic: int | None = Field(default=None, ge=1, description="Forum konusu (topic) ID'si; `reply_to=topic`.")
    parse_mode: ParseMode | None = Field(default=None, description="`html` veya `md`; `null` ise düz metin.")
    silent: bool = Field(default=False, description="Bildirimsiz gönder.")
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, description="1..128 karakter; `(account, kind, key)` kapsamında idempotent."
    )
    reply_to_message_id: int | None = Field(
        default=None, ge=1, description="Bu mesaja yanıt olarak gönder; `topic` ile birlikte `InputReplyToMessage(top_msg_id=topic)` kullanılır."
    )
