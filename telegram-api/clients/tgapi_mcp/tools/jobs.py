"""Job araçları: tg_get_job ve tg_wait_job."""

from __future__ import annotations

from typing import Any, Mapping

from clients.tgapi_client import TGAPIClient, wait_for_job

from ..hints import get_number, require_str
from .common import WAIT_CHUNK_S


def tool_get_job(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    job_id = require_str(args, "job_id")
    return client.job(job_id)


def tool_wait_job(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    job_id = require_str(args, "job_id")
    timeout_seconds = get_number(args, "timeout_seconds", default=60.0)
    if timeout_seconds <= 0:
        data = client.wait_job(job_id, timeout_seconds=0)
        if isinstance(data, Mapping):
            return data
        return {"job": data, "timed_out": False}
    final_job, timed_out, _ = wait_for_job(
        client,
        job_id,
        total_timeout=timeout_seconds,
        chunk=WAIT_CHUNK_S,
    )
    return {"job": final_job, "timed_out": bool(timed_out)}
