"""Sohbet/grup yönetimi istek ve yanıt şemaları."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from .chat import ChatProfile


class ChatJoinRequest(BaseModel):
    """`POST /v1/chats/join` istek gövdesi."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"account": "test", "chat": "https://t.me/+InviteHash"}},
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    chat: str = Field(
        ...,
        min_length=1,
        max_length=2048,
        description="Kullanıcıadı (`username`/`@username`), sayısal ID, davet linki veya `+hash`.",
    )


class ChatLeaveRequest(BaseModel):
    """`POST /v1/chats/leave` istek gövdesi."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"account": "test", "chat": "-1001234567890"}},
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    chat: str = Field(
        ...,
        min_length=1,
        max_length=2048,
        description="Ayrılınacak sohbet: sayısal ID veya `@kullanıcıadı`; `me` 400 `TARGET_INVALID` ile reddedilir.",
    )


class ChatInviteRequest(BaseModel):
    """`POST /v1/chats/{chat}/invite` istek gövdesi."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {"account": "test", "expire_seconds": 86400, "usage_limit": 10, "request_needed": False}
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    expire_seconds: int | None = Field(
        default=None, ge=1, le=31_536_000, description="Davet linkinin geçerlilik süresi (saniye)."
    )
    usage_limit: int | None = Field(default=None, ge=1, le=1_000_000, description="Maksimum kullanım sayısı.")
    request_needed: bool = Field(default=False, description="`true` ise katılım talebi onay gerektirir.")


class TopicCreateRequest(BaseModel):
    """`POST /v1/chats/{chat}/topics` istek gövdesi."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {"account": "test", "title": "Duyurular", "icon_color": 7322096, "icon_emoji_id": None}
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    title: str = Field(..., min_length=1, max_length=128, description="Konu başlığı (boş olamaz, en çok 128 karakter).")
    icon_color: int | None = Field(default=None, ge=0, le=16_777_215, description="Konu simge rengi (RGB).")
    icon_emoji_id: int | None = Field(default=None, ge=1, description="Konu simgesi emoji/document ID'si.")

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Konu başlığı boş olamaz.")
        return stripped


class TopicUpdateRequest(BaseModel):
    """`PATCH /v1/chats/{chat}/topics/{topic_id}` istek gövdesi (en az biri zorunlu)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"account": "test", "title": "Yeni Başlık", "closed": False}},
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    title: str | None = Field(default=None, min_length=1, max_length=128, description="Yeni konu başlığı.")
    closed: bool | None = Field(default=None, description="Konu kapalı mı?")

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Konu başlığı boş olamaz.")
        return stripped

    @model_validator(mode="after")
    def _require_any_field(self) -> "TopicUpdateRequest":
        if self.title is None and self.closed is None:
            raise PydanticCustomError(
                "topic_update_empty",
                "En az bir alan (`title` veya `closed`) zorunlu.",
            )
        return self


class ChatPinRequest(BaseModel):
    """`POST /v1/chats/{chat}/pin` istek gövdesi."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"account": "test", "message_id": 123, "unpin": False}},
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    message_id: int = Field(
        ...,
        description="Mesaj ID'si; 1..2_147_483_647 dışındakiler RPC'siz 404 `MESSAGE_NOT_FOUND` döner.",
    )
    unpin: bool = Field(default=False, description="`true` ise mesajın sabitlemesini kaldırır.")


# --------------------------------------------------------------------------- yanıtlar
class ChatJoinData(BaseModel):
    joined: bool = True
    chat: ChatProfile | None = None


class ChatJoinEnvelope(BaseModel):
    ok: bool = True
    data: ChatJoinData
    request_id: str


class ChatLeaveData(BaseModel):
    left: bool = True
    chat: ChatProfile


class ChatLeaveEnvelope(BaseModel):
    ok: bool = True
    data: ChatLeaveData
    request_id: str


class ParticipantItem(BaseModel):
    """Katılımcının güvenli kullanıcı özeti."""

    id: int
    username: str | None = None
    first_name: str = ""
    last_name: str | None = None
    bot: bool = False
    admin: bool = False


class ParticipantsData(BaseModel):
    participants: list[ParticipantItem]
    count: int = Field(description="Bu sayfada dönen katılımcı sayısı.")
    total: int = Field(description="Telegram'ın bildirdiği toplam katılımcı sayısı.")


class ParticipantsEnvelope(BaseModel):
    ok: bool = True
    data: ParticipantsData
    request_id: str


class ChatInviteData(BaseModel):
    invite_link: str
    expire_date: str | None = Field(default=None, description="ISO-8601 UTC; süresizse `null`.")
    usage_limit: int | None = None
    request_needed: bool = False


class ChatInviteEnvelope(BaseModel):
    ok: bool = True
    data: ChatInviteData
    request_id: str


class TopicAdminItem(BaseModel):
    """Forum konusu özeti (`TopicItem` alanları + `icon_emoji_id`)."""

    id: int
    title: str
    top_message: int = 0
    unread_count: int = 0
    closed: bool = False
    pinned: bool = False
    hidden: bool = False
    date: str | None = None
    icon_color: int = 0
    icon_emoji_id: int | None = None


class TopicCreateEnvelope(BaseModel):
    ok: bool = True
    data: TopicAdminItem
    request_id: str


class TopicUpdateEnvelope(BaseModel):
    ok: bool = True
    data: TopicAdminItem
    request_id: str


class ChatPinData(BaseModel):
    chat: ChatProfile
    message_id: int
    pinned: bool


class ChatPinEnvelope(BaseModel):
    ok: bool = True
    data: ChatPinData
    request_id: str
