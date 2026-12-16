"""Job işçisi: hesap başına kuyruk, durum makinesi, iptal, retry, ilerleme kaydı.

Durum makinesi (CONTRACT §4.5):
- upload: `queued → running → uploading → sending → done` (dry_run'da `sending` yok)
- send_message: `queued → running → done`
- hata: `failed`; iptal: `canceled`; restart: `failed` + `SERVER_RESTARTED`.

Hesap başına eşzamanlı job sayısı `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT` (vars. 1);
fazlası `queued` kuyruğunda bekler. Tek süreç / tek event loop varsayımıyla çalışır.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from telethon import utils
from telethon.tl import types

from . import upload_engine
from .config import Config
from .db import Database, default_progress, iso_utc
from .errors import (
    ACTIVE_STATUSES,
    CANCELED_ERROR,
    SERVER_RESTARTED_ERROR,
    TERMINAL_STATUSES,
    ApiError,
    FloodWaitExceeded,
    JobCanceled,
)
from .paths import validate_file_path
from .telegram_manager import TelegramManager, document_info, reply_to_fields

logger = logging.getLogger("tgapi.worker")

_PROGRESS_KEYS = (
    "bytes_done",
    "bytes_total",
    "percent",
    "speed_mb_s",
    "parts_done",
    "parts_total",
    "in_flight",
    "elapsed_s",
    "flood_waits",
    "retries",
)


def _progress_from_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Motor ilerleme anlık görüntüsünü job `progress` şemasına indirger."""
    return {key: snapshot.get(key, 0) for key in _PROGRESS_KEYS}


def build_upload_result(
    *,
    msg: Any,
    local_size: int,
    topic: int | None,
    outcome: upload_engine.UploadOutcome,
    send_seconds: float,
) -> dict[str, Any]:
    """`done` upload job'ı için doğrulamalı `result` nesnesini üretir."""
    document = getattr(msg, "document", None)
    remote_size: int | None = int(getattr(document, "size", 0) or 0) if document is not None else None
    size_ok = bool(remote_size == local_size) if remote_size is not None else False
    reply_to = reply_to_fields(msg)
    topic_ok: bool | None = None
    topic_warning: str | None = None
    if topic is not None:
        if reply_to is not None and (reply_to.get("reply_to_msg_id") is not None or reply_to.get("reply_to_top_id") is not None):
            topic_ok = bool(reply_to.get("reply_to_top_id") == topic or reply_to.get("reply_to_msg_id") == topic)
            if not topic_ok:
                topic_warning = f"topic {topic} reply_to alanlarıyla eşleşmiyor: {reply_to}"
        else:
            topic_ok = None
    verification: dict[str, Any] = {
        "size_ok": size_ok,
        "remote_size": remote_size,
        "topic_ok": topic_ok,
        "reply_to": reply_to,
    }
    if topic_warning:
        verification["topic_warning"] = topic_warning
    chat_id = getattr(msg, "chat_id", None)
    if chat_id is None:
        peer_id = getattr(msg, "peer_id", None)
        if peer_id is not None:
            try:
                chat_id = utils.get_peer_id(peer_id)
            except Exception:  # noqa: BLE001
                chat_id = None
    upload_seconds = float(outcome.upload_seconds)
    avg_mb_s = local_size / 1048576.0 / max(upload_seconds, 1e-9)
    return {
        "message_id": int(getattr(msg, "id", 0) or 0),
        "chat_id": int(chat_id) if chat_id is not None else None,
        "topic": topic,
        "document": document_info(document),
        "local_size": int(local_size),
        "verification": verification,
        "upload_seconds": round(upload_seconds, 3),
        "send_seconds": round(float(send_seconds), 3),
        "total_seconds": round(upload_seconds + float(send_seconds), 3),
        "avg_mb_s": round(avg_mb_s, 2),
        "flood_waits": int(outcome.flood_waits),
        "retries": int(outcome.retries),
    }


