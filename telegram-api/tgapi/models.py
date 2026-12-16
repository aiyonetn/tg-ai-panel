"""Pydantic istek/yanıt modelleri (OpenAPI şeması dahil)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .features import validate_webhook_url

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
    reply_to_message_id: int | None = Field(
        default=None, ge=1, description="Bu mesaja yanıt olarak gönder (`InputReplyToMessage`); topic ile birlikte `top_msg_id` kurulur."
    )
    precheck: bool = Field(
        default=False,
        description="`true` + `dry_run=false` ise job oluşturmadan önce mükerrer yükleme ön kontrolü (§14) çalışır; eşleşmede 409 `DUPLICATE_UPLOAD`.",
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
    reply_to_message_id: int | None = Field(
        default=None, ge=1, description="Bu mesaja yanıt olarak gönder; `topic` ile birlikte `InputReplyToMessage(top_msg_id=topic)` kullanılır."
    )


class PrecheckRequest(BaseModel):
    """`POST /v1/uploads/precheck` istek gövdesi (CONTRACT §14.1; salt okunur)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "target": "-1001234567001",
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


class DownloadRequest(BaseModel):
    """`POST /v1/downloads` istek gövdesi (CONTRACT §15)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "account": "test",
                "message_link": "https://t.me/c/1234567001/256",
                "dest_dir": "/tmp/indirilenler",
                "filename": None,
                "idempotency_key": None,
            }
        },
    )

    account: str | None = Field(default=None, description="Hesap id'si; yoksa varsayılan hesap.")
    message_link: str | None = Field(
        default=None, min_length=1, max_length=2048, description="`https://t.me/c/<internal>/<msg>` / `.../<topic>/<msg>` / `https://t.me/<username>/<msg>`; `http://` ve şemasız `t.me/` kabul."
    )
    chat: str | None = Field(default=None, min_length=1, description="Kaynak sohbet (sayısal ID, `@kullanıcıadı` veya `me`); `message_id` ile birlikte.")
    message_id: int | None = Field(default=None, ge=1, description="Kaynak mesaj ID'si; `chat` ile birlikte.")
    dest_dir: str = Field(..., min_length=1, description="Hedef dizin (MUTLAK, izinli kök altında; yoksa oluşturulur).")
    filename: str | None = Field(
        default=None, min_length=1, max_length=255, description="Güvenli tek dosya adı (yol ayırıcı/`..` yok); yoksa belge adı veya `telegram_<chat>_<msg>.<uzantı>`."
    )
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, description="1..128 karakter; `(account, 'download', key)` kapsamında idempotent."
    )


WebhookEvent = Literal["job.done", "job.failed", "job.canceled"]
DEFAULT_WEBHOOK_EVENTS: tuple[str, ...] = ("job.done", "job.failed", "job.canceled")


class WebhookCreateRequest(BaseModel):
    """`POST /v1/webhooks` istek gövdesi (CONTRACT §16.1)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "url": "http://127.0.0.1:9000/hook",
                "events": ["job.done", "job.failed", "job.canceled"],
                "account": None,
                "enabled": True,
            }
        },
    )

    url: str = Field(..., min_length=1, max_length=2048, description="`http://` veya `https://`; host zorunlu.")
    events: list[WebhookEvent] = Field(
        default_factory=lambda: list(DEFAULT_WEBHOOK_EVENTS), description="Olay alt kümesi; varsayılan üçü."
    )
    secret: str | None = Field(
        default=None, min_length=8, max_length=512, description="HMAC-SHA256 sırrı (>=8 karakter); yoksa 24 byte hex üretilir. Yalnız oluşturmada düz döner."
    )
    account: str | None = Field(default=None, description="Hesap id'si; `null` = tüm hesaplar; bilinmeyen hesap 404 `ACCOUNT_UNKNOWN`.")
    enabled: bool = Field(default=True, description="`false` ise olay üretilmez (DELETE yok; devre dışı bırakma).")

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        return validate_webhook_url(value)


