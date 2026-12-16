"""Webhook yönetimi araç şemaları (6 araç)."""

from __future__ import annotations

from typing import Any, Dict, List

from .schema_common import ACCOUNT_PROP, schema

WEBHOOK_EVENTS = ["job.done", "job.failed", "job.canceled"]

_WEBHOOK_ID_PROP = {
    "type": "string",
    "minLength": 1,
    "description": "Webhook ID'si.",
}
_EVENTS_PROP = {
    "type": "array",
    "items": {"type": "string", "enum": WEBHOOK_EVENTS},
    "description": (
        "Olay alt kümesi: job.done, job.failed, job.canceled (verilmezse üçü)."
    ),
}

WEBHOOK_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "tg_list_webhooks",
        "description": (
            "Kayıtlı webhook'ları listeler (GET /v1/webhooks; secret gizli, "
            "`secret_set: true`). Salt okunur."
        ),
        "inputSchema": schema({}),
    },
    {
        "name": "tg_create_webhook",
        "description": (
            "Yeni webhook kaydı oluşturur (POST /v1/webhooks; 201). Düz "
            "`secret` YALNIZCA bu yanıtta döner; saklayın ve çıktılara/"
            "loglara yazmayın. `secret` verilmezse 24 byte hex üretilir."
        ),
        "inputSchema": schema(
            {
                "url": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 2048,
                    "description": "http:// veya https:// teslimat adresi (host zorunlu).",
                },
                "events": _EVENTS_PROP,
                "secret": {
                    "type": "string",
                    "minLength": 8,
                    "maxLength": 512,
                    "description": (
                        "HMAC-SHA256 sırrı (>=8 karakter; opsiyonel; gizli; "
                        "yanıtta bir kez düz döner)."
                    ),
                },
                "account": ACCOUNT_PROP,
                "enabled": {
                    "type": "boolean",
                    "description": (
                        "false ise olay üretilmez. Varsayılan true."
                    ),
                },
            },
            required=["url"],
        ),
    },
    {
        "name": "tg_get_webhook",
        "description": (
            "Tek webhook kaydını getirir (GET /v1/webhooks/{webhook_id}; "
            "secret gizli). Salt okunur."
        ),
        "inputSchema": schema(
            {"webhook_id": _WEBHOOK_ID_PROP},
            required=["webhook_id"],
        ),
    },
    {
        "name": "tg_update_webhook",
        "description": (
            "Webhook kaydını günceller (PATCH /v1/webhooks/{webhook_id}; "
            "url/events/secret/account/enabled). En az bir alan zorunludur; "
            "`enabled=false` devre dışı bırakır (DELETE ucu yok). `secret` "
            "gizlidir; çıktılara/loglara yazmayın."
        ),
        "inputSchema": schema(
            {
                "webhook_id": _WEBHOOK_ID_PROP,
                "url": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 2048,
                    "description": "Yeni URL (http/https; host zorunlu).",
                },
                "events": _EVENTS_PROP,
                "secret": {
                    "type": "string",
                    "minLength": 8,
                    "maxLength": 512,
                    "description": "Yeni HMAC-SHA256 sırrı (>=8 karakter; gizli).",
                },
                "account": {
                    "type": ["string", "null"],
                    "description": (
                        "Hesap ID'si; null = tüm hesaplar. Verilmezse değişmez."
                    ),
                },
                "enabled": {
                    "type": "boolean",
                    "description": "false = devre dışı; true = etkin.",
                },
            },
            required=["webhook_id"],
        ),
    },
    {
        "name": "tg_test_webhook",
        "description": (
            "Kayıtlı URL'ye `webhook.test` POST'u atar (POST "
            "/v1/webhooks/{webhook_id}/test; tek deneme, 5 sn timeout). "
            "Teslimat başarısız olsa da API 200 + `delivered:false` döner."
        ),
        "inputSchema": schema(
            {"webhook_id": _WEBHOOK_ID_PROP},
            required=["webhook_id"],
        ),
    },
    {
        "name": "tg_list_webhook_deliveries",
        "description": (
            "Webhook teslimat geçmişini listeler (GET "
            "/v1/webhooks/{webhook_id}/deliveries; yeni → eski). Salt okunur."
        ),
        "inputSchema": schema(
            {
                "webhook_id": _WEBHOOK_ID_PROP,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "description": (
                        "Teslimat sayısı (1..100; verilmezse API varsayılanı 20)."
                    ),
                },
            },
            required=["webhook_id"],
        ),
    },
]
