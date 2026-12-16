"""Telethon paralel parça yükleme motoru — FastAPI'den bağımsız.

Tasarım (CONTRACT §5):
- Tek TCP bağlantısı (`TelegramClient`); aynı istemci üzerinde `concurrency`
  kadar `SaveBigFilePartRequest`/`SaveFilePartRequest` uçuşta (semaphore).
- 512 KiB varsayılan parça (128/256/512); >10 MiB `saveBigFilePart` + `InputFileBig`,
  ≤10 MiB `saveFilePart` + MD5 + `InputFile`.
- `cryptg` varsa hızlı AES; yoksa uyarı logu (hata değil).
- Parça okuma `os.pread` + executor; ilerleme 2 sn'lik hız penceresiyle raporlanır.
- Flood/retry: kısa flood'da uyu + aynı parçayı tekrar dene (6 deneme); sınırı aşan
  flood `FloodWaitExceeded` → iş `FLOOD_WAIT` (retryable). Bağlantı hatalarında
  2,4,8... sn backoff (6 deneme). `saveFilePart` False → tekrar.
- `cancel_event` set edilince yeni parça başlatılmaz; uçuştaki parçalar tamamlanır;
  flood/backoff uykusu iptal edilebilir; sonuç `JobCanceled`.
- `dry_run=True` yalnızca parçaları yükler; mesaj gönderilmez.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from telethon import errors, helpers
from telethon.crypto import aes as _aes
from telethon.tl.functions.upload import SaveBigFilePartRequest, SaveFilePartRequest
from telethon.tl.types import DocumentAttributeVideo, InputFile, InputFileBig

from .domain.errors import ApiError, FloodWaitExceeded, JobCanceled
from .security import paths as path_utils

logger = logging.getLogger("tgapi.engine")

BIG_FILE_THRESHOLD = 10 * 1024 * 1024  # 10 MiB
PART_SIZE_KB_DEFAULT = 512
ALLOWED_PART_SIZES_KB = (128, 256, 512)
MAX_PART_RETRIES = 6
MAX_CONCURRENCY = 32
VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi"})
DEFAULT_MAX_PARTS = 8000
DEFAULT_MAX_FLOOD_WAIT_S = 120

_cryptg_warned = False


# --------------------------------------------------------------------------- yardımcılar
def cryptg_available() -> bool:
    """`cryptg` (hızlı AES-IGE C eklentisi) yüklü mü?"""
    return bool(getattr(_aes, "cryptg", None))


def aes_backend() -> str:
    """Etkin AES-IGE arka ucu: `cryptg` | `libssl` | `pyaes` (health için)."""
    if cryptg_available():
        return "cryptg"
    if getattr(getattr(_aes, "libssl", None), "encrypt_ige", None):
        return "libssl"
    return "pyaes"


def _warn_cryptg_once() -> None:
    global _cryptg_warned
    if _cryptg_warned:
        return
    _cryptg_warned = True
    if not cryptg_available():
        logger.warning(
            "cryptg bulunamadı; AES-IGE yavaş yoldan (libssl/pyaes) çalışacak. "
            "Hız için 'pip install cryptg' önerilir (hata değil, yalnızca uyarı)."
        )


def _read_exact(fd: int, length: int, offset: int) -> bytes:
    """`os.pread` ile `offset`'ten `length` bayt okur (kısa okumalara karşı döngülü)."""
    chunks: list[bytes] = []
    got = 0
    while got < length:
        chunk = os.pread(fd, length - got, offset + got)
        if not chunk:
            break
        chunks.append(chunk)
        got += len(chunk)
    return b"".join(chunks)


def _file_md5(path: Path) -> str:
    """Dosyanın MD5 özeti (≤10 MiB `InputFile` için)."""
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


async def _sleep_or_cancel(seconds: float, cancel_event: asyncio.Event | None) -> bool:
    """`seconds` kadar uyur; iptal gelirse erken döner (`False` = iptal edildi)."""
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


# --------------------------------------------------------------------------- veri tipleri
@dataclass
class UploadOutcome:
    """`parallel_upload` sonucu: yüklenmiş dosya + ölçümler."""

    file_id: int
    part_count: int
    part_size: int
    size: int
    is_big: bool
    input_file: Any
    upload_seconds: float
    avg_mb_s: float
    flood_waits: int
    retries: int
    dry_run: bool = False


@dataclass
class MediaPlan:
    """`as` / `thumbnail` kararları: video attribute'ları ve kapak yolu."""

    is_video: bool = False
    attributes: list[Any] = field(default_factory=list)
    thumb: Path | None = None
    generated_thumb: Path | None = None

    def cleanup(self) -> None:
        """Motorun ürettiği geçici kapağı siler (kullanıcı dosyasına dokunmaz)."""
        if self.generated_thumb is not None:
            try:
                self.generated_thumb.unlink(missing_ok=True)
            except OSError:
                pass
            self.generated_thumb = None


