"""Webhook olay payload'ı ve API webhook gösterimi."""
from __future__ import annotations

import json
from typing import Any

from ..domain.time import utc_now

EVENT_BY_STATUS = {"done": "job.done", "failed": "job.failed", "canceled": "job.canceled"}
ALL_WEBHOOK_EVENTS = ("job.done", "job.failed", "job.canceled")


def build_payload(event: str, delivery_id: str, job: dict[str, Any] | None, *, created_at: str | None = None) -> str:
    """Teslimat gövdesini (raw JSON string) üretir; imza bu baytlar üzerinden hesaplanır."""
    payload = {
        "event": event,
        "delivery_id": delivery_id,
        "created_at": created_at or utc_now(),
        "job": job,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def public_webhook(row: dict[str, Any], *, include_secret: bool = False) -> dict[str, Any]:
    """API için webhook nesnesi: `secret` yalnız `include_secret=True` (oluşturma) döner."""
    data: dict[str, Any] = {
        "id": row["id"],
        "url": row["url"],
        "events": list(row.get("events") or []),
        "account": row.get("account"),
        "enabled": bool(row.get("enabled", True)),
        "secret_set": True,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_secret:
        data["secret"] = row["secret"]
    return data
