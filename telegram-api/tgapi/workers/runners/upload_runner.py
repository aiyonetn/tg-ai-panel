"""Upload job'ı yürütücüsü: doğrula → (medya hazırla) → uploading → (dry_run|sending) → done."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from ...domain.errors import ApiError, JobCanceled
from ...domain.hashing import sha256_file
from ...persistence.repositories import default_progress
from ...security.paths import validate_file_path
from ...uploads import engine as upload_engine
from ...uploads import media as upload_media
from ..results.upload_result import build_upload_result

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


async def run_upload(
    worker: Any, job: dict[str, Any], cancel_event: asyncio.Event, run_progress: dict[str, Any]
) -> None:
    """Upload job'ı: doğrula → (medya hazırla) → uploading → (dry_run|sending) → done."""
    job_id = str(job["id"])
    account = str(job["account"])
    req = job["request"]
    dry_run = bool(req.get("dry_run", False))
    topic = req.get("topic")
    target = req.get("target")
    part_size_kb = int(req.get("part_size_kb", 512))
    concurrency = int(req.get("concurrency", worker.config.default_concurrency))

    # Dosya yeniden doğrulanır (job oluşturulduktan sonra silinmiş/taşınmış olabilir).
    path = validate_file_path(str(req.get("file_path", "")), worker.config.allowed_roots)
    size = path.stat().st_size
    file_sha = await asyncio.to_thread(sha256_file, path)
    part_size = part_size_kb * 1024
    part_count = (size + part_size - 1) // part_size

    profile = await worker.manager.profile(account)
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
    worker.jobs.update_progress(job_id, initial)
    client = await worker.manager.get_client(account)

    # Video attribute + kapak hazırlığı (as=video ise ffprobe zorunlu → erken hata).
    media: upload_media.MediaPlan | None = None
    if not dry_run:
        media = upload_media.prepare_media(
            path,
            as_mode=str(req.get("as", "auto")),
            thumbnail_mode=str(req.get("thumbnail", "auto")),
            supports_streaming=bool(req.get("supports_streaming", True)),
            allowed_roots=worker.config.allowed_roots,
            tmp_dir=worker.config.tmp_dir,
            job_id=job_id,
        )
    try:
        worker.jobs.set_status(job_id, "uploading")
        last_write = {"t": 0.0}

        def on_progress(snapshot: dict[str, Any]) -> None:
            snap = _progress_from_snapshot(snapshot)
            run_progress["last"] = snap
            now = time.perf_counter()
            if now - last_write["t"] >= 0.4 or snapshot.get("bytes_done", 0) >= size:
                last_write["t"] = now
                worker.jobs.update_progress(job_id, snap)

        outcome = await upload_engine.parallel_upload(
            client,
            path,
            concurrency=concurrency,
            part_size_kb=part_size_kb,
            dry_run=dry_run,
            cancel_event=cancel_event,
            progress_cb=on_progress,
            max_parts=max_parts,
            max_flood_wait_s=worker.config.max_flood_wait_s,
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
            worker.jobs.finish_job(job_id, "done", result=result, progress=final_progress)
            return

        entity = await worker.manager.resolve_entity(account, target)
        if cancel_event.is_set():
            raise JobCanceled()
        reply_to_message_id = req.get("reply_to_message_id")
        reply_to_id = int(reply_to_message_id) if reply_to_message_id is not None else None
        if reply_to_id is not None:
            # Geçersiz yanıt hedefi mesaj göndermeden failed olsun (§12).
            await worker.manager.ensure_message_exists(account, entity, reply_to_id)
        worker.jobs.set_status(job_id, "sending")
        send_started = time.perf_counter()
        assert media is not None
        msg = await worker.manager.send_upload(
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
            worker.upload_hashes.add_upload_hash(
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
        worker.jobs.finish_job(job_id, "done", result=result, progress=final_progress)
    finally:
        if media is not None:
            media.cleanup()
