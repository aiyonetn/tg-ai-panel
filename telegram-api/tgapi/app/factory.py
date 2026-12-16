"""FastAPI uygulama fabrikası: ayarlar, lifespan, middleware, hata handler'ları ve router bağlama."""
from __future__ import annotations

import logging
import re
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from ..api.router import build_public_router, build_router
from ..api.routes import setup as setup_routes
from ..config.settings import VERSION, Config, load_config
from ..domain.envelopes import error_envelope
from ..events.dispatcher import WebhookDispatcher
from ..persistence.database import Database
from ..persistence.repositories import Repositories
from ..security import request_ids
from ..security.locks import FileLock, LockBusyError
from ..services import setup_service
from ..telegram.manager import TelegramManager
from ..uploads.engine import aes_backend
from ..workers.worker import JobWorker
from .error_handlers import register_exception_handlers

logger = logging.getLogger("tgapi")

API_DESCRIPTION = """\
Telegram kullanıcı hesabı için yüksek hızlı dosya yükleme + mesaj/sohbet yönetimi API'si.

- **Kimlik doğrulama:** `/v1/health`, `/docs`, `/redoc`, `/openapi.json` dışındaki tüm uçlar
  `X-API-Key: <key>` veya `Authorization: Bearer <key>` ister.
- **Zarf:** Başarılı yanıt `{ok:true, data, request_id}`; hata `{ok:false, error:{code,message,retryable,details?}, request_id}`.
- **Async job modeli:** `POST /v1/uploads`, `/v1/messages`, `/v1/downloads`, `/v1/forward`,
  `/v1/forward/bulk` ve `/v1/albums` 202 ile job döner
  (`queued → running → uploading|downloading → sending → done/failed/canceled`); `GET /v1/jobs/{id}/wait` ile beklenir.
- **Silme:** HTTP `DELETE` metodu/uçu yoktur; Telegram mesaj silme `POST /v1/messages/delete`
  aksiyonu ile desteklenir (geri alınamaz; `revoke` semantiği: `true` tüm katılımcılardan,
  `false` yalnız kendi tarafından; kanal/süper grupta Telethon `delete_messages` revoke davranışı).
- **Güvenlik:** `file_path` mutlak olmalı ve `TGAPI_ALLOWED_ROOTS` altında bulunmalıdır
  (`resolve()` + symlink kontrolü). Yalnızca yerel dosya yolu kabul edilir.
- **İdempotency:** `idempotency_key` kapsamı `(account, kind, key)`; aynı istek → mevcut job 200 +
  `X-Idempotent-Replay: true`; farklı istek → 409 `IDEMPOTENCY_CONFLICT`.
"""


# --------------------------------------------------------------------------- yardımcılar
_SETUP_TOKEN_QUERY_RE = re.compile(r"(/setup\?(?:[^\s\"']*&)?token=)[^&\s\"']+")


class _SetupTokenRedactFilter(logging.Filter):
    """Uvicorn access loglarında `/setup?token=...` sorgusundaki token'ı maskeler."""

    @staticmethod
    def _mask(value: Any) -> Any:
        if isinstance(value, str):
            return _SETUP_TOKEN_QUERY_RE.sub(r"\1***", value)
        return value

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._mask(arg) for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: self._mask(value) for key, value in record.args.items()}
        return True


def _configure_logging() -> None:
    """tgapi loglarını INFO seviyesinde yapılandırır; Telethon gürültüsünü kısar."""
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("tgapi").setLevel(logging.INFO)
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(existing, _SetupTokenRedactFilter) for existing in access_logger.filters):
        access_logger.addFilter(_SetupTokenRedactFilter())
    for name in ("telethon", "telethon.client", "telethon.network", "telethon.session", "telethon.extensions"):
        logging.getLogger(name).setLevel(logging.WARNING)


# --------------------------------------------------------------------------- yaşam döngüsü
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Uygulama başlangıcı: sunucu kilidi, config, DB, manager, worker, kurtarma; kapanışta temizlik."""
    _configure_logging()
    config: Config | None = app.state.config
    if config is None:
        config = load_config()
        app.state.config = config
    try:
        config.data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Veri dizini oluşturulamadı: {config.data_dir}: {exc}") from exc

    # Global sunucu kilidi: aynı data_dir için ikinci instance başlamaz.
    server_lock = FileLock(config.data_dir / "server.lock", description=f"server:{config.data_dir}")
    try:
        server_lock.acquire()
    except LockBusyError as exc:
        logger.error("SERVER_ALREADY_RUNNING: %s", config.data_dir)
        raise RuntimeError(
            f"SERVER_ALREADY_RUNNING: Bu veri dizini için sunucu zaten çalışıyor: {config.data_dir}"
        ) from exc
    app.state.server_lock = server_lock

    # İlk kurulum: hesaplar yoksa veya setup_token varsa aktif; URL lifecycle başında bir kez loglanır.
    setup_service.initialize_setup(app, config)

    database: Database | None = None
    repos: Repositories | None = None
    manager: TelegramManager | None = None
    dispatcher: WebhookDispatcher | None = None
    worker: JobWorker | None = None
    try:
        database = Database(config.data_dir / "tgapi.sqlite3")
        database.init()
        repos = Repositories(database)
        try:
            manager = TelegramManager(config)
        except RuntimeError:
            # İlk kurulumda hesap henüz yok; setup modu aktifse boş hesapla devam et.
            if not (app.state.setup_enabled and not setup_service.has_configured_accounts(config.accounts_file)):
                raise
            manager = setup_service.create_empty_manager(config)
            logger.info("Kurulum modu: hesap tanımı yok; boş hesapla başlatıldı.")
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
            aes_backend(),
            config.data_dir,
        )
        yield
    finally:
        logger.info("Kapanış başladı: worker durduruluyor...")
        if worker is not None:
            try:
                await worker.stop()
            except Exception:  # noqa: BLE001
                logger.exception("Worker durdurulurken hata")
        if dispatcher is not None:
            try:
                await dispatcher.stop()
            except Exception:  # noqa: BLE001
                logger.exception("Webhook dispatcher durdurulurken hata")
        if manager is not None:
            try:
                await manager.close_all()
            except Exception:  # noqa: BLE001
                logger.exception("Telegram istemcileri kapatılırken hata")
        if database is not None:
            database.close()
        app.state.worker = None
        app.state.manager = None
        app.state.dispatcher = None
        app.state.repos = None
        try:
            server_lock.release()
        finally:
            app.state.server_lock = None
        logger.info("Kapanış tamamlandı.")


def create_app(config: Config | None = None) -> FastAPI:
    """FastAPI uygulamasını oluşturur (testlerde özel `Config` verilebilir).

    `config` verilmezse import/oluşturma anında `load_config()` çağrılmaz; yapılandırma
    lifespan başlangıcında lazy olarak yüklenir (`app.state.config` None ise).
    """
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
            {"name": "accounts", "description": "Hesap listesi, profil, yaşam döngüsü (ekle/kaldır), login/2FA/QR, logout ve canlı durum"},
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
    app.state.config = config
    app.state.repos = None
    app.state.manager = None
    app.state.worker = None
    app.state.dispatcher = None
    app.state.server_lock = None
    app.state.setup_enabled = False
    app.state.setup_token = None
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

    app.include_router(build_public_router())
    app.include_router(build_router())
    # Setup ekranı API anahtarı istemez; kendi X-Setup-Token kapısı vardır ve OpenAPI dışıdır.
    app.include_router(setup_routes.router, include_in_schema=False)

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
