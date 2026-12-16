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
import hashlib
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable

from telethon import errors, utils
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
from .features import fallback_download_filename, sanitize_filename, sha256_file, validate_download_filename
from .paths import validate_dest_dir, validate_file_path
from .telegram_manager import (
    TelegramManager,
    chat_profile,
    document_info,
    document_media_fields,
    downloadable_media,
    reply_to_fields,
)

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


async def _sleep_or_cancel(seconds: float, cancel_event: asyncio.Event | None) -> bool:
    """`seconds` uyur; iptal gelirse erken döner (`False` = iptal edildi)."""
    if seconds <= 0:
        return not (cancel_event is not None and cancel_event.is_set())
    if cancel_event is None:
        await asyncio.sleep(seconds)
        return True
    if cancel_event.is_set():
        return False
    try:
        await asyncio.wait_for(cancel_event.wait(), timeout=seconds)
        return False
    except asyncio.TimeoutError:
        return True


def _truncate_name(name: str, max_len: int = 180) -> str:
    """Geçici dosya adı için uzun dosya adını (uzantıyı koruyarak) kısaltır."""
    if len(name) <= max_len:
        return name
    path = Path(name)
    suffix = path.suffix
    stem = path.stem
    keep = max(1, max_len - len(suffix))
    return stem[:keep] + suffix


def _unique_dest_path(dest_dir: Path, name: str) -> Path:
    """Hedef ad varsa otomatik sonek üretir: `ad (1).ext`, `ad (2).ext`… (mevcut dosya ezilmez)."""
    candidate = dest_dir / name
    if not candidate.exists():
        return candidate
    path = Path(name)
    stem = path.stem
    suffix = path.suffix
    for index in range(1, 10000):
        alt = dest_dir / f"{stem} ({index}){suffix}"
        if not alt.exists():
            return alt
    return dest_dir / f"{stem} ({time.time_ns()}){suffix}"


def _download_progress(
    written: int, expected_size: int | None, started: float, flood_waits: int, retries: int
) -> dict[str, Any]:
    """İndirme ilerleme anlık görüntüsü (`progress` şeması)."""
    elapsed = max(time.perf_counter() - started, 1e-9)
    total = int(expected_size) if expected_size else 0
    percent = round(written * 100.0 / total, 2) if total > 0 else 0.0
    return {
        "bytes_done": int(written),
        "bytes_total": total,
        "percent": percent,
        "speed_mb_s": round(written / 1048576.0 / elapsed, 2),
        "parts_done": 0,
        "parts_total": 0,
        "in_flight": 0,
        "elapsed_s": round(elapsed, 2),
        "flood_waits": int(flood_waits),
        "retries": int(retries),
    }


def build_upload_result(
    *,
    msg: Any,
    local_size: int,
    topic: int | None,
    outcome: upload_engine.UploadOutcome,
    send_seconds: float,
    local_sha256: str | None = None,
    reply_to_message_id: int | None = None,
) -> dict[str, Any]:
    """`done` upload job'ı için doğrulamalı `result` nesnesini üretir.

    §11: `document` + `verification` medya meta verisi (`duration`/`width`/`height`),
    `file_sha256` + `verification.local_sha256`. §12: `reply_to`/`reply_to_message_id`,
    `verification.reply_to_ok`.
    """
    document = getattr(msg, "document", None)
    remote_size: int | None = int(getattr(document, "size", 0) or 0) if document is not None else None
    size_ok = bool(remote_size == local_size) if remote_size is not None else False
    reply_to = reply_to_fields(msg)
    media_fields = document_media_fields(document) if document is not None else {"duration": None, "width": None, "height": None}
    topic_ok: bool | None = None
    topic_warning: str | None = None
    if topic is not None:
        if reply_to is not None and (reply_to.get("reply_to_msg_id") is not None or reply_to.get("reply_to_top_id") is not None):
            topic_ok = bool(reply_to.get("reply_to_top_id") == topic or reply_to.get("reply_to_msg_id") == topic)
            if not topic_ok:
                topic_warning = f"topic {topic} reply_to alanlarıyla eşleşmiyor: {reply_to}"
        else:
            topic_ok = None
    reply_to_ok: bool | None = None
    if reply_to_message_id is not None:
        want = int(reply_to_message_id)
        reply_to_ok = bool(
            reply_to is not None
            and (reply_to.get("reply_to_msg_id") == want or reply_to.get("reply_to_top_id") == want)
        )
    verification: dict[str, Any] = {
        "size_ok": size_ok,
        "remote_size": remote_size,
        "topic_ok": topic_ok,
        "reply_to": reply_to,
        "duration": media_fields["duration"],
        "width": media_fields["width"],
        "height": media_fields["height"],
        "local_sha256": local_sha256,
        "reply_to_ok": reply_to_ok,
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
        "file_sha256": local_sha256,
        "local_size": int(local_size),
        "reply_to": reply_to,
        "reply_to_message_id": int(reply_to_message_id) if reply_to_message_id is not None else None,
        "verification": verification,
        "upload_seconds": round(upload_seconds, 3),
        "send_seconds": round(float(send_seconds), 3),
        "total_seconds": round(upload_seconds + float(send_seconds), 3),
        "avg_mb_s": round(avg_mb_s, 2),
        "flood_waits": int(outcome.flood_waits),
        "retries": int(outcome.retries),
    }


