"""CLI: sağlık ve hesap komutları."""

from __future__ import annotations

import argparse

from ...http import TGAPIClient
from ...settings import EXIT_OK
from ..output import _emit_success


def cmd_health(args: argparse.Namespace, client: TGAPIClient) -> int:
    data = client.health()
    _emit_success(args, client, data)
    return EXIT_OK


def cmd_accounts(args: argparse.Namespace, client: TGAPIClient) -> int:
    if args.account:
        data = client.account(args.account)
    else:
        data = client.accounts()
    _emit_success(args, client, data)
    return EXIT_OK
