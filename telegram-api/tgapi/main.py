"""FastAPI uygulaması: TG AI Panel uçları, zarf, request_id middleware, yaşam döngüsü.

Uçlar (CONTRACT §4.4):
  GET  /v1/health (anahtarsız), GET /v1/accounts, GET /v1/accounts/{account},
  POST /v1/uploads, POST /v1/messages, GET /v1/jobs, GET /v1/jobs/{id},
  GET  /v1/jobs/{id}/wait, POST /v1/jobs/{id}/cancel, POST /v1/jobs/{id}/retry,
  GET  /v1/chats, GET /v1/chats/{chat}, GET /v1/chats/{chat}/topics,
  GET  /v1/chats/{chat}/topics/{topic_id}, GET /v1/messages (+ `topic` filtresi).
Tüm yanıtlar `{ok, data, request_id}` / `{ok:false, error:{...}, request_id}` zarfındadır.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Body, Depends, FastAPI, Path, Query, Request, Security
from fastapi.encoders import jsonable_encoder
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, StreamingResponse

from . import upload_engine
from .api.schemas.album import AlbumRequest
from .api.schemas.chat import (
    ChatProfileEnvelope,
    ChatsEnvelope,
    MessagesEnvelope,
    TopicDetailEnvelope,
    TopicsEnvelope,
)
from .api.schemas.common import (
    AccountProfileEnvelope,
    AccountsEnvelope,
    ErrorEnvelope,
    HealthEnvelope,
    JOB_ERROR_RESPONSES,
)
from .api.schemas.download import DownloadRequest
from .api.schemas.forward import ForwardRequest
from .api.schemas.job import JobEnvelope, JobsEnvelope, RetryRequest, WaitEnvelope
from .api.schemas.message import MessageRequest
from .api.schemas.precheck import PrecheckEnvelope, PrecheckRequest
from .api.schemas.search import SearchEnvelope
from .api.schemas.upload import UploadRequest
from .api.schemas.webhook import (
    WebhookCreateEnvelope,
    WebhookCreateRequest,
    WebhookDeliveriesEnvelope,
    WebhookEnvelope,
    WebhookListEnvelope,
    WebhookTestEnvelope,
    WebhookUpdateRequest,
)
from .app.error_handlers import register_exception_handlers
from .config.settings import VERSION, Config, load_config
from .domain.constants import ALL_STATUSES, TERMINAL_STATUSES
from .domain.envelopes import error_envelope, ok_envelope
from .domain.errors import ApiError
from .domain.filenames import validate_download_filename
from .domain.links import parse_message_link
from .domain.targets import normalize_target
from .domain.time import utc_now
from .persistence.database import Database
from .persistence.repositories import Repositories, default_progress
from .security import auth, request_ids
from .security.paths import resolve_allowed_path, validate_dest_dir, validate_file_path, validate_thumbnail_path
from .services import precheck_service
from .telegram_manager import TelegramManager
from .webhooks import WebhookDispatcher, public_webhook
from .worker import JobWorker

logger = logging.getLogger("tgapi")

_VALID_KINDS = ("upload", "send_message", "download", "forward", "album")

API_DESCRIPTION = """\
Telegram kullanıcı hesabı için yüksek hızlı dosya yükleme + mesaj/sohbet yönetimi API'si.

- **Kimlik doğrulama:** `/v1/health`, `/docs`, `/redoc`, `/openapi.json` dışındaki tüm uçlar
  `X-API-Key: <key>` veya `Authorization: Bearer <key>` ister.
- **Zarf:** Başarılı yanıt `{ok:true, data, request_id}`; hata `{ok:false, error:{code,message,retryable,details?}, request_id}`.
- **Async job modeli:** `POST /v1/uploads` ve `POST /v1/messages` 202 ile job döner
  (`queued → running → uploading → sending → done/failed/canceled`); `GET /v1/jobs/{id}/wait` ile beklenir.
- **Silme yoktur:** v0.1'de hiçbir silme ucu yoktur; `delete_messages` çağrılmaz.
- **Güvenlik:** `file_path` mutlak olmalı ve `TGAPI_ALLOWED_ROOTS` altında bulunmalıdır
  (`resolve()` + symlink kontrolü). Yalnızca yerel dosya yolu kabul edilir.
- **İdempotency:** `idempotency_key` kapsamı `(account, kind, key)`; aynı istek → mevcut job 200 +
  `X-Idempotent-Replay: true`; farklı istek → 409 `IDEMPOTENCY_CONFLICT`.
"""


# --------------------------------------------------------------------------- yardımcılar
def _configure_logging() -> None:
    """tgapi loglarını INFO seviyesinde yapılandırır; Telethon gürültüsünü kısar."""
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("tgapi").setLevel(logging.INFO)
    for name in ("telethon", "telethon.client", "telethon.network", "telethon.session", "telethon.extensions"):
        logging.getLogger(name).setLevel(logging.WARNING)


def _rid(request: Request) -> str:
    return str(getattr(request.state, "request_id", "req_unknown"))


def _ok(
    request: Request,
    data: Any,
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Zarf içinde başarı yanıtı döner."""
    payload = jsonable_encoder(ok_envelope(data, _rid(request)))
    return JSONResponse(status_code=status_code, content=payload, headers=headers)


def _components(request: Request) -> tuple[Config, Repositories | None, TelegramManager, JobWorker]:
    state = request.app.state
    return state.config, state.repos, state.manager, state.worker


