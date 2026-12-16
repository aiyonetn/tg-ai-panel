"""Job araçları: listeleme, detay, bekleme, iptal, retry ve SSE olayları."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Mapping, Optional

from clients.tgapi_client import TGAPIClient, wait_for_job

from ..hints import (
    ToolValidationError,
    get_int,
    get_number,
    opt_str,
    require_str,
)
from .common import WAIT_CHUNK_S

JOB_STATUS_VALUES = (
    "queued",
    "running",
    "uploading",
    "sending",
    "downloading",
    "done",
    "failed",
    "canceled",
)
JOB_KIND_VALUES = ("upload", "send_message", "download", "forward", "album")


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


def tool_list_jobs(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = opt_str(args, "account")
    status = opt_str(args, "status")
    if status is not None and status not in JOB_STATUS_VALUES:
        raise ToolValidationError(
            "'status' queued, running, uploading, sending, downloading, done, "
            "failed veya canceled olmalı"
        )
    kind = opt_str(args, "kind")
    if kind is not None and kind not in JOB_KIND_VALUES:
        raise ToolValidationError(
            "'kind' upload, send_message, download, forward veya album olmalı"
        )
    limit = get_int(args, "limit", minimum=1, maximum=100)
    offset = get_int(args, "offset", minimum=0)
    return client.jobs(
        account=account, status=status, kind=kind, limit=limit, offset=offset
    )


def tool_cancel_job(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    job_id = require_str(args, "job_id")
    return client.cancel_job(job_id)


def tool_retry_job(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    job_id = require_str(args, "job_id")
    return client.retry_job(job_id)


def _parse_event_data(data_text: str) -> Any:
    try:
        return json.loads(data_text)
    except ValueError:
        return data_text


def _append_sse_event(
    events: List[Dict[str, Any]],
    event_name: Optional[str],
    data_lines: List[str],
) -> Optional[str]:
    if not data_lines:
        return None
    name = event_name or "message"
    data = _parse_event_data("\n".join(data_lines))
    events.append({"event": name, "data": data})
    return name


def tool_job_events(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    job_id = require_str(args, "job_id")
    timeout_seconds = get_int(
        args, "timeout_seconds", minimum=1, maximum=300, default=30
    )
    timeout = int(timeout_seconds or 30)
    deadline = time.monotonic() + float(timeout)

    events: List[Dict[str, Any]] = []
    stream = client.job_events(job_id, timeout_seconds=timeout)
    try:
        iterator = iter(stream)
        current_event: Optional[str] = None
        data_lines: List[str] = []
        stopped = False
        while not stopped:
            if time.monotonic() >= deadline:
                break
            try:
                raw_line = next(iterator)
            except StopIteration:
                break
            if time.monotonic() >= deadline:
                break
            if isinstance(raw_line, (bytes, bytearray)):
                line = raw_line.decode("utf-8", "replace")
            else:
                line = str(raw_line)
            line = line.rstrip("\r\n")
            if line == "":
                completed = _append_sse_event(events, current_event, data_lines)
                current_event = None
                data_lines = []
                if completed in ("end", "timeout"):
                    stopped = True
                continue
            if line.startswith(":"):
                continue
            if ":" in line:
                field, _, value = line.partition(":")
                if value.startswith(" "):
                    value = value[1:]
            else:
                field, value = line, ""
            if field == "event":
                current_event = value
            elif field == "data":
                data_lines.append(value)
        if not stopped:
            completed = _append_sse_event(events, current_event, data_lines)
            if completed in ("end", "timeout"):
                stopped = True
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            close()
    return {"events": events}
