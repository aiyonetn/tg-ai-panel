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
import logging
import os
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from telethon import errors, helpers
from telethon.crypto import aes as _aes
from telethon.tl.functions.upload import SaveBigFilePartRequest, SaveFilePartRequest
from telethon.tl.types import InputFile, InputFileBig

from ..domain.errors import ApiError, FloodWaitExceeded, JobCanceled

logger = logging.getLogger("tgapi.engine")

BIG_FILE_THRESHOLD = 10 * 1024 * 1024  # 10 MiB
PART_SIZE_KB_DEFAULT = 512
ALLOWED_PART_SIZES_KB = (128, 256, 512)
MAX_PART_RETRIES = 6
MAX_CONCURRENCY = 32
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
