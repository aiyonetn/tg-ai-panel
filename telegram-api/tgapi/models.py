"""Pydantic istek/yanıt modelleri (OpenAPI şeması dahil)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ParseMode = Literal["html", "md"]
AsMode = Literal["auto", "video", "document"]
PartSizeKb = Literal[128, 256, 512]


# --------------------------------------------------------------------------- istekler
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


class RetryRequest(BaseModel):
    """`POST /v1/jobs/{job_id}/retry` opsiyonel gövdesi."""

    model_config = ConfigDict(extra="forbid")
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, description="Yoksa `retry:<kaynak_job_id>` kullanılır."
    )


# --------------------------------------------------------------------------- zarf
class Envelope(BaseModel):
    """Başarı zarfı."""

    ok: bool = True
    data: Any
    request_id: str = Field(description="İstek kimliği (`req_<8hex>` veya istemcinin güvenli `X-Request-ID`'si).")


class ErrorInfo(BaseModel):
    """Hata ayrıntısı."""

    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] | None = None


class ErrorEnvelope(BaseModel):
    """Hata zarfı."""

    ok: bool = False
    error: ErrorInfo
    request_id: str


# --------------------------------------------------------------------------- sağlık / hesap
class HealthData(BaseModel):
    name: str = Field(default="TG AI Panel", description="Ürün adı.")
    status: str = "ok"
    version: str
    time: str
    uptime_s: float
    aes_backend: Literal["cryptg", "libssl", "pyaes"]
    cryptg: bool
    default_account: str
    accounts: list[str]
    jobs: dict[str, int] = Field(description="Durum sayıları: queued, running (aktif toplam), done, failed, canceled.")


class HealthEnvelope(BaseModel):
    ok: bool = True
    data: HealthData
    request_id: str


class AccountItem(BaseModel):
    id: str
    label: str
    default: bool
    session: str = Field(description="Telethon oturum yolu (yerel; sır değil).")


class AccountsData(BaseModel):
    items: list[AccountItem]
    count: int


class AccountsEnvelope(BaseModel):
    ok: bool = True
    data: AccountsData
    request_id: str


class AccountProfile(BaseModel):
    id: str
    label: str
    user_id: int
    first_name: str
    username: str | None = None
    premium: bool
    dc_id: int | None = None
    server: str | None = None
    max_parts: int = Field(description="4000 (non-premium) veya 8000 (premium).")
    max_file_bytes: int = Field(description="max_parts * 512 * 1024.")


class AccountProfileEnvelope(BaseModel):
    ok: bool = True
    data: AccountProfile
    request_id: str


# --------------------------------------------------------------------------- job
class JobProgress(BaseModel):
    bytes_done: int = 0
    bytes_total: int = 0
    percent: float = 0.0
    speed_mb_s: float = 0.0
    parts_done: int = 0
    parts_total: int = 0
    in_flight: int = 0
    elapsed_s: float = 0.0
    flood_waits: int = 0
    retries: int = 0


class JobError(BaseModel):
    code: str
    message: str
    retryable: bool = False


class Job(BaseModel):
    id: str
    kind: Literal["upload", "send_message"]
    account: str
    status: Literal["queued", "running", "uploading", "sending", "done", "failed", "canceled"]
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    idempotency_key: str | None = None
    request: dict[str, Any] = Field(description="Güvenli, normalize edilmiş istek özeti (varsayılanlar doldurulmuş).")
    progress: JobProgress
    result: dict[str, Any] | None = None
    error: JobError | None = None


class JobEnvelope(BaseModel):
    ok: bool = True
    data: Job
    request_id: str


class JobsData(BaseModel):
    items: list[Job]
    count: int = Field(description="Bu sayfadaki öğe sayısı (`len(items)`).")
    total: int = Field(description="Filtreye uyan toplam job sayısı (limit/offset'ten bağımsız).")
    limit: int
    offset: int


class JobsEnvelope(BaseModel):
    ok: bool = True
    data: JobsData
    request_id: str


class WaitData(BaseModel):
    job: Job
    timed_out: bool = Field(description="`true` ise süre doldu, iş hâlâ terminal değil (iş iptal edilmez).")


class WaitEnvelope(BaseModel):
    ok: bool = True
    data: WaitData
    request_id: str


# --------------------------------------------------------------------------- sohbet / mesaj
class ChatItem(BaseModel):
    id: int
    title: str
    type: Literal["user", "bot", "group", "supergroup", "channel"]
    username: str | None = None
    unread: int = 0
    last_message_date: str | None = None


class ChatsData(BaseModel):
    items: list[ChatItem]
    count: int


class ChatsEnvelope(BaseModel):
    ok: bool = True
    data: ChatsData
    request_id: str


class ChatProfile(BaseModel):
    id: int
    title: str
    type: Literal["user", "bot", "group", "supergroup", "channel"]
    username: str | None = None
    is_forum: bool = False


class ChatProfileEnvelope(BaseModel):
    ok: bool = True
    data: ChatProfile
    request_id: str


class MessageReply(BaseModel):
    reply_to_msg_id: int | None = None
    reply_to_top_id: int | None = None


class MediaDocument(BaseModel):
    id: int
    size: int
    name: str
    mime: str = Field(description="MIME türü (sözleşme alanı).")
    mime_type: str | None = Field(default=None, description="Geriye dönük uyumluluk için aynı değer.")


class MessageMedia(BaseModel):
    type: str | None = Field(description="`document`, `video`, `photo`, `webpage` veya medya yoksa `null`.")
    document: MediaDocument | None = None
    has_photo: bool = False


class MessageItem(BaseModel):
    id: int
    date: str | None = None
    sender_id: int | None = None
    text: str = ""
    reply_to: MessageReply | None = None
    media: MessageMedia | None = None


class MessagesData(BaseModel):
    items: list[MessageItem]
    count: int


class MessagesEnvelope(BaseModel):
    ok: bool = True
    data: MessagesData
    request_id: str


JOB_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorEnvelope, "description": "Geçersiz istek / dosya hatası"},
    401: {"model": ErrorEnvelope, "description": "API anahtarı yok veya geçersiz"},
    404: {"model": ErrorEnvelope, "description": "Kaynak/hesap bulunamadı"},
    409: {"model": ErrorEnvelope, "description": "Çakışma (idempotency, hesap, job durumu)"},
    422: {"model": ErrorEnvelope, "description": "Doğrulama hatası"},
    429: {"model": ErrorEnvelope, "description": "Telegram flood beklemesi"},
    500: {"model": ErrorEnvelope, "description": "Sunucu hatası"},
    502: {"model": ErrorEnvelope, "description": "Telegram işlemi başarısız"},
}
