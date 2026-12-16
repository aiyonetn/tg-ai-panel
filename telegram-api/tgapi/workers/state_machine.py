"""Job durum makinesi: yürütme, hata/iptal yönetimi ve terminal bildirimi."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from ..domain.constants import TERMINAL_STATUSES
from ..domain.errors import (
    CANCELED_ERROR,
    SERVER_RESTARTED_ERROR,
    ApiError,
    FloodWaitExceeded,
    JobCanceled,
)
from .runners import album_runner, download_runner, forward_runner, message_runner, upload_runner

logger = logging.getLogger("tgapi.worker")


async def run_job(worker: Any, job_id: str) -> None:
    """Tek job'ı durum makinesine göre yürütür ve terminal duruma yazar."""
    job = worker.jobs.get_job(job_id)
    if job is None or job["status"] != "queued":
        return
    if not worker.jobs.try_start_job(job_id):
        return
    job = worker.jobs.get_job(job_id) or job
    cancel_event = asyncio.Event()
    worker._cancel_events[job_id] = cancel_event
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
            await upload_runner.run_upload(worker, job, cancel_event, run_progress)
        elif job["kind"] == "album":
            await album_runner.run_album(worker, job, cancel_event, run_progress)
        elif job["kind"] == "send_message":
            await message_runner.run_send_message(worker, job, cancel_event)
        elif job["kind"] == "download":
            await download_runner.run_download(worker, job, cancel_event, run_progress)
        elif job["kind"] == "forward":
            await forward_runner.run_forward(worker, job, cancel_event)
        else:
            raise ApiError("INTERNAL", f"Bilinmeyen job türü: {job['kind']!r}", 500)
        logger.info("Job tamamlandı [job_id=%s kind=%s süre=%.2fs]", job_id, job["kind"], time.perf_counter() - started)
    except asyncio.CancelledError:
        # Sunucu kapanışı / task iptali: yarıda kalan iş failed + SERVER_RESTARTED.
        notify_terminal = False
        logger.warning("Job iptal edildi (kapanış) [job_id=%s]; SERVER_RESTARTED işaretleniyor.", job_id)
        worker.jobs.finish_job(job_id, "failed", error=SERVER_RESTARTED_ERROR, progress=_final_progress())
        raise
    except JobCanceled:
        logger.info("Job kullanıcı tarafından iptal edildi [job_id=%s]", job_id)
        worker.jobs.finish_job(job_id, "canceled", error=CANCELED_ERROR, progress=_final_progress())
    except FloodWaitExceeded as exc:
        message = (
            f"Telegram flood beklemesi {exc.seconds} sn; TGAPI_MAX_FLOOD_WAIT_S="
            f"{worker.config.max_flood_wait_s} sn sınırını aştı. Daha sonra 'retry' ile deneyin."
        )
        logger.warning("Job flood nedeniyle başarısız [job_id=%s seconds=%s]", job_id, exc.seconds)
        worker.jobs.finish_job(
            job_id,
            "failed",
            error={"code": "FLOOD_WAIT", "message": message, "retryable": True},
            progress=_final_progress(),
        )
    except ApiError as exc:
        logger.warning("Job başarısız [job_id=%s code=%s]: %s", job_id, exc.code, exc.message)
        worker.jobs.finish_job(
            job_id,
            "failed",
            error={"code": exc.code, "message": exc.message, "retryable": bool(exc.retryable)},
            progress=_final_progress(),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Job beklenmedik hata [job_id=%s]", job_id)
        worker.jobs.finish_job(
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
        worker._cancel_events.pop(job_id, None)
        if notify_terminal and worker.on_job_terminal is not None:
            try:
                final_job = worker.jobs.get_job(job_id)
                if final_job is not None and final_job["status"] in TERMINAL_STATUSES:
                    worker.on_job_terminal(final_job)
            except Exception:  # noqa: BLE001 - webhook tetikleme job sonucunu bozmasın
                logger.exception("Terminal hook hatası [job_id=%s]", job_id)