def _request_hash(request_summary: dict[str, Any]) -> str:
    """Normalize edilmiş istek özetinin sha256'sı (idempotency karşılaştırması)."""
    canonical = json.dumps(request_summary, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_webhook_account(manager: TelegramManager, raw: Any) -> str | None:
    """Webhook `account` alanı: `None` = tüm hesaplar; bilinmeyen hesap 404 `ACCOUNT_UNKNOWN`."""
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        raise ApiError("VALIDATION_ERROR", "account boş olamaz; `null` = tüm hesaplar.", 422, details={"field": "account"})
    if not manager.is_known(value):
        raise ApiError(
            "ACCOUNT_UNKNOWN",
            f"Bilinmeyen hesap: {value!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
            404,
            details={"accounts": manager.account_ids()},
        )
    return value


def _normalize_upload(
    config: Config, manager: TelegramManager, account: str, body: UploadRequest
) -> tuple[dict[str, Any], str | None]:
    """Upload gövdesini normalize eder; `(request_summary, explicit_thumbnail_path)` döner.

    Varsayılanlar doldurulur; `dry_run=true` ise `target` ve `topic` yok sayılır (null).
    Yol izinli kök dışındaysa `PATH_NOT_ALLOWED`; varlık/dizin/boş kontrolü idempotency
    sorgusundan sonra yapılır (replay dosya silinmiş olsa bile çalışsın).
    """
    dry_run = bool(body.dry_run)
    resolved = resolve_allowed_path(
        str(body.file_path), config.allowed_roots, field="file_path", require_exists=False
    )
    target: str | None
    topic: int | None
    reply_to_message_id: int | None
    if dry_run:
        target = None
        topic = None
        reply_to_message_id = None
    else:
        target_raw = (body.target or "").strip()
        if not target_raw:
            raise ApiError(
                "VALIDATION_ERROR",
                "target zorunlu (dry_run=false iken): sayısal ID, @kullanıcıadı veya 'me'.",
                422,
                details={"field": "target"},
            )
        target = normalize_target(target_raw)
        topic = int(body.topic) if body.topic is not None else None
        reply_to_message_id = int(body.reply_to_message_id) if body.reply_to_message_id is not None else None

    thumb_raw = str(body.thumbnail if body.thumbnail is not None else "auto").strip()
    explicit_thumb: str | None = None
    if thumb_raw in ("auto", "none"):
        thumb_norm = thumb_raw
    else:
        thumb_resolved = resolve_allowed_path(
            thumb_raw, config.allowed_roots, field="thumbnail", require_exists=False
        )
        thumb_norm = str(thumb_resolved)
        explicit_thumb = thumb_norm

    concurrency = int(body.concurrency) if body.concurrency is not None else int(config.default_concurrency)
    request_summary: dict[str, Any] = {
        "account": account,
        "file_path": str(resolved),
        "target": target,
        "topic": topic,
        "reply_to_message_id": reply_to_message_id,
        "precheck": bool(body.precheck),
        "caption": body.caption or "",
        "parse_mode": body.parse_mode,
        "as": body.as_mode,
        "supports_streaming": bool(body.supports_streaming),
        "thumbnail": thumb_norm,
        "concurrency": concurrency,
        "part_size_kb": int(body.part_size_kb),
        "dry_run": dry_run,
    }
    return request_summary, explicit_thumb


def _normalize_album(
    config: Config, account: str, body: AlbumRequest
) -> tuple[dict[str, Any], list[tuple[int, str]]]:
    """Albüm gövdesini normalize eder; `(request_summary, explicit_thumbnails)` döner.

    Her öğe için `file_path`/`thumbnail` izinli kök kontrolünden (varlık kontrolü
    olmadan; idempotency replay dosya silinmiş olsa bile çalışsın) geçirilir ve
    varsayılanlar doldurulur. Varlık/dizin/boş dosya kontrolleri `create_album`
    içinde idempotency sorgusundan sonra yapılır (upload ile aynı kalıp).
    """
    target = normalize_target(body.target)
    topic = int(body.topic) if body.topic is not None else None
    reply_to_message_id = int(body.reply_to_message_id) if body.reply_to_message_id is not None else None
    concurrency = int(body.concurrency) if body.concurrency is not None else int(config.default_concurrency)
    items: list[dict[str, Any]] = []
    explicit_thumbs: list[tuple[int, str]] = []
    for idx, item in enumerate(body.items):
        resolved = resolve_allowed_path(
            str(item.file_path),
            config.allowed_roots,
            field=f"items[{idx}].file_path",
            require_exists=False,
        )
        thumb_raw = str(item.thumbnail if item.thumbnail is not None else "auto").strip()
        if thumb_raw in ("auto", "none"):
            thumb_norm = thumb_raw
        else:
            thumb_resolved = resolve_allowed_path(
                thumb_raw,
                config.allowed_roots,
                field=f"items[{idx}].thumbnail",
                require_exists=False,
            )
            thumb_norm = str(thumb_resolved)
            explicit_thumbs.append((idx, thumb_norm))
        items.append(
            {
                "file_path": str(resolved),
                "caption": item.caption or "",
                "parse_mode": item.parse_mode,
                "as": item.as_mode,
                "supports_streaming": bool(item.supports_streaming),
                "thumbnail": thumb_norm,
            }
        )
    request_summary: dict[str, Any] = {
        "account": account,
        "target": target,
        "topic": topic,
        "reply_to_message_id": reply_to_message_id,
        "silent": bool(body.silent),
        "part_size_kb": int(body.part_size_kb),
        "concurrency": concurrency,
        "items": items,
    }
    return request_summary, explicit_thumbs


# --------------------------------------------------------------------------- yaşam döngüsü
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Uygulama başlangıcı: DB, manager, worker, restart kurtarma; kapanışta temiz durdurma."""
    _configure_logging()
    config: Config = app.state.config
    database = Database(config.data_dir / "tgapi.sqlite3")
    database.init()
    repos = Repositories(database)
    manager = TelegramManager(config)
    dispatcher = WebhookDispatcher(repos.webhooks, repos.deliveries, repos.jobs)
    worker = JobWorker(
        config,
        repos.jobs,
        repos.upload_hashes,
        manager,
        on_job_terminal=dispatcher.notify_job_terminal,
    )
    app.state.repos = repos
    app.state.manager = manager
    app.state.worker = worker
    app.state.dispatcher = dispatcher
    app.state.started_at = time.time()
    try:
        recovery = repos.jobs.recover_on_startup()
        if recovery["recovered"]:
            logger.warning(
                "Restart kurtarma: %d yarıda kalan job 'failed' + SERVER_RESTARTED yapıldı.",
                recovery["recovered"],
            )
        await dispatcher.start()
        worker.start()
        logger.info(
            "TG AI Panel v%s hazır | hesaplar=%s | varsayılan=%s | aes=%s | veri=%s",
            VERSION,
            manager.account_ids(),
            manager.default_account,
            upload_engine.aes_backend(),
            config.data_dir,
        )
        yield
    finally:
        logger.info("Kapanış başladı: worker durduruluyor...")
        try:
            await worker.stop()
        except Exception:  # noqa: BLE001
            logger.exception("Worker durdurulurken hata")
        try:
            await dispatcher.stop()
        except Exception:  # noqa: BLE001
            logger.exception("Webhook dispatcher durdurulurken hata")
        try:
            await manager.close_all()
        except Exception:  # noqa: BLE001
            logger.exception("Telegram istemcileri kapatılırken hata")
        database.close()
        app.state.worker = None
        app.state.manager = None
        app.state.dispatcher = None
        app.state.repos = None
        logger.info("Kapanış tamamlandı.")


def create_app(config: Config | None = None) -> FastAPI:
    """FastAPI uygulamasını oluşturur (testlerde özel `Config` verilebilir)."""
    cfg = config or load_config()
    app = FastAPI(
        title="TG AI Panel",
        version=VERSION,
        description=API_DESCRIPTION,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
        openapi_tags=[
            {"name": "health", "description": "Anahtarsız sağlık kontrolü"},
            {"name": "accounts", "description": "Hesap listesi ve profil"},
            {"name": "uploads", "description": "Dosya yükleme job'ları"},
            {"name": "messages", "description": "Metin mesajı job'ları ve mesaj listeleme"},
            {"name": "jobs", "description": "Job durumu, bekleme, iptal, retry"},
            {"name": "chats", "description": "Sohbet/diyalog okuma"},
            {"name": "search", "description": "Tüm sohbetlerde/sohbet içinde arama (salt okunur)"},
            {"name": "downloads", "description": "Medya indirme job'ları"},
            {"name": "forward", "description": "Mesaj iletme (forward) job'ları"},
            {"name": "albums", "description": "Albüm / çoklu dosya (medya grubu) job'ları"},
            {"name": "webhooks", "description": "Webhook kayıtları, test ve teslimat geçmişi"},
            {"name": "events", "description": "Job olayları için SSE akışı"},
        ],
    )
    app.state.config = cfg
    app.state.repos = None
    app.state.manager = None
    app.state.worker = None
    app.state.dispatcher = None
    app.state.started_at = time.time()

    register_exception_handlers(app, logger)

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next: Any) -> Any:
        """`X-Request-ID` üretir/doğrular, yanıt başlığına yazar; beklenmedik hatayı zarflar."""
        rid = request_ids.sanitize_request_id(request.headers.get("X-Request-ID")) or request_ids.generate_request_id()
        request.state.request_id = rid
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Beklenmedik hata [request_id=%s path=%s]: %s", rid, request.url.path, type(exc).__name__)
            body = error_envelope("INTERNAL", "Beklenmedik sunucu hatası.", rid)
            response = JSONResponse(status_code=500, content=jsonable_encoder(body))
        response.headers["X-Request-ID"] = rid
        return response

    # Korumalı uçlar: `require_api_key` doğrulamayı yapar; Security bağımlılıkları
    # OpenAPI'de `securitySchemes` + operation `security` alanlarını üretir.
    router = APIRouter(
        prefix="/v1",
        dependencies=[
            Depends(auth.require_api_key),
            Security(auth.api_key_scheme),
            Security(auth.bearer_scheme),
        ],
    )

    # ------------------------------------------------------------------ health (anahtarsız)
    @app.get(
        "/v1/health",
        response_model=HealthEnvelope,
        tags=["health"],
        summary="Sağlık durumu (API anahtarı gerekmez)",
    )
    async def health(request: Request) -> JSONResponse:
        config, repos, manager, _worker = _components(request)
        counts = repos.jobs.status_counts() if repos is not None else {}
        jobs = {
            "queued": int(counts.get("queued", 0)),
            "running": int(
                counts.get("running", 0)
                + counts.get("uploading", 0)
                + counts.get("sending", 0)
                + counts.get("downloading", 0)
            ),
            "done": int(counts.get("done", 0)),
            "failed": int(counts.get("failed", 0)),
            "canceled": int(counts.get("canceled", 0)),
        }
        data = {
            "name": "TG AI Panel",
            "status": "ok",
            "version": VERSION,
            "time": utc_now(),
            "uptime_s": round(time.time() - float(request.app.state.started_at), 2),
            "aes_backend": upload_engine.aes_backend(),
            "cryptg": upload_engine.cryptg_available(),
            "default_account": manager.default_account if manager is not None else "",
            "accounts": manager.account_ids() if manager is not None else [],
            "jobs": jobs,
        }
        return _ok(request, data)

    # ------------------------------------------------------------------ accounts
    @router.get(
        "/accounts",
        response_model=AccountsEnvelope,
        tags=["accounts"],
        summary="Tanımlı hesapları listele",
        responses=JOB_ERROR_RESPONSES,
    )
    async def list_accounts(request: Request) -> JSONResponse:
        _config, _repos, manager, _worker = _components(request)
        items = manager.accounts_info()
        return _ok(request, {"items": items, "count": len(items)})

    @router.get(
        "/accounts/{account}",
        response_model=AccountProfileEnvelope,
        tags=["accounts"],
        summary="Hesap profili (bağlanır, get_me)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def get_account(account: str, request: Request) -> JSONResponse:
        _config, _repos, manager, _worker = _components(request)
        profile = await manager.profile(account)
        return _ok(request, profile)

    # ------------------------------------------------------------------ uploads
    @router.post(
        "/uploads",
        status_code=202,
        response_model=JobEnvelope,
        tags=["uploads"],
        summary="Upload job'ı oluştur (202; idempotent replay 200)",
        responses={
            200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
            **JOB_ERROR_RESPONSES,
        },
    )
    async def create_upload(body: UploadRequest, request: Request) -> JSONResponse:
        config, repos, manager, worker = _components(request)
        account = manager.default_account if body.account is None else body.account.strip()
        if not manager.is_known(account):
            raise ApiError(
                "ACCOUNT_UNKNOWN",
                f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
                404,
                details={"accounts": manager.account_ids()},
            )
        req, explicit_thumb = _normalize_upload(config, manager, account, body)
        req_hash = _request_hash(req)
        key = body.idempotency_key

        # 1) Idempotency: aynı anahtar + aynı normalize gövde → mevcut job (200 replay).
        if key:
            existing = repos.jobs.find_idempotent(account, "upload", key)
            if existing is not None:
                if existing["request_hash"] == req_hash:
                    return _ok(
                        request,
                        repos.jobs.public_job(existing),
                        status_code=200,
                        headers={"X-Idempotent-Replay": "true"},
                    )
                raise ApiError(
                    "IDEMPOTENCY_CONFLICT",
                    f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                    409,
                    details={"idempotency_key": key, "existing_job_id": existing["id"]},
                )

        # 2) Dosya doğrulama (varlık, dizin, boş) + opsiyonel kapak dosyası.
        path = validate_file_path(req["file_path"], config.allowed_roots)
        if explicit_thumb is not None:
            validate_thumbnail_path(explicit_thumb, config.allowed_roots)
        size = path.stat().st_size
        part_size = int(req["part_size_kb"]) * 1024
        part_count = (size + part_size - 1) // part_size
        # `as=video` için ffprobe zorunlu: geçersizse job oluşturmadan 400 dön.
        if req["as"] == "video" and upload_engine.probe_video(path) is None:
            raise ApiError(
                "VIDEO_METADATA_FAILED",
                f"Video meta verisi okunamadı (ffprobe başarısız): {path.name}. "
                "'as=video' için geçerli bir video dosyası gerekli; 'as=auto' veya 'as=document' deneyin.",
                400,
                details={"file": path.name, "as": "video"},
            )

        # 3) Hesap profili (bağlan + get_me) → max_parts; yetkisizse ACCOUNT_NOT_AUTHORIZED.
        profile = await manager.profile(account)
        max_parts = int(profile["max_parts"])
        if part_count > max_parts:
            max_bytes = max_parts * part_size
            raise ApiError(
                "FILE_TOO_LARGE",
                f"Dosya çok büyük: {part_count} parça > {max_parts} parça sınırı "
                f"({account} hesabı: {'premium' if profile['premium'] else 'non-premium (4000 parça)'}; "
                f"{req['part_size_kb']} KB parça ile en fazla {max_bytes} bayt / {max_bytes // 1048576} MiB).",
                400,
                details={
                    "part_count": part_count,
                    "max_parts": max_parts,
                    "part_size_kb": int(req["part_size_kb"]),
                    "max_file_bytes": max_bytes,
                    "premium": bool(profile["premium"]),
                    "account": account,
                },
            )

        # 4) Gerçek gönderimde hedefi şimdi çöz (geçersizse 400 TARGET_INVALID; job oluşmaz).
        if not req["dry_run"]:
            await manager.resolve_entity(account, req["target"])

        # 4b) `precheck:true` (§14.2): job oluşturmadan önce mükerrer kontrol; eşleşme → 409.
        if req["precheck"] and not req["dry_run"]:
            pre = await precheck_service.run_precheck(
                config=config,
                upload_hashes=repos.upload_hashes,
                manager=manager,
                account=account,
                target=str(req["target"]),
                topic=req["topic"],
                caption=str(req["caption"]),
                file_path=str(req["file_path"]),
                file_hash=None,
                scan_limit=100,
            )
            if pre["matches"]:
                raise ApiError(
                    "DUPLICATE_UPLOAD",
                    f"Mükerrer yükleme: {len(pre['matches'])} eşleşme bulundu (caption/size/name/hash); job oluşturulmadı.",
                    409,
                    retryable=False,
                    details={
                        "matches": pre["matches"],
                        "scanned": pre["scanned"],
                        "target": pre["target"],
                        "topic": pre["topic"],
                        "query": pre["query"],
                    },
                )

        # 5) Job'ı atomik oluştur (yarış durumunda idempotency tekrar uygulanır).
        progress = default_progress(size, part_count)
        job, replayed = repos.jobs.create_or_get_job(
            kind="upload",
            account=account,
            request=req,
            request_hash=req_hash,
            idempotency_key=key,
            progress=progress,
        )
        if job is None:
            existing = repos.jobs.find_idempotent(account, "upload", key or "")
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                409,
                details={"idempotency_key": key, "existing_job_id": existing["id"] if existing else None},
            )
        if replayed:
            return _ok(request, repos.jobs.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        worker.submit(job)
        return _ok(request, repos.jobs.public_job(job), status_code=202)

    @router.post(
        "/uploads/precheck",
        response_model=PrecheckEnvelope,
        tags=["uploads"],
        summary="Mükerrer yükleme ön kontrolü (senkron, salt okunur; job oluşturmaz, mesaj göndermez)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def precheck_upload(body: PrecheckRequest, request: Request) -> JSONResponse:
        config, repos, manager, _worker = _components(request)
        account = manager.default_account if body.account is None else body.account.strip()
        if not manager.is_known(account):
            raise ApiError(
                "ACCOUNT_UNKNOWN",
                f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
                404,
                details={"accounts": manager.account_ids()},
            )
        target = normalize_target(body.target)
        data = await precheck_service.run_precheck(
            config=config,
            upload_hashes=repos.upload_hashes,
            manager=manager,
            account=account,
            target=target,
            topic=int(body.topic) if body.topic is not None else None,
            caption=str(body.caption or ""),
            file_path=body.file_path,
            file_hash=body.hash,
            scan_limit=int(body.scan_limit),
        )
        return _ok(request, data)

    # ------------------------------------------------------------------ messages (POST)
    @router.post(
        "/messages",
        status_code=202,
        response_model=JobEnvelope,
        tags=["messages"],
        summary="Metin mesajı job'ı oluştur (202; idempotent replay 200)",
        responses={
            200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
            **JOB_ERROR_RESPONSES,
        },
    )
    async def create_message(body: MessageRequest, request: Request) -> JSONResponse:
        _config, repos, manager, worker = _components(request)
        account = manager.default_account if body.account is None else body.account.strip()
        if not manager.is_known(account):
            raise ApiError(
                "ACCOUNT_UNKNOWN",
                f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
                404,
                details={"accounts": manager.account_ids()},
            )
        target = normalize_target(body.target)
        req: dict[str, Any] = {
            "account": account,
            "target": target,
            "text": str(body.text),
            "topic": int(body.topic) if body.topic is not None else None,
            "reply_to_message_id": int(body.reply_to_message_id) if body.reply_to_message_id is not None else None,
            "parse_mode": body.parse_mode,
            "silent": bool(body.silent),
        }
        req_hash = _request_hash(req)
        key = body.idempotency_key

        if key:
            existing = repos.jobs.find_idempotent(account, "send_message", key)
            if existing is not None:
                if existing["request_hash"] == req_hash:
                    return _ok(
                        request,
                        repos.jobs.public_job(existing),
                        status_code=200,
                        headers={"X-Idempotent-Replay": "true"},
                    )
                raise ApiError(
                    "IDEMPOTENCY_CONFLICT",
                    f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                    409,
                    details={"idempotency_key": key, "existing_job_id": existing["id"]},
                )

        # Hedefi şimdi çöz: geçersiz hedef 400 TARGET_INVALID; yetkisiz oturum 409.
        await manager.resolve_entity(account, target)

        job, replayed = repos.jobs.create_or_get_job(
            kind="send_message",
            account=account,
            request=req,
            request_hash=req_hash,
            idempotency_key=key,
            progress=default_progress(),
        )
        if job is None:
            existing = repos.jobs.find_idempotent(account, "send_message", key or "")
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                409,
                details={"idempotency_key": key, "existing_job_id": existing["id"] if existing else None},
            )
        if replayed:
            return _ok(request, repos.jobs.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        worker.submit(job)
        return _ok(request, repos.jobs.public_job(job), status_code=202)

    # ------------------------------------------------------------------ downloads (§15)
    @router.post(
        "/downloads",
        status_code=202,
        response_model=JobEnvelope,
        tags=["downloads"],
        summary="Medya indirme job'ı oluştur (202; idempotent replay 200; `kind=download`, durum `downloading`)",
        responses={
            200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
            403: {"model": ErrorEnvelope, "description": "İzin verilmeyen yol (PATH_NOT_ALLOWED)"},
            **JOB_ERROR_RESPONSES,
        },
    )
    async def create_download(body: DownloadRequest, request: Request) -> JSONResponse:
        config, repos, manager, worker = _components(request)
        account = manager.default_account if body.account is None else body.account.strip()
        if not manager.is_known(account):
            raise ApiError(
                "ACCOUNT_UNKNOWN",
                f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
                404,
                details={"accounts": manager.account_ids()},
            )

        link = (body.message_link or "").strip() or None
        chat = (body.chat or "").strip() or None
        msg_id = body.message_id
        if link is not None and (chat is not None or msg_id is not None):
            raise ApiError(
                "VALIDATION_ERROR",
                "Kaynak için ya `message_link` ya da `chat`+`message_id` verin; ikisi birlikte kullanılamaz.",
                422,
                details={"fields": ["message_link", "chat", "message_id"]},
            )
        source_topic: int | None = None
        if link is None:
            if chat is None and msg_id is None:
                raise ApiError(
                    "VALIDATION_ERROR",
                    "Kaynak gerekli: `message_link` veya `chat`+`message_id`.",
                    422,
                    details={"fields": ["message_link", "chat", "message_id"]},
                )
            if chat is None:
                raise ApiError("VALIDATION_ERROR", "`chat` zorunlu (`message_id` ile birlikte).", 422, details={"field": "chat"})
            if msg_id is None:
                raise ApiError("VALIDATION_ERROR", "`message_id` zorunlu (`chat` ile birlikte).", 422, details={"field": "message_id"})
            chat_target = normalize_target(chat)
            source_msg = int(msg_id)
        else:
            parsed = parse_message_link(link)
            chat_target = parsed["chat"]
            source_msg = int(parsed["message_id"])
            source_topic = parsed["topic"]

        dest_dir = validate_dest_dir(body.dest_dir, config.allowed_roots, create=True)
        filename = validate_download_filename(body.filename)
        req: dict[str, Any] = {
            "account": account,
            "message_link": link,
            "chat": chat_target,
            "message_id": source_msg,
            "topic": source_topic,
            "dest_dir": str(dest_dir),
            "filename": filename,
        }
        req_hash = _request_hash(req)
        key = body.idempotency_key

        if key:
            existing = repos.jobs.find_idempotent(account, "download", key)
            if existing is not None:
                if existing["request_hash"] == req_hash:
                    return _ok(
                        request,
                        repos.jobs.public_job(existing),
                        status_code=200,
                        headers={"X-Idempotent-Replay": "true"},
                    )
                raise ApiError(
                    "IDEMPOTENCY_CONFLICT",
                    f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                    409,
                    details={"idempotency_key": key, "existing_job_id": existing["id"]},
                )

        job, replayed = repos.jobs.create_or_get_job(
            kind="download",
            account=account,
            request=req,
            request_hash=req_hash,
            idempotency_key=key,
            progress=default_progress(),
        )
        if job is None:
            existing = repos.jobs.find_idempotent(account, "download", key or "")
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                409,
                details={"idempotency_key": key, "existing_job_id": existing["id"] if existing else None},
            )
        if replayed:
            return _ok(request, repos.jobs.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        worker.submit(job)
        return _ok(request, repos.jobs.public_job(job), status_code=202)

    # ------------------------------------------------------------------ forward (§18)
    @router.post(
        "/forward",
        status_code=202,
        response_model=JobEnvelope,
        tags=["forward"],
        summary="Mesajı Telegram forward'ı olarak ilet (202; idempotent replay 200; `kind=forward`)",
        responses={
            200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
            **JOB_ERROR_RESPONSES,
        },
    )
    async def create_forward(body: ForwardRequest, request: Request) -> JSONResponse:
        _config, repos, manager, worker = _components(request)
        account = manager.default_account if body.account is None else body.account.strip()
        if not manager.is_known(account):
            raise ApiError(
                "ACCOUNT_UNKNOWN",
                f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
                404,
                details={"accounts": manager.account_ids()},
            )

        link = (body.message_link or "").strip() or None
        chat = (body.chat or "").strip() or None
        msg_id = body.message_id
        if link is not None and (chat is not None or msg_id is not None):
            raise ApiError(
                "VALIDATION_ERROR",
                "Kaynak için ya `message_link` ya da `chat`+`message_id` verin; ikisi birlikte kullanılamaz.",
                422,
                details={"fields": ["message_link", "chat", "message_id"]},
            )
        source_topic: int | None = None
        if link is None:
            if chat is None and msg_id is None:
                raise ApiError(
                    "VALIDATION_ERROR",
                    "Kaynak gerekli: `message_link` veya `chat`+`message_id`.",
                    422,
                    details={"fields": ["message_link", "chat", "message_id"]},
                )
            if chat is None:
                raise ApiError("VALIDATION_ERROR", "`chat` zorunlu (`message_id` ile birlikte).", 422, details={"field": "chat"})
            if msg_id is None:
                raise ApiError("VALIDATION_ERROR", "`message_id` zorunlu (`chat` ile birlikte).", 422, details={"field": "message_id"})
            chat_target = normalize_target(chat)
            source_msg = int(msg_id)
        else:
            parsed = parse_message_link(link)
            chat_target = parsed["chat"]
            source_msg = int(parsed["message_id"])
            source_topic = parsed["topic"]

        target = normalize_target(body.target)
        req: dict[str, Any] = {
            "account": account,
            "message_link": link,
            "chat": chat_target,
            "message_id": source_msg,
            "source_topic": source_topic,
            "target": target,
            "topic": int(body.topic) if body.topic is not None else None,
            "hide_author": bool(body.hide_author),
            "drop_media_captions": bool(body.drop_media_captions),
        }
        req_hash = _request_hash(req)
        key = body.idempotency_key

        if key:
            existing = repos.jobs.find_idempotent(account, "forward", key)
            if existing is not None:
                if existing["request_hash"] == req_hash:
                    return _ok(
                        request,
                        repos.jobs.public_job(existing),
                        status_code=200,
                        headers={"X-Idempotent-Replay": "true"},
                    )
                raise ApiError(
                    "IDEMPOTENCY_CONFLICT",
                    f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                    409,
                    details={"idempotency_key": key, "existing_job_id": existing["id"]},
                )

        # Hedefi şimdi çöz: geçersiz hedef 400 TARGET_INVALID; yetkisiz oturum 409.
        await manager.resolve_entity(account, target)

        job, replayed = repos.jobs.create_or_get_job(
            kind="forward",
            account=account,
            request=req,
            request_hash=req_hash,
            idempotency_key=key,
            progress=default_progress(),
        )
        if job is None:
            existing = repos.jobs.find_idempotent(account, "forward", key or "")
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                409,
                details={"idempotency_key": key, "existing_job_id": existing["id"] if existing else None},
            )
        if replayed:
            return _ok(request, repos.jobs.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        worker.submit(job)
        return _ok(request, repos.jobs.public_job(job), status_code=202)

    # ------------------------------------------------------------------ albums (§19)
    @router.post(
        "/albums",
        status_code=202,
        response_model=JobEnvelope,
        tags=["albums"],
        summary="Albüm / çoklu dosya gönder (1..10 öğe; aynı medya sınıfı tek grupta birleşir, karışık sınıf ayrı ardışık koşulara bölünür (§19.1); 202; idempotent replay 200; `kind=album`)",
        responses={
            200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
            **JOB_ERROR_RESPONSES,
        },
    )
    async def create_album(body: AlbumRequest, request: Request) -> JSONResponse:
        config, repos, manager, worker = _components(request)
        account = manager.default_account if body.account is None else body.account.strip()
        if not manager.is_known(account):
            raise ApiError(
                "ACCOUNT_UNKNOWN",
                f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
                404,
                details={"accounts": manager.account_ids()},
            )
        req, explicit_thumbs = _normalize_album(config, account, body)
        req_hash = _request_hash(req)
        key = body.idempotency_key

        # 1) Idempotency: aynı anahtar + aynı normalize gövde → mevcut job (200 replay).
        if key:
            existing = repos.jobs.find_idempotent(account, "album", key)
            if existing is not None:
                if existing["request_hash"] == req_hash:
                    return _ok(
                        request,
                        repos.jobs.public_job(existing),
                        status_code=200,
                        headers={"X-Idempotent-Replay": "true"},
                    )
                raise ApiError(
                    "IDEMPOTENCY_CONFLICT",
                    f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                    409,
                    details={"idempotency_key": key, "existing_job_id": existing["id"]},
                )

        # 2) Dosya doğrulama (varlık, dizin, boş) + açık kapak dosyaları.
        paths = [validate_file_path(str(item["file_path"]), config.allowed_roots) for item in req["items"]]
        for _idx, thumb_path in explicit_thumbs:
            validate_thumbnail_path(thumb_path, config.allowed_roots)
        part_size_kb = int(req["part_size_kb"])
        part_size = part_size_kb * 1024
        sizes = [path.stat().st_size for path in paths]
        part_counts = [(size + part_size - 1) // part_size for size in sizes]
        # `as=video` için ffprobe zorunlu: geçersizse job oluşturmadan 400 dön (upload kalıbı).
        for idx, (item, path) in enumerate(zip(req["items"], paths)):
            if item["as"] == "video" and upload_engine.probe_video(path) is None:
                raise ApiError(
                    "VIDEO_METADATA_FAILED",
                    f"Video meta verisi okunamadı (ffprobe başarısız): {path.name} (items[{idx}]). "
                    "'as=video' için geçerli bir video dosyası gerekli; 'as=auto' veya 'as=document' deneyin.",
                    400,
                    details={"file": path.name, "as": "video", "index": idx},
                )

        # 3) Hesap profili (bağlan + get_me) → max_parts; yetkisizse ACCOUNT_NOT_AUTHORIZED.
        profile = await manager.profile(account)
        max_parts = int(profile["max_parts"])
        for idx, (size, part_count) in enumerate(zip(sizes, part_counts)):
            if part_count > max_parts:
                max_bytes = max_parts * part_size
                raise ApiError(
                    "FILE_TOO_LARGE",
                    f"Dosya çok büyük: items[{idx}] {part_count} parça > {max_parts} parça sınırı "
                    f"({account} hesabı: {'premium' if profile['premium'] else 'non-premium (4000 parça)'}; "
                    f"{part_size_kb} KB parça ile en fazla {max_bytes} bayt / {max_bytes // 1048576} MiB).",
                    400,
                    details={
                        "index": idx,
                        "file": paths[idx].name,
                        "size": int(size),
                        "part_count": int(part_count),
                        "max_parts": max_parts,
                        "part_size_kb": part_size_kb,
                        "max_file_bytes": max_bytes,
                        "premium": bool(profile["premium"]),
                        "account": account,
                    },
                )

        # 4) Hedefi şimdi çöz (geçersizse 400 TARGET_INVALID; yetkisiz oturum 409; job oluşmaz).
        await manager.resolve_entity(account, req["target"])

        # 5) Job'ı atomik oluştur (yarış durumunda idempotency tekrar uygulanır).
        progress = default_progress(sum(sizes), sum(part_counts))
        job, replayed = repos.jobs.create_or_get_job(
            kind="album",
            account=account,
            request=req,
            request_hash=req_hash,
            idempotency_key=key,
            progress=progress,
        )
        if job is None:
            existing = repos.jobs.find_idempotent(account, "album", key or "")
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                409,
                details={"idempotency_key": key, "existing_job_id": existing["id"] if existing else None},
            )
        if replayed:
            return _ok(request, repos.jobs.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        worker.submit(job)
        return _ok(request, repos.jobs.public_job(job), status_code=202)

    # ------------------------------------------------------------------ jobs
    @router.get(
        "/jobs",
        response_model=JobsEnvelope,
        tags=["jobs"],
        summary="Job'ları listele (filtre: account, status, kind, limit, offset)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def list_jobs(
        request: Request,
        account: str | None = Query(default=None, description="Hesap id'si filtresi."),
        status: str | None = Query(default=None, description="Durum filtresi: queued|running|uploading|sending|done|failed|canceled."),
        kind: str | None = Query(default=None, description="Tür filtresi: upload|send_message|download|forward|album."),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> JSONResponse:
        _config, repos, _manager, _worker = _components(request)
        if status is not None and status not in ALL_STATUSES:
            raise ApiError(
                "VALIDATION_ERROR",
                f"Geçersiz status: {status!r}. Geçerli değerler: {', '.join(ALL_STATUSES)}",
                422,
                details={"field": "status", "allowed": list(ALL_STATUSES)},
            )
        if kind is not None and kind not in _VALID_KINDS:
            raise ApiError(
                "VALIDATION_ERROR",
                f"Geçersiz kind: {kind!r}. Geçerli değerler: {', '.join(_VALID_KINDS)}",
                422,
                details={"field": "kind", "allowed": list(_VALID_KINDS)},
            )
        account_filter = account.strip() if account and account.strip() else None
        items, total = repos.jobs.list_jobs(account=account_filter, status=status, kind=kind, limit=limit, offset=offset)
        return _ok(
            request,
            {
                "items": [repos.jobs.public_job(job) for job in items],
                "count": len(items),
                "total": total,
                "limit": limit,
                "offset": offset,
            },
        )

    @router.get(
        "/jobs/{job_id}",
        response_model=JobEnvelope,
        tags=["jobs"],
        summary="Job durumunu getir",
        responses=JOB_ERROR_RESPONSES,
    )
    async def get_job(job_id: str, request: Request) -> JSONResponse:
        _config, repos, _manager, _worker = _components(request)
        job = repos.jobs.get_job(job_id)
        if job is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404, details={"job_id": job_id})
        return _ok(request, repos.jobs.public_job(job))

    @router.get(
        "/jobs/{job_id}/wait",
        response_model=WaitEnvelope,
        tags=["jobs"],
        summary="Job terminal olana kadar bekle (timeout işi başarısız yapmaz)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def wait_job(
        job_id: str,
        request: Request,
        timeout_seconds: float = Query(default=60.0, ge=0, le=600, description="0..600 sn; varsayılan 60."),
    ) -> JSONResponse:
        _config, _repos, _manager, worker = _components(request)
        result = await worker.wait(job_id, timeout_seconds=timeout_seconds)
        return _ok(
            request,
            {"job": _repos.jobs.public_job(result["job"]), "timed_out": bool(result["timed_out"])},
        )

    @router.post(
        "/jobs/{job_id}/cancel",
        response_model=JobEnvelope,
        tags=["jobs"],
        summary="Job'ı iptal et (queued → anında; aktif → parça bitince; mesaj gönderilmez)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def cancel_job(job_id: str, request: Request) -> JSONResponse:
        _config, repos, _manager, worker = _components(request)
        job = await worker.cancel(job_id)
        return _ok(request, repos.jobs.public_job(job), status_code=200)

    @router.post(
        "/jobs/{job_id}/retry",
        status_code=202,
        response_model=JobEnvelope,
        tags=["jobs"],
        summary="failed/canceled job için aynı istekle yeni job oluştur",
        responses={
            200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut retry job'ı"},
            **JOB_ERROR_RESPONSES,
        },
    )
    async def retry_job(
        job_id: str,
        request: Request,
        body: RetryRequest | None = Body(default=None),
    ) -> JSONResponse:
        _config, repos, _manager, worker = _components(request)
        idempotency_key = body.idempotency_key if body is not None else None
        job, replayed = await worker.retry(job_id, idempotency_key=idempotency_key)
        if replayed:
            return _ok(request, repos.jobs.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        return _ok(request, repos.jobs.public_job(job), status_code=202)

    # ------------------------------------------------------------------ chats
    @router.get(
        "/chats",
        response_model=ChatsEnvelope,
        tags=["chats"],
        summary="Diyalog listesi (limit 1..100, vars. 30; query başlık/kullanıcıadı filtresi)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def list_chats(
        request: Request,
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
        limit: int = Query(default=30, ge=1, le=100),
        query: str | None = Query(default=None, description="Başlık/kullanıcıadı içinde arama."),
    ) -> JSONResponse:
        _config, _repos, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        items = await manager.get_dialogs(account_id, limit=limit, query=query)
        return _ok(request, {"items": items, "count": len(items)})

    @router.get(
        "/chats/{chat}",
        response_model=ChatProfileEnvelope,
        tags=["chats"],
        summary="Sohbeti çözümle (ID, @kullanıcıadı veya 'me')",
        responses=JOB_ERROR_RESPONSES,
    )
    async def get_chat(
        chat: str,
        request: Request,
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
    ) -> JSONResponse:
        _config, _repos, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        data = await manager.get_chat(account_id, chat)
        return _ok(request, data)

    # ------------------------------------------------------------------ forum konuları (topic)
    @router.get(
        "/chats/{chat}/topics",
        response_model=TopicsEnvelope,
        tags=["chats"],
        summary="Forum grubunun konularını listele (salt okunur; limit 1..100, vars. 50)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def list_topics(
        chat: str,
        request: Request,
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
        limit: int = Query(default=50, ge=1, le=100, description="Konu sayısı (1..100)."),
        q: str | None = Query(default=None, description="Konu başlığı araması; boşsa yok."),
    ) -> JSONResponse:
        _config, _repos, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        data = await manager.get_forum_topics(account_id, chat, limit=limit, q=q)
        return _ok(request, data)

    @router.get(
        "/chats/{chat}/topics/{topic_id}",
        response_model=TopicDetailEnvelope,
        tags=["chats"],
        summary="Forum grubunda tek konuyu getir (salt okunur; topic_id >= 1)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def get_topic(
        chat: str,
        request: Request,
        topic_id: int = Path(..., ge=1, description="Forum konusu (topic) ID'si; >= 1."),
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
    ) -> JSONResponse:
        _config, _repos, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        data = await manager.get_forum_topic(account_id, chat, topic_id)
        return _ok(request, data)

    # ------------------------------------------------------------------ messages (GET)
    @router.get(
        "/messages",
        response_model=MessagesEnvelope,
        tags=["messages"],
        summary="Sohbet mesajlarını listele (salt okunur; limit 1..100, vars. 20)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def list_messages(
        request: Request,
        chat: str = Query(..., min_length=1, description="Sohbet: sayısal ID, @kullanıcıadı veya 'me'."),
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
        limit: int = Query(default=20, ge=1, le=100),
        offset_id: int = Query(default=0, ge=0, description="Bu mesaj ID'sinden daha eski mesajlar."),
        topic: int | None = Query(
            default=None,
            ge=1,
            description="Forum konusu (topic) ID'si; verilirse yalnız o konunun mesajları döner (sohbet forum grubu olmalı).",
        ),
    ) -> JSONResponse:
        _config, _repos, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        items = await manager.get_messages(
            account_id, chat, limit=limit, offset_id=offset_id, topic=topic
        )
        return _ok(request, {"items": items, "count": len(items)})

    # ------------------------------------------------------------------ arama (§13)
    @router.get(
        "/search",
        response_model=SearchEnvelope,
        tags=["search"],
        summary="Mesaj ara: global (tüm sohbetler), sohbet içi veya forum konusu içi (salt okunur)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def search_messages(
        request: Request,
        q: str = Query(..., min_length=1, max_length=200, description="Arama metni (1..200 karakter; boş olamaz)."),
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
        chat: str | None = Query(default=None, description="Sohbet: sayısal ID, @kullanıcıadı veya 'me'; yoksa tüm sohbetlerde (global) arama."),
        topic: int | None = Query(default=None, ge=1, description="Forum konusu ID'si; yalnızca `chat` ile birlikte kullanılabilir."),
        limit: int = Query(default=20, ge=1, le=100, description="Sonuç sayısı (1..100)."),
        offset_id: int = Query(default=0, ge=0, description="Chat aramasında bu mesaj ID'sinden daha eski sonuçlar."),
    ) -> JSONResponse:
        _config, _repos, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        query = q.strip()
        if not query:
            raise ApiError("VALIDATION_ERROR", "q boş olamaz (1..200 karakter).", 422, details={"field": "q"})
        chat_target = (chat or "").strip() or None
        if topic is not None and chat_target is None:
            raise ApiError(
                "VALIDATION_ERROR",
                "`topic` yalnızca `chat` parametresiyle birlikte kullanılabilir.",
                422,
                details={"field": "topic"},
            )
        data = await manager.search_messages(
            account_id,
            query,
            chat=chat_target,
            topic=int(topic) if topic is not None else None,
            limit=limit,
            offset_id=offset_id,
        )
        return _ok(request, data)

    # ------------------------------------------------------------------ webhooks (§16)
    @router.post(
        "/webhooks",
        status_code=201,
        response_model=WebhookCreateEnvelope,
        tags=["webhooks"],
        summary="Webhook kaydı oluştur (201; `secret` yalnız bu yanıtta düz döner; DELETE ucu yok)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def create_webhook(body: WebhookCreateRequest, request: Request) -> JSONResponse:
        _config, repos, manager, _worker = _components(request)
        account = _validate_webhook_account(manager, body.account)
        events = list(dict.fromkeys(body.events))
        secret = body.secret if body.secret is not None else secrets.token_hex(24)
        row = repos.webhooks.create_webhook(
            url=body.url,
            events=events,
            account=account,
            secret=secret,
            enabled=bool(body.enabled),
        )
        return _ok(request, public_webhook(row, include_secret=True), status_code=201)

    @router.get(
        "/webhooks",
        response_model=WebhookListEnvelope,
        tags=["webhooks"],
        summary="Webhook'ları listele (secret gizli; `secret_set: true`)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def list_webhooks(request: Request) -> JSONResponse:
        _config, repos, _manager, _worker = _components(request)
        items = [public_webhook(row) for row in repos.webhooks.list_webhooks()]
        return _ok(request, {"items": items, "count": len(items)})

    @router.get(
        "/webhooks/{webhook_id}",
        response_model=WebhookEnvelope,
        tags=["webhooks"],
        summary="Tek webhook getir (secret gizli)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def get_webhook(webhook_id: str, request: Request) -> JSONResponse:
        _config, repos, _manager, _worker = _components(request)
        row = repos.webhooks.get_webhook(webhook_id)
        if row is None:
            raise ApiError("NOT_FOUND", f"Webhook bulunamadı: {webhook_id}", 404, details={"webhook_id": webhook_id})
        return _ok(request, public_webhook(row))

    @router.patch(
        "/webhooks/{webhook_id}",
        response_model=WebhookEnvelope,
        tags=["webhooks"],
        summary="Webhook güncelle (url/events/secret/account/enabled; `enabled:false` = devre dışı; DELETE yok)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def update_webhook(webhook_id: str, body: WebhookUpdateRequest, request: Request) -> JSONResponse:
        _config, repos, manager, _worker = _components(request)
        row = repos.webhooks.get_webhook(webhook_id)
        if row is None:
            raise ApiError("NOT_FOUND", f"Webhook bulunamadı: {webhook_id}", 404, details={"webhook_id": webhook_id})
        fields = set(body.model_fields_set)
        if not fields:
            raise ApiError(
                "VALIDATION_ERROR",
                "PATCH gövdesinde en az bir alan olmalı: url, events, secret, account veya enabled.",
                422,
                details={"fields": ["url", "events", "secret", "account", "enabled"]},
            )
        updates: dict[str, Any] = {}
        for field in fields:
            value = getattr(body, field)
            if field == "account":
                updates["account"] = _validate_webhook_account(manager, value)
                continue
            if value is None:
                raise ApiError(
                    "VALIDATION_ERROR",
                    f"`{field}` null olamaz.",
                    422,
                    details={"field": field},
                )
            if field == "events":
                updates["events"] = list(dict.fromkeys(value))
            elif field == "enabled":
                updates["enabled"] = bool(value)
            else:
                updates[field] = value
        updated = repos.webhooks.update_webhook(webhook_id, updates)
        if updated is None:
            raise ApiError("NOT_FOUND", f"Webhook bulunamadı: {webhook_id}", 404, details={"webhook_id": webhook_id})
        return _ok(request, public_webhook(updated))

    @router.post(
        "/webhooks/{webhook_id}/test",
        response_model=WebhookTestEnvelope,
        tags=["webhooks"],
        summary="Kayıtlı URL'ye `webhook.test` POST'u at (tek deneme, 5 sn timeout; başarısız olsa da 200 + `delivered:false`)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def test_webhook(webhook_id: str, request: Request) -> JSONResponse:
        _config, repos, _manager, _worker = _components(request)
        row = repos.webhooks.get_webhook(webhook_id)
        if row is None:
            raise ApiError("NOT_FOUND", f"Webhook bulunamadı: {webhook_id}", 404, details={"webhook_id": webhook_id})
        dispatcher = getattr(request.app.state, "dispatcher", None)
        if dispatcher is None:
            dispatcher = WebhookDispatcher(repos.webhooks, repos.deliveries, repos.jobs)
        data = await dispatcher.test_webhook(row)
        return _ok(request, data)

    @router.get(
        "/webhooks/{webhook_id}/deliveries",
        response_model=WebhookDeliveriesEnvelope,
        tags=["webhooks"],
        summary="Webhook teslimat geçmişi (yeni → eski; limit 1..100, vars. 20)",
        responses=JOB_ERROR_RESPONSES,
    )
    async def list_webhook_deliveries(
        webhook_id: str,
        request: Request,
        limit: int = Query(default=20, ge=1, le=100, description="Teslimat sayısı (1..100)."),
    ) -> JSONResponse:
        _config, repos, _manager, _worker = _components(request)
        row = repos.webhooks.get_webhook(webhook_id)
        if row is None:
            raise ApiError("NOT_FOUND", f"Webhook bulunamadı: {webhook_id}", 404, details={"webhook_id": webhook_id})
        items = repos.deliveries.list_deliveries(webhook_id, limit=limit)
        return _ok(request, {"items": items, "count": len(items)})

    # ------------------------------------------------------------------ SSE (§16.3)
    @router.get(
        "/jobs/{job_id}/events",
        tags=["events"],
        summary="Job olaylarını SSE (`text/event-stream`) olarak izle: `event: job`, terminalde `event: end`, süre dolunca `event: timeout`, `: ping`",
        response_class=StreamingResponse,
        responses={
            200: {
                "description": (
                    "SSE akışı. İlk olay hemen `event: job`; her değişimde `event: job`; terminal durumda son "
                    "`event: job` + `event: end` (`{\"job_id\",\"status\"}`) ve akış kapanır; `timeout_seconds` "
                    "dolunca `event: timeout`; ~10 sn'de bir `: ping` yorumu. Auth: `X-API-Key` veya Bearer başlığı."
                ),
                "content": {
                    "text/event-stream": {
                        "schema": {"type": "string"},
                        "example": "event: job\ndata: {\"id\":\"job_...\",\"status\":\"done\",...}\n\nevent: end\ndata: {\"job_id\":\"job_...\",\"status\":\"done\"}\n\n",
                    }
                },
            },
            **{code: spec for code, spec in JOB_ERROR_RESPONSES.items()},
        },
    )
    async def job_events(
        job_id: str,
        request: Request,
        timeout_seconds: int = Query(default=120, ge=1, le=300, description="Akış süresi (1..300 sn; vars. 120)."),
    ) -> StreamingResponse:
        _config, repos, _manager, _worker = _components(request)
        initial = repos.jobs.get_job(job_id)
        if initial is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404, details={"job_id": job_id})

        async def event_stream() -> Any:
            loop = asyncio.get_running_loop()
            started = loop.time()
            last_ping = started
            last_sig: str | None = None
            current = repos.jobs.get_job(job_id)
            while current is not None:
                public = repos.jobs.public_job(current) or {}
                public_json = json.dumps(public, ensure_ascii=False, separators=(",", ":"))
                if public_json != last_sig:
                    last_sig = public_json
                    yield f"event: job\ndata: {public_json}\n\n"
                    status = str(current.get("status") or "")
                    if status in TERMINAL_STATUSES:
                        end_json = json.dumps(
                            {"job_id": job_id, "status": status}, ensure_ascii=False, separators=(",", ":")
                        )
                        yield f"event: end\ndata: {end_json}\n\n"
                        return
                now = loop.time()
                elapsed = now - started
                if elapsed >= timeout_seconds:
                    timeout_json = json.dumps(
                        {"job_id": job_id, "status": str(current.get("status") or "")},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    yield f"event: timeout\ndata: {timeout_json}\n\n"
                    return
                if now - last_ping >= 10.0:
                    last_ping = now
                    yield ": ping\n\n"
                remaining = max(0.05, min(0.2, timeout_seconds - elapsed))
                await asyncio.sleep(remaining)
                current = repos.jobs.get_job(job_id)

        headers = {
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
        return StreamingResponse(event_stream(), media_type="text/event-stream", headers=headers)

    app.include_router(router)

    # OpenAPI: health anahtarsız (`security: []`); korumalı uçlarda Security bağımlılıkları
    # `components.securitySchemes` (ApiKeyAuth + BearerAuth) ve operation `security` üretir.
    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=app.openapi_tags,
        )
        health_op = schema.get("paths", {}).get("/v1/health", {}).get("get")
        if isinstance(health_op, dict):
            health_op["security"] = []
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    return app


app = create_app()
