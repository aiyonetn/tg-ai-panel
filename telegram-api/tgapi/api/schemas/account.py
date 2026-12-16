"""Hesap yaşam döngüsü şemaları: CRUD, login/2FA, QR, logout ve canlı durum."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ACCOUNT_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- CRUD
class AccountCreateRequest(_StrictModel):
    """`POST /v1/accounts` istek gövdesi."""

    id: str = Field(
        ...,
        min_length=1,
        max_length=64,
        pattern=ACCOUNT_ID_PATTERN,
        description="Yeni hesap id'si (harf/rakam ile başlar; harf, rakam, '_', '-', '.').",
    )
    label: str | None = Field(default=None, max_length=200, description="Görünen etiket; yoksa id kullanılır.")
    session: str | None = Field(
        default=None,
        min_length=1,
        description="Telethon session taban yolu; yoksa `data_dir/sessions/<id>` kullanılır.",
    )
    api_id: int | str | None = Field(default=None, description="Hesaba özel Telegram API ID (opsiyonel).")
    api_hash: str | None = Field(default=None, min_length=1, description="Hesaba özel API hash (yanıtta dönmez).")


class AccountCreateData(BaseModel):
    id: str
    label: str
    default: bool
    session: str = Field(description="Telethon oturum yolu (sır değil).")


class AccountCreateEnvelope(BaseModel):
    ok: bool = True
    data: AccountCreateData
    request_id: str


class AccountRemoveRequest(_StrictModel):
    """`POST /v1/accounts/{account}/remove` istek gövdesi."""

    delete_session: bool = Field(default=False, description="true ise session dosyası da silinir (izinli kök içindeyse).")


class AccountRemoveData(BaseModel):
    account: str
    removed: bool = True
    session_deleted: bool = False


class AccountRemoveEnvelope(BaseModel):
    ok: bool = True
    data: AccountRemoveData
    request_id: str


# --------------------------------------------------------------------------- login / 2FA
class LoginSendCodeRequest(_StrictModel):
    """`POST /v1/accounts/{account}/login/send-code` istek gövdesi."""

    phone: str | None = Field(
        default=None,
        min_length=1,
        max_length=32,
        description="Telefon numarası (E.164); yoksa hesap kaydındaki/önceki telefon kullanılır.",
    )


class LoginSendCodeData(BaseModel):
    account: str = Field(description="Kod gönderilen hesap id'si (hash/telefon istemciye dönmez).")


class LoginSendCodeEnvelope(BaseModel):
    ok: bool = True
    data: LoginSendCodeData
    request_id: str


class LoginVerifyRequest(_StrictModel):
    """`POST /v1/accounts/{account}/login/verify` istek gövdesi."""

    code: str = Field(..., min_length=1, max_length=32, description="Telegram'dan gelen doğrulama kodu.")
    password: str | None = Field(default=None, min_length=1, description="2FA şifresi (yalnızca gerekiyorsa).")


class LoginUser(BaseModel):
    id: int
    username: str | None = None
    first_name: str = ""
    last_name: str | None = None


class LoginVerifyData(BaseModel):
    account: str
    authorized: bool = True
    user: LoginUser


class LoginVerifyEnvelope(BaseModel):
    ok: bool = True
    data: LoginVerifyData
    request_id: str


# --------------------------------------------------------------------------- QR
class QrStartData(BaseModel):
    login_id: str
    url: str
    expires_at: str | None = None


class QrStartEnvelope(BaseModel):
    ok: bool = True
    data: QrStartData
    request_id: str


class QrStatusData(BaseModel):
    login_id: str
    account: str
    status: Literal["pending", "authorized", "expired", "error"]
    expires_at: str | None = None
    url: str | None = None
    user: LoginUser | None = None
    error: str | None = None


class QrStatusEnvelope(BaseModel):
    ok: bool = True
    data: QrStatusData
    request_id: str


# --------------------------------------------------------------------------- logout / status
class LogoutData(BaseModel):
    account: str
    logged_out: bool = True


class LogoutEnvelope(BaseModel):
    ok: bool = True
    data: LogoutData
    request_id: str


class AccountStatusData(BaseModel):
    account: str
    configured: bool
    default: bool = False
    session_exists: bool
    authorized: bool
    connected: bool | None = None
    user_id: int | None = None
    username: str | None = None
    first_name: str | None = None
    reason: str | None = Field(default=None, description="authorized=false ise neden kodu (ör. SESSION_MISSING).")
    locked: bool | None = None
    retry_after_s: int | None = None


class AccountStatusEnvelope(BaseModel):
    ok: bool = True
    data: AccountStatusData
    request_id: str
