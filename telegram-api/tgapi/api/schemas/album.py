"""Albüm istek şemaları (§19)."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .common import AsMode, ParseMode, PartSizeKb


class AlbumItem(BaseModel):
    """`POST /v1/albums` öğesi (CONTRACT §19): tek dosya + kendi caption/medya kararları."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    file_path: str = Field(
        ...,
        min_length=1,
        description="Yüklenecek dosyanın MUTLAK yolu; `TGAPI_ALLOWED_ROOTS` altında olmalı (resolve + symlink kontrolü).",
    )
    caption: str = Field(default="", max_length=1024, description="Öğenin caption'ı (vars. \"\"; albümde öğe başına ayrı uygulanır).")
    parse_mode: ParseMode | None = Field(
        default=None, description="`html` veya `md`; `null` ise düz metin."
    )
    as_mode: AsMode = Field(
        default="auto",
        alias="as",
        description="`auto`: video uzantısı + ffprobe başarılıysa video, değilse doküman (`.srt`/`.vtt`/`.ass`/`.ssa` auto'da doküman olur). `video`: ffprobe zorunlu. `document`: video attribute yok, force_document.",
    )
    supports_streaming: bool = Field(default=True, description="Video attribute'unda streaming desteği (video olmayan öğede yok sayılır).")
    thumbnail: str = Field(
        default="auto",
        description="`auto`: yalnız video için 1. sn'den 320px JPG kapak; `none`: kapak yok; veya izinli kök altında mutlak JPG yolu. Açık yol tüm öğe türlerinde doğrulanır ve medyaya eklenir (yok sayılmaz); bulunamazsa `400 FILE_NOT_FOUND`.",
    )


class AlbumRequest(BaseModel):
    """`POST /v1/albums` istek gövdesi (CONTRACT §19): 1..10 dosya; aynı medya sınıfı tek grupta birleşir, karışık sınıf ayrı ardışık koşulara bölünür (§19.1)."""

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        json_schema_extra={
            "example": {
                "account": "test",
                "target": "me",
                "topic": None,
                "reply_to_message_id": None,
                "silent": False,
                "part_size_kb": 512,
                "concurrency": None,
                "idempotency_key": None,
                "items": [
                    {
                        "file_path": "/tmp/bolum.mp4",
                        "caption": "🎬 Bölüm 1",
                        "parse_mode": None,
                        "as": "auto",
                        "supports_streaming": True,
                        "thumbnail": "auto",
                    },
                    {
                        "file_path": "/tmp/bolum.srt",
                        "caption": "",
                        "parse_mode": None,
                        "as": "auto",
                        "supports_streaming": False,
                        "thumbnail": "none",
                    },
                ],
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    target: str = Field(
        ...,
        min_length=1,
        description="Hedef: sayısal ID, `@kullaniciadi` veya `me`; istek oluşturulurken çözülür (geçersiz 400 `TARGET_INVALID`).",
    )
    topic: int | None = Field(default=None, ge=1, description="Forum konusu (topic) ID'si; `reply_to` içinde `top_msg_id`/`reply_to_msg_id` olarak kullanılır.")
    reply_to_message_id: int | None = Field(
        default=None, ge=1, description="Bu mesaja yanıt olarak gönder (`InputReplyToMessage`); hedef sohbette var mı worker'da `ensure_message_exists` ile doğrulanır."
    )
    silent: bool = Field(default=False, description="Bildirimsiz gönder (`SendMultiMediaRequest.silent=True`).")
    part_size_kb: PartSizeKb = Field(default=512, description="Parça boyutu: 128, 256 veya 512 KB (tüm öğeler için).")
    concurrency: int | None = Field(
        default=None, ge=1, le=32, description="Öğe başına paralel parça sayısı (1..32); yoksa `TGAPI_DEFAULT_CONCURRENCY`."
    )
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, description="1..128 karakter; `(account, 'album', key)` kapsamında idempotent."
    )
    items: list[AlbumItem] = Field(
        ...,
        min_length=1,
        max_length=10,
        description="Albüm öğeleri: 1..10 dosya (Telegram medya grubu sınırı 10). Boş/11+ → 422 `VALIDATION_ERROR`.",
    )
