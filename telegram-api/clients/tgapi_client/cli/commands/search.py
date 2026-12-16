"""CLI: mesaj arama komutu."""

from __future__ import annotations

import argparse

from ...http import TGAPIClient
from ...settings import EXIT_OK
from ..body_builders import build_search_params
from ..output import _emit_success, _print_search_results


def cmd_search(args: argparse.Namespace, client: TGAPIClient) -> int:
    """`search` — mesaj arama (salt okunur; GET /v1/search)."""
    params = build_search_params(args)
    data = client.search(
        params["q"],
        account=params.get("account"),
        chat=params.get("chat"),
        topic=params.get("topic"),
        limit=params.get("limit"),
        offset_id=params.get("offset_id"),
    )
    if args.json:
        _emit_success(args, client, data)
    else:
        _print_search_results(data)
    return EXIT_OK
