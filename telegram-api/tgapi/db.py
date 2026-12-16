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
