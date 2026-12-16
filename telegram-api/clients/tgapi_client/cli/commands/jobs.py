"""CLI: job durumu/bekleme/listeleme/iptal/yeniden deneme komutları."""

from __future__ import annotations

import argparse
from typing import Mapping

from ...http import TGAPIClient
from ...settings import EXIT_API_ERROR, EXIT_OK, TERMINAL_STATUSES
from ..output import _describe_job_failure, _emit_success, _note


def cmd_job(args: argparse.Namespace, client: TGAPIClient) -> int:
    _emit_success(args, client, client.job(args.job_id))
    return EXIT_OK


def cmd_wait(args: argparse.Namespace, client: TGAPIClient) -> int:
    data = client.wait_job(args.job_id, timeout_seconds=int(args.timeout))
    _emit_success(args, client, data)
    job = data.get("job") if isinstance(data, Mapping) else None
    if not isinstance(job, Mapping):
        return EXIT_API_ERROR
    timed_out = bool(data.get("timed_out")) or job.get("status") not in TERMINAL_STATUSES
    if job.get("status") == "done" and not timed_out:
        return EXIT_OK
    if not args.json:
        _note(_describe_job_failure(job, timed_out=timed_out))
    return EXIT_API_ERROR


def cmd_jobs(args: argparse.Namespace, client: TGAPIClient) -> int:
    data = client.jobs(
        account=args.account,
        status=args.status,
        kind=args.kind,
        limit=args.limit,
        offset=args.offset,
    )
    _emit_success(args, client, data)
    return EXIT_OK


def cmd_cancel(args: argparse.Namespace, client: TGAPIClient) -> int:
    _emit_success(args, client, client.cancel_job(args.job_id))
    return EXIT_OK


def cmd_retry(args: argparse.Namespace, client: TGAPIClient) -> int:
    _emit_success(args, client, client.retry_job(args.job_id))
    return EXIT_OK
