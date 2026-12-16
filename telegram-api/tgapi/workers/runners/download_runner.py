"""İndirme job'ı yürütücüsü (CONTRACT §15)."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from pathlib import Path
from typing import Any

from telethon import errors, utils

from ...domain.errors import (
    ApiError,
    FloodWaitExceeded,
    JobCanceled,
)
from ...domain.filenames import fallback_download_filename, sanitize_filename, validate_download_filename
from ...persistence.repositories import default_progress
from ...security.paths import validate_dest_dir
from ...telegram.mapping import chat_profile, downloadable_media

logger = logging.getLogger("tgapi.worker")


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


def _download_filename(requested: Any, info: dict[str, Any], chat_id: int | None, message_id: int) -> str:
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


async def run_download(
    worker: Any, job: dict[str, Any], cancel_event: asyncio.Event, run_progress: dict[str, Any]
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

    dest_dir = validate_dest_dir(str(req.get("dest_dir", "")), worker.config.allowed_roots, create=True)
    if cancel_event.is_set():
        raise JobCanceled()

    entity, message = await worker.manager.get_message(account, chat_raw, message_id)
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
    base_name = _download_filename(req.get("filename"), info, chat_id, actual_message_id)
    temp_name = "." + _truncate_name(base_name, 180) + f".part-{job_id}"
    tmp_path = dest_dir / temp_name

    initial = default_progress(expected_size or 0, 0)
    run_progress["last"] = initial
    worker.jobs.update_progress(job_id, initial)
    client = await worker.manager.get_client(account)
    worker.jobs.set_status(job_id, "downloading")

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
                            worker.jobs.update_progress(job_id, progress)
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
                if seconds > int(worker.config.max_flood_wait_s) or attempt >= 3:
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
        worker.jobs.finish_job(job_id, "done", result=result, progress=final_progress)
    finally:
        if not moved:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
