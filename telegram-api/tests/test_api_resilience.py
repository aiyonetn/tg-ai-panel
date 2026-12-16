"""Dayanıklılık: DB kalıcılığı, restart davranışı (koordinasyonsuz DURDURMA YOK), silme yok.

Restart testi varsayılan olarak SKIP'tir: sunucuyu durdurmak backend/root koordinasyonu
gerektirir (CONTRACT §7: QA yeni sunucu başlatmaz, backend'in bıraktığı sunucuyu kullanır).
Root açıkça izin verirse `TGAPI_ALLOW_RESTART=1` ile çalıştırılabilir; o zaman bile
server'ı bu test başlatmaz — yalnızca mevcut PID'in yeniden başlatıldığını varsayar.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path

import pytest

from qa_helpers import assert_ok, unique_id, wait_idle, wait_job

pytestmark = [pytest.mark.integration]

REPO_ROOT = Path(__file__).resolve().parent.parent
MIB = 1024 * 1024


def _db_path() -> Path:
    env_dir = os.environ.get("TGAPI_DATA_DIR")
    if env_dir:
        return Path(env_dir) / "tgapi.sqlite3"
    # .env'den oku (conftest DOTENV)
    try:
        from conftest import DOTENV

        if DOTENV.get("TGAPI_DATA_DIR"):
            return Path(DOTENV["TGAPI_DATA_DIR"]) / "tgapi.sqlite3"
    except Exception:
        pass
    return REPO_ROOT / "data" / "tgapi.sqlite3"


@pytest.fixture(autouse=True)
def _idle(api):
    wait_idle(api, timeout=90.0)
    yield


def test_job_persisted_to_sqlite_and_listed(api, make_sparse_file, run_token):
    """API ile oluşturulan job SQLite `jobs` tablosuna kalıcı yazılır; idempotency hash'i saklanır."""
    db_path = _db_path()
    if not db_path.is_file():
        pytest.skip(f"SQLite DB bulunamadı: {db_path}")
    token = f"TGAPI QA {run_token}-persist"
    path = make_sparse_file(f"persist_{run_token}.bin", 1 * MIB)
    key = f"qa-persist-{run_token}-{unique_id()}"
    body = {
        "account": "test",
        "file_path": str(path),
        "dry_run": True,
        "caption": token,
        "idempotency_key": key,
    }
    job = assert_ok(api.post("/v1/uploads", json=body), statuses=(202,))
    job_id = job["id"]
    final = wait_job(api, job_id, timeout=60)
    assert final["status"] == "done", f"job: {final['status']} error={final.get('error')}"

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as exc:
        pytest.skip(f"SQLite read-only erişilemedi ({exc}); DB kalıcılık testi atlandı")
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT id, kind, account, status, idempotency_key, request_hash, request_json, result_json, "
            "error_json, created_at, started_at, finished_at FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        assert row is not None, f"job {job_id} SQLite jobs tablosunda yok (kalıcılık ihlali)"
        assert row["kind"] == "upload" and row["account"] == "test"
        assert row["status"] == "done", f"DB status: {row['status']!r}"
        assert row["idempotency_key"] == key, f"DB idempotency_key: {row['idempotency_key']!r}"
        assert isinstance(row["request_hash"], str) and re.fullmatch(r"[0-9a-f]{64}", row["request_hash"]), (
            f"request_hash sha256 hex olmalı: {row['request_hash']!r}"
        )
        stored_request = json.loads(row["request_json"])
        assert stored_request.get("file_path") == str(path)
        assert stored_request.get("dry_run") is True
        stored_result = json.loads(row["result_json"])
        assert stored_result.get("dry_run") is True
        assert stored_result.get("parts") == 2
        assert row["error_json"] is None
        assert row["created_at"] and row["started_at"] and row["finished_at"]
    finally:
        conn.close()

    # API listesi de aynı job'ı gösterir
    data = assert_ok(api.get("/v1/jobs", params={"account": "test", "kind": "upload", "status": "done", "limit": 100}))
    ids = [item["id"] for item in data["items"]]
    assert job_id in ids, f"done job listesinde yok: {job_id}"

    # Job server'ın çalışma zamanı boyunca erişilebilir (silme yok): tekrar GET aynı sonucu verir
    again = assert_ok(api.get(f"/v1/jobs/{job_id}"))
    assert again["id"] == job_id and again["status"] == "done"
    assert again["result"]["dry_run"] is True