# --------------------------------------------------------------------------- paralel upload
async def parallel_upload(
    client: Any,
    path: str | Path,
    *,
    concurrency: int = 8,
    part_size_kb: int = PART_SIZE_KB_DEFAULT,
    dry_run: bool = False,
    cancel_event: asyncio.Event | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    max_parts: int = DEFAULT_MAX_PARTS,
    max_flood_wait_s: int = DEFAULT_MAX_FLOOD_WAIT_S,
) -> UploadOutcome:
    """Dosyayı tek bağlantıda paralel parçalarla yükler ve `UploadOutcome` döner.

    `client`: `await client(request)` çağrılabilen Telethon istemcisi (veya fake).
    `progress_cb`: her parça/flood/retry olayında `progress` sözlüğüyle çağrılır.
    İptalde `JobCanceled`, aşılan flood'da `FloodWaitExceeded`, parça hatalarında
    `ApiError("UPLOAD_FAILED", ...)` fırlatır.
    """
    _warn_cryptg_once()
    path = Path(path)
    if not 1 <= int(concurrency) <= MAX_CONCURRENCY:
        raise ValueError(f"concurrency 1..{MAX_CONCURRENCY} aralığında olmalı: {concurrency}")
    if int(part_size_kb) not in ALLOWED_PART_SIZES_KB:
        raise ValueError(f"part_size_kb {ALLOWED_PART_SIZES_KB} değerlerinden biri olmalı: {part_size_kb}")

    size = path.stat().st_size
    if size <= 0:
        raise ApiError("VALIDATION_ERROR", f"Dosya boş: {path}", 422)
    part_size = int(part_size_kb) * 1024
    part_count = (size + part_size - 1) // part_size
    if part_count > int(max_parts):
        raise ApiError(
            "FILE_TOO_LARGE",
            f"Dosya çok büyük: {part_count} parça > {max_parts} parça sınırı "
            f"({part_size_kb} KB parça ile en fazla {max_parts * part_size // 1048576} MiB). "
            "Premium olmayan hesap 4000 parça (2 GiB @512KB), Premium 8000 parça (4 GiB @512KB) destekler.",
            400,
            details={"part_count": part_count, "max_parts": int(max_parts), "part_size_kb": int(part_size_kb)},
        )
    is_big = size > BIG_FILE_THRESHOLD
    file_id = helpers.generate_random_long()
    md5_hex: str | None = None
    if not is_big:
        md5_hex = await asyncio.to_thread(_file_md5, path)

    fd = os.open(path, os.O_RDONLY)
    loop = asyncio.get_running_loop()
    sem = asyncio.Semaphore(int(concurrency))
    state: dict[str, int] = {"done": 0, "parts_done": 0, "in_flight": 0, "flood_waits": 0, "retries": 0}
    samples: deque[tuple[float, int]] = deque(maxlen=64)
    started = time.perf_counter()
    next_index = 0

    def snapshot() -> dict[str, Any]:
        now = time.perf_counter()
        elapsed = max(now - started, 0.0)
        done = state["done"]
        if len(samples) >= 2:
            dt = samples[-1][0] - samples[0][0]
            db = samples[-1][1] - samples[0][1]
            speed = (db / dt / 1048576.0) if dt > 1e-6 else 0.0
        else:
            speed = (done / elapsed / 1048576.0) if elapsed > 1e-6 else 0.0
        return {
            "bytes_done": done,
            "bytes_total": size,
            "percent": round(done * 100.0 / size, 2),
            "speed_mb_s": round(max(speed, 0.0), 2),
            "parts_done": state["parts_done"],
            "parts_total": part_count,
            "in_flight": state["in_flight"],
            "elapsed_s": round(elapsed, 2),
            "flood_waits": state["flood_waits"],
            "retries": state["retries"],
        }

    def emit() -> None:
        if progress_cb is None:
            return
        try:
            progress_cb(snapshot())
        except Exception:  # noqa: BLE001 - ilerleme geri çağrısı işi bozmasın
            logger.exception("progress_cb hatası yutuldu")

    async def upload_one(index: int) -> None:
        async with sem:
            if cancel_event is not None and cancel_event.is_set():
                return
            offset = index * part_size
            read_len = min(part_size, size - offset)
            state["in_flight"] += 1
            last_err: Exception | None = None
            try:
                data = await loop.run_in_executor(None, _read_exact, fd, read_len, offset)
                if len(data) != read_len:
                    raise ApiError(
                        "UPLOAD_FAILED",
                        f"Parça {index} okunamadı ({len(data)}/{read_len} bayt); dosya değişmiş olabilir.",
                        502,
                        retryable=True,
                        details={"part": index},
                    )
                if is_big:
                    request = SaveBigFilePartRequest(file_id, index, part_count, data)
                else:
                    request = SaveFilePartRequest(file_id, index, data)
                for attempt in range(1, MAX_PART_RETRIES + 1):
                    if cancel_event is not None and cancel_event.is_set():
                        return
                    try:
                        ok = await client(request)
                        if ok:
                            last_err = None
                            break
                        last_err = RuntimeError(f"saveFilePart({index}) False döndü")
                        state["retries"] += 1
                        emit()
                        if attempt < MAX_PART_RETRIES:
                            if not await _sleep_or_cancel(min(0.5 * (2 ** (attempt - 1)), 4.0), cancel_event):
                                return
                    except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                        seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                        premium = isinstance(exc, errors.FloodPremiumWaitError)
                        state["flood_waits"] += 1
                        emit()
                        if seconds > int(max_flood_wait_s) or attempt >= MAX_PART_RETRIES:
                            raise FloodWaitExceeded(seconds, premium=premium) from exc
                        if not await _sleep_or_cancel(seconds + 1, cancel_event):
                            return
                        state["retries"] += 1
                        last_err = exc
                        emit()
                    except asyncio.CancelledError:
                        raise
                    except (errors.RPCError, ConnectionError, OSError, asyncio.TimeoutError) as exc:
                        last_err = exc
                        state["retries"] += 1
                        emit()
                        if attempt >= MAX_PART_RETRIES:
                            break
                        if not await _sleep_or_cancel(min(2 ** attempt, 8), cancel_event):
                            return
                if last_err is not None:
                    raise ApiError(
                        "UPLOAD_FAILED",
                        f"Parça {index} {MAX_PART_RETRIES} denemede yüklenemedi: "
                        f"{type(last_err).__name__}: {last_err}",
                        502,
                        retryable=True,
                        details={"part": index, "attempts": MAX_PART_RETRIES},
                    )
            finally:
                state["in_flight"] -= 1
            state["done"] += read_len
            state["parts_done"] += 1
            samples.append((time.perf_counter(), state["done"]))
            emit()

    async def worker_loop() -> None:
        nonlocal next_index
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return
            if next_index >= part_count:
                return
            index = next_index
            next_index += 1
            await upload_one(index)

    emit()
    workers = [asyncio.create_task(worker_loop()) for _ in range(int(concurrency))]
    try:
        try:
            await asyncio.gather(*workers)
        except BaseException:
            for task in workers:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise
    finally:
        os.close(fd)

    if cancel_event is not None and cancel_event.is_set():
        raise JobCanceled()
    if state["parts_done"] != part_count:
        raise ApiError(
            "UPLOAD_FAILED",
            f"Yükleme tamamlanamadı: {state['parts_done']}/{part_count} parça.",
            502,
            retryable=True,
            details={"parts_done": state["parts_done"], "parts_total": part_count},
        )

    elapsed = max(time.perf_counter() - started, 1e-9)
    avg_mb_s = size / 1048576.0 / elapsed
    emit()
    if is_big:
        input_file: Any = InputFileBig(file_id, part_count, path.name)
    else:
        input_file = InputFile(file_id, part_count, path.name, md5_checksum=md5_hex)
    return UploadOutcome(
        file_id=file_id,
        part_count=part_count,
        part_size=part_size,
        size=size,
        is_big=is_big,
        input_file=input_file,
        upload_seconds=elapsed,
        avg_mb_s=avg_mb_s,
        flood_waits=state["flood_waits"],
        retries=state["retries"],
        dry_run=bool(dry_run),
    )


