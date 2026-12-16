"""Mesaj iletme (forward) istek şemaları."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from .job import Job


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


class BulkForwardItem(BaseModel):
    """`POST /v1/forward/bulk` öğesi: tek forward kaynağı + öğe bazlı override'lar.

    Kaynak kuralları `ForwardRequest` ile aynıdır (`message_link` VEYA `chat` +
    `message_id`); asıl kaynak doğrulaması serviste `resolve_download_source` ile
    yapılır. Alındığında batch değerlerini ezen opsiyonel `hide_author`,
    `drop_media_captions` ve `topic` override'ları taşır.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "message_link": "https://t.me/c/3930719892/300",
                "chat": None,
                "message_id": None,
                "idempotency_key": "batch-1",
                "hide_author": True,
                "drop_media_captions": True,
                "topic": 5,
            }
        },
    )

    message_link: str | None = Field(
        default=None,
        min_length=1,
        max_length=2048,
        description="`https://t.me/c/<internal>/<msg>` / `.../<topic>/<msg>` / `https://t.me/<username>/<msg>`; `http://` ve şemasız `t.me/` kabul.",
    )
    chat: str | None = Field(
        default=None, min_length=1, description="Kaynak sohbet (sayısal ID, `@kullanıcıadı` veya `me`); `message_id` ile birlikte."
    )
    message_id: int | None = Field(default=None, ge=1, description="Kaynak mesaj ID'si; `chat` ile birlikte.")
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="1..128 karakter; öğe için `(account, 'forward', key)` kapsamında idempotent.",
    )
    hide_author: bool | None = Field(
        default=None,
        description="Öğe override'ı; yoksa batch `hide_author` kullanılır (`true` → `drop_author=true`).",
    )
    drop_media_captions: bool | None = Field(
        default=None,
        description="Öğe override'ı; yoksa batch `drop_media_captions` kullanılır. Etkin `hide_author=true` gerektirir.",
    )
    topic: int | None = Field(
        default=None,
        ge=1,
        description="Öğe override'ı hedef forum konusu; yoksa batch `topic` kullanılır.",
    )

    def effective_options(
        self, *, hide_author: bool, drop_media_captions: bool, topic: int | None
    ) -> tuple[bool, bool, int | None]:
        """Etkin `(hide_author, drop_media_captions, topic)` değerlerini döner."""
        return (
            bool(self.hide_author) if self.hide_author is not None else bool(hide_author),
            bool(self.drop_media_captions) if self.drop_media_captions is not None else bool(drop_media_captions),
            int(self.topic) if self.topic is not None else (int(topic) if topic is not None else None),
        )


class BulkForwardRequest(BaseModel):
    """`POST /v1/forward/bulk` istek gövdesi: 1..50 forward öğesi tek istekte.

    Batch alanları varsayılan/ortak değerleri taşır; her öğe kendi override'ıyla
    mevcut tekil forward akışıyla aynı `kind="forward"` job'ı üretir.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "target": "me",
                "topic": None,
                "hide_author": False,
                "drop_media_captions": False,
                "messages": [
                    {"message_link": "https://t.me/c/3930719892/256"},
                    {"chat": "@kanal", "message_id": 123, "idempotency_key": "batch-1"},
                    {
                        "message_link": "https://t.me/c/3930719892/300",
                        "hide_author": True,
                        "drop_media_captions": True,
                        "topic": 5,
                    },
                ],
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    target: str = Field(
        ...,
        min_length=1,
        description="Hedef: sayısal ID, `@kullanıcıadı` veya `me` (istek oluşturulurken bir kez çözülür; geçersizse 400 `TARGET_INVALID`).",
    )
    topic: int | None = Field(default=None, ge=1, description="Tüm öğeler için varsayılan hedef forum konusu.")
    hide_author: bool = Field(default=False, description="Tüm öğeler için varsayılan `hide_author`.")
    drop_media_captions: bool = Field(
        default=False,
        description="Tüm öğeler için varsayılan `drop_media_captions`; etkin `hide_author=true` gerektirir.",
    )
    messages: list[BulkForwardItem] = Field(
        ...,
        min_length=1,
        max_length=50,
        description="Forward öğeleri: 1..50 öğe. Boş/51+ → 422 `VALIDATION_ERROR`.",
    )

    @model_validator(mode="after")
    def _validate_effective_caption_drop(self) -> "BulkForwardRequest":
        for item in self.messages:
            eff_hide, eff_drop, _topic = item.effective_options(
                hide_author=self.hide_author,
                drop_media_captions=self.drop_media_captions,
                topic=self.topic,
            )
            if eff_drop and not eff_hide:
                raise PydanticCustomError(
                    "drop_media_captions_requires_hide_author",
                    "`drop_media_captions=true` için etkin `hide_author=true` gerekli.",
                )
        return self


class BulkForwardData(BaseModel):
    """`POST /v1/forward/bulk` başarı verisi: oluşturulan/mevcut job'lar sırayla."""

    jobs: list[Job]
    count: int = Field(description="`len(jobs)`.")


class BulkForwardEnvelope(BaseModel):
    ok: bool = True
    data: BulkForwardData
    request_id: str
