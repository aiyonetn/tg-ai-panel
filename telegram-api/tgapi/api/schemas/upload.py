"""Upload istek şemaları."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .common import AsMode, ParseMode, PartSizeKb


class UploadRequest(BaseModel):
    """`POST /v1/uploads` istek gövdesi (CONTRACT §4.4)."""

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        json_schema_extra={
            "example": {
                "account": "test",
                "file_path": "/tmp/ornek.mp4",
                "target": "me",
                "caption": "TGAPI smoke test",
                "as": "auto",
                "supports_streaming": True,
                "thumbnail": "auto",
                "concurrency": 8,
                "part_size_kb": 512,
                "dry_run": False,
                "idempotency_key": "abc123",
            }
        },
    )

    account: str | None = Field(
        default=None, description="Hesap id'si; yoksa varsayılan hesap (`test`)."
    )
    file_path: str = Field(
        ...,
        min_length=1,
        description="Yüklenecek dosyanın MUTLAK yolu; `TGAPI_ALLOWED_ROOTS` altında olmalı (resolve + symlink kontrolü).",
    )
    target: str | None = Field(
        default=None,
        description="Hedef: sayısal ID (ör. `-100...`), `@kullaniciadi` veya `me`. `dry_run=false` ise zorunlu; `dry_run=true` ise gerekmez.",
    )
    topic: int | None = Field(
        default=None,
        ge=1,
        description="Forum konusu (topic) ID'si; verilirse `target` zorunlu, `reply_to=topic` kullanılır. `dry_run=true` ise yok sayılır.",
    )
    caption: str = Field(default="", max_length=1024, description="Mesaj başlığı (caption).")
    parse_mode: ParseMode | None = Field(
        default=None, description="`html` veya `md`; `null` ise düz metin."
    )
    as_mode: AsMode = Field(
        default="auto",
        alias="as",
        description="`auto`: video uzantısı + ffprobe başarılıysa video, değilse doküman. `video`: ffprobe zorunlu. `document`: video attribute yok, force_document.",
    )
    supports_streaming: bool = Field(default=True, description="Video attribute'unda streaming desteği.")
    thumbnail: str = Field(
        default="auto",
        description="`auto`: video için 1. sn'den 320px JPG kapak; `none`: kapak yok; veya izinli kök altında mutlak JPG yolu.",
    )
    concurrency: int | None = Field(
        default=None, ge=1, le=32, description="Paralel parça sayısı (1..32); yoksa `TGAPI_DEFAULT_CONCURRENCY`."
    )
    part_size_kb: PartSizeKb = Field(default=512, description="Parça boyutu: 128, 256 veya 512 KB.")
    dry_run: bool = Field(
        default=False, description="`true` ise yalnızca parçalar yüklenir, mesaj gönderilmez; `target` gerekmez."
    )
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, description="1..128 karakter; `(account, kind, key)` kapsamında idempotent."
    )
    reply_to_message_id: int | None = Field(
        default=None, ge=1, description="Bu mesaja yanıt olarak gönder (`InputReplyToMessage`); topic ile birlikte `top_msg_id` kurulur."
    )
    precheck: bool = Field(
        default=False,
        description="`true` + `dry_run=false` ise job oluşturmadan önce mükerrer yükleme ön kontrolü (§14) çalışır; eşleşmede 409 `DUPLICATE_UPLOAD`.",
    )
