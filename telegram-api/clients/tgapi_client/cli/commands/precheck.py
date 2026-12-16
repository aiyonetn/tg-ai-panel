"""CLI: mükerrer yükleme ön kontrol komutu."""

from __future__ import annotations

import argparse

from ...http import TGAPIClient
from ...settings import EXIT_OK
from ..body_builders import build_precheck_body
from ..output import _emit_success, _print_precheck


def cmd_precheck(args: argparse.Namespace, client: TGAPIClient) -> int:
    """`precheck` — mükerrer yükleme ön kontrolü (salt okunur; POST /v1/uploads/precheck)."""
    body = build_precheck_body(args)
    data = client.precheck_upload(body)
    if args.json:
        _emit_success(args, client, data)
    else:
        _print_precheck(data)
    return EXIT_OK
