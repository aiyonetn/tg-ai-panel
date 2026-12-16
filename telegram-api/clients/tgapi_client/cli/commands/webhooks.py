"""CLI: webhook yönetim komutu."""

from __future__ import annotations

import argparse
from typing import Any, Dict, List, Optional, Sequence

from ...errors import UsageError
from ...http import TGAPIClient
from ...settings import EXIT_OK
from ..output import _emit_success, _note


def _parse_webhook_events(values: Optional[Sequence[str]]) -> Optional[List[str]]:
    """`--events` tekrarlı/virgüllü değerlerini olay listesine çevirir."""
    if not values:
        return None
    events: List[str] = []
    for value in values:
        for part in str(value).split(","):
            part = part.strip()
            if part and part not in events:
                events.append(part)
    return events or None


def cmd_webhook(args: argparse.Namespace, client: TGAPIClient) -> int:
    """`webhook` — webhook REST uçları (list/create/get/patch/test/deliveries)."""
    action = args.webhook_action
    if action == "list":
        data = client.webhooks()
    elif action == "create":
        body: Dict[str, Any] = {"url": args.hook_url}
        events = _parse_webhook_events(args.events)
        if events is not None:
            body["events"] = events
        if args.secret is not None:
            body["secret"] = args.secret
        if args.account is not None:
            body["account"] = args.account
        if args.disabled:
            body["enabled"] = False
        data = client.create_webhook(body)
        if not args.json:
            _note(
                "Not: `secret` yalnızca bu oluşturma yanıtında düz metin döner; "
                "sonraki GET/PATCH yanıtlarında gizlenir. Gerekirse saklayın."
            )
    elif action == "get":
        data = client.webhook(args.id)
    elif action == "patch":
        body = {}
        if args.hook_url is not None:
            body["url"] = args.hook_url
        events = _parse_webhook_events(args.events)
        if events is not None:
            body["events"] = events
        if args.secret is not None:
            body["secret"] = args.secret
        if args.account is not None:
            body["account"] = args.account
        if args.disabled:
            body["enabled"] = False
        elif args.enabled:
            body["enabled"] = True
        if not body:
            raise UsageError(
                "patch için en az bir alan verin: --hook-url, --events, --secret, "
                "--account, --enabled veya --disabled"
            )
        data = client.update_webhook(args.id, body)
    elif action == "test":
        data = client.test_webhook(args.id)
    elif action == "deliveries":
        data = client.webhook_deliveries(args.id, limit=args.limit)
    else:  # pragma: no cover - argparse choices garanti eder
        raise UsageError(f"Bilinmeyen webhook eylemi: {action}")
    _emit_success(args, client, data)
    return EXIT_OK