# --------------------------------------------------------------------------- medya hazırlığı
def probe_video(path: str | Path) -> dict[str, int] | None:
    """`ffprobe` ile ilk video akışının genişlik/yükseklik/süresini okur; olmazsa `None`."""
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "json", str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        payload = json.loads(proc.stdout or "{}")
    except ValueError:
        return None
    streams = payload.get("streams") or []
    if not streams:
        return None
    stream = streams[0] if isinstance(streams[0], dict) else {}
    try:
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    try:
        duration = int(round(float((payload.get("format") or {}).get("duration") or 0)))
    except (TypeError, ValueError):
        duration = 0
    return {"width": width, "height": height, "duration": max(duration, 0)}


def generate_thumbnail(path: str | Path, out_path: str | Path) -> Path | None:
    """Videodan 1. saniyeden 320px genişlikte JPG kapak üretir; başarısızsa `None`."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    for seek in ("1", "0"):
        try:
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", seek, "-i", str(path), "-vframes", "1",
                    "-vf", "scale=320:-2", "-q:v", "4", str(out),
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        try:
            if out.is_file() and out.stat().st_size > 0:
                return out
        except OSError:
            return None
    return None


def prepare_media(
    path: str | Path,
    *,
    as_mode: str = "auto",
    thumbnail_mode: str = "auto",
    supports_streaming: bool = True,
    allowed_roots: list[Path] | None = None,
    tmp_dir: str | Path | None = None,
    job_id: str = "job",
) -> MediaPlan:
    """`as` ve `thumbnail` kurallarını uygular; video attribute'ları + kapağı hazırlar.

    - `as=auto`: video uzantısı + `ffprobe` başarılıysa video; değilse doküman.
    - `as=video`: `ffprobe` zorunlu; başarısızsa `VIDEO_METADATA_FAILED`.
    - `as=document`: video attribute yok (`force_document=True` çağıran tarafta).
    - `thumbnail=auto`: yalnızca video için ffmpeg kapağı (başarısızsa kapaksız devam).
    - `thumbnail=none`: kapak yok. Yol: izinli kök altında olmalı (`validate_thumbnail_path`).
    """
    file_path = Path(path)
    if as_mode not in ("auto", "video", "document"):
        raise ApiError("VALIDATION_ERROR", f"as değeri geçersiz: {as_mode!r}", 422)
    if thumbnail_mode not in ("auto", "none") and not (
        isinstance(thumbnail_mode, str) and thumbnail_mode.strip()
    ):
        raise ApiError("VALIDATION_ERROR", f"thumbnail değeri geçersiz: {thumbnail_mode!r}", 422)

    explicit_thumb: Path | None = None
    if thumbnail_mode not in ("auto", "none"):
        if not allowed_roots:
            raise ApiError("VALIDATION_ERROR", "thumbnail yolu için izinli kökler tanımlı değil.", 422)
        explicit_thumb = path_utils.validate_thumbnail_path(thumbnail_mode, allowed_roots)

    meta: dict[str, int] | None = None
    if as_mode == "document":
        is_video = False
    elif as_mode == "video":
        meta = probe_video(file_path)
        if meta is None:
            raise ApiError(
                "VIDEO_METADATA_FAILED",
                f"Video meta verisi okunamadı (ffprobe başarısız): {file_path.name}. "
                "'as=video' için geçerli bir video dosyası gerekli; 'as=auto' veya 'as=document' deneyin.",
                400,
                details={"file": file_path.name, "as": "video"},
            )
        is_video = True
    else:
        is_video = False
        if file_path.suffix.lower() in VIDEO_EXTENSIONS:
            meta = probe_video(file_path)
            is_video = meta is not None

    attributes: list[Any] = []
    if is_video and meta is not None:
        attributes = [
            DocumentAttributeVideo(
                duration=int(meta["duration"]),
                w=int(meta["width"]),
                h=int(meta["height"]),
                supports_streaming=bool(supports_streaming),
            )
        ]

    thumb: Path | None = None
    generated: Path | None = None
    if thumbnail_mode == "none":
        thumb = None
    elif thumbnail_mode == "auto":
        if is_video:
            base = Path(tmp_dir) if tmp_dir is not None else Path("/tmp")
            generated = generate_thumbnail(file_path, base / f"thumb_{job_id}.jpg")
            thumb = generated
        else:
            thumb = None
    else:
        thumb = explicit_thumb
    return MediaPlan(is_video=is_video, attributes=attributes, thumb=thumb, generated_thumb=generated)


# --------------------------------------------------------------------------- gönderim
async def send_uploaded(
    client: Any,
    entity: Any,
    input_file: Any,
    *,
    caption: str = "",
    parse_mode: str | None = None,
    topic: int | None = None,
    reply_to: Any = None,
    attributes: list[Any] | None = None,
    thumb: str | Path | None = None,
    supports_streaming: bool = True,
    force_document: bool = False,
    silent: bool = False,
) -> Any:
    """Yüklenmiş `InputFile`/`InputFileBig` nesnesini `client.send_file` ile gönderir."""
    kwargs: dict[str, Any] = {
        "caption": caption or "",
        "attributes": list(attributes or []),
        "supports_streaming": bool(supports_streaming),
        "force_document": bool(force_document),
    }
    if parse_mode:
        kwargs["parse_mode"] = parse_mode
    if reply_to is not None:
        kwargs["reply_to"] = reply_to
    elif topic is not None:
        kwargs["reply_to"] = int(topic)
    if thumb is not None:
        kwargs["thumb"] = str(thumb)
    if silent:
        kwargs["silent"] = True
    return await client.send_file(entity, input_file, **kwargs)
