"""Webhook yönetimi araçları: listeleme, oluşturma, güncelleme, test, teslimatlar."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from clients.tgapi_client import TGAPIClient

from ..hints import (
    ToolValidationError,
    get_bool,
    get_int,
    opt_str,
    require_str,
)

WEBHOOK_EVENTS = ("job.done", "job.failed", "job.canceled")


def _parse_events(raw: Any) -> List[str]:
    if not isinstance(raw, list):
        raise ToolValidationError("'events' bir dizi (array) olmalı")
    events: List[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str) or item not in WEBHOOK_EVENTS:
            raise ToolValidationError(
                f"'events[{index}]' job.done, job.failed veya job.canceled olmalı"
            )
        events.append(item)
    return events


def _validate_secret(secret: str) -> str:
    if len(secret) < 8 or len(secret) > 512:
        raise ToolValidationError("'secret' 8..512 karakter olmalı")
    return secret


def tool_list_webhooks(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    return client.webhooks()


def tool_create_webhook(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    url = require_str(args, "url")
    if len(url) > 2048:
        raise ToolValidationError("'url' en fazla 2048 karakter olabilir")
    raw_events = args.get("events")
    events = _parse_events(raw_events) if raw_events is not None else None
    secret = opt_str(args, "secret")
    if secret is not None:
        secret = _validate_secret(secret)
    account = opt_str(args, "account")
    enabled = get_bool(args, "enabled", default=True)

    body: Dict[str, Any] = {"url": url}
    if events is not None:
        body["events"] = events
    if secret is not None:
        body["secret"] = secret
    if account is not None:
        body["account"] = account
    if not enabled:
        body["enabled"] = False
    return client.create_webhook(body)


def tool_get_webhook(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    webhook_id = require_str(args, "webhook_id")
    return client.webhook(webhook_id)


def tool_update_webhook(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    webhook_id = require_str(args, "webhook_id")
    body: Dict[str, Any] = {}

    if "url" in args and args.get("url") is not None:
        url = require_str(args, "url")
        if len(url) > 2048:
            raise ToolValidationError("'url' en fazla 2048 karakter olabilir")
        body["url"] = url
    if "events" in args and args.get("events") is not None:
        body["events"] = _parse_events(args["events"])
    if "secret" in args and args.get("secret") is not None:
        secret = opt_str(args, "secret")
        if secret is not None:
            body["secret"] = _validate_secret(secret)
    if "account" in args:
        if args["account"] is None:
            body["account"] = None
        else:
            body["account"] = opt_str(args, "account")
    if "enabled" in args and args.get("enabled") is not None:
        body["enabled"] = get_bool(args, "enabled", default=True)
    if not body:
        raise ToolValidationError(
            "Güncelleme için en az bir alan ('url', 'events', 'secret', "
            "'account' veya 'enabled') verilmelidir"
        )
    return client.update_webhook(webhook_id, body)


def tool_test_webhook(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    webhook_id = require_str(args, "webhook_id")
    return client.test_webhook(webhook_id)


def tool_list_webhook_deliveries(
    client: TGAPIClient, args: Mapping[str, Any]
) -> Any:
    webhook_id = require_str(args, "webhook_id")
    limit = get_int(args, "limit", minimum=1, maximum=100)
    return client.webhook_deliveries(webhook_id, limit=limit)
