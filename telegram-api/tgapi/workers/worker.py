"""Job işçisi: hesap başına kuyruk, yaşam döngüsü, iptal, retry ve bekleme.

Durum makinesi (CONTRACT §4.5):
- upload: `queued → running → uploading → sending → done` (dry_run'da `sending` yok)
- album: `queued → running → uploading → sending → done` (öğeler sırayla yüklenir; medya sınıfı başına ardışık gönderim koşuları)
- send_message: `queued → running → done`
- forward: `queued → running → done` (tek RPC; `sending` kullanılmaz)
- hata: `failed`; iptal: `canceled`; restart: `failed` + `SERVER_RESTARTED`.

Hesap başına eşzamanlı job sayısı `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT` (vars. 1);
fazlası `queued` kuyruğunda bekler. Tek süreç / tek event loop varsayımıyla çalışır.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

from ..config.settings import Config
from ..domain.constants import ACTIVE_STATUSES, TERMINAL_STATUSES
from ..domain.errors import ApiError
from ..persistence.repositories import JobsRepository, UploadHashesRepository, default_progress
from ..security.paths import validate_file_path
from ..telegram.manager import TelegramManager
from .runners import album_runner, download_runner, forward_runner, message_runner, upload_runner
from .state_machine import run_job

logger = logging.getLogger("tgapi.worker")


class JobWorker:
    """Hesap başına kuyruk + job yürütücü."""

    def __init__(
        self,
        config: Config,
        jobs: JobsRepository,
        upload_hashes: UploadHashesRepository,
        manager: TelegramManager,
        *,
        on_job_terminal: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.config = config
        self.jobs = jobs
        self.upload_hashes = upload_hashes
        self.manager = manager
        self.on_job_terminal = on_job_terminal
        self._queues: dict[str, asyncio.Queue[str]] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._started = False
        self._stopping = False

    # ------------------------------------------------------------------ yaşam döngüsü
    def start(self) -> None:
        """Kuyrukları ve işçi task'larını başlatır; `queued` job'ları yeniden planlar."""
        if self._started:
            return
        self._started = True
        self._stopping = False
        for account in self.manager.account_ids():
            self._queues[account] = asyncio.Queue()
            for index in range(max(1, int(self.config.max_concurrent_jobs_per_account))):
                task = asyncio.create_task(self._worker_loop(account, index), name=f"tgapi-worker-{account}-{index}")
                self._tasks.append(task)
        for job in self.jobs.list_by_status("queued", ascending=True):
            account = job["account"]
            if account not in self._queues:
                logger.warning("Kuyruktaki job hesabı config'de yok [job_id=%s account=%s]; failed işaretleniyor.", job["id"], account)
                self.jobs.finish_job(
                    job["id"],
                    "failed",
                    error={
                        "code": "ACCOUNT_UNKNOWN",
                        "message": f"Job hesabı '{account}' yapılandırmada tanımlı değil.",
                        "retryable": False,
                    },
                )
                continue
            logger.info("Kuyruktaki job yeniden planlandı [job_id=%s account=%s]", job["id"], account)
            self.submit(job)

    async def stop(self) -> None:
        """İşçi task'larını iptal eder; çalışan job'lar `SERVER_RESTARTED` ile failed olur."""
        if self._stopping:
            return
        self._stopping = True
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._started = False

    def submit(self, job: dict[str, Any]) -> None:
        """Job'ı ilgili hesabın kuyruğuna ekler (kuyruk yoksa uyarır)."""
        account = str(job["account"])
        queue = self._queues.get(account)
        if queue is None:
            logger.warning("Job için kuyruk yok [job_id=%s account=%s]", job.get("id"), account)
            return
        queue.put_nowait(str(job["id"]))

    # ------------------------------------------------------------------ dış API (main çağırır)
    async def cancel(self, job_id: str) -> dict[str, Any]:
        """Job'ı iptal eder: queued → anında canceled; aktif → bayrak set edilir."""
        job = self.jobs.get_job(job_id)
        if job is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404)
        if job["status"] in TERMINAL_STATUSES:
            raise ApiError(
                "JOB_NOT_CANCELABLE",
                f"Job '{job_id}' zaten terminal durumda ({job['status']}); iptal edilemez.",
                409,
                details={"status": job["status"]},
            )
        if job["status"] == "queued" and self.jobs.cancel_queued(job_id):
            updated = self.jobs.get_job(job_id)
            if updated is not None:
                return updated
        current = self.jobs.get_job(job_id)
        if current is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404)
        if current["status"] in ACTIVE_STATUSES:
            event = self._cancel_events.get(job_id)
            if event is not None:
                event.set()
        return self.jobs.get_job(job_id) or current

    async def retry(self, job_id: str, idempotency_key: str | None = None) -> tuple[dict[str, Any], bool]:
        """failed/canceled job için aynı istekle yeni job oluşturur: `(job, replayed)`."""
        source = self.jobs.get_job(job_id)
        if source is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404)
        if source["status"] not in ("failed", "canceled"):
            raise ApiError(
                "JOB_NOT_RETRYABLE",
                f"Job '{job_id}' yeniden denenemez (durum: {source['status']}); yalnızca 'failed' veya 'canceled' job'lar retry edilebilir.",
                409,
                details={"status": source["status"]},
            )
        key = (idempotency_key or "").strip() or f"retry:{job_id}"
        if len(key) > 128:
            raise ApiError("VALIDATION_ERROR", "idempotency_key en fazla 128 karakter olabilir.", 422)
        kind = source["kind"]
        account = source["account"]
        request = source["request"]
        progress = self._initial_progress(kind, request)
        job, replayed = self.jobs.create_or_get_job(
            kind=kind,
            account=account,
            request=request,
            request_hash=source["request_hash"],
            idempotency_key=key,
            source_job_id=job_id,
            progress=progress,
        )
        if job is None:
            existing = self.jobs.find_idempotent(account, kind, key)
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                f"'{key}' idempotency anahtarı farklı bir istekle kullanılmış.",
                409,
                details={"idempotency_key": key, "existing_job_id": existing["id"] if existing else None},
            )
        if not replayed:
            self.submit(job)
            logger.info("Retry job oluşturuldu [source_job_id=%s job_id=%s]", job_id, job["id"])
        return job, replayed

    async def wait(self, job_id: str, timeout_seconds: float = 60.0) -> dict[str, Any]:
        """Job terminal olana kadar bekler (en fazla `timeout_seconds`); işi iptal etmez."""
        job = self.jobs.get_job(job_id)
        if job is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.0, float(timeout_seconds))
        while True:
            if job["status"] in TERMINAL_STATUSES:
                return {"job": job, "timed_out": False}
            remaining = deadline - loop.time()
            if remaining <= 0:
                latest = self.jobs.get_job(job_id) or job
                return {"job": latest, "timed_out": latest["status"] not in TERMINAL_STATUSES}
            await asyncio.sleep(min(0.1, remaining))
            job = self.jobs.get_job(job_id) or job

    # ------------------------------------------------------------------ iç yardımcılar
    def _initial_progress(self, kind: str, request: dict[str, Any]) -> dict[str, Any]:
        """Retry/yeni job için başlangıç progress'i (upload/album'da boyut biliniyorsa doldurulur)."""
        if kind == "upload":
            try:
                path = validate_file_path(str(request.get("file_path", "")), self.config.allowed_roots)
                size = path.stat().st_size
                part_size = int(request.get("part_size_kb", 512)) * 1024
                parts = (size + part_size - 1) // part_size
                return default_progress(size, parts)
            except (ApiError, OSError, ValueError):
                return default_progress()
        if kind == "album":
            try:
                part_size = int(request.get("part_size_kb", 512)) * 1024
                total_bytes = 0
                total_parts = 0
                for item in request.get("items") or []:
                    if not isinstance(item, dict):
                        continue
                    path = validate_file_path(str(item.get("file_path", "")), self.config.allowed_roots)
                    size = path.stat().st_size
                    total_bytes += size
                    total_parts += (size + part_size - 1) // part_size
                return default_progress(total_bytes, total_parts)
            except (ApiError, OSError, ValueError, TypeError):
                return default_progress()
        return default_progress()

    async def _worker_loop(self, account: str, index: int) -> None:
        """Hesap kuyruğundan job alıp sırayla yürüten işçi döngüsü."""
        queue = self._queues[account]
        while True:
            job_id = await queue.get()
            try:
                job = self.jobs.get_job(job_id)
                if job is None or job["status"] != "queued":
                    continue
                await self._run_job(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - işçi döngüsü asla ölmemeli
                logger.exception("İşçi döngüsü hatası [account=%s worker=%s job_id=%s]", account, index, job_id)
            finally:
                queue.task_done()

    async def _run_job(self, job_id: str) -> None:
        """Tek job'ı durum makinesine göre yürütür ve terminal duruma yazar."""
        await run_job(self, job_id)

    # ------------------------------------------------------------------ job türü yürütücüleri
    async def _run_upload(
        self, job: dict[str, Any], cancel_event: asyncio.Event, run_progress: dict[str, Any]
    ) -> None:
        """Upload job'ı yürütücüsüne devret."""
        await upload_runner.run_upload(self, job, cancel_event, run_progress)

    async def _run_album(
        self, job: dict[str, Any], cancel_event: asyncio.Event, run_progress: dict[str, Any]
    ) -> None:
        """Albüm job'ı yürütücüsüne devret."""
        await album_runner.run_album(self, job, cancel_event, run_progress)

    async def _run_send_message(self, job: dict[str, Any], cancel_event: asyncio.Event) -> None:
        """Metin mesajı job'ı yürütücüsüne devret."""
        await message_runner.run_send_message(self, job, cancel_event)

    async def _run_forward(self, job: dict[str, Any], cancel_event: asyncio.Event) -> None:
        """Forward job'ı yürütücüsüne devret."""
        await forward_runner.run_forward(self, job, cancel_event)

    async def _run_download(
        self, job: dict[str, Any], cancel_event: asyncio.Event, run_progress: dict[str, Any]
    ) -> None:
        """İndirme job'ı yürütücüsüne devret."""
        await download_runner.run_download(self, job, cancel_event, run_progress)
