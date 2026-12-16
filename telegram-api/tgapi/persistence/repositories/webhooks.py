"""Webhook kayıtları repository'si (§16)."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from ...domain.ids import new_webhook_id
from ...domain.time import utc_now
from ..database import Database


class WebhooksRepository:
    """Webhook CRUD/listeleme/güncelleme (paylaşılan bağlantı)."""

    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _row_to_webhook(row: sqlite3.Row) -> dict[str, Any]:
        try:
            events = json.loads(row["events_json"] or "[]")
        except ValueError:
            events = []
        return {
            "id": row["id"],
            "url": row["url"],
            "events": events if isinstance(events, list) else [],
            "account": row["account"],
            "enabled": bool(row["enabled"]),
            "secret": row["secret"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_webhook(
        self,
        *,
        url: str,
        events: list[str],
        account: str | None,
        secret: str,
        enabled: bool = True,
    ) -> dict[str, Any]:
        """Yeni webhook kaydı ekler ve döner (secret dahil)."""
        webhook_id = new_webhook_id()
        now = utc_now()
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO webhooks (id, url, events_json, account, enabled, secret, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    webhook_id,
                    url,
                    json.dumps(list(events), ensure_ascii=False),
                    account,
                    1 if enabled else 0,
                    secret,
                    now,
                    now,
                ),
            )
            row = self._db.conn.execute("SELECT * FROM webhooks WHERE id = ?", (webhook_id,)).fetchone()
            assert row is not None
            return self._row_to_webhook(row)

    def get_webhook(self, webhook_id: str) -> dict[str, Any] | None:
        """Webhook kaydını döner (yoksa `None`)."""
        with self._db.lock:
            row = self._db.conn.execute("SELECT * FROM webhooks WHERE id = ?", (webhook_id,)).fetchone()
            return self._row_to_webhook(row) if row else None

    def list_webhooks(self) -> list[dict[str, Any]]:
        """Tüm webhook'lar (oluşturma sırasıyla)."""
        with self._db.lock:
            rows = self._db.conn.execute("SELECT * FROM webhooks ORDER BY created_at ASC, rowid ASC").fetchall()
            return [self._row_to_webhook(row) for row in rows]

    def update_webhook(self, webhook_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """Webhook alanlarını günceller; kayıt yoksa `None`."""
        allowed = {"url", "events", "account", "enabled", "secret"}
        sets: list[str] = []
        params: list[Any] = []
        for key, value in updates.items():
            if key not in allowed:
                continue
            if key == "events":
                sets.append("events_json = ?")
                params.append(json.dumps(list(value), ensure_ascii=False))
            elif key == "enabled":
                sets.append("enabled = ?")
                params.append(1 if value else 0)
            else:
                sets.append(f"{key} = ?")
                params.append(value)
        sets.append("updated_at = ?")
        params.append(utc_now())
        params.append(webhook_id)
        with self._db.lock:
            cur = self._db.conn.execute(f"UPDATE webhooks SET {', '.join(sets)} WHERE id = ?", params)
            if cur.rowcount == 0:
                return None
            return self.get_webhook(webhook_id)
