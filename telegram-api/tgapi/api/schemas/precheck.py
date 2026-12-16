"""Mükerrer ön kontrol (§14) istek/yanıt şemaları."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PrecheckRequest(BaseModel):
    """`POST /v1/uploads/precheck` istek gövdesi (CONTRACT §14.1; salt okunur)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "target": "-1003930719892",
                "topic": 180,
                "caption": "🎬 Regular Show - S07E14: The Eileen Plan",
                "file_path": "/tmp/bolum.mp4",
                "hash": None,
                "scan_limit": 100,
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    target: str = Field(..., min_length=1, description="Hedef: sayısal ID, `@kullanıcıadı` veya `me`; forum grubunda `topic` ile birlikte.")
    topic: int | None = Field(default=None, ge=1, description="Forum konusu (topic) ID'si; verilirse hedef forum grubu olmalı.")
    caption: str = Field(default="", max_length=4096, description="Karşılaştırılacak caption (trim + boşluk normalizasyonu).")
    file_path: str | None = Field(
        default=None, min_length=1, description="Yerel dosyanın MUTLAK yolu; izinli kök altında olmalı; verilirse `name`, `size`, `sha256` hesaplanır."
    )
    hash: str | None = Field(
        default=None, pattern=r"^[0-9a-fA-F]{64}$", description="SHA-256 hex (64); `file_path` ile birlikteyse dosya hash'i esas alınır."
    )
    scan_limit: int = Field(default=100, ge=1, le=200, description="Hedefte taranacak son mesaj sayısı (1..200).")


class PrecheckDocument(BaseModel):
    """Eşleşen mesajın belge özeti (video/ses meta verisi dahil)."""

    id: int | None = Field(default=None, description="Telegram belge ID'si; defter (`uploads`) kaydında null.")
    name: str = ""
    size: int = 0
    mime: str = "application/octet-stream"
    mime_type: str | None = None
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    has_video_attribute: bool = False
    has_thumbnail: bool = False


class PrecheckMatch(BaseModel):
    """Ön kontrol eşleşmesi (`telegram`: son mesaj taraması; `uploads`: hash defteri)."""

    source: Literal["telegram", "uploads"]
    message_id: int | None = None
    job_id: str | None = None
    date: str | None = None
    caption: str | None = None
    reasons: list[str] = Field(description="`caption`, `size`, `name`, `hash` alt kümesi.")
    document: PrecheckDocument | None = None


class PrecheckScanned(BaseModel):
    telegram_messages: int
    local_uploads: int


class PrecheckFileInfo(BaseModel):
    path: str
    name: str
    size: int
    sha256: str


class PrecheckQuery(BaseModel):
    caption: str = ""
    hash: str | None = None


class PrecheckTarget(BaseModel):
    id: int
    title: str
    type: str
    username: str | None = None
    is_forum: bool = False


class PrecheckData(BaseModel):
    exists: bool
    matches: list[PrecheckMatch]
    scanned: PrecheckScanned
    target: PrecheckTarget
    topic: int | None = None
    file: PrecheckFileInfo | None = None
    query: PrecheckQuery


class PrecheckEnvelope(BaseModel):
    ok: bool = True
    data: PrecheckData
    request_id: str
