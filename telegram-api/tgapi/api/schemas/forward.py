"""Mesaj iletme (forward) istek şemaları."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError


class ForwardRequest(BaseModel):
    """`POST /v1/forward` istek gövdesi (CONTRACT §18).

    Kaynak: ya `message_link` ya da `chat` + `message_id` (ikisi birlikte / ikisi de
    yok → 422 `VALIDATION_ERROR`; uç noktada doğrulanır). `target` zorunlu.
    `drop_media_captions=true` yalnızca `hide_author=true` ile kullanılabilir.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "message_link": "https://t.me/c/3930719892/256",
                "chat": None,
                "message_id": None,
                "target": "me",
                "topic": None,
                "hide_author": False,
                "drop_media_captions": False,
                "idempotency_key": None,
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    message_link: str | None = Field(
        default=None,
        min_length=1,
        max_length=2048,
        description="`https://t.me/c/<internal>/<msg>` / `.../<topic>/<msg>` / `https://t.me/<username>/<msg>`; `http://` ve şemasız `t.me/` kabul.",
    )
    chat: str | None = Field(default=None, min_length=1, description="Kaynak sohbet (sayısal ID, `@kullanıcıadı` veya `me`); `message_id` ile birlikte.")
    message_id: int | None = Field(default=None, ge=1, description="Kaynak mesaj ID'si; `chat` ile birlikte.")
    target: str = Field(..., min_length=1, description="Hedef: sayısal ID, `@kullanıcıadı` veya `me` (istek oluşturulurken çözülür; geçersizse 400 `TARGET_INVALID`).")
    topic: int | None = Field(default=None, ge=1, description="Hedef forum konusu; Telegram forward isteğine `top_msg_id` olarak geçirilir.")
    hide_author: bool = Field(default=False, description="`true` → `drop_author=true` (forward başlığında orijinal gönderen gösterilmez).")
    drop_media_captions: bool = Field(
        default=False,
        description="`true` → `drop_media_captions=true`; yalnızca `hide_author=true` ile kullanılabilir (aksi 422 `VALIDATION_ERROR`).",
    )
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, description="1..128 karakter; `(account, 'forward', key)` kapsamında idempotent."
    )

    @model_validator(mode="after")
    def _validate_caption_drop(self) -> "ForwardRequest":
        if self.drop_media_captions and not self.hide_author:
            raise PydanticCustomError(
                "drop_media_captions_requires_hide_author",
                "`drop_media_captions=true` için `hide_author=true` gerekli.",
            )
        return self
