"""Mesaj düzenleme, silme ve reaction istek/yanıt şemaları."""
from __future__ import annotations

import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .chat import ChatProfile
from .common import ParseMode
from .rgi_emoji import RGI_ZWJ_SEQUENCES

_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x2600, 0x27BF),
    (0x2300, 0x23FF),
    (0x2B00, 0x2BFF),
    (0x2190, 0x21FF),
    (0x25A0, 0x25FF),
    (0x2900, 0x297F),
    (0x3030, 0x3030),
    (0x303D, 0x303D),
    (0x3297, 0x3297),
    (0x3299, 0x3299),
)
_VARIATION_SELECTORS = {0xFE0E, 0xFE0F}
_ZWJ = 0x200D
_KEYCAP_MARK = 0x20E3
_KEYCAP_BASES = {0x23, 0x2A, *range(0x30, 0x3A)}
_REGIONAL_START, _REGIONAL_END = 0x1F1E6, 0x1F1FF
_SKIN_TONE_START, _SKIN_TONE_END = 0x1F3FB, 0x1F3FF
# RGI ZWJ dizileri en fazla 10 kod noktasıdır (ör. ten tonlu çift + kalp + öpücük);
# sınır ZWJ tablosunu kapsayacak şekilde geniş tutulur.
_MAX_EMOJI_CODEPOINTS = 16


def _is_regional(cp: int) -> bool:
    return _REGIONAL_START <= cp <= _REGIONAL_END


def _is_skin_tone(cp: int) -> bool:
    return _SKIN_TONE_START <= cp <= _SKIN_TONE_END


def _is_emoji_base(cp: int) -> bool:
    if _is_regional(cp) or _is_skin_tone(cp):
        return False
    return any(lo <= cp <= hi for lo, hi in _EMOJI_RANGES)


def normalize_reaction_emoji(raw: str | None) -> str | None:
    """Reaction emoji'sini temel kurallarla doğrular/normalize eder.

    `None` veya boş/yalnız boşluk → `None` (reaction temizleme). Dolu değer tek
    bir emoji (ZWJ dizisi, varyasyon seçicisi, ten tonu, bayrak veya keycap dahil)
    olmalıdır; aksi halde `ValueError`.
    """
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        return None
    if len(value) > _MAX_EMOJI_CODEPOINTS:
        raise ValueError(f"emoji en fazla {_MAX_EMOJI_CODEPOINTS} kod noktası olabilir")
    cps = [ord(ch) for ch in value]
    if any(ch.isspace() or unicodedata.category(ch) == "Cc" for ch in value):
        raise ValueError("emoji boşluk veya kontrol karakteri içeremez")

    # ZWJ içeren girdiler yalnızca UTS #51 RGI tam (fully-qualified) dizi kümesindeyse kabul edilir.
    if _ZWJ in cps:
        if value not in RGI_ZWJ_SEQUENCES:
            raise ValueError("geçersiz ZWJ emoji dizisi")
        return value

    if _KEYCAP_MARK in cps:
        allowed = _KEYCAP_BASES | _VARIATION_SELECTORS | {_KEYCAP_MARK}
        bases = [cp for cp in cps if cp in _KEYCAP_BASES]
        if len(bases) == 1 and all(cp in allowed for cp in cps):
            return value
        raise ValueError("geçersiz keycap emoji dizisi")

    regional_count = sum(1 for cp in cps if _is_regional(cp))
    if regional_count:
        if regional_count == 2 and len(cps) == 2:
            return value
        raise ValueError("bayrak emoji'si tam iki bölgesel gösterge olmalıdır")

    # Tek emoji (ZWJ'siz): tek taban + en fazla bir varyasyon seçici + en fazla bir ten tonu.
    if not _is_emoji_base(cps[0]):
        raise ValueError("değer bir emoji değil")
    variation_seen = False
    skin_tone_seen = False
    for cp in cps[1:]:
        if cp in _VARIATION_SELECTORS:
            if variation_seen or skin_tone_seen:
                raise ValueError("varyasyon seçicisi konumu geçersiz")
            variation_seen = True
        elif _is_skin_tone(cp):
            if skin_tone_seen:
                raise ValueError("bir emojiye birden fazla ten tonu eklenemez")
            skin_tone_seen = True
        else:
            raise ValueError("değer tek bir emoji değil")
    return value


