"""Job bekleme yardımcıları."""

from __future__ import annotations

import time
from typing import Any, Dict, Mapping, Optional, Tuple

from .http import TGAPIClient
from .settings import DEFAULT_WAIT_CHUNK_S, MAX_WAIT_CHUNK_S, TERMINAL_STATUSES


def wait_for_job(
    client: TGAPIClient,
    job_id: str,
    *,
    total_timeout: float = 1800.0,
    chunk: float = DEFAULT_WAIT_CHUNK_S,
) -> Tuple[Dict[str, Any], bool, Dict[str, Any]]:
    """Job terminal olana kadar `/v1/jobs/{id}/wait` çağrılarını döngüde yapar.

    `total_timeout` toplam bekleme bütçesidir (saniye); `0` veya negatif
    değer sınırsız demektir. Her HTTP çağrısı en fazla `chunk` (en çok 600)
    saniye bekler; sunucu `timed_out=true` döndürse bile bütçe varsa döngü
    devam eder.

    Döndürür: `(job, timed_out, last_data)` — `last_data`, son `/wait`
    yanıtının `data` alanıdır (`{"job": ..., "timed_out": ...}`).
    """
    chunk = float(min(max(chunk, 1.0), MAX_WAIT_CHUNK_S))
    unlimited = total_timeout is None or float(total_timeout) <= 0
    deadline = None if unlimited else time.monotonic() + float(total_timeout)
    job: Optional[Dict[str, Any]] = None
    last_data: Dict[str, Any] = {}
    timed_out = False

    while True:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0 and job is not None:
                timed_out = True
                break
            wait_for = int(max(1, min(chunk, remaining))) if remaining > 0 else 1
        else:
            wait_for = int(chunk)

        data = client.wait_job(job_id, timeout_seconds=wait_for)
        if isinstance(data, Mapping):
            last_data = dict(data)
            maybe_job = data.get("job")
            if isinstance(maybe_job, Mapping):
                job = dict(maybe_job)
            timed_out = bool(data.get("timed_out", False))
        if job is None:
            # /wait beklenmedik biçimde job döndürmediyse düz GET'e düş.
            job = client.job(job_id)
            last_data = {"job": job, "timed_out": timed_out}
        if job.get("status") in TERMINAL_STATUSES:
            timed_out = False
            break
        if deadline is not None and time.monotonic() >= deadline:
            timed_out = True
            break
        if not timed_out:
            # Sunucu terminal olmayan yanıtı timed_out=false ile döndürdüyse
            # sıkı döngüye girmemek için kısa bir nefes al.
            time.sleep(0.25)

    if job is None:  # pragma: no cover - savunma amaçlı
        job = client.job(job_id)
    return job, bool(timed_out), last_data
