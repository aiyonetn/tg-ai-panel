"""Sağlık durumu servisi: sürüm, uptime, AES arka ucu, hesaplar ve job sayıları."""
from __future__ import annotations

import time
from typing import Any

from ..config.settings import VERSION
from ..domain.time import utc_now
from ..uploads.engine import aes_backend, cryptg_available


def build_health(config: Any, repos: Any, manager: Any, started_at: float) -> dict[str, Any]:
    """`GET /v1/health` veri gövdesini üretir."""
    counts = repos.jobs.status_counts() if repos is not None else {}
    jobs = {
        "queued": int(counts.get("queued", 0)),
        "running": int(
            counts.get("running", 0)
            + counts.get("uploading", 0)
            + counts.get("sending", 0)
            + counts.get("downloading", 0)
        ),
        "done": int(counts.get("done", 0)),
        "failed": int(counts.get("failed", 0)),
        "canceled": int(counts.get("canceled", 0)),
    }
    return {
        "name": "TG AI Panel",
        "status": "ok",
        "version": VERSION,
        "time": utc_now(),
        "uptime_s": round(time.time() - float(started_at), 2),
        "aes_backend": aes_backend(),
        "cryptg": cryptg_available(),
        "default_account": manager.default_account if manager is not None else "",
        "accounts": manager.account_ids() if manager is not None else [],
        "jobs": jobs,
    }