class EditMessageRequest(BaseModel):
    """`POST /v1/messages/edit` istek gövdesi."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "target": "me",
                "message_id": 483,
                "text": "Güncellenmiş metin",
                "parse_mode": None,
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    target: str = Field(..., min_length=1, description="Hedef: sayısal ID, `@kullaniciadi` veya `me`.")
    message_id: int = Field(
        ...,
        description="Mesaj ID'si; 1..2147483647 dışı değer RPC'ye gitmeden 404 `MESSAGE_NOT_FOUND` döner.",
    )
    text: str = Field(..., min_length=1, max_length=4096, description="Yeni mesaj metni (1..4096 karakter; boş olamaz).")
    parse_mode: ParseMode | None = Field(default=None, description="`html` veya `md`; `null` ise düz metin.")


class DeleteMessageRequest(BaseModel):
    """`POST /v1/messages/delete` istek gövdesi (HTTP DELETE ucu yoktur)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "target": "me",
                "message_id": 483,
                "revoke": True,
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    target: str = Field(..., min_length=1, description="Hedef: sayısal ID, `@kullaniciadi` veya `me`.")
    message_id: int = Field(
        ...,
        description="Mesaj ID'si; 1..2147483647 dışı değer RPC'ye gitmeden 404 `MESSAGE_NOT_FOUND` döner.",
    )
    revoke: bool = Field(default=True, description="`true` → tüm katılımcılardan sil (`revoke=True`).")


class ReactMessageRequest(BaseModel):
    """`POST /v1/messages/react` istek gövdesi."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "target": "me",
                "message_id": 483,
                "emoji": "👍",
                "big": False,
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    target: str = Field(..., min_length=1, description="Hedef: sayısal ID, `@kullaniciadi` veya `me`.")
    message_id: int = Field(
        ...,
        description="Mesaj ID'si; 1..2147483647 dışı değer RPC'ye gitmeden 404 `MESSAGE_NOT_FOUND` döner.",
    )
    emoji: str | None = Field(
        default=None,
        description="Tek emoji (ör. `👍`); `null` veya boş string reaction'ı temizler. Geçersizse 422 `VALIDATION_ERROR`.",
    )
    big: bool = Field(default=False, description="Büyük animasyonlu reaction (`big=True`).")

    @field_validator("emoji")
    @classmethod
    def _validate_emoji(cls, value: str | None) -> str | None:
        return normalize_reaction_emoji(value)


class EditMessageData(BaseModel):
    account: str
    chat: ChatProfile
    message_id: int
    edited: bool = True


class DeleteMessageData(BaseModel):
    account: str
    chat: ChatProfile
    message_id: int
    deleted: bool = True
    revoke: bool


class ReactMessageData(BaseModel):
    account: str
    chat: ChatProfile
    message_id: int
    reacted: bool
    emoji: str | None = None


class EditMessageEnvelope(BaseModel):
    ok: bool = True
    data: EditMessageData
    request_id: str


class DeleteMessageEnvelope(BaseModel):
    ok: bool = True
    data: DeleteMessageData
    request_id: str


class ReactMessageEnvelope(BaseModel):
    ok: bool = True
    data: ReactMessageData
    request_id: str


__all__ = [
    "DeleteMessageData",
    "DeleteMessageEnvelope",
    "DeleteMessageRequest",
    "EditMessageData",
    "EditMessageEnvelope",
    "EditMessageRequest",
    "ReactMessageData",
    "ReactMessageEnvelope",
    "ReactMessageRequest",
    "normalize_reaction_emoji",
]
