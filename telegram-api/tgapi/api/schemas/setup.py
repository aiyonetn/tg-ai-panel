"""İlk kurulum (setup) web ekranı istek şemaları."""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .account import ACCOUNT_ID_PATTERN

API_KEY_MIN_LENGTH = 8
_MAX_SECRET_LENGTH = 512
_CONTROL_RE = re.compile(r"[\x00\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029\r\n]")
_QUOTE_CHARS = ("'", '"')


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _single_line(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} metin olmalıdır.")
    if _CONTROL_RE.search(value):
        raise ValueError(f"{field_name} satır sonu veya kontrol karakteri içeremez.")
    clean = value.strip()
    if not clean:
        raise ValueError(f"{field_name} boş olamaz.")
    if clean[0] in _QUOTE_CHARS or clean[-1] in _QUOTE_CHARS:
        raise ValueError(f"{field_name} başında veya sonunda tırnak içeremez.")
    return clean


class SetupSettingsRequest(_StrictModel):
    """`POST /setup/api/settings` istek gövdesi."""

    api_id: int | str = Field(..., description="Telegram API ID (pozitif tam sayı).")
    api_hash: str = Field(..., min_length=1, max_length=_MAX_SECRET_LENGTH, description="Telegram API Hash (yanıtta dönmez).")
    api_key: str | None = Field(
        default=None,
        max_length=_MAX_SECRET_LENGTH,
        description="İsteğe bağlı yeni API anahtarı; boş/verilmezse mevcut korunur.",
    )

    @field_validator("api_id", mode="before")
    @classmethod
    def _validate_api_id(cls, value: Any) -> int:
        if isinstance(value, bool) or value is None:
            raise ValueError("api_id pozitif bir tam sayı olmalıdır.")
        if isinstance(value, int):
            parsed = value
        elif isinstance(value, str):
            raw = value.strip()
            if not re.fullmatch(r"\+?\d+", raw):
                raise ValueError("api_id pozitif bir tam sayı olmalıdır.")
            parsed = int(raw)
        else:
            raise ValueError("api_id pozitif bir tam sayı olmalıdır.")
        if parsed <= 0:
            raise ValueError("api_id pozitif bir tam sayı olmalıdır.")
        return parsed

    @field_validator("api_hash", mode="before")
    @classmethod
    def _validate_api_hash(cls, value: Any) -> str:
        return _single_line(value, "api_hash")

    @field_validator("api_key", mode="before")
    @classmethod
    def _validate_api_key(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("api_key metin olmalıdır.")
        if _CONTROL_RE.search(value):
            raise ValueError("api_key satır sonu veya kontrol karakteri içeremez.")
        clean = value.strip()
        if not clean:
            return None
        if clean[0] in _QUOTE_CHARS or clean[-1] in _QUOTE_CHARS:
            raise ValueError("api_key başında veya sonunda tırnak içeremez.")
        if len(clean) < API_KEY_MIN_LENGTH:
            raise ValueError(f"api_key en az {API_KEY_MIN_LENGTH} karakter olmalıdır.")
        return clean


class SetupAccountRequest(_StrictModel):
    """`POST /setup/api/account` istek gövdesi."""

    id: str = Field(
        ...,
        min_length=1,
        max_length=64,
        pattern=ACCOUNT_ID_PATTERN,
        description="Yeni hesap id'si (session `data_dir/sessions/<id>` altında oluşur).",
    )
    label: str | None = Field(default=None, max_length=200)


class SetupSendCodeRequest(_StrictModel):
    """`POST /setup/api/login/send-code` istek gövdesi."""

    account: str = Field(..., min_length=1, max_length=64)
    phone: str = Field(..., min_length=1, max_length=32)

    @field_validator("phone", mode="before")
    @classmethod
    def _validate_phone(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("phone metin olmalıdır.")
        clean = value.strip()
        if not clean or _CONTROL_RE.search(clean):
            raise ValueError("Telefon numarası boş olamaz.")
        if re.search(r"[^0-9+()\- ]", clean) or len(re.findall(r"\d", clean)) < 5:
            raise ValueError("Telefon numarası ülke koduyla geçerli olmalı (ör. +905551112233).")
        return clean


class SetupVerifyRequest(_StrictModel):
    """`POST /setup/api/login/verify` istek gövdesi."""

    account: str = Field(..., min_length=1, max_length=64)
    code: str = Field(..., min_length=1, max_length=32)
    password: str | None = Field(default=None, max_length=256)

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("code metin olmalıdır.")
        clean = value.strip()
        if not clean or _CONTROL_RE.search(clean):
            raise ValueError("Doğrulama kodu boş olamaz.")
        return clean

    @field_validator("password", mode="before")
    @classmethod
    def _validate_password(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("password metin olmalıdır.")
        if not value:
            return None
        if "\x00" in value:
            raise ValueError("password geçersiz karakter içeriyor.")
        return value


class SetupQrStartRequest(_StrictModel):
    """`POST /setup/api/login/qr/start` istek gövdesi."""

    account: str = Field(..., min_length=1, max_length=64)


class SetupCompleteRequest(_StrictModel):
    """`POST /setup/api/complete` istek gövdesi."""

    account: str | None = Field(default=None, max_length=64)