def build_message_result(*, msg: Any, topic: int | None, reply_to_message_id: int | None = None) -> dict[str, Any]:
    """`done` send_message job'ı için `result` nesnesini üretir (§12 reply echo dahil)."""
    chat_id = getattr(msg, "chat_id", None)
    return {
        "message_id": int(getattr(msg, "id", 0) or 0),
        "chat_id": int(chat_id) if chat_id is not None else None,
        "topic": topic,
        "date": iso_utc(getattr(msg, "date", None)),
        "reply_to": reply_to_fields(msg),
        "reply_to_message_id": int(reply_to_message_id) if reply_to_message_id is not None else None,
    }


class JobWorker:
    """Hesap başına kuyruk + job yürütücü."""

    def __init__(
        self,
        config: Config,
        db: Database,
        manager: TelegramManager,
        *,
        on_job_terminal: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.config = config
        self.db = db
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
        notify_terminal = True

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
            elif job["kind"] == "download":
                await self._run_download(job, cancel_event, run_progress)
            else:
                raise ApiError("INTERNAL", f"Bilinmeyen job türü: {job['kind']!r}", 500)
            logger.info("Job tamamlandı [job_id=%s kind=%s süre=%.2fs]", job_id, job["kind"], time.perf_counter() - started)
        except asyncio.CancelledError:
            # Sunucu kapanışı / task iptali: yarıda kalan iş failed + SERVER_RESTARTED.
            notify_terminal = False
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
            if notify_terminal and self.on_job_terminal is not None:
                try:
                    final_job = self.db.get_job(job_id)
                    if final_job is not None and final_job["status"] in TERMINAL_STATUSES:
                        self.on_job_terminal(final_job)
                except Exception:  # noqa: BLE001 - webhook tetikleme job sonucunu bozmasın
                    logger.exception("Terminal hook hatası [job_id=%s]", job_id)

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
        file_sha = await asyncio.to_thread(sha256_file, path)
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
                    "file_sha256": file_sha,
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
            reply_to_message_id = req.get("reply_to_message_id")
            reply_to_id = int(reply_to_message_id) if reply_to_message_id is not None else None
            if reply_to_id is not None:
                # Geçersiz yanıt hedefi mesaj göndermeden failed olsun (§12).
                await self.manager.ensure_message_exists(account, entity, reply_to_id)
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
                reply_to_message_id=reply_to_id,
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
                local_sha256=file_sha,
                reply_to_message_id=reply_to_id,
            )
            try:
                self.db.add_upload_hash(
                    sha256=file_sha,
                    account=account,
                    target=str(target),
                    topic=int(topic) if topic is not None else None,
                    job_id=job_id,
                    message_id=result["message_id"],
                    file_name=path.name,
                    size=int(size),
                    caption=str(req.get("caption", "")),
                )
            except Exception:  # noqa: BLE001 - defter hatası tamamlanan job'ı bozmasın
                logger.exception("Upload hash deftere yazılamadı [job_id=%s]", job_id)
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
        reply_to_id = int(req["reply_to_message_id"]) if req.get("reply_to_message_id") is not None else None
        if reply_to_id is not None:
            # Geçersiz yanıt hedefi mesaj göndermeden failed olsun (§12).
            await self.manager.ensure_message_exists(account, entity, reply_to_id)
        msg = await self.manager.send_text(
            account,
            entity,
            text=str(req["text"]),
            topic=int(req["topic"]) if req.get("topic") is not None else None,
            reply_to_message_id=int(req["reply_to_message_id"]) if req.get("reply_to_message_id") is not None else None,
            parse_mode=req.get("parse_mode"),
            silent=bool(req.get("silent", False)),
            cancel_event=cancel_event,
        )
        topic = int(req["topic"]) if req.get("topic") is not None else None
        self.db.finish_job(job_id, "done", result=build_message_result(msg=msg, topic=topic, reply_to_message_id=reply_to_id))

    # ------------------------------------------------------------------ download (§15)
    def _download_filename(self, requested: Any, info: dict[str, Any], chat_id: int | None, message_id: int) -> str:
        """İndirilecek dosya adını belirler: istek `filename` > belge adı > `telegram_<chat>_<msg>.<uzantı>`."""
        if requested:
            try:
                safe = validate_download_filename(str(requested))
                if safe:
                    return safe
            except ApiError:
                pass
        doc_name = sanitize_filename(info.get("doc_name"))
        if doc_name:
            return doc_name
        return fallback_download_filename(chat_id, message_id, info.get("mime"), info.get("media_type"))

    async def _run_download(
        self, job: dict[str, Any], cancel_event: asyncio.Event, run_progress: dict[str, Any]
    ) -> None:
        """İndirme job'ı: mesaj/medya çöz → `downloading` → `iter_download` → atomik `os.replace` → done.

        Geçici dosya `dest_dir/.<name>.part-<job_id>`; hata/iptalde silinir. Hedef ad
        varsa otomatik sonek (`ad (1).ext`); mevcut dosya ezilmez. En fazla 3 deneme
        (flood/bağlantı/RPC); hepsi başarısızsa `DOWNLOAD_FAILED` (502, retryable).
        """
        job_id = str(job["id"])
        account = str(job["account"])
        req = job["request"]
        chat_raw = str(req.get("chat") or "")
        message_id = int(req.get("message_id") or 0)
        link = req.get("message_link")
        link_topic = req.get("topic")

        dest_dir = validate_dest_dir(str(req.get("dest_dir", "")), self.config.allowed_roots, create=True)
        if cancel_event.is_set():
            raise JobCanceled()

        entity, message = await self.manager.get_message(account, chat_raw, message_id)
        info = downloadable_media(message)
        if info is None:
            raise ApiError(
                "NO_MEDIA",
                f"Mesajda indirilebilir medya yok (metin/servis mesajı): chat={chat_raw!r} message_id={message_id}",
                400,
                retryable=False,
                details={"chat": chat_raw, "message_id": message_id},
            )
        actual_message_id = int(getattr(message, "id", message_id) or message_id)
        try:
            chat_id: int | None = int(utils.get_peer_id(entity))
        except Exception:  # noqa: BLE001
            chat_id = getattr(message, "chat_id", None)
        expected = info.get("expected_size")
        expected_size = int(expected) if expected is not None else None
        base_name = self._download_filename(req.get("filename"), info, chat_id, actual_message_id)
        temp_name = "." + _truncate_name(base_name, 180) + f".part-{job_id}"
        tmp_path = dest_dir / temp_name

        initial = default_progress(expected_size or 0, 0)
        run_progress["last"] = initial
        self.db.update_progress(job_id, initial)
        client = await self.manager.get_client(account)
        self.db.set_status(job_id, "downloading")

        flood_waits = 0
        retries = 0
        written = 0
        sha256_hex = ""
        last_error: Exception | None = None
        moved = False
        started = time.perf_counter()
        try:
            for attempt in range(1, 4):
                if cancel_event.is_set():
                    raise JobCanceled()
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                digest = hashlib.sha256()
                written = 0
                last_emit = 0.0
                attempt_started = time.perf_counter()
                try:
                    with open(tmp_path, "wb") as handle:
                        async for chunk in client.iter_download(info["media"], request_size=512 * 1024):
                            if cancel_event.is_set():
                                raise JobCanceled()
                            if not chunk:
                                continue
                            handle.write(chunk)
                            digest.update(chunk)
                            written += len(chunk)
                            now = time.perf_counter()
                            if now - last_emit >= 0.25:
                                last_emit = now
                                progress = _download_progress(
                                    written, expected_size, attempt_started, flood_waits, retries
                                )
                                run_progress["last"] = progress
                                self.db.update_progress(job_id, progress)
                        handle.flush()
                        try:
                            os.fsync(handle.fileno())
                        except OSError:
                            pass
                    sha256_hex = digest.hexdigest()
                    if written <= 0:
                        raise ApiError("DOWNLOAD_FAILED", "İndirme boş dosya döndürdü.", 502, retryable=True)
                    if expected_size is not None and written != expected_size:
                        raise ApiError(
                            "DOWNLOAD_FAILED",
                            f"İndirilen boyut beklenenle uyuşmuyor: {written}/{expected_size} bayt.",
                            502,
                            retryable=True,
                            details={"bytes": written, "expected_size": expected_size},
                        )
                    last_error = None
                    break
                except JobCanceled:
                    raise
                except FloodWaitExceeded:
                    raise
                except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                    seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                    flood_waits += 1
                    last_error = exc
                    if seconds > int(self.config.max_flood_wait_s) or attempt >= 3:
                        raise FloodWaitExceeded(seconds, premium=isinstance(exc, errors.FloodPremiumWaitError)) from exc
                    retries += 1
                    if not await _sleep_or_cancel(seconds + 1, cancel_event):
                        raise JobCanceled()
                    continue
                except ApiError as exc:
                    last_error = exc
                    if attempt >= 3:
                        raise
                    retries += 1
                    if not await _sleep_or_cancel(min(2 ** attempt, 8), cancel_event):
                        raise JobCanceled()
                    continue
                except (errors.RPCError, ConnectionError, OSError, asyncio.TimeoutError) as exc:
                    last_error = exc
                    if attempt >= 3:
                        raise ApiError(
                            "DOWNLOAD_FAILED",
                            f"İndirme 3 denemede başarısız: {type(exc).__name__}: {exc}",
                            502,
                            retryable=True,
                            details={"attempts": 3},
                        ) from exc
                    retries += 1
                    if not await _sleep_or_cancel(min(2 ** attempt, 8), cancel_event):
                        raise JobCanceled()
                    continue
            else:
                raise ApiError(
                    "DOWNLOAD_FAILED",
                    f"İndirme tamamlanamadı: {type(last_error).__name__ if last_error else 'bilinmeyen hata'}",
                    502,
                    retryable=True,
                )

            if cancel_event.is_set():
                raise JobCanceled()
            final_path = _unique_dest_path(dest_dir, base_name)
            os.replace(tmp_path, final_path)
            moved = True
            elapsed = max(time.perf_counter() - started, 1e-9)
            final_progress = {
                "bytes_done": int(written),
                "bytes_total": int(expected_size) if expected_size is not None else int(written),
                "percent": 100.0,
                "speed_mb_s": round(written / 1048576.0 / elapsed, 2),
                "parts_done": 0,
                "parts_total": 0,
                "in_flight": 0,
                "elapsed_s": round(elapsed, 2),
                "flood_waits": int(flood_waits),
                "retries": int(retries),
            }
            result = {
                "source": {
                    "chat": chat_profile(entity),
                    "message_id": actual_message_id,
                    "message_link": link,
                    "topic": int(link_topic) if link_topic is not None else None,
                },
                "path": str(final_path),
                "file_name": final_path.name,
                "size": int(written),
                "bytes": int(written),
                "sha256": sha256_hex,
                "media_type": info["media_type"],
                "duration": info["duration"],
                "width": info["width"],
                "height": info["height"],
                "dest_dir": str(dest_dir),
                "verification": {
                    "size_ok": bool(expected_size is None or written == expected_size),
                    "expected_size": expected_size,
                    "sha256": sha256_hex,
                },
            }
            self.db.finish_job(job_id, "done", result=result, progress=final_progress)
        finally:
            if not moved:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
