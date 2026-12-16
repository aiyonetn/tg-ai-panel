"""SSE olay üretici: job durum değişimlerini `text/event-stream` olarak yayınlar."""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from ..domain.constants import TERMINAL_STATUSES

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


async def job_event_stream(repos: Any, job_id: str, timeout_seconds: int) -> AsyncIterator[str]:
    """İlk `event: job`, her değişimde `event: job`, terminalde `event: end`, sürede `event: timeout`."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    last_ping = started
    last_sig: str | None = None
    current = repos.jobs.get_job(job_id)
    while current is not None:
        public = repos.jobs.public_job(current) or {}
        public_json = json.dumps(public, ensure_ascii=False, separators=(",", ":"))
        if public_json != last_sig:
            last_sig = public_json
            yield f"event: job\ndata: {public_json}\n\n"
            status = str(current.get("status") or "")
            if status in TERMINAL_STATUSES:
                end_json = json.dumps(
                    {"job_id": job_id, "status": status}, ensure_ascii=False, separators=(",", ":")
                )
                yield f"event: end\ndata: {end_json}\n\n"
                return
        now = loop.time()
        elapsed = now - started
        if elapsed >= timeout_seconds:
            timeout_json = json.dumps(
                {"job_id": job_id, "status": str(current.get("status") or "")},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            yield f"event: timeout\ndata: {timeout_json}\n\n"
            return
        if now - last_ping >= 10.0:
            last_ping = now
            yield ": ping\n\n"
        remaining = max(0.05, min(0.2, timeout_seconds - elapsed))
        await asyncio.sleep(remaining)
        current = repos.jobs.get_job(job_id)