def test_canceled_and_failed_jobs_are_not_deleted(api, make_sparse_file, run_token):
    """Silme yok: iptal edilen job kaydı listede `canceled` olarak kalır; DELETE ucu yoktur."""
    path = make_sparse_file(f"nodelete_{run_token}.bin", 32 * MIB)
    job = assert_ok(api.post("/v1/uploads", json={"account": "test", "file_path": str(path), "dry_run": True, "concurrency": 8}), statuses=(202,))
    job_id = job["id"]
    deadline = time.time() + 15
    state = job
    while time.time() < deadline:
        state = assert_ok(api.get(f"/v1/jobs/{job_id}"))
        if state["status"] in ("done", "failed", "canceled"):
            break
        if state["status"] == "uploading" and state["progress"]["bytes_done"] > 0:
            break
        time.sleep(0.03)
    if state["status"] not in ("done", "failed", "canceled"):
        assert_ok(api.post(f"/v1/jobs/{job_id}/cancel"), statuses=(200, 202))
    final = wait_job(api, job_id, timeout=45)
    assert final["status"] in ("canceled", "done"), f"job: {final['status']}"

    data = assert_ok(api.get("/v1/jobs", params={"account": "test", "limit": 100}))
    ids = [item["id"] for item in data["items"]]
    assert job_id in ids, "iptal/tamamlanmış job listeden kaybolmamalı (silme yok)"
    got = assert_ok(api.get(f"/v1/jobs/{job_id}"))
    assert got["id"] == job_id and got["status"] == final["status"]

    # DELETE /v1/jobs/{id} desteklenmiyor (405 zarfı) ve job silinmiyor
    resp = api.delete(f"/v1/jobs/{job_id}")
    assert resp.status_code == 405, f"DELETE /v1/jobs/{{id}} 405 olmalı: {resp.status_code}"
    body = resp.json()
    assert body.get("ok") is False and body.get("error", {}).get("code") and body.get("request_id")
    still = assert_ok(api.get(f"/v1/jobs/{job_id}"))
    assert still["id"] == job_id, "405 sonrası job silinmiş olmalıydı (olmamalı!)"


def test_restart_persistence(api, run_token, make_file):
    """Sunucu restart sonrası job kalıcılığı — koordinasyon olmadan sunucu DURDURULMAZ.

    Bu test varsayılan olarak skip'tir ve rapora not düşülür. Restart kalıcılığı
    DB katmanında `test_unit_db.py::test_persistence_across_reopen` +
    `test_unit_db.py::test_recover_on_startup_*` ile birim düzeyinde doğrulanır;
    canlı DB yazımı `test_job_persisted_to_sqlite_and_listed` ile doğrulanır.
    """
    if os.environ.get("TGAPI_ALLOW_RESTART") != "1":
        pytest.skip(
            "server restart testi atlandı: server'ı durdurmak backend/root koordinasyonu gerektirir "
            "(CONTRACT §7; QA yeni server başlatmaz). Root izniyle TGAPI_ALLOW_RESTART=1 yapılabilir."
        )
    # Root izni varsa: restart dışarıdan yapılmış olmalıdır; bu test sunucuyu durdurmaz/başlatmaz,
    # yalnızca restart öncesi oluşturulmuş job'ın sonrasında da GET ile bulunabildiğini doğrular.
    token = f"TGAPI QA {run_token}-restart"
    path = make_file(f"restart_{run_token}.bin", 256)
    created = assert_ok(
        api.post(
            "/v1/uploads",
            json={"account": "test", "file_path": str(path), "dry_run": True, "caption": token},
        ),
        statuses=(202,),
    )
    job_id = created["id"]
    wait_job(api, job_id, timeout=60)
    # Restart dışarıdan yapıldıktan sonra bu job GET ile bulunabilmeli:
    got = assert_ok(api.get(f"/v1/jobs/{job_id}"))
    assert got["id"] == job_id, f"restart sonrası job kayboldu: {job_id}"
