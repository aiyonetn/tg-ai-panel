"""Telegram'sız birim testleri: `tgapi.persistence` — SQLite job deposu, idempotency, restart kurtarma."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone

import pytest

from tgapi.domain.errors import CANCELED_ERROR, SERVER_RESTARTED_ERROR
from tgapi.domain.ids import new_job_id
from tgapi.domain.time import iso_utc, utc_now
from tgapi.persistence.database import Database
from tgapi.persistence.repositories import JobsRepository, default_progress

pytestmark = [pytest.mark.unit]

ACCOUNT = "test"


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "tgapi.sqlite3")
    database.init()
    yield JobsRepository(database)
    database.close()


def _create(db, *, kind="upload", account=ACCOUNT, key=None, request=None, request_hash="h-default", source_job_id=None, progress=None):
    return db.create_job(
        kind=kind,
        account=account,
        request=request or {"file_path": "/tmp/qa.bin", "dry_run": True},
        request_hash=request_hash,
        idempotency_key=key,
        source_job_id=source_job_id,
        progress=progress,
    )


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def test_default_progress_shape():
    prog = default_progress(100, 2)
    assert prog == {
        "bytes_done": 0,
        "bytes_total": 100,
        "percent": 0.0,
        "speed_mb_s": 0.0,
        "parts_done": 0,
        "parts_total": 2,
        "in_flight": 0,
        "elapsed_s": 0.0,
        "flood_waits": 0,
        "retries": 0,
    }
    assert default_progress()["bytes_total"] == 0 and default_progress()["parts_total"] == 0


def test_utc_now_and_iso_utc_format():
    now = utc_now()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", now), f"utc_now biçimi: {now!r}"
    parsed = datetime.fromisoformat(now.replace("Z", "+00:00"))
    assert parsed.tzinfo == timezone.utc
    assert abs((datetime.now(timezone.utc) - parsed).total_seconds()) < 5

    assert iso_utc(None) is None
    naive = datetime(2026, 12, 16, 1, 2, 3)
    assert iso_utc(naive) == "2026-12-16T01:02:03Z", "naive datetime UTC sayılmalı"
    aware = datetime(2026, 12, 16, 4, 2, 3, tzinfo=timezone.utc)
    assert iso_utc(aware) == "2026-12-16T04:02:03Z"


def test_new_job_id_format_and_uniqueness():
    ids = {new_job_id() for _ in range(50)}
    assert len(ids) == 50
    for job_id in ids:
        assert re.fullmatch(r"job_[0-9a-f]{12}", job_id), f"job id biçimi: {job_id!r}"


# ---------------------------------------------------------------------------
# CRUD + public_job
# ---------------------------------------------------------------------------
def test_init_is_idempotent(tmp_path):
    path = tmp_path / "x.sqlite3"
    database = Database(path)
    database.init()
    database.init()
    assert path.is_file()
    database.close()
    database.close()  # ikinci close güvenli


def test_create_and_get_job(db):
    job = _create(db, request={"file_path": "/tmp/a.bin", "dry_run": True})
    assert re.fullmatch(r"job_[0-9a-f]{12}", job["id"])
    assert job["kind"] == "upload" and job["account"] == ACCOUNT
    assert job["status"] == "queued"
    assert job["created_at"] and job["started_at"] is None and job["finished_at"] is None
    assert job["result"] is None and job["error"] is None
    assert job["idempotency_key"] is None
    assert job["request"] == {"file_path": "/tmp/a.bin", "dry_run": True}
    assert job["source_job_id"] is None
    assert job["progress"] == default_progress()

    fetched = db.get_job(job["id"])
    assert fetched is not None
    assert fetched["id"] == job["id"]
    assert fetched["request"] == job["request"]
    assert db.get_job("job_yok") is None

    public = JobsRepository.public_job(fetched)
    assert set(public) == {
        "id", "kind", "account", "status", "created_at", "started_at", "finished_at",
        "idempotency_key", "request", "progress", "result", "error",
    }, f"public_job iç alan sızdırıyor: {sorted(public)}"
    assert "request_hash" not in public and "source_job_id" not in public
    assert JobsRepository.public_job(None) is None


def test_create_job_with_progress_and_source(db):
    prog = default_progress(1024, 2)
    parent = _create(db)
    job = _create(db, progress=prog, source_job_id=parent["id"], key="retry:abc")
    assert job["progress"] == prog
    assert job["source_job_id"] == parent["id"]
    assert job["idempotency_key"] == "retry:abc"


def test_unique_idempotency_index_blocks_raw_duplicate(db):
    _create(db, key="k1", request_hash="h1")
    with pytest.raises(sqlite3.IntegrityError):
        _create(db, key="k1", request_hash="h2")
    # Farklı hesap / farklı kind aynı anahtarı kullanabilir
    _create(db, account="baska", key="k1", request_hash="h3")
    _create(db, kind="send_message", key="k1", request_hash="h4")
    assert db.find_idempotent(ACCOUNT, "upload", "k1")["request_hash"] == "h1"
    assert db.find_idempotent(ACCOUNT, "send_message", "k1")["request_hash"] == "h4"
    assert db.find_idempotent("baska", "upload", "k1")["request_hash"] == "h3"
    assert db.find_idempotent(ACCOUNT, "upload", "yok") is None
    # NULL anahtarlar benzersizliği etkilemez
    a = _create(db, key=None)
    b = _create(db, key=None)
    assert a["id"] != b["id"]


# ---------------------------------------------------------------------------
# Idempotency: create_or_get_job
# ---------------------------------------------------------------------------
def test_create_or_get_job_replay_and_conflict(db):
    job1, replayed1 = db.create_or_get_job(
        kind="upload", account=ACCOUNT, request={"file_path": "/tmp/a.bin", "dry_run": True},
        request_hash="hash-A", idempotency_key="anahtar-1",
    )
    assert replayed1 is False and job1["status"] == "queued"

    job2, replayed2 = db.create_or_get_job(
        kind="upload", account=ACCOUNT, request={"file_path": "/tmp/a.bin", "dry_run": True},
        request_hash="hash-A", idempotency_key="anahtar-1",
    )
    assert replayed2 is True, "aynı anahtar + aynı hash -> replay"
    assert job2["id"] == job1["id"], "replay aynı job'ı döndürmeli"

    # Aynı anahtar + farklı hash -> çakışma: (None, False); yeni job oluşmamalı
    before = db.status_counts()
    conflict_job, replayed3 = db.create_or_get_job(
        kind="upload", account=ACCOUNT, request={"file_path": "/tmp/b.bin", "dry_run": True},
        request_hash="hash-B", idempotency_key="anahtar-1",
    )
    assert conflict_job is None, "farklı gövde -> çakışma (None)"
    assert replayed3 is False
    assert db.status_counts() == before, "çakışmada yeni job oluşturulmamalı"
    assert db.find_idempotent(ACCOUNT, "upload", "anahtar-1")["id"] == job1["id"], "mevcut job korunmalı"

    # Kapsam (account, kind): aynı anahtar farklı kind/account için yeni job
    other_kind, replayed4 = db.create_or_get_job(
        kind="send_message", account=ACCOUNT, request={"target": "me", "text": "x"},
        request_hash="hash-A", idempotency_key="anahtar-1",
    )
    assert replayed4 is False and other_kind["id"] != job1["id"]
    other_account, replayed5 = db.create_or_get_job(
        kind="upload", account="baska", request={"file_path": "/tmp/a.bin", "dry_run": True},
        request_hash="hash-A", idempotency_key="anahtar-1",
    )
    assert replayed5 is False and other_account["id"] != job1["id"]


def test_create_or_get_job_without_key_always_creates(db):
    a, r1 = db.create_or_get_job(kind="upload", account=ACCOUNT, request={}, request_hash="h", idempotency_key=None)
    b, r2 = db.create_or_get_job(kind="upload", account=ACCOUNT, request={}, request_hash="h", idempotency_key=None)
    assert r1 is False and r2 is False and a["id"] != b["id"]


def test_create_or_get_job_replay_after_terminal_state(db):
    job, _ = db.create_or_get_job(
        kind="upload", account=ACCOUNT, request={"file_path": "/tmp/a.bin"},
        request_hash="h-terminal", idempotency_key="anahtar-terminal",
    )
    db.finish_job(job["id"], "done", result={"message_id": 1})
    again, replayed = db.create_or_get_job(
        kind="upload", account=ACCOUNT, request={"file_path": "/tmp/a.bin"},
        request_hash="h-terminal", idempotency_key="anahtar-terminal",
    )
    assert replayed is True and again["id"] == job["id"], "tamamlanmış job da replay edilmeli"
    assert again["status"] == "done" and again["result"] == {"message_id": 1}


def test_create_or_get_job_concurrent_threads_single_job(db):
    """Aynı anahtarla eşzamanlı yaratma: yalnızca bir job oluşmalı (atomik)."""
    import threading

    results = []
    errors = []
    barrier = threading.Barrier(8)

    def worker():
        try:
            barrier.wait(timeout=5)
            job, replayed = db.create_or_get_job(
                kind="upload", account=ACCOUNT, request={"file_path": "/tmp/c.bin"},
                request_hash="h-conc", idempotency_key="anahtar-conc",
            )
            results.append((job["id"] if job else None, replayed))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not errors, f"eşzamanlı create_or_get_job hataları: {errors}"
    ids = {job_id for job_id, _ in results}
    assert None not in ids, f"çakışma döndü: {results}"
    assert len(ids) == 1, f"aynı anahtarla birden fazla job oluştu: {ids}"
    assert sorted(rep for _, rep in results) == [False] + [True] * 7, f"replay bayrakları: {results}"


# ---------------------------------------------------------------------------
# Durum geçişleri
# ---------------------------------------------------------------------------
def test_try_start_job_atomic_once(db):
    job = _create(db)
    assert db.try_start_job(job["id"]) is True
    started = db.get_job(job["id"])
    assert started["status"] == "running"
    assert started["started_at"] is not None and started["finished_at"] is None
    assert db.try_start_job(job["id"]) is False, "ikinci kez start edilememeli"
    assert db.get_job(job["id"])["status"] == "running"
    assert db.try_start_job("job_yok") is False


def test_set_status_and_update_progress(db):
    job = _create(db)
    db.set_status(job["id"], "uploading")
    uploading = db.get_job(job["id"])
    assert uploading["status"] == "uploading"
    assert uploading["started_at"] is not None, "started_at otomatik doldurulmalı"
    first_started = uploading["started_at"]
    db.update_progress(
        job["id"],
        {"bytes_done": 512, "bytes_total": 1024, "percent": 50.0, "speed_mb_s": 1.5,
         "parts_done": 1, "parts_total": 2, "in_flight": 1, "elapsed_s": 0.3, "flood_waits": 0, "retries": 0},
    )
    after = db.get_job(job["id"])
    assert after["progress"]["bytes_done"] == 512
    assert after["progress"]["percent"] == 50.0
    db.set_status(job["id"], "sending")
    assert db.get_job(job["id"])["started_at"] == first_started, "started_at korunmalı"


def test_finish_job_done_and_failed(db):
    done_job = _create(db)
    db.try_start_job(done_job["id"])
    result = {"message_id": 444, "chat_id": -100, "verification": {"size_ok": True}}
    prog = default_progress(1024, 2)
    prog.update({"bytes_done": 1024, "parts_done": 2, "percent": 100.0})
    db.finish_job(done_job["id"], "done", result=result, progress=prog)
    done = db.get_job(done_job["id"])
    assert done["status"] == "done"
    assert done["finished_at"] is not None
    assert done["result"] == result and done["error"] is None
    assert done["progress"]["bytes_done"] == 1024
    assert db.status_counts().get("done") == 1

    failed_job = _create(db)
    err = {"code": "UPLOAD_FAILED", "message": "patladı", "retryable": True}
    db.finish_job(failed_job["id"], "failed", error=err)
    failed = db.get_job(failed_job["id"])
    assert failed["status"] == "failed"
    assert failed["error"] == err and failed["result"] is None
    assert failed["finished_at"] is not None
    assert failed["progress"] == default_progress(), "progress verilmezse mevcut korunmalı"


def test_finish_job_rejects_non_terminal_status(db):
    job = _create(db)
    for bad in ("queued", "running", "uploading", "sending", "bogus"):
        with pytest.raises(AssertionError):
            db.finish_job(job["id"], bad)
    assert db.get_job(job["id"])["status"] == "queued"


def test_cancel_queued_job(db):
    job = _create(db)
    assert db.cancel_queued(job["id"]) is True
    canceled = db.get_job(job["id"])
    assert canceled["status"] == "canceled"
    assert canceled["error"] == CANCELED_ERROR
    assert canceled["error"]["code"] == "CANCELED"
    assert canceled["finished_at"] is not None
    assert canceled["started_at"] is None
    assert db.cancel_queued(job["id"]) is False, "zaten canceled"

    running = _create(db)
    db.try_start_job(running["id"])
    assert db.cancel_queued(running["id"]) is False, "çalışan job queued iptaliyle iptal edilmemeli"
    assert db.get_job(running["id"])["status"] == "running"

    done = _create(db)
    db.finish_job(done["id"], "done", result={})
    assert db.cancel_queued(done["id"]) is False


# ---------------------------------------------------------------------------
# Listeleme / filtreler
# ---------------------------------------------------------------------------
def test_list_jobs_filters_and_order(tmp_path):
    database = Database(tmp_path / "list.sqlite3")
    database.init()
    jobs = JobsRepository(database)
    try:
        a = _create(jobs, kind="upload", account="test", key=None)
        b = _create(jobs, kind="send_message", account="test", key=None)
        c = _create(jobs, kind="upload", account="a", key=None)
        d = _create(jobs, kind="upload", account="test", key=None)
        jobs.finish_job(d["id"], "done", result={"ok": 1})

        items, total = jobs.list_jobs(account="test", limit=100)
        ids = [j["id"] for j in items]
        assert total == 3 and len(items) == 3, f"account=test: total={total}, len={len(items)}"
        assert set(ids) == {a["id"], b["id"], d["id"]}
        assert c["id"] not in ids, "farklı hesap sızmamalı"
        assert ids == [d["id"], b["id"], a["id"]], "yeniden eskiye sıralama (created_at DESC, rowid DESC)"

        items, total = jobs.list_jobs(account="test", status="done", limit=100)
        assert [j["id"] for j in items] == [d["id"]] and total == 1

        items, total = jobs.list_jobs(account="test", kind="send_message", limit=100)
        assert [j["id"] for j in items] == [b["id"]] and total == 1

        items, total = jobs.list_jobs(kind="upload", limit=100)
        assert set(j["id"] for j in items) == {a["id"], c["id"], d["id"]} and total == 3

        items, total = jobs.list_jobs(account="test", status="queued", kind="upload", limit=100)
        assert [j["id"] for j in items] == [a["id"]] and total == 1

        items, total = jobs.list_jobs(account="test", limit=2, offset=0)
        assert len(items) == 2 and total == 3, "total filtreye uyan toplam olmalı"
        page2, total2 = jobs.list_jobs(account="test", limit=2, offset=2)
        assert len(page2) == 1 and total2 == 3
        assert [j["id"] for j in page2] == [a["id"]]
        assert [j["id"] for j in items] + [j["id"] for j in page2] == [d["id"], b["id"], a["id"]], "sayfalama tüm kayıtları kapsamalı"

        empty, total_empty = jobs.list_jobs(status="canceled", limit=10)
        assert empty == [] and total_empty == 0
    finally:
        database.close()


def test_status_counts(db):
    assert db.status_counts() == {}
    a = _create(db)
    b = _create(db)
    c = _create(db)
    db.finish_job(c["id"], "done", result={})
    db.cancel_queued(b["id"])
    counts = db.status_counts()
    assert counts.get("queued") == 1, f"counts: {counts}"
    assert counts.get("done") == 1
    assert counts.get("canceled") == 1
    assert a["id"]  # kullanıldı


# ---------------------------------------------------------------------------
# Restart kurtarma + kalıcılık
# ---------------------------------------------------------------------------
def test_recover_on_startup_marks_active_jobs_failed_and_returns_queued(db):
    queued1 = _create(db, request={"file_path": "/tmp/q1.bin"})
    queued2 = _create(db, request={"file_path": "/tmp/q2.bin"})
    running = _create(db)
    uploading = _create(db)
    sending = _create(db)
    done = _create(db)
    failed = _create(db)
    canceled = _create(db)

    db.try_start_job(running["id"])                      # running
    db.try_start_job(uploading["id"]); db.set_status(uploading["id"], "uploading")
    db.try_start_job(sending["id"]); db.set_status(sending["id"], "sending")
    db.finish_job(done["id"], "done", result={"message_id": 1})
    db.finish_job(failed["id"], "failed", error={"code": "X", "message": "x", "retryable": False})
    db.cancel_queued(canceled["id"])

    recovery = db.recover_on_startup()
    assert recovery["recovered"] == 3, f"running/uploading/sending -> 3 kurtarılmalı: {recovery}"
    recovered_ids = sorted(j["id"] for j in recovery["queued"])
    assert recovered_ids == sorted([queued1["id"], queued2["id"]]), "queued job'lar yeniden planlanmak üzere dönmeli"

    for job in (running, uploading, sending):
        got = db.get_job(job["id"])
        assert got["status"] == "failed", f"{job['id']} failed olmalı: {got['status']}"
        assert got["error"] == SERVER_RESTARTED_ERROR, f"{job['id']} error: {got['error']}"
        assert got["error"]["code"] == "SERVER_RESTARTED" and got["error"]["retryable"] is True
        assert got["finished_at"] is not None
        assert got["result"] is None

    for job in (queued1, queued2):
        got = db.get_job(job["id"])
        assert got["status"] == "queued", "queued job'lara dokunulmamalı"
        assert got["error"] is None and got["finished_at"] is None
        assert got["started_at"] is None

    for job, expected in ((done, "done"), (failed, "failed"), (canceled, "canceled")):
        got = db.get_job(job["id"])
        assert got["status"] == expected, f"terminal job {job['id']} değişmemeli"
    assert db.get_job(failed["id"])["error"]["code"] == "X", "mevcut failed error korunmalı"

    # İkinci kurtarma: yapılacak iş kalmadı
    again = db.recover_on_startup()
    assert again["recovered"] == 0
    assert sorted(j["id"] for j in again["queued"]) == sorted([queued1["id"], queued2["id"]])


def test_recover_on_startup_on_empty_db(db):
    recovery = db.recover_on_startup()
    assert recovery == {"recovered": 0, "queued": []}


def test_persistence_across_reopen(tmp_path):
    """DB kapanıp yeniden açıldığında job'lar, idempotency ve sonuçlar kalıcı olmalı."""
    path = tmp_path / "persist.sqlite3"
    db1 = Database(path)
    db1.init()
    jobs1 = JobsRepository(db1)
    job, _ = jobs1.create_or_get_job(
        kind="upload", account=ACCOUNT, request={"file_path": "/tmp/p.bin", "dry_run": True},
        request_hash="h-persist", idempotency_key="anahtar-persist",
    )
    jobs1.try_start_job(job["id"])
    jobs1.update_progress(job["id"], {**default_progress(1024, 2), "bytes_done": 1024, "parts_done": 2, "percent": 100.0})
    jobs1.finish_job(job["id"], "done", result={"message_id": 445, "verification": {"size_ok": True}})
    db1.close()

    db2 = Database(path)
    db2.init()
    jobs2 = JobsRepository(db2)
    try:
        got = jobs2.get_job(job["id"])
        assert got is not None, "job yeniden açılışta kaybolmamalı"
        assert got["status"] == "done"
        assert got["result"] == {"message_id": 445, "verification": {"size_ok": True}}
        assert got["progress"]["bytes_done"] == 1024
        assert got["created_at"] == job["created_at"]
        # Idempotency kaydı da kalıcı: aynı anahtar + aynı hash replay
        replay, replayed = jobs2.create_or_get_job(
            kind="upload", account=ACCOUNT, request={"file_path": "/tmp/p.bin", "dry_run": True},
            request_hash="h-persist", idempotency_key="anahtar-persist",
        )
        assert replayed is True and replay["id"] == job["id"]
    finally:
        db2.close()
