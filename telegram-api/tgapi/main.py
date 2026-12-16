"""FastAPI uygulaması: TG AI Panel uçları, zarf, request_id middleware, yaşam döngüsü.

Uçlar (CONTRACT §4.4):
  GET  /v1/health (anahtarsız), GET /v1/accounts, GET /v1/accounts/{account},
  POST /v1/uploads, POST /v1/messages, GET /v1/jobs, GET /v1/jobs/{id},
  GET  /v1/jobs/{id}/wait, POST /v1/jobs/{id}/cancel, POST /v1/jobs/{id}/retry,
  GET  /v1/chats, GET /v1/chats/{chat}, GET /v1/messages.
Tüm yanıtlar `{ok, data, request_id}` / `{ok:false, error:{...}, request_id}` zarfındadır.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Body, Depends, FastAPI, Query, Request, Security
from fastapi.encoders import jsonable_encoder
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from . import auth, models, upload_engine
from .config import VERSION, Config, load_config
from .db import Database, default_progress, utc_now
from .errors import (
    ALL_STATUSES,
    ApiError,
    error_envelope,
    ok_envelope,
    register_exception_handlers,
)
from .paths import resolve_allowed_path, validate_file_path, validate_thumbnail_path
from .telegram_manager import TelegramManager
from .worker import JobWorker

logger = logging.getLogger("tgapi")

_TARGET_NUMERIC = re.compile(r"^-?\d+$")
_TARGET_USERNAME = re.compile(r"^@?[A-Za-z][A-Za-z0-9_]{2,31}$")
_VALID_KINDS = ("upload", "send_message")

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


def _components(request: Request) -> tuple[Config, Database, TelegramManager, JobWorker]:
    state = request.app.state
    return state.config, state.db, state.manager, state.worker


def _request_hash(request_summary: dict[str, Any]) -> str:
    """Normalize edilmiş istek özetinin sha256'sı (idempotency karşılaştırması)."""
    canonical = json.dumps(request_summary, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def normalize_target(raw: str) -> str:
    """Hedefi normalize eder: `me`, sayısal ID veya `@kullanıcıadı`; geçersizse `TARGET_INVALID`."""
    value = str(raw).strip()
    if value.lower() in ("me", "self"):
        return "me"
    if _TARGET_NUMERIC.match(value):
        return str(int(value))
    if _TARGET_USERNAME.match(value):
        return value if value.startswith("@") else "@" + value
    raise ApiError(
        "TARGET_INVALID",
        f"target biçimi geçersiz: {raw!r}. Sayısal ID (ör. -100...), @kullanıcıadı veya 'me' kullanın.",
        400,
        details={"field": "target"},
    )


def _normalize_upload(
    config: Config, manager: TelegramManager, account: str, body: models.UploadRequest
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
    if dry_run:
        target = None
        topic = None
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


# --------------------------------------------------------------------------- yaşam döngüsü
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Uygulama başlangıcı: DB, manager, worker, restart kurtarma; kapanışta temiz durdurma."""
    _configure_logging()
    config: Config = app.state.config
    db = Database(config.data_dir / "tgapi.sqlite3")
    db.init()
    manager = TelegramManager(config)
    worker = JobWorker(config, db, manager)
    app.state.db = db
    app.state.manager = manager
    app.state.worker = worker
    app.state.started_at = time.time()
    try:
        recovery = db.recover_on_startup()
        if recovery["recovered"]:
            logger.warning(
                "Restart kurtarma: %d yarıda kalan job 'failed' + SERVER_RESTARTED yapıldı.",
                recovery["recovered"],
            )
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
            await manager.close_all()
        except Exception:  # noqa: BLE001
            logger.exception("Telegram istemcileri kapatılırken hata")
        db.close()
        app.state.worker = None
        app.state.manager = None
        app.state.db = None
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
        ],
    )
    app.state.config = cfg
    app.state.db = None
    app.state.manager = None
    app.state.worker = None
    app.state.started_at = time.time()

    register_exception_handlers(app, logger)

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next: Any) -> Any:
        """`X-Request-ID` üretir/doğrular, yanıt başlığına yazar; beklenmedik hatayı zarflar."""
        rid = auth.sanitize_request_id(request.headers.get("X-Request-ID")) or auth.generate_request_id()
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
        response_model=models.HealthEnvelope,
        tags=["health"],
        summary="Sağlık durumu (API anahtarı gerekmez)",
    )
    async def health(request: Request) -> JSONResponse:
        config, db, manager, _worker = _components(request)
        counts = db.status_counts() if db is not None else {}
        jobs = {
            "queued": int(counts.get("queued", 0)),
            "running": int(counts.get("running", 0) + counts.get("uploading", 0) + counts.get("sending", 0)),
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
        response_model=models.AccountsEnvelope,
        tags=["accounts"],
        summary="Tanımlı hesapları listele",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def list_accounts(request: Request) -> JSONResponse:
        _config, _db, manager, _worker = _components(request)
        items = manager.accounts_info()
        return _ok(request, {"items": items, "count": len(items)})

    @router.get(
        "/accounts/{account}",
        response_model=models.AccountProfileEnvelope,
        tags=["accounts"],
        summary="Hesap profili (bağlanır, get_me)",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def get_account(account: str, request: Request) -> JSONResponse:
        _config, _db, manager, _worker = _components(request)
        profile = await manager.profile(account)
        return _ok(request, profile)

    # ------------------------------------------------------------------ uploads
    @router.post(
        "/uploads",
        status_code=202,
        response_model=models.JobEnvelope,
        tags=["uploads"],
        summary="Upload job'ı oluştur (202; idempotent replay 200)",
        responses={
            200: {"model": models.JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
            **models.JOB_ERROR_RESPONSES,
        },
    )
    async def create_upload(body: models.UploadRequest, request: Request) -> JSONResponse:
        config, db, manager, worker = _components(request)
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
            existing = db.find_idempotent(account, "upload", key)
            if existing is not None:
                if existing["request_hash"] == req_hash:
                    return _ok(
                        request,
                        db.public_job(existing),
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

        # 5) Job'ı atomik oluştur (yarış durumunda idempotency tekrar uygulanır).
        progress = default_progress(size, part_count)
        job, replayed = db.create_or_get_job(
            kind="upload",
            account=account,
            request=req,
            request_hash=req_hash,
            idempotency_key=key,
            progress=progress,
        )
        if job is None:
            existing = db.find_idempotent(account, "upload", key or "")
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                409,
                details={"idempotency_key": key, "existing_job_id": existing["id"] if existing else None},
            )
        if replayed:
            return _ok(request, db.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        worker.submit(job)
        return _ok(request, db.public_job(job), status_code=202)

    # ------------------------------------------------------------------ messages (POST)
    @router.post(
        "/messages",
        status_code=202,
        response_model=models.JobEnvelope,
        tags=["messages"],
        summary="Metin mesajı job'ı oluştur (202; idempotent replay 200)",
        responses={
            200: {"model": models.JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
            **models.JOB_ERROR_RESPONSES,
        },
    )
    async def create_message(body: models.MessageRequest, request: Request) -> JSONResponse:
        _config, db, manager, worker = _components(request)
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
            "parse_mode": body.parse_mode,
            "silent": bool(body.silent),
        }
        req_hash = _request_hash(req)
        key = body.idempotency_key

        if key:
            existing = db.find_idempotent(account, "send_message", key)
            if existing is not None:
                if existing["request_hash"] == req_hash:
                    return _ok(
                        request,
                        db.public_job(existing),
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

        job, replayed = db.create_or_get_job(
            kind="send_message",
            account=account,
            request=req,
            request_hash=req_hash,
            idempotency_key=key,
            progress=default_progress(),
        )
        if job is None:
            existing = db.find_idempotent(account, "send_message", key or "")
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                f"'{key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
                409,
                details={"idempotency_key": key, "existing_job_id": existing["id"] if existing else None},
            )
        if replayed:
            return _ok(request, db.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        worker.submit(job)
        return _ok(request, db.public_job(job), status_code=202)

    # ------------------------------------------------------------------ jobs
    @router.get(
        "/jobs",
        response_model=models.JobsEnvelope,
        tags=["jobs"],
        summary="Job'ları listele (filtre: account, status, kind, limit, offset)",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def list_jobs(
        request: Request,
        account: str | None = Query(default=None, description="Hesap id'si filtresi."),
        status: str | None = Query(default=None, description="Durum filtresi: queued|running|uploading|sending|done|failed|canceled."),
        kind: str | None = Query(default=None, description="Tür filtresi: upload|send_message."),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> JSONResponse:
        _config, db, _manager, _worker = _components(request)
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
        items, total = db.list_jobs(account=account_filter, status=status, kind=kind, limit=limit, offset=offset)
        return _ok(
            request,
            {
                "items": [db.public_job(job) for job in items],
                "count": len(items),
                "total": total,
                "limit": limit,
                "offset": offset,
            },
        )

    @router.get(
        "/jobs/{job_id}",
        response_model=models.JobEnvelope,
        tags=["jobs"],
        summary="Job durumunu getir",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def get_job(job_id: str, request: Request) -> JSONResponse:
        _config, db, _manager, _worker = _components(request)
        job = db.get_job(job_id)
        if job is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404, details={"job_id": job_id})
        return _ok(request, db.public_job(job))

    @router.get(
        "/jobs/{job_id}/wait",
        response_model=models.WaitEnvelope,
        tags=["jobs"],
        summary="Job terminal olana kadar bekle (timeout işi başarısız yapmaz)",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def wait_job(
        job_id: str,
        request: Request,
        timeout_seconds: float = Query(default=60.0, ge=0, le=600, description="0..600 sn; varsayılan 60."),
    ) -> JSONResponse:
        _config, _db, _manager, worker = _components(request)
        result = await worker.wait(job_id, timeout_seconds=timeout_seconds)
        return _ok(
            request,
            {"job": _db.public_job(result["job"]), "timed_out": bool(result["timed_out"])},
        )

    @router.post(
        "/jobs/{job_id}/cancel",
        response_model=models.JobEnvelope,
        tags=["jobs"],
        summary="Job'ı iptal et (queued → anında; aktif → parça bitince; mesaj gönderilmez)",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def cancel_job(job_id: str, request: Request) -> JSONResponse:
        _config, db, _manager, worker = _components(request)
        job = await worker.cancel(job_id)
        return _ok(request, db.public_job(job), status_code=200)

    @router.post(
        "/jobs/{job_id}/retry",
        status_code=202,
        response_model=models.JobEnvelope,
        tags=["jobs"],
        summary="failed/canceled job için aynı istekle yeni job oluştur",
        responses={
            200: {"model": models.JobEnvelope, "description": "Idempotent replay: mevcut retry job'ı"},
            **models.JOB_ERROR_RESPONSES,
        },
    )
    async def retry_job(
        job_id: str,
        request: Request,
        body: models.RetryRequest | None = Body(default=None),
    ) -> JSONResponse:
        _config, db, _manager, worker = _components(request)
        idempotency_key = body.idempotency_key if body is not None else None
        job, replayed = await worker.retry(job_id, idempotency_key=idempotency_key)
        if replayed:
            return _ok(request, db.public_job(job), status_code=200, headers={"X-Idempotent-Replay": "true"})
        return _ok(request, db.public_job(job), status_code=202)

    # ------------------------------------------------------------------ chats
    @router.get(
        "/chats",
        response_model=models.ChatsEnvelope,
        tags=["chats"],
        summary="Diyalog listesi (limit 1..100, vars. 30; query başlık/kullanıcıadı filtresi)",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def list_chats(
        request: Request,
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
        limit: int = Query(default=30, ge=1, le=100),
        query: str | None = Query(default=None, description="Başlık/kullanıcıadı içinde arama."),
    ) -> JSONResponse:
        _config, _db, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        items = await manager.get_dialogs(account_id, limit=limit, query=query)
        return _ok(request, {"items": items, "count": len(items)})

    @router.get(
        "/chats/{chat}",
        response_model=models.ChatProfileEnvelope,
        tags=["chats"],
        summary="Sohbeti çözümle (ID, @kullanıcıadı veya 'me')",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def get_chat(
        chat: str,
        request: Request,
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
    ) -> JSONResponse:
        _config, _db, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        data = await manager.get_chat(account_id, chat)
        return _ok(request, data)

    # ------------------------------------------------------------------ messages (GET)
    @router.get(
        "/messages",
        response_model=models.MessagesEnvelope,
        tags=["messages"],
        summary="Sohbet mesajlarını listele (salt okunur; limit 1..100, vars. 20)",
        responses=models.JOB_ERROR_RESPONSES,
    )
    async def list_messages(
        request: Request,
        chat: str = Query(..., min_length=1, description="Sohbet: sayısal ID, @kullanıcıadı veya 'me'."),
        account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
        limit: int = Query(default=20, ge=1, le=100),
        offset_id: int = Query(default=0, ge=0, description="Bu mesaj ID'sinden daha eski mesajlar."),
    ) -> JSONResponse:
        _config, _db, manager, _worker = _components(request)
        account_id = (account.strip() if account else "") or manager.default_account
        items = await manager.get_messages(account_id, chat, limit=limit, offset_id=offset_id)
        return _ok(request, {"items": items, "count": len(items)})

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
