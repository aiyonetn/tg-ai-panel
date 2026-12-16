"""CLI: yükleme ve mesaj gönderme komutları."""

from __future__ import annotations

import argparse
from typing import Any, Mapping

from ...errors import UsageError
from ...http import TGAPIClient
from ...settings import EXIT_API_ERROR, EXIT_OK, TERMINAL_STATUSES
from ...wait import wait_for_job
from ..body_builders import build_message_body, build_upload_body
from ..output import (
    _describe_job_failure,
    _emit_success,
    _job_outcome_exit,
    _note,
)


def _finish_job_wait(
    args: argparse.Namespace, client: TGAPIClient, job: Mapping[str, Any]
) -> int:
    """`upload/send --wait` sonucunu yazdırır ve çıkış kodunu belirler."""
    _emit_success(args, client, job)
    status = job.get("status")
    if status == "done":
        return EXIT_OK
    timed_out = status not in TERMINAL_STATUSES
    if not args.json:
        _note(_describe_job_failure(job, timed_out=timed_out))
    return _job_outcome_exit(job, timed_out=timed_out)


def cmd_upload(args: argparse.Namespace, client: TGAPIClient) -> int:
    if getattr(args, "reply_to", None) is not None and not args.target:
        raise UsageError("--reply-to verildiğinde --target zorunludur")
    body = build_upload_body(args)
    job = client.create_upload(body)
    if not args.wait:
        _emit_success(args, client, job)
        return EXIT_OK
    if not isinstance(job, Mapping) or not job.get("id"):
        _emit_success(args, client, job)
        _note("Sunucu geçerli bir job döndürmedi; bekleme yapılamadı.")
        return EXIT_API_ERROR
    final_job, timed_out, _ = wait_for_job(
        client,
        str(job["id"]),
        total_timeout=float(args.wait_timeout),
    )
    if timed_out:
        # Bütçe doldu: son bilinen job'ı yazdır, hata notu düş.
        _emit_success(args, client, final_job)
        if not args.json:
            _note(_describe_job_failure(final_job, timed_out=True))
        return EXIT_API_ERROR
    return _finish_job_wait(args, client, final_job)


def cmd_send(args: argparse.Namespace, client: TGAPIClient) -> int:
    body = build_message_body(args)
    job = client.create_message(body)
    if not args.wait:
        _emit_success(args, client, job)
        return EXIT_OK
    if not isinstance(job, Mapping) or not job.get("id"):
        _emit_success(args, client, job)
        _note("Sunucu geçerli bir job döndürmedi; bekleme yapılamadı.")
        return EXIT_API_ERROR
    final_job, timed_out, _ = wait_for_job(
        client,
        str(job["id"]),
        total_timeout=float(args.wait_timeout),
    )
    if timed_out:
        _emit_success(args, client, final_job)
        if not args.json:
            _note(_describe_job_failure(final_job, timed_out=True))
        return EXIT_API_ERROR
    return _finish_job_wait(args, client, final_job)
