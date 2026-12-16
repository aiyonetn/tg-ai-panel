"""Upload hash defteri repository'si (§14)."""
from __future__ import annotations

from typing import Any

from ...domain.time import utc_now
from ..database import Database


class UploadHashesRepository:
    """Tamamlanan upload job'larının SHA-256 defteri (paylaşılan bağlantı)."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def add_upload_hash(
        self,
        *,
        sha256: str,
        account: str,
        target: str,
        topic: int | None,
        job_id: str | None,
        message_id: int | None,
        file_name: str | None,
        size: int | None,
        caption: str | None,
    ) -> None:
        """Tamamlanan upload job'ının dosya SHA-256'sını deftere ekler."""
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO upload_hashes (sha256, account, target, topic, job_id, message_id, "
                "file_name, size, caption, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(sha256).lower(),
                    str(account),
                    str(target),
                    int(topic) if topic is not None else None,
                    job_id,
                    int(message_id) if message_id is not None else None,
                    file_name,
                    int(size) if size is not None else None,
                    caption,
                    utc_now(),
                ),
            )

    def list_upload_hashes(
        self,
        *,
        account: str,
        target: str,
        topic: int | None,
        sha256: str | None = None,
    ) -> list[dict[str, Any]]:
        """`account+target+topic` kapsamındaki defter kayıtları (yeni → eski)."""
        clauses = ["account = ?", "target = ?"]
        params: list[Any] = [str(account), str(target)]
        if topic is None:
            clauses.append("topic IS NULL")
        else:
            clauses.append("topic = ?")
            params.append(int(topic))
        if sha256 is not None:
            clauses.append("sha256 = ?")
            params.append(str(sha256).lower())
        where = " AND ".join(clauses)
        with self._db.lock:
            rows = self._db.conn.execute(
                "SELECT id, sha256, account, target, topic, job_id, message_id, file_name, size, "
                f"caption, created_at FROM upload_hashes WHERE {where} ORDER BY created_at DESC, id DESC",
                params,
            ).fetchall()
            return [dict(row) for row in rows]
