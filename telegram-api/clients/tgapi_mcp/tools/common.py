"""Araç uygulamaları için ortak yardımcılar (yol mutlaklaştırma, job bekleme)."""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping

from clients.tgapi_client import TGAPIClient, TERMINAL_STATUSES, wait_for_job

#: `tg_wait_job` içinde sunucuya yapılan tek `/wait` çağrısının üst sınırı (sn).
WAIT_CHUNK_S = 60.0


def abs_path(raw: str) -> str:
    """Kullanıcı yolunu mutlaklaştırır (`~` genişletilir, göreli yol MCP cwd'sine göre)."""
    return os.path.abspath(os.path.expanduser(raw))


def wait_result(
    client: TGAPIClient, job: Mapping[str, Any], wait_seconds: float
) -> Dict[str, Any]:
    """Job oluşturulduktan sonra `wait_seconds` kadar bekler; `{job, timed_out}` döner."""
    job_id = job.get("id")
    if not job_id:
        return {"job": dict(job), "timed_out": False}
    if job.get("status") in TERMINAL_STATUSES:
        return {"job": dict(job), "timed_out": False}
    final_job, timed_out, _ = wait_for_job(
        client,
        str(job_id),
        total_timeout=float(wait_seconds),
        chunk=WAIT_CHUNK_S,
    )
    return {"job": final_job, "timed_out": bool(timed_out)}
