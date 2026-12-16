"""SQLite kalıcılık katmanı: `jobs` tablosu, idempotency, restart kurtarma.

Tek süreç (uvicorn 1 worker) için tasarlandı; kısa senkron sorgular bir
`threading.RLock` ile korunur (asyncio event loop'unu bloklamayacak kadar kısa).
"""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import CANCELED_ERROR, SERVER_RESTARTED_ERROR, TERMINAL_STATUSES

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

_JOB_COLUMNS = (
    "id, kind, account, status, created_at, started_at, finished_at, "
    "idempotency_key, request_json, request_hash, progress_json, result_json, error_json, source_job_id"
)


def utc_now() -> str:
    """ISO-8601 UTC zaman damgası (`2026-12-16T01:00:00Z`)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_utc(value: datetime | None) -> str | None:
    """`datetime` → ISO-8601 UTC (`Z`); `None` → `None`."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_progress(bytes_total: int = 0, parts_total: int = 0) -> dict[str, Any]:
    """Job `progress` nesnesinin sıfır değerli başlangıç hali."""
    return {
        "bytes_done": 0,
        "bytes_total": int(bytes_total),
        "percent": 0.0,
        "speed_mb_s": 0.0,
        "parts_done": 0,
        "parts_total": int(parts_total),
        "in_flight": 0,
        "elapsed_s": 0.0,
        "flood_waits": 0,
        "retries": 0,
    }


def new_job_id() -> str:
    """`job_<12 hex>` biçiminde job kimliği."""
    return "job_" + secrets.token_hex(6)


def new_webhook_id() -> str:
    """`wh_<12 hex>` biçiminde webhook kimliği."""
    return "wh_" + secrets.token_hex(6)


def new_delivery_id() -> str:
    """`dl_<12 hex>` biçiminde teslimat kimliği."""
    return "dl_" + secrets.token_hex(6)


