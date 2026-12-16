"""Album job'ı yürütücüsü (CONTRACT §19)."""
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
from ..results.album_result import build_album_result

logger = logging.getLogger("tgapi.worker")


async def run_album(
    worker: Any, job: dict[str, Any], cancel_event: asyncio.Event, run_progress: dict[str, Any]
) -> None:
    """Albüm job'ı: doğrula → medya hazırla → öğeleri sırayla yükle → gönderim → done.

    Durum makinesi: `queued → running → uploading → sending → done/failed/canceled`.
    Öğeler `items` sırasıyla §5 upload motoruyla (`parallel_upload`) yüklenir;
    progress toplam bayt/parça üzerinden toplanır. Tümü yüklendikten sonra hedef
    çözülür, `reply_to_message_id` doğrulanır (`MESSAGE_NOT_FOUND`) ve öğeler
    `media_class` (`video` | `document`) sınıfına göre ardışık koşulara ayrılıp her
    koşu ayrı `messages.sendMultiMedia` çağrısıyla gönderilir (§19.1): aynı medya
    sınıfı tek grupta birleşir, karışık sınıf ayrı ardışık koşulara bölünür. `cancel_event`
    öğeler arasında, parça döngüsünde, gönderim öncesinde ve her koşunun başında
    kontrol edilir; öğe yüklemesi sırasında/ilk koşudan önce iptalde mesaj gönderilmez,
    job `canceled` olur. Birden fazla koşulu albümde önceki koşuların mesajları
    gönderildikten sonra iptal/hatada o mesajlar geri alınamaz (Telegram'da silme
    yoktur); job failed sonrası retry tüm öğeleri yeniden yükleyip gönderir (çift
    mesaj riski). Hatalar mevcut upload kodlarıyla
    eşlenir (`UPLOAD_FAILED` 502 retryable, `FLOOD_WAIT`, `FILE_NOT_FOUND`,
    `PATH_NOT_ALLOWED`, `FILE_TOO_LARGE`, `VIDEO_METADATA_FAILED`, `TARGET_INVALID`,
    `MESSAGE_NOT_FOUND`, `SERVER_RESTARTED`).
    """
    job_id = str(job["id"])
    account = str(job["account"])
    req = job["request"]
    items = list(req.get("items") or [])
    if not items:
        raise ApiError("VALIDATION_ERROR", "Albüm öğeleri boş.", 422, details={"field": "items"})
    topic = int(req["topic"]) if req.get("topic") is not None else None
    target = str(req.get("target") or "")
    reply_to_message_id = req.get("reply_to_message_id")
    reply_to_id = int(reply_to_message_id) if reply_to_message_id is not None else None
    silent = bool(req.get("silent", False))
    part_size_kb = int(req.get("part_size_kb", 512))
    concurrency = int(req.get("concurrency", worker.config.default_concurrency))

    # Dosyalar yeniden doğrulanır (job oluşturulduktan sonra silinmiş/taşınmış olabilir).
    paths = [validate_file_path(str(item.get("file_path", "")), worker.config.allowed_roots) for item in items]
    sizes = [path.stat().st_size for path in paths]
    part_size = part_size_kb * 1024
    part_counts = [(size + part_size - 1) // part_size for size in sizes]
    total_bytes = int(sum(sizes))
    total_parts = int(sum(part_counts))

    profile = await worker.manager.profile(account)
    max_parts = int(profile["max_parts"])
    for idx, part_count in enumerate(part_counts):
        if part_count > max_parts:
            raise ApiError(
                "FILE_TOO_LARGE",
                f"Dosya çok büyük: items[{idx}] {part_count} parça > {max_parts} parça sınırı "
                f"({account} hesabı, {'premium' if profile['premium'] else 'non-premium'}).",
                400,
                retryable=False,
                details={
                    "index": idx,
                    "file": paths[idx].name,
                    "part_count": part_count,
                    "max_parts": max_parts,
                    "part_size_kb": part_size_kb,
                },
            )

    initial = default_progress(total_bytes, total_parts)
    run_progress["last"] = initial
    worker.jobs.update_progress(job_id, initial)
    client = await worker.manager.get_client(account)
    shas = [await asyncio.to_thread(sha256_file, path) for path in paths]

    plans: list[upload_media.MediaPlan] = []
    try:
        # Video attribute + kapak hazırlığı (as=video ise ffprobe zorunlu → erken hata).
        for idx, (item, path) in enumerate(zip(items, paths)):
            plans.append(
                upload_media.prepare_media(
                    path,
                    as_mode=str(item.get("as", "auto")),
                    thumbnail_mode=str(item.get("thumbnail", "auto")),
                    supports_streaming=bool(item.get("supports_streaming", True)),
                    allowed_roots=worker.config.allowed_roots,
                    tmp_dir=worker.config.tmp_dir,
                    job_id=f"{job_id}_{idx}",
                )
            )
        worker.jobs.set_status(job_id, "uploading")
        last_write = {"t": 0.0}
        upload_started = time.perf_counter()
        bytes_before = 0
        parts_before = 0
        flood_total = 0
        retry_total = 0
        outcomes: list[upload_engine.UploadOutcome] = []

        for idx, path in enumerate(paths):
            if cancel_event.is_set():
                raise JobCanceled()

            def on_progress(
                snapshot: dict[str, Any],
                *,
                bytes_before: int = bytes_before,
                parts_before: int = parts_before,
                flood_base: int = flood_total,
                retry_base: int = retry_total,
            ) -> None:
                done = bytes_before + int(snapshot.get("bytes_done", 0) or 0)
                now = time.perf_counter()
                elapsed = max(now - upload_started, 1e-9)
                snap = {
                    "bytes_done": int(done),
                    "bytes_total": total_bytes,
                    "percent": round(done * 100.0 / total_bytes, 2) if total_bytes > 0 else 0.0,
                    "speed_mb_s": round(done / 1048576.0 / elapsed, 2),
                    "parts_done": int(parts_before + int(snapshot.get("parts_done", 0) or 0)),
                    "parts_total": total_parts,
                    "in_flight": int(snapshot.get("in_flight", 0) or 0),
                    "elapsed_s": round(elapsed, 2),
                    "flood_waits": int(flood_base + int(snapshot.get("flood_waits", 0) or 0)),
                    "retries": int(retry_base + int(snapshot.get("retries", 0) or 0)),
                }
                run_progress["last"] = snap
                write_now = time.perf_counter()
                if write_now - last_write["t"] >= 0.4 or done >= total_bytes:
                    last_write["t"] = write_now
                    worker.jobs.update_progress(job_id, snap)

            outcome = await upload_engine.parallel_upload(
                client,
                path,
                concurrency=concurrency,
                part_size_kb=part_size_kb,
                dry_run=False,
                cancel_event=cancel_event,
                progress_cb=on_progress,
                max_parts=max_parts,
                max_flood_wait_s=worker.config.max_flood_wait_s,
            )
            outcomes.append(outcome)
            bytes_before += int(sizes[idx])
            parts_before += int(part_counts[idx])
            flood_total += int(outcome.flood_waits)
            retry_total += int(outcome.retries)
            if cancel_event.is_set():
                raise JobCanceled()

        upload_seconds_total = sum(float(outcome.upload_seconds) for outcome in outcomes)
        upload_progress = {
            "bytes_done": total_bytes,
            "bytes_total": total_bytes,
            "percent": 100.0,
            "speed_mb_s": round(total_bytes / 1048576.0 / max(upload_seconds_total, 1e-9), 2),
            "parts_done": total_parts,
            "parts_total": total_parts,
            "in_flight": 0,
            "elapsed_s": round(time.perf_counter() - upload_started, 2),
            "flood_waits": int(flood_total),
            "retries": int(retry_total),
        }
        run_progress["last"] = upload_progress
        worker.jobs.update_progress(job_id, upload_progress)
        entity = await worker.manager.resolve_entity(account, target)
        if cancel_event.is_set():
            raise JobCanceled()
        if reply_to_id is not None:
            # Geçersiz yanıt hedefi albüm gönderilmeden failed olsun (§12/§19).
            await worker.manager.ensure_message_exists(account, entity, reply_to_id)
        if cancel_event.is_set():
            raise JobCanceled()
        worker.jobs.set_status(job_id, "sending")
        send_started = time.perf_counter()
        album_specs = [
            {
                "input_file": outcomes[i].input_file,
                "caption": str(items[i].get("caption", "") or ""),
                "parse_mode": items[i].get("parse_mode"),
                "attributes": plans[i].attributes,
                "thumb": plans[i].thumb,
                "supports_streaming": bool(items[i].get("supports_streaming", True)),
                "force_document": not plans[i].is_video,
                "media_class": "video" if plans[i].is_video else "document",
            }
            for i in range(len(items))
        ]
        messages = await worker.manager.send_album(
            account,
            entity,
            album_specs,
            topic=topic,
            reply_to_message_id=reply_to_id,
            silent=silent,
            cancel_event=cancel_event,
        )
        send_seconds = time.perf_counter() - send_started
        items_meta = [
            {
                "file_name": paths[i].name,
                "size": int(sizes[i]),
                "sha256": shas[i],
                "is_video": bool(plans[i].is_video),
            }
            for i in range(len(items))
        ]
        result = build_album_result(
            messages=messages,
            items_meta=items_meta,
            topic=topic,
            reply_to_message_id=reply_to_id,
            silent=silent,
            upload_seconds=upload_seconds_total,
            send_seconds=send_seconds,
            flood_waits=flood_total,
            retries=retry_total,
        )
        worker.jobs.finish_job(job_id, "done", result=result, progress=upload_progress)
    finally:
        for plan in plans:
            plan.cleanup()