class WebhookUpdateRequest(BaseModel):
    """`PATCH /v1/webhooks/{webhook_id}` istek gövdesi; en az bir alan zorunlu (DELETE yok)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"enabled": False}},
    )

    url: str | None = Field(default=None, min_length=1, max_length=2048, description="Yeni URL (`http`/`https`).")
    events: list[WebhookEvent] | None = Field(default=None, description="Yeni olay alt kümesi.")
    secret: str | None = Field(default=None, min_length=8, max_length=512, description="Yeni sır (>=8 karakter).")
    account: str | None = Field(default=None, description="Hesap id'si; `null` = tüm hesaplar.")
    enabled: bool | None = Field(default=None, description="`false` = devre dışı; `true` = etkin.")

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return validate_webhook_url(value)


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
    kind: Literal["upload", "send_message", "download"]
    account: str
    status: Literal["queued", "running", "uploading", "sending", "downloading", "done", "failed", "canceled"]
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


# --------------------------------------------------------------------------- forum konuları (topic)
class TopicItem(BaseModel):
    """Forum grubundaki tek konu (`messages.ForumTopic`; `ForumTopicDeleted` atlanır)."""

    id: int
    title: str
    top_message: int = Field(description="Konunun en üst/ilk mesaj ID'si.")
    unread_count: int = 0
    closed: bool = False
    pinned: bool = False
    hidden: bool = False
    date: str | None = Field(default=None, description="ISO-8601 UTC; yoksa `null`.")
    icon_color: int = 0


class TopicsData(BaseModel):
    chat: ChatProfile
    items: list[TopicItem]
    count: int = Field(
        description="Telegram'ın toplam konu sayısı; `items` General (id=1) dahil olabildiği için `len(items)` ile farklı olabilir."
    )


class TopicsEnvelope(BaseModel):
    ok: bool = True
    data: TopicsData
    request_id: str


class TopicDetailData(BaseModel):
    chat: ChatProfile
    topic: TopicItem


class TopicDetailEnvelope(BaseModel):
    ok: bool = True
    data: TopicDetailData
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
    duration: float | None = Field(default=None, description="Medya süresi (saniye; video/audio; yoksa null).")
    width: int | None = Field(default=None, description="Video genişliği (piksel; yoksa null).")
    height: int | None = Field(default=None, description="Video yüksekliği (piksel; yoksa null).")
    has_video_attribute: bool = Field(default=False, description="`DocumentAttributeVideo` var mı?")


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


# --------------------------------------------------------------------------- arama (§13)
class SearchChatBrief(BaseModel):
    """Arama öğesindeki sohbet özeti."""

    id: int
    title: str
    type: Literal["user", "bot", "group", "supergroup", "channel"]
    username: str | None = None


class SearchScope(BaseModel):
    """Arama kapsamı."""

    model_config = ConfigDict(populate_by_name=True)
    global_: bool = Field(alias="global", description="`true` ise sohbet filtresi yok (tüm sohbetler).")
    chat: ChatProfile | None = None
    topic: int | None = None


class SearchItem(BaseModel):
    """Tek arama sonucu: sohbet özeti + `MessageItem`."""

    chat: SearchChatBrief
    message: MessageItem


class SearchData(BaseModel):
    query: str
    scope: SearchScope
    items: list[SearchItem]
    count: int


class SearchEnvelope(BaseModel):
    ok: bool = True
    data: SearchData
    request_id: str


# --------------------------------------------------------------------------- mükerrer ön kontrol (§14)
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


# --------------------------------------------------------------------------- webhook'lar (§16)
class WebhookItem(BaseModel):
    """Maskeli webhook kaydı (`secret` yok; `secret_set` her zaman true)."""

    id: str
    url: str
    events: list[WebhookEvent]
    account: str | None = None
    enabled: bool = True
    secret_set: bool = True
    created_at: str
    updated_at: str


class WebhookCreateData(WebhookItem):
    """Oluşturma yanıtı: düz `secret` yalnız burada döner."""

    secret: str = Field(description="HMAC-SHA256 sırrı (düz metin; yalnız `POST /v1/webhooks` yanıtında).")


class WebhookListData(BaseModel):
    items: list[WebhookItem]
    count: int


class WebhookEnvelope(BaseModel):
    ok: bool = True
    data: WebhookItem
    request_id: str


class WebhookCreateEnvelope(BaseModel):
    ok: bool = True
    data: WebhookCreateData
    request_id: str


class WebhookListEnvelope(BaseModel):
    ok: bool = True
    data: WebhookListData
    request_id: str


class WebhookTestData(BaseModel):
    delivered: bool
    status_code: int | None = None
    error: str | None = None
    duration_ms: int
    event: Literal["webhook.test"] = "webhook.test"
    delivery_id: str


class WebhookTestEnvelope(BaseModel):
    ok: bool = True
    data: WebhookTestData
    request_id: str


class WebhookDeliveryItem(BaseModel):
    id: str
    event: str
    job_id: str | None = None
    status: Literal["pending", "delivered", "failed"]
    attempts: int = 0
    last_status_code: int | None = None
    last_error: str | None = None
    created_at: str
    delivered_at: str | None = None


class WebhookDeliveriesData(BaseModel):
    items: list[WebhookDeliveryItem]
    count: int


class WebhookDeliveriesEnvelope(BaseModel):
    ok: bool = True
    data: WebhookDeliveriesData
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