def build_message_result(*, msg: Any, topic: int | None) -> dict[str, Any]:
    """`done` send_message job'ı için `result` nesnesini üretir."""
    chat_id = getattr(msg, "chat_id", None)
    return {
        "message_id": int(getattr(msg, "id", 0) or 0),
        "chat_id": int(chat_id) if chat_id is not None else None,
        "topic": topic,
        "date": iso_utc(getattr(msg, "date", None)),
        "reply_to": reply_to_fields(msg),
    }


class JobWorker:
    """Hesap başına kuyruk + job yürütücü."""

    def __init__(self, config: Config, db: Database, manager: TelegramManager) -> None:
        self.config = config
        self.db = db
        self.manager = manager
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
        for job in self.db.list_by_status("queued", ascending=True):
            account = job["account"]
            if account not in self._queues:
                logger.warning("Kuyruktaki job hesabı config'de yok [job_id=%s account=%s]; failed işaretleniyor.", job["id"], account)
                self.db.finish_job(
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
        job = self.db.get_job(job_id)
        if job is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404)
        if job["status"] in TERMINAL_STATUSES:
            raise ApiError(
                "JOB_NOT_CANCELABLE",
                f"Job '{job_id}' zaten terminal durumda ({job['status']}); iptal edilemez.",
                409,
                details={"status": job["status"]},
            )
        if job["status"] == "queued" and self.db.cancel_queued(job_id):
            updated = self.db.get_job(job_id)
            if updated is not None:
                return updated
        current = self.db.get_job(job_id)
        if current is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404)
        if current["status"] in ACTIVE_STATUSES:
            event = self._cancel_events.get(job_id)
            if event is not None:
                event.set()
        return self.db.get_job(job_id) or current

    async def retry(self, job_id: str, idempotency_key: str | None = None) -> tuple[dict[str, Any], bool]:
        """failed/canceled job için aynı istekle yeni job oluşturur: `(job, replayed)`."""
        source = self.db.get_job(job_id)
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
        job, replayed = self.db.create_or_get_job(
            kind=kind,
            account=account,
            request=request,
            request_hash=source["request_hash"],
            idempotency_key=key,
            source_job_id=job_id,
            progress=progress,
        )
        if job is None:
            existing = self.db.find_idempotent(account, kind, key)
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
        job = self.db.get_job(job_id)
        if job is None:
            raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.0, float(timeout_seconds))
        while True:
            if job["status"] in TERMINAL_STATUSES:
                return {"job": job, "timed_out": False}
            remaining = deadline - loop.time()
            if remaining <= 0:
                latest = self.db.get_job(job_id) or job
                return {"job": latest, "timed_out": latest["status"] not in TERMINAL_STATUSES}
            await asyncio.sleep(min(0.1, remaining))
            job = self.db.get_job(job_id) or job

    # ------------------------------------------------------------------ iç yardımcılar
    def _initial_progress(self, kind: str, request: dict[str, Any]) -> dict[str, Any]:
        """Retry/yeni job için başlangıç progress'i (upload'da dosya boyutu biliniyorsa doldurulur)."""
        if kind != "upload":
            return default_progress()
        try:
            path = validate_file_path(str(request.get("file_path", "")), self.config.allowed_roots)
            size = path.stat().st_size
            part_size = int(request.get("part_size_kb", 512)) * 1024
            parts = (size + part_size - 1) // part_size
            return default_progress(size, parts)
        except (ApiError, OSError, ValueError):
            return default_progress()

    async def _worker_loop(self, account: str, index: int) -> None:
        """Hesap kuyruğundan job alıp sırayla yürüten işçi döngüsü."""
        queue = self._queues[account]
        while True:
            job_id = await queue.get()
            try:
                job = self.db.get_job(job_id)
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
        job = self.db.get_job(job_id)
        if job is None or job["status"] != "queued":
            return
        if not self.db.try_start_job(job_id):
            return
        job = self.db.get_job(job_id) or job
        cancel_event = asyncio.Event()
        self._cancel_events[job_id] = cancel_event
        started = time.perf_counter()
        # Son bilinen ilerleme anlık görüntüsü; terminal hatalarda `in_flight=0` ile yazılır
        # (aksi halde iptal/başarısızlıkta throttle nedeniyle bayat `in_flight` kalabilir).
        run_progress: dict[str, Any] = {}

        def _final_progress() -> dict[str, Any] | None:
            last = run_progress.get("last")
            if not isinstance(last, dict):
                return None
            return {**last, "in_flight": 0}

        try:
            if job["kind"] == "upload":
                await self._run_upload(job, cancel_event, run_progress)
            elif job["kind"] == "send_message":
                await self._run_send_message(job, cancel_event)
            else:
                raise ApiError("INTERNAL", f"Bilinmeyen job türü: {job['kind']!r}", 500)
            logger.info("Job tamamlandı [job_id=%s kind=%s süre=%.2fs]", job_id, job["kind"], time.perf_counter() - started)
        except asyncio.CancelledError:
            # Sunucu kapanışı / task iptali: yarıda kalan iş failed + SERVER_RESTARTED.
            logger.warning("Job iptal edildi (kapanış) [job_id=%s]; SERVER_RESTARTED işaretleniyor.", job_id)
            self.db.finish_job(job_id, "failed", error=SERVER_RESTARTED_ERROR, progress=_final_progress())
            raise
        except JobCanceled:
            logger.info("Job kullanıcı tarafından iptal edildi [job_id=%s]", job_id)
            self.db.finish_job(job_id, "canceled", error=CANCELED_ERROR, progress=_final_progress())
        except FloodWaitExceeded as exc:
            message = (
                f"Telegram flood beklemesi {exc.seconds} sn; TGAPI_MAX_FLOOD_WAIT_S="
                f"{self.config.max_flood_wait_s} sn sınırını aştı. Daha sonra 'retry' ile deneyin."
            )
            logger.warning("Job flood nedeniyle başarısız [job_id=%s seconds=%s]", job_id, exc.seconds)
            self.db.finish_job(
                job_id,
                "failed",
                error={"code": "FLOOD_WAIT", "message": message, "retryable": True},
                progress=_final_progress(),
            )
        except ApiError as exc:
            logger.warning("Job başarısız [job_id=%s code=%s]: %s", job_id, exc.code, exc.message)
            self.db.finish_job(
                job_id,
                "failed",
                error={"code": exc.code, "message": exc.message, "retryable": bool(exc.retryable)},
                progress=_final_progress(),
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Job beklenmedik hata [job_id=%s]", job_id)
            self.db.finish_job(
                job_id,
                "failed",
                error={
                    "code": "INTERNAL",
                    "message": f"Beklenmedik sunucu hatası: {type(exc).__name__}",
                    "retryable": True,
                },
                progress=_final_progress(),
            )
        finally:
            self._cancel_events.pop(job_id, None)

    async def _run_upload(
        self, job: dict[str, Any], cancel_event: asyncio.Event, run_progress: dict[str, Any]
    ) -> None:
        """Upload job'ı: doğrula → (medya hazırla) → uploading → (dry_run|sending) → done."""
        job_id = str(job["id"])
        account = str(job["account"])
        req = job["request"]
        dry_run = bool(req.get("dry_run", False))
        topic = req.get("topic")
        target = req.get("target")
        part_size_kb = int(req.get("part_size_kb", 512))
        concurrency = int(req.get("concurrency", self.config.default_concurrency))

        # Dosya yeniden doğrulanır (job oluşturulduktan sonra silinmiş/taşınmış olabilir).
        path = validate_file_path(str(req.get("file_path", "")), self.config.allowed_roots)
        size = path.stat().st_size
        part_size = part_size_kb * 1024
        part_count = (size + part_size - 1) // part_size

        profile = await self.manager.profile(account)
        max_parts = int(profile["max_parts"])
        if part_count > max_parts:
            raise ApiError(
                "FILE_TOO_LARGE",
                f"Dosya çok büyük: {part_count} parça > {max_parts} parça sınırı "
                f"({account} hesabı, {'premium' if profile['premium'] else 'non-premium'}).",
                400,
                retryable=False,
                details={"part_count": part_count, "max_parts": max_parts, "part_size_kb": part_size_kb},
            )

        initial = default_progress(size, part_count)
        run_progress["last"] = initial
        self.db.update_progress(job_id, initial)
        client = await self.manager.get_client(account)

        # Video attribute + kapak hazırlığı (as=video ise ffprobe zorunlu → erken hata).
        media: upload_engine.MediaPlan | None = None
        if not dry_run:
            media = upload_engine.prepare_media(
                path,
                as_mode=str(req.get("as", "auto")),
                thumbnail_mode=str(req.get("thumbnail", "auto")),
                supports_streaming=bool(req.get("supports_streaming", True)),
                allowed_roots=self.config.allowed_roots,
                tmp_dir=self.config.tmp_dir,
                job_id=job_id,
            )
        try:
            self.db.set_status(job_id, "uploading")
            last_write = {"t": 0.0}

            def on_progress(snapshot: dict[str, Any]) -> None:
                snap = _progress_from_snapshot(snapshot)
                run_progress["last"] = snap
                now = time.perf_counter()
                if now - last_write["t"] >= 0.4 or snapshot.get("bytes_done", 0) >= size:
                    last_write["t"] = now
                    self.db.update_progress(job_id, snap)

            outcome = await upload_engine.parallel_upload(
                client,
                path,
                concurrency=concurrency,
                part_size_kb=part_size_kb,
                dry_run=dry_run,
                cancel_event=cancel_event,
                progress_cb=on_progress,
                max_parts=max_parts,
                max_flood_wait_s=self.config.max_flood_wait_s,
            )
            if cancel_event.is_set():
                raise JobCanceled()
            final_progress = {
                "bytes_done": size,
                "bytes_total": size,
                "percent": 100.0,
                "speed_mb_s": round(outcome.avg_mb_s, 2),
                "parts_done": outcome.part_count,
                "parts_total": outcome.part_count,
                "in_flight": 0,
                "elapsed_s": round(outcome.upload_seconds, 2),
                "flood_waits": int(outcome.flood_waits),
                "retries": int(outcome.retries),
            }
            if dry_run:
                result = {
                    "dry_run": True,
                    "file_id": int(outcome.file_id),
                    "parts": int(outcome.part_count),
                    "bytes": int(size),
                    "upload_seconds": round(outcome.upload_seconds, 3),
                    "avg_mb_s": round(outcome.avg_mb_s, 2),
                    "flood_waits": int(outcome.flood_waits),
                    "retries": int(outcome.retries),
                }
                self.db.finish_job(job_id, "done", result=result, progress=final_progress)
                return

            entity = await self.manager.resolve_entity(account, target)
            if cancel_event.is_set():
                raise JobCanceled()
            self.db.set_status(job_id, "sending")
            send_started = time.perf_counter()
            assert media is not None
            msg = await self.manager.send_upload(
                account,
                entity,
                outcome.input_file,
                caption=str(req.get("caption", "")),
                parse_mode=req.get("parse_mode"),
                topic=int(topic) if topic is not None else None,
                attributes=media.attributes,
                thumb=media.thumb,
                supports_streaming=bool(req.get("supports_streaming", True)),
                force_document=not media.is_video,
                silent=False,
                cancel_event=cancel_event,
            )
            send_seconds = time.perf_counter() - send_started
            result = build_upload_result(
                msg=msg,
                local_size=size,
                topic=int(topic) if topic is not None else None,
                outcome=outcome,
                send_seconds=send_seconds,
            )
            self.db.finish_job(job_id, "done", result=result, progress=final_progress)
        finally:
            if media is not None:
                media.cleanup()

    async def _run_send_message(self, job: dict[str, Any], cancel_event: asyncio.Event) -> None:
        """Metin mesajı job'ı: running → (hedef çözümle) → send_message → done."""
        job_id = str(job["id"])
        account = str(job["account"])
        req = job["request"]
        entity = await self.manager.resolve_entity(account, req["target"])
        if cancel_event.is_set():
            raise JobCanceled()
        msg = await self.manager.send_text(
            account,
            entity,
            text=str(req["text"]),
            topic=int(req["topic"]) if req.get("topic") is not None else None,
            parse_mode=req.get("parse_mode"),
            silent=bool(req.get("silent", False)),
            cancel_event=cancel_event,
        )
        topic = int(req["topic"]) if req.get("topic") is not None else None
        self.db.finish_job(job_id, "done", result=build_message_result(msg=msg, topic=topic))
