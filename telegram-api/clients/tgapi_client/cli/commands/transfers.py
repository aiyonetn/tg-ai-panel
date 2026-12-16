"""CLI: indirme, iletme ve albüm komutları."""

from __future__ import annotations

import argparse
from typing import Mapping

from ...http import TGAPIClient
from ...settings import EXIT_API_ERROR, EXIT_OK
from ...wait import wait_for_job
from ..body_builders import build_album_body, build_download_body, build_forward_body
from ..output import (
    _describe_job_failure,
    _emit_success,
    _note,
    _print_album_result,
    _print_download_result,
    _print_forward_result,
)


def cmd_download(args: argparse.Namespace, client: TGAPIClient) -> int:
    """`download` — indirme job'ı oluşturur; `--wait` ile sonucu (path/size) yazdırır."""
    body = build_download_body(args)
    job = client.create_download(body)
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
    if args.json:
        _emit_success(args, client, final_job)
    else:
        _print_download_result(final_job)
    if timed_out:
        if not args.json:
            _note(_describe_job_failure(final_job, timed_out=True))
        return EXIT_API_ERROR
    return EXIT_OK if final_job.get("status") == "done" else EXIT_API_ERROR


def cmd_forward(args: argparse.Namespace, client: TGAPIClient) -> int:
    """`forward` — iletme job'ı oluşturur; `--wait` ile sonucu/hatasını yazdırır."""
    body = build_forward_body(args)
    job = client.create_forward(body)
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
    if args.json:
        _emit_success(args, client, final_job)
    else:
        _print_forward_result(final_job)
    if timed_out:
        if not args.json:
            _note(_describe_job_failure(final_job, timed_out=True))
        return EXIT_API_ERROR
    if final_job.get("status") != "done":
        return EXIT_API_ERROR
    return EXIT_OK


def cmd_album(args: argparse.Namespace, client: TGAPIClient) -> int:
    """`album` — albüm/çoklu dosya job'ı oluşturur; `--wait` ile sonucu/hatasını yazdırır."""
    body = build_album_body(args)
    job = client.create_album(body)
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
    if args.json:
        _emit_success(args, client, final_job)
    else:
        _print_album_result(final_job)
    if timed_out:
        if not args.json:
            _note(_describe_job_failure(final_job, timed_out=True))
        return EXIT_API_ERROR
    if final_job.get("status") != "done":
        return EXIT_API_ERROR
    return EXIT_OK
