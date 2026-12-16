"""Webhook teslimat kayıtları repository'si (§16)."""
from __future__ import annotations

import sqlite3
from typing import Any

from ...domain.ids import new_delivery_id
from ...domain.time import utc_now
from ..database import Database


class DeliveriesRepository:
    """Webhook teslimat kayıtları: oluşturma, okuma, güncelleme ve recovery."""

    def __init__(self, database: Database) -> None:
        self._db = database

    @staticmethod
    def _row_to_delivery(row: sqlite3.Row, *, include_internal: bool = False) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": row["id"],
            "event": row["event"],
            "job_id": row["job_id"],
            "status": row["status"],
            "attempts": int(row["attempts"] or 0),
            "last_status_code": row["last_status_code"],
            "last_error": row["last_error"],
            "created_at": row["created_at"],
            "delivered_at": row["delivered_at"],
        }
        if include_internal:
            item.update(
                {
                    "webhook_id": row["webhook_id"],
                    "next_attempt_at": row["next_attempt_at"],
                    "payload_json": row["payload_json"],
                    "updated_at": row["updated_at"],
                }
            )
        return item

    def create_delivery(
        self,
        *,
        webhook_id: str,
        event: str,
        job_id: str | None,
        payload_json: str,
        status: str = "pending",
        delivery_id: str | None = None,
    ) -> dict[str, Any]:
        """Teslimat kaydı oluşturur (`pending`; test için `delivered`/`failed` da olabilir)."""
        did = delivery_id or new_delivery_id()
        now = utc_now()
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO webhook_deliveries (id, webhook_id, event, job_id, status, attempts, "
                "next_attempt_at, last_status_code, last_error, payload_json, created_at, delivered_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 0, NULL, NULL, NULL, ?, ?, NULL, ?)",
                (did, webhook_id, event, job_id, status, payload_json, now, now),
            )
            row = self._db.conn.execute("SELECT * FROM webhook_deliveries WHERE id = ?", (did,)).fetchone()
            assert row is not None
            return self._row_to_delivery(row, include_internal=True)

    def get_delivery(self, delivery_id: str) -> dict[str, Any] | None:
        """Teslimat kaydını (iç alanlarla) döner."""
        with self._db.lock:
            row = self._db.conn.execute("SELECT * FROM webhook_deliveries WHERE id = ?", (delivery_id,)).fetchone()
            return self._row_to_delivery(row, include_internal=True) if row else None

    def list_deliveries(self, webhook_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """Webhook'un son teslimatları (yeni → eski)."""
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT * FROM webhook_deliveries WHERE webhook_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (webhook_id, int(limit)),
            ).fetchall()
            return [self._row_to_delivery(row) for row in rows]

    def list_pending_deliveries(self) -> list[dict[str, Any]]:
        """Restart sonrası devam ettirilecek `pending` teslimatlar (eski → yeni)."""
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT * FROM webhook_deliveries WHERE status = 'pending' ORDER BY created_at ASC, rowid ASC"
            ).fetchall()
            return [self._row_to_delivery(row, include_internal=True) for row in rows]

    def update_delivery(
        self,
        delivery_id: str,
        *,
        status: str | None = None,
        attempts: int | None = None,
        last_status_code: Any = ...,
        last_error: Any = ...,
        next_attempt_at: Any = ...,
        delivered_at: Any = ...,
    ) -> dict[str, Any] | None:
        """Teslimat kaydını günceller (yalnız verilen alanlar)."""
        sets: list[str] = []
        params: list[Any] = []
        if status is not None:
            sets.append("status = ?")
            params.append(status)
        if attempts is not None:
            sets.append("attempts = ?")
            params.append(int(attempts))
        if last_status_code is not ...:
            sets.append("last_status_code = ?")
            params.append(last_status_code)
        if last_error is not ...:
            sets.append("last_error = ?")
            params.append(last_error)
        if next_attempt_at is not ...:
            sets.append("next_attempt_at = ?")
            params.append(next_attempt_at)
        if delivered_at is not ...:
            sets.append("delivered_at = ?")
            params.append(delivered_at)
        sets.append("updated_at = ?")
        params.append(utc_now())
        params.append(delivery_id)
        with self._db.lock:
            cur = self._db.conn.execute(f"UPDATE webhook_deliveries SET {', '.join(sets)} WHERE id = ?", params)
            if cur.rowcount == 0:
                return None
            return self.get_delivery(delivery_id)
