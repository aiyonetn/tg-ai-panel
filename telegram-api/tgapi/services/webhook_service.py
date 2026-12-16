"""Webhook kayıt/tests/deliveries iş akışı servisi (§16)."""
from __future__ import annotations

import secrets
from typing import Any

from ..api.schemas.webhook import WebhookCreateRequest, WebhookUpdateRequest
from ..domain.errors import ApiError
from ..events.dispatcher import WebhookDispatcher
from ..events.payloads import public_webhook


def validate_webhook_account(manager: Any, raw: Any) -> str | None:
    """Webhook `account` alanı: `None` = tüm hesaplar; bilinmeyen hesap 404 `ACCOUNT_UNKNOWN`."""
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        raise ApiError(
            "VALIDATION_ERROR", "account boş olamaz; `null` = tüm hesaplar.", 422, details={"field": "account"}
        )
    if not manager.is_known(value):
        raise ApiError(
            "ACCOUNT_UNKNOWN",
            f"Bilinmeyen hesap: {value!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
            404,
            details={"accounts": manager.account_ids()},
        )
    return value


def create_webhook(repos: Any, manager: Any, body: WebhookCreateRequest) -> dict[str, Any]:
    """Yeni webhook kaydı oluşturur; `secret` bu yanıtta düz döner."""
    account = validate_webhook_account(manager, body.account)
    events = list(dict.fromkeys(body.events))
    secret = body.secret if body.secret is not None else secrets.token_hex(24)
    row = repos.webhooks.create_webhook(
        url=body.url,
        events=events,
        account=account,
        secret=secret,
        enabled=bool(body.enabled),
    )
    return public_webhook(row, include_secret=True)


def list_webhooks(repos: Any) -> dict[str, Any]:
    """Webhook'ları `{items, count}` olarak döner (secret gizli)."""
    items = [public_webhook(row) for row in repos.webhooks.list_webhooks()]
    return {"items": items, "count": len(items)}


def _require_webhook(repos: Any, webhook_id: str) -> dict[str, Any]:
    row = repos.webhooks.get_webhook(webhook_id)
    if row is None:
        raise ApiError("NOT_FOUND", f"Webhook bulunamadı: {webhook_id}", 404, details={"webhook_id": webhook_id})
    return row


def get_webhook(repos: Any, webhook_id: str) -> dict[str, Any]:
    """Tek webhook'u API gösterimiyle döner."""
    return public_webhook(_require_webhook(repos, webhook_id))


def update_webhook(
    repos: Any, manager: Any, webhook_id: str, body: WebhookUpdateRequest
) -> dict[str, Any]:
    """Webhook alanlarını günceller; boş gövde 422 `VALIDATION_ERROR`."""
    _require_webhook(repos, webhook_id)
    fields = set(body.model_fields_set)
    if not fields:
        raise ApiError(
            "VALIDATION_ERROR",
            "PATCH gövdesinde en az bir alan olmalı: url, events, secret, account veya enabled.",
            422,
            details={"fields": ["url", "events", "secret", "account", "enabled"]},
        )
    updates: dict[str, Any] = {}
    for field in fields:
        value = getattr(body, field)
        if field == "account":
            updates["account"] = validate_webhook_account(manager, value)
            continue
        if value is None:
            raise ApiError(
                "VALIDATION_ERROR",
                f"`{field}` null olamaz.",
                422,
                details={"field": field},
            )
        if field == "events":
            updates["events"] = list(dict.fromkeys(value))
        elif field == "enabled":
            updates["enabled"] = bool(value)
        else:
            updates[field] = value
    updated = repos.webhooks.update_webhook(webhook_id, updates)
    if updated is None:
        raise ApiError("NOT_FOUND", f"Webhook bulunamadı: {webhook_id}", 404, details={"webhook_id": webhook_id})
    return public_webhook(updated)


async def test_webhook(repos: Any, webhook_id: str, dispatcher: Any = None) -> dict[str, Any]:
    """Kayıtlı URL'ye `webhook.test` atar; dispatcher yoksa geçici olanı kullanır."""
    row = _require_webhook(repos, webhook_id)
    if dispatcher is None:
        dispatcher = WebhookDispatcher(repos.webhooks, repos.deliveries, repos.jobs)
    return await dispatcher.test_webhook(row)


def list_deliveries(repos: Any, webhook_id: str, *, limit: int) -> dict[str, Any]:
    """Webhook teslimat geçmişini `{items, count}` olarak döner."""
    _require_webhook(repos, webhook_id)
    items = repos.deliveries.list_deliveries(webhook_id, limit=limit)
    return {"items": items, "count": len(items)}
