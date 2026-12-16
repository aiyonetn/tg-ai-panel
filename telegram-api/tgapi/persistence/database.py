"""SQLite kalıcılık altyapısı: tek bağlantı, RLock, şema ve yaşam döngüsü.

Tek süreç (uvicorn 1 worker) için tasarlandı; kısa senkron sorgular bir
`threading.RLock` ile korunur (asyncio event loop'unu bloklamayacak kadar kısa).
Domain CRUD SQL'i `persistence.repositories` altındaki repository'lerdedir.
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    account TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    idempotency_key TEXT,
    request_json TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    progress_json TEXT NOT NULL,
    result_json TEXT,
    error_json TEXT,
    source_job_id TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_idempotency
    ON jobs(account, kind, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

CREATE TABLE IF NOT EXISTS upload_hashes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256 TEXT NOT NULL,
    account TEXT NOT NULL,
    target TEXT NOT NULL,
    topic INTEGER,
    job_id TEXT,
    message_id INTEGER,
    file_name TEXT,
    size INTEGER,
    caption TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_upload_hashes_scope
    ON upload_hashes(account, target, topic, sha256);
CREATE INDEX IF NOT EXISTS idx_upload_hashes_sha ON upload_hashes(sha256);

CREATE TABLE IF NOT EXISTS webhooks (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    events_json TEXT NOT NULL,
    account TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    secret TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id TEXT PRIMARY KEY,
    webhook_id TEXT NOT NULL,
    event TEXT NOT NULL,
    job_id TEXT,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    last_status_code INTEGER,
    last_error TEXT,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_webhook
    ON webhook_deliveries(webhook_id, created_at);
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_status ON webhook_deliveries(status);
"""


class Database:
    """SQLite bağlantısı ve kilit altyapısı (tek bağlantı, kilitli erişim)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    # ------------------------------------------------------------------ yaşam döngüsü
    def init(self) -> None:
        """Veritabanını ve şemayı açar (idempotent)."""
        with self._lock:
            if self._conn is not None:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.executescript(SCHEMA)
            self._conn = conn

    def close(self) -> None:
        """Bağlantıyı kapatır."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None

    # ------------------------------------------------------------------ erişim yardımcıları
    @property
    def lock(self) -> threading.RLock:
        """Repository'lerin aynı bağlantı üzerinde kullandığı kilit."""
        return self._lock

    @property
    def conn(self) -> sqlite3.Connection:
        """Açık SQLite bağlantısı (gerekirse `init()` çağırır)."""
        if self._conn is None:
            self.init()
        assert self._conn is not None
        return self._conn