def parse_iso_utc(value: str | None) -> datetime | None:
    """`2026-12-16T01:00:00Z` → UTC `datetime`; çözülemezse `None`."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


class Database:
    """SQLite tabanlı job deposu (tek bağlantı, kilitli erişim)."""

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

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.init()
        assert self._conn is not None
        return self._conn

    # ------------------------------------------------------------------ dönüşüm
    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "kind": row["kind"],
            "account": row["account"],
            "status": row["status"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "idempotency_key": row["idempotency_key"],
            "request_hash": row["request_hash"],
            "request": json.loads(row["request_json"] or "{}"),
            "progress": json.loads(row["progress_json"] or "{}"),
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "error": json.loads(row["error_json"]) if row["error_json"] else None,
            "source_job_id": row["source_job_id"],
        }

    @staticmethod
    def public_job(job: dict[str, Any] | None) -> dict[str, Any] | None:
        """API'ye dönen job nesnesi (iç alanlar `source_job_id`/`request_hash` hariç)."""
        if job is None:
            return None
        return {
            "id": job["id"],
            "kind": job["kind"],
            "account": job["account"],
            "status": job["status"],
            "created_at": job["created_at"],
            "started_at": job["started_at"],
            "finished_at": job["finished_at"],
            "idempotency_key": job["idempotency_key"],
            "request": job["request"],
            "progress": job["progress"],
            "result": job["result"],
            "error": job["error"],
        }

    # ------------------------------------------------------------------ okuma
    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Job'ı döner (yoksa `None`)."""
        with self._lock:
            row = self.conn.execute(f"SELECT {_JOB_COLUMNS} FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def find_idempotent(self, account: str, kind: str, idempotency_key: str) -> dict[str, Any] | None:
        """`(account, kind, key)` kapsamındaki mevcut job'ı döner."""
        with self._lock:
            row = self.conn.execute(
                f"SELECT {_JOB_COLUMNS} FROM jobs WHERE account = ? AND kind = ? AND idempotency_key = ?",
                (account, kind, idempotency_key),
            ).fetchone()
            return self._row_to_job(row) if row else None

    def list_jobs(
        self,
        *,
        account: str | None = None,
        status: str | None = None,
        kind: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """Filtreli job listesi (yeniden eskiye) ve filtreye uyan toplam sayı."""
        clauses: list[str] = []
        params: list[Any] = []
        if account is not None:
            clauses.append("account = ?")
            params.append(account)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            total = int(self.conn.execute(f"SELECT COUNT(*) FROM jobs{where}", params).fetchone()[0])
            rows = self.conn.execute(
                f"SELECT {_JOB_COLUMNS} FROM jobs{where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                [*params, int(limit), int(offset)],
            ).fetchall()
            return [self._row_to_job(r) for r in rows], total

    def list_by_status(self, status: str, *, ascending: bool = True) -> list[dict[str, Any]]:
        """Belirli durumdaki tüm job'lar (kuyruk kurtarma için, eski→yeni)."""
        order = "ASC" if ascending else "DESC"
        with self._lock:
            rows = self.conn.execute(
                f"SELECT {_JOB_COLUMNS} FROM jobs WHERE status = ? ORDER BY created_at {order}, rowid {order}",
                (status,),
            ).fetchall()
            return [self._row_to_job(r) for r in rows]

    def status_counts(self) -> dict[str, int]:
        """Durum başına job sayıları (tüm durumlar dahil)."""
        with self._lock:
            rows = self.conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status").fetchall()
            return {str(row["status"]): int(row["n"]) for row in rows}

    # ------------------------------------------------------------------ yazma
    def create_job(
        self,
        *,
        kind: str,
        account: str,
        request: dict[str, Any],
        request_hash: str,
        idempotency_key: str | None = None,
        source_job_id: str | None = None,
        progress: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Yeni job ekler (benzersizlik çakışmasında `sqlite3.IntegrityError` fırlatır)."""
        job_id = new_job_id()
        now = utc_now()
        prog = progress or default_progress()
        with self._lock:
            for _ in range(5):
                try:
                    self.conn.execute(
                        "INSERT INTO jobs (id, kind, account, status, created_at, started_at, finished_at, "
                        "idempotency_key, request_json, request_hash, progress_json, result_json, error_json, source_job_id) "
                        "VALUES (?, ?, ?, 'queued', ?, NULL, NULL, ?, ?, ?, ?, NULL, NULL, ?)",
                        (
                            job_id,
                            kind,
                            account,
                            now,
                            idempotency_key,
                            json.dumps(request, ensure_ascii=False, sort_keys=True),
                            request_hash,
                            json.dumps(prog, ensure_ascii=False),
                            source_job_id,
                        ),
                    )
                    break
                except sqlite3.IntegrityError:
                    if self.get_job(job_id) is not None:
                        job_id = new_job_id()
                        continue
                    raise
            job = self.get_job(job_id)
            assert job is not None
            return job

    def create_or_get_job(
        self,
        *,
        kind: str,
        account: str,
        request: dict[str, Any],
        request_hash: str,
        idempotency_key: str | None = None,
        source_job_id: str | None = None,
        progress: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Idempotency'yi atomik uygular: `(job, replayed)`; çakışmada `None` job döner.

        Aynı `(account, kind, key)` + aynı `request_hash` → mevcut job (`replayed=True`).
        Aynı anahtar + farklı hash → `(None, False)` (çağıran `IDEMPOTENCY_CONFLICT` üretir).
        """
        with self._lock:
            if idempotency_key:
                existing = self.find_idempotent(account, kind, idempotency_key)
                if existing is not None:
                    if existing["request_hash"] == request_hash:
                        return existing, True
                    return None, False
            try:
                job = self.create_job(
                    kind=kind,
                    account=account,
                    request=request,
                    request_hash=request_hash,
                    idempotency_key=idempotency_key,
                    source_job_id=source_job_id,
                    progress=progress,
                )
                return job, False
            except sqlite3.IntegrityError:
                existing = self.find_idempotent(account, kind, idempotency_key or "")
                if existing is not None and existing["request_hash"] == request_hash:
                    return existing, True
                return None, False

    def try_start_job(self, job_id: str) -> bool:
        """`queued` → `running` atomik geçişi; başka durumdaysa `False`."""
        with self._lock:
            cur = self.conn.execute(
                "UPDATE jobs SET status = 'running', started_at = ? WHERE id = ? AND status = 'queued'",
                (utc_now(), job_id),
            )
            return cur.rowcount == 1

    def cancel_queued(self, job_id: str) -> bool:
        """`queued` job'ı anında `canceled` yapar; aksi halde `False`."""
        with self._lock:
            cur = self.conn.execute(
                "UPDATE jobs SET status = 'canceled', finished_at = ?, error_json = ? "
                "WHERE id = ? AND status = 'queued'",
                (utc_now(), json.dumps(CANCELED_ERROR, ensure_ascii=False), job_id),
            )
            return cur.rowcount == 1

    def set_status(self, job_id: str, status: str) -> None:
        """Job durumunu günceller (started_at zaten doluysa korunur)."""
        with self._lock:
            self.conn.execute(
                "UPDATE jobs SET status = ?, started_at = COALESCE(started_at, ?) WHERE id = ?",
                (status, utc_now(), job_id),
            )

    def update_progress(self, job_id: str, progress: dict[str, Any]) -> None:
        """Job ilerleme bilgisini yazar."""
        with self._lock:
            self.conn.execute(
                "UPDATE jobs SET progress_json = ? WHERE id = ?",
                (json.dumps(progress, ensure_ascii=False), job_id),
            )

    def finish_job(
        self,
        job_id: str,
        status: str,
        *,
        result: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
        progress: dict[str, Any] | None = None,
    ) -> None:
        """Job'ı terminal duruma (`done`/`failed`/`canceled`) geçirir."""
        assert status in TERMINAL_STATUSES, f"terminal olmayan durum: {status}"
        with self._lock:
            self.conn.execute(
                "UPDATE jobs SET status = ?, finished_at = ?, result_json = ?, error_json = ?, "
                "progress_json = COALESCE(?, progress_json) WHERE id = ?",
                (
                    status,
                    utc_now(),
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    json.dumps(error, ensure_ascii=False) if error is not None else None,
                    json.dumps(progress, ensure_ascii=False) if progress is not None else None,
                    job_id,
                ),
            )

    def recover_on_startup(self) -> dict[str, Any]:
        """Yarıda kalan aktif job'ları `failed` + `SERVER_RESTARTED` yapar.

        `queued` job'lara dokunmaz; worker başlarken bunları yeniden planlar.
        """
        now = utc_now()
        with self._lock:
            cur = self.conn.execute(
                "UPDATE jobs SET status = 'failed', finished_at = ?, error_json = ? "
                "WHERE status IN ('running', 'uploading', 'sending')",
                (now, json.dumps(SERVER_RESTARTED_ERROR, ensure_ascii=False)),
            )
            recovered = cur.rowcount
            queued = self.list_by_status("queued", ascending=True)
            return {"recovered": int(recovered), "queued": queued}

    # ------------------------------------------------------------------ upload hash defteri (§14)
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
        with self._lock:
            self.conn.execute(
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
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, sha256, account, target, topic, job_id, message_id, file_name, size, "
                f"caption, created_at FROM upload_hashes WHERE {where} ORDER BY created_at DESC, id DESC",
                params,
            ).fetchall()
            return [dict(row) for row in rows]

    # ------------------------------------------------------------------ webhooks (§16)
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
        with self._lock:
            self.conn.execute(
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
            row = self.conn.execute("SELECT * FROM webhooks WHERE id = ?", (webhook_id,)).fetchone()
            assert row is not None
            return self._row_to_webhook(row)

    def get_webhook(self, webhook_id: str) -> dict[str, Any] | None:
        """Webhook kaydını döner (yoksa `None`)."""
        with self._lock:
            row = self.conn.execute("SELECT * FROM webhooks WHERE id = ?", (webhook_id,)).fetchone()
            return self._row_to_webhook(row) if row else None

    def list_webhooks(self) -> list[dict[str, Any]]:
        """Tüm webhook'lar (oluşturma sırasıyla)."""
        with self._lock:
            rows = self.conn.execute("SELECT * FROM webhooks ORDER BY created_at ASC, rowid ASC").fetchall()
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
        with self._lock:
            cur = self.conn.execute(f"UPDATE webhooks SET {', '.join(sets)} WHERE id = ?", params)
            if cur.rowcount == 0:
                return None
            return self.get_webhook(webhook_id)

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
        with self._lock:
            self.conn.execute(
                "INSERT INTO webhook_deliveries (id, webhook_id, event, job_id, status, attempts, "
                "next_attempt_at, last_status_code, last_error, payload_json, created_at, delivered_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 0, NULL, NULL, NULL, ?, ?, NULL, ?)",
                (did, webhook_id, event, job_id, status, payload_json, now, now),
            )
            row = self.conn.execute("SELECT * FROM webhook_deliveries WHERE id = ?", (did,)).fetchone()
            assert row is not None
            return self._row_to_delivery(row, include_internal=True)

    def get_delivery(self, delivery_id: str) -> dict[str, Any] | None:
        """Teslimat kaydını (iç alanlarla) döner."""
        with self._lock:
            row = self.conn.execute("SELECT * FROM webhook_deliveries WHERE id = ?", (delivery_id,)).fetchone()
            return self._row_to_delivery(row, include_internal=True) if row else None

    def list_deliveries(self, webhook_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """Webhook'un son teslimatları (yeni → eski)."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM webhook_deliveries WHERE webhook_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (webhook_id, int(limit)),
            ).fetchall()
            return [self._row_to_delivery(row) for row in rows]

    def list_pending_deliveries(self) -> list[dict[str, Any]]:
        """Restart sonrası devam ettirilecek `pending` teslimatlar (eski → yeni)."""
        with self._lock:
            rows = self.conn.execute(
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
        with self._lock:
            cur = self.conn.execute(f"UPDATE webhook_deliveries SET {', '.join(sets)} WHERE id = ?", params)
            if cur.rowcount == 0:
                return None
            return self.get_delivery(delivery_id)
