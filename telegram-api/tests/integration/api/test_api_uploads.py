"""Canlı API: upload doğrulamaları, dry-run hızı, job modeli, idempotency, cancel, retry, eşzamanlılık.

Kurallar:
- Gerçek gönderim YOKTUR bu modülde (tüm yüklemeler dry_run=true; hedef `me` yalnızca
  doğrulama hatalarının hedef gerektirdiği yerde verilir; hiçbir mesaj oluşmaz).
- Büyük dosyalar /tmp altında sparse üretilir; conftest tmp_dir finalizer'ı siler.
"""
from __future__ import annotations

import json
import time
import warnings
from datetime import datetime, timedelta

import pytest

from qa_helpers import (
    ACTIVE_STATUSES,
    TERMINAL_STATUSES,
    assert_error,
    assert_job_shape,
    assert_ok,
    assert_progress_shape,
    extract_error_text,
    list_messages,
    messages_containing,
    snapshot_messages,
    unique_id,
    wait_idle,
    wait_job,
)

pytestmark = [pytest.mark.integration]

KIB = 1024
MIB = 1024 * 1024
PART = 512 * KIB


@pytest.fixture(autouse=True)
def _ensure_account_idle(api):
    """Her testten önce hesapta aktif iş kalmadığından emin ol (hesap başına 1 iş kuralı)."""
    wait_idle(api, timeout=90.0)
    yield


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def post_upload(api, file_path, *, dry_run: bool = True, target: str | None = None, **extra):
    body: dict = {"account": "test", "file_path": str(file_path)}
    if dry_run:
        body["dry_run"] = True
    else:
        body["dry_run"] = False
        if target is not None:
            body["target"] = target
    body.update(extra)
    return api.post("/v1/uploads", json=body)


def _ts(value: str) -> datetime:
    assert isinstance(value, str) and value, f"ISO zaman damgası değil: {value!r}"
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"zaman damgası timezone'suz: {value!r}"
    return parsed


def _no_message_with_token(api, token: str, *, max_before: int, run_token: str | None = None) -> None:
    """Dry-run/cancel sonrası `me`'de bu işten mesaj oluşmadığını doğrular (max id kıyası).

    QA işlerinin oluşturduğu her mesaj `run_token` içerir (caption veya dosya adı; caption
    `TGAPI QA <run_token>-...`). `max_before` sonrasında yalnızca `run_token` içermeyen
    mesajlar varsa bunlar başka süreçlerin (ör. backend smoke testi) `me` mesajlarıdır;
    max-id kıyası kirlenmiş olur ama işimizin mesaj üretmediği kesindir → uyarı verilir.
    """
    items = list_messages(api, chat="me", account="test", limit=100)
    new = [m for m in items if int(m["id"]) > max_before]
    if run_token:
        ours = messages_containing(new, run_token)
        assert not ours, (
            f"Mesaj oluşmamalıydı ama QA işine ait yeni mesaj(lar) var: {[m['id'] for m in ours]} "
            f"(max_before={max_before})"
        )
    tagged = messages_containing(new, token)
    assert not tagged, f"Mesaj oluşmamalıydı ama token'lı mesaj var: {[m['id'] for m in tagged]}"
    foreign = [m for m in new if not run_token or run_token not in json.dumps(m, ensure_ascii=False)]
    if foreign:
        warnings.warn(
            f"`me`'de QA dışı yeni mesaj(lar) var (başka süreç): id={[m['id'] for m in foreign]}; "
            "max-id kıyası kirlendi, QA token'ı içermedikleri için bu işten olmadıkları kesin.",
            stacklevel=2,
        )


# ---------------------------------------------------------------------------
# Doğrulama hataları (upload olmadan; hızlı)
# ---------------------------------------------------------------------------
def test_upload_missing_target_not_dry_run(api, make_file):
    path = make_file("target-yok.bin", 1024)
    resp = post_upload(api, path, dry_run=False)
    body = assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR", "TARGET_INVALID"), retryable=False)
    assert body["error"]["message"]


def test_upload_empty_target_rejected(api, make_file):
    path = make_file("bos-target.bin", 1024)
    resp = post_upload(api, path, dry_run=False, target="")
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR", "TARGET_INVALID"), retryable=False)


def test_upload_topic_without_target_rejected(api, make_file):
    path = make_file("topic-target-yok.bin", 1024)
    resp = post_upload(api, path, dry_run=False, topic=513)
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR", "TARGET_INVALID"), retryable=False)


def test_upload_missing_file_path(api):
    resp = api.post("/v1/uploads", json={"account": "test", "target": "me", "dry_run": True})
    assert_error(resp, status=(400, 422), code="VALIDATION_ERROR", retryable=False)


@pytest.mark.parametrize("value", [64, 1024, 0, 513, -128])
def test_upload_part_size_invalid(api, make_file, value):
    path = make_file("part-size.bin", 1024)
    resp = post_upload(api, path, target="me", part_size_kb=value)
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


@pytest.mark.parametrize("value", [0, 33, -1, 100])
def test_upload_concurrency_invalid(api, make_file, value):
    path = make_file("concurrency.bin", 1024)
    resp = post_upload(api, path, target="me", concurrency=value)
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_upload_invalid_as_mode(api, make_file):
    path = make_file("as-mode.bin", 1024)
    resp = post_upload(api, path, target="me", **{"as": "audio"})
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_upload_invalid_parse_mode(api, make_file):
    path = make_file("parse-mode.bin", 1024)
    resp = post_upload(api, path, target="me", parse_mode="markdown")
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_upload_invalid_idempotency_key_too_long(api, make_file):
    path = make_file("idem-uzun.bin", 1024)
    resp = post_upload(api, path, target="me", idempotency_key="k" * 129)
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_upload_unknown_account(api, make_file):
    path = make_file("hesap-yok.bin", 1024)
    resp = api.post(
        "/v1/uploads",
        json={"account": "qa-olmayan-hesap", "file_path": str(path), "dry_run": True},
    )
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)


def test_upload_topic_wrong_type(api, make_file):
    """topic int olmalı; yanlış tipte 422. (dry_run ile güvenli; job açılırsa beklenip kapatılır.)"""
    path = make_file("topic-tip.bin", 1024)
    resp = post_upload(api, path, target="me", topic="abc")
    if resp.status_code in (200, 202):
        job = resp.json().get("data") or {}
        if job.get("id"):
            wait_job(api, job["id"], timeout=30)
        pytest.fail(f"topic='abc' kabul edildi (422 VALIDATION_ERROR beklendi): {resp.text[:300]}")
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_upload_file_too_large(api, make_sparse_file):
    """max_parts sınırını aşan dosya: 400 FILE_TOO_LARGE; mesaj boyut/part bilgisi içermeli."""
    profile = assert_ok(api.get("/v1/accounts/test"))
    max_parts = profile["max_parts"]
    max_file_bytes = profile["max_file_bytes"]
    part_count = max_parts + 1
    size = part_count * PART
    assert size == max_file_bytes + PART
    path = make_sparse_file("too-big.bin", size)
    try:
        resp = post_upload(api, path, target="me", part_size_kb=512)
        body = assert_error(resp, status=400, code="FILE_TOO_LARGE", retryable=False)
        text = extract_error_text(body)
        hints = [str(max_file_bytes), str(max_parts), str(part_count), "MiB", "MB", "premium", "part", "parti"]
        assert any(h in text for h in hints), (
            f"FILE_TOO_LARGE mesajı max bayt/part/hesap tipi bilgisi içermiyor: {text}"
        )
    finally:
        path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Dry-run: küçük doğrulamalar
# ---------------------------------------------------------------------------
def test_dry_run_topic_ignored_without_target(api, make_sparse_file, run_token):
    """dry_run=true + topic + caption, target yok: topic yok sayılır, 202 job, mesaj oluşmaz."""
    token = f"TGAPI QA {run_token}-dry-topic"
    max_before, _ = snapshot_messages(api)
    path = make_sparse_file(f"dry_topic_{run_token}.bin", 1 * MIB)
    resp = post_upload(api, path, topic=513, caption=f"{token} dry-run topic yok sayılır")
    data = assert_ok(resp, statuses=(202,))
    assert_job_shape(data)
    job = wait_job(api, data["id"], timeout=60)
    assert job["status"] == "done", f"dry-run job done olmadı: {job['status']} {extract_error_text(job['error'] or {}) if job.get('error') else ''}"
    result = job["result"]
    assert isinstance(result, dict) and result.get("dry_run") is True, f"dry-run sonucu: {result!r}"
    assert result.get("parts") == 2, f"1 MiB / 512 KiB = 2 part beklendi: {result!r}"
    assert result.get("bytes") == 1 * MIB, f"bytes: {result.get('bytes')!r}"
    assert job["progress"]["bytes_done"] == 1 * MIB
    assert job["progress"]["parts_done"] == 2
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)


def test_part_size_128_kb(api, make_sparse_file, run_token):
    """part_size_kb=128: 1 MiB -> 8 part; dry-run tamamlanır."""
    token = f"TGAPI QA {run_token}-part128"
    max_before, _ = snapshot_messages(api)
    path = make_sparse_file(f"part128_{run_token}.bin", 1 * MIB)
    resp = post_upload(api, path, part_size_kb=128, caption=token)
    data = assert_ok(resp, statuses=(202,))
    job = wait_job(api, data["id"], timeout=60)
    assert job["status"] == "done", f"job: {job['status']} error={job.get('error')}"
    result = job["result"]
    assert result["dry_run"] is True
    assert result["parts"] == 8, f"1 MiB / 128 KiB = 8 part beklendi: {result!r}"
    assert result["bytes"] == 1 * MIB
    assert job["progress"]["parts_done"] == 8
    assert job["progress"]["parts_total"] == 8
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)


# ---------------------------------------------------------------------------
# Dry-run 64 MiB hız testi (kabul kriteri §8.3)
# ---------------------------------------------------------------------------
def test_dry_run_64mib_speed_c8(api, make_sparse_file, run_token):
    """64 MiB dry-run, c=8: avg_mb_s >= 5; progress alanları dolu; mesaj oluşmaz."""
    size = 64 * MIB
    token = f"TGAPI QA {run_token}-dry64"
    path = make_sparse_file(f"dry64_{run_token}.bin", size)
    max_before, _ = snapshot_messages(api)

    started = time.time()
    resp = post_upload(api, path, concurrency=8, part_size_kb=512)
    job = assert_ok(resp, statuses=(202,))
    assert_job_shape(job)
    job_id = job["id"]
    assert job["kind"] == "upload" and job["account"] == "test"
    assert job["status"] == "queued", f"yeni job queued olmalı: {job['status']!r}"
    assert job["idempotency_key"] is None, f"anahtar verilmedi: {job['idempotency_key']!r}"
    p0 = job["progress"]
    assert_progress_shape(p0)
    assert p0["bytes_total"] == size, f"bytes_total: {p0['bytes_total']!r}"
    assert p0["parts_total"] == 128, f"parts_total: {p0['parts_total']!r} (64 MiB / 512 KiB = 128)"

    # İlerleme anlık görüntüleri (en az 500 ms'de bir güncellenmeli)
    snapshots: list[tuple[float, dict]] = [(time.time(), job)]
    deadline = started + 90
    while time.time() < deadline:
        cur = assert_ok(api.get(f"/v1/jobs/{job_id}"))
        assert_job_shape(cur)
        snapshots.append((time.time(), cur))
        if cur["status"] in TERMINAL_STATUSES:
            break
        time.sleep(0.08)

    final = snapshots[-1][1]
    if final["status"] not in TERMINAL_STATUSES:
        final = wait_job(api, job_id, timeout=90)
    elapsed = time.time() - started

    assert final["status"] == "done", (
        f"dry-run job done olmadı: {final['status']} error={final.get('error')}"
    )
    assert final["error"] is None, f"done job'da error olmamalı: {final['error']}"
    assert final["kind"] == "upload" and final["account"] == "test"
    assert _ts(final["finished_at"]) >= _ts(final["started_at"]), "finished_at < started_at"
    assert _ts(final["started_at"]) >= _ts(final["created_at"]) - timedelta(seconds=2), "started_at < created_at"

    result = final["result"]
    assert isinstance(result, dict), f"result dict değil: {result!r}"
    assert result.get("dry_run") is True, f"result.dry_run true olmalı: {result!r}"
    assert result.get("parts") == 128, f"result.parts: {result.get('parts')!r}"
    assert result.get("bytes") == size, f"result.bytes: {result.get('bytes')!r}"
    assert isinstance(result.get("file_id"), int) and result["file_id"] != 0, f"result.file_id: {result.get('file_id')!r}"
    upload_s = result.get("upload_seconds")
    avg = result.get("avg_mb_s")
    assert isinstance(upload_s, (int, float)) and upload_s > 0, f"upload_seconds: {upload_s!r}"
    assert isinstance(avg, (int, float)) and avg > 0, f"avg_mb_s: {avg!r}"
    assert avg >= 5.0, f"avg_mb_s >= 5 MB/s beklendi (kabul kriteri §8.3), gelen {avg!r} MB/s"
    lo = min(size / 1e6, size / MIB) / upload_s
    hi = max(size / 1e6, size / MIB) / upload_s
    assert 0.75 * lo <= avg <= 1.25 * hi, (
        f"avg_mb_s tutarsız: avg={avg!r}, upload_seconds={upload_s!r}, beklenen aralık [{lo:.2f}, {hi:.2f}]"
    )
    for key in ("flood_waits", "retries"):
        assert isinstance(result.get(key), int) and result[key] >= 0, f"result.{key}: {result.get(key)!r}"
    assert result.get("message_id") is None, f"dry-run result'ta message_id olmamalı: {result.get('message_id')!r}"
    assert not result.get("verification"), f"dry-run result'ta verification olmamalı: {result.get('verification')!r}"

    # Nihai progress
    pf = final["progress"]
    assert_progress_shape(pf)
    assert pf["bytes_done"] == size, f"bytes_done: {pf['bytes_done']!r}"
    assert pf["bytes_total"] == size, f"bytes_total: {pf['bytes_total']!r}"
    assert pf["parts_done"] == 128, f"parts_done: {pf['parts_done']!r}"
    assert pf["parts_total"] == 128, f"parts_total: {pf['parts_total']!r}"
    assert pf["percent"] == pytest.approx(100.0, abs=0.01), f"percent: {pf['percent']!r}"
    assert pf["in_flight"] == 0, f"done job'da in_flight=0 olmalı: {pf['in_flight']!r}"
    assert pf["elapsed_s"] > 0, f"elapsed_s: {pf['elapsed_s']!r}"
    assert pf["flood_waits"] == result["flood_waits"], "progress.flood_waits != result.flood_waits"
    assert pf["retries"] == result["retries"], "progress.retries != result.retries"

    # Ara anlık görüntüler: ilerleme gerçekten güncelleniyor olmalı
    mid = [
        (t, s) for (t, s) in snapshots
        if s["status"] in ("running", "uploading") and 0 < s["progress"]["bytes_done"] < size
    ]
    assert mid, (
        "Yükleme sırasında ara ilerleme yakalanamadı (progress en az 500 ms'de bir güncellenmeli); "
        f"görülen durumlar: {sorted({s['status'] for (_, s) in snapshots})}"
    )
    last_done = -1
    max_inflight = 0
    for t, snap in snapshots:
        p = snap["progress"]
        assert_progress_shape(p)
        assert p["in_flight"] <= 8, f"in_flight concurrency (8) aşıldı: {p['in_flight']} (durum {snap['status']})"
        assert p["parts_done"] <= 128, f"parts_done > 128: {p['parts_done']}"
        assert p["bytes_done"] <= size, f"bytes_done > bytes_total: {p['bytes_done']}"
        assert p["bytes_done"] >= last_done, f"bytes_done geriye gitti: {last_done} -> {p['bytes_done']}"
        last_done = p["bytes_done"]
        max_inflight = max(max_inflight, p["in_flight"])
    assert max_inflight >= 1, (
        "Hiçbir ara anlık görüntüde in_flight >= 1 görülmedi; paralel parça bilgisi raporlanmıyor olabilir"
    )
    assert elapsed < 60, f"64 MiB dry-run beklenenden yavaş: {elapsed:.1f} s"

    # Mesaj oluşmadı: token'lı dosya adı `me` mesajlarında olmamalı + max id kıyası
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------
def test_idempotency_same_body_same_job_and_conflict(api, make_sparse_file, run_token):
    token = f"TGAPI QA {run_token}-idem"
    path = make_sparse_file(f"idem_{run_token}.bin", 1 * MIB)
    key = f"qa-idem-{run_token}-{unique_id()}"
    body = {
        "account": "test",
        "file_path": str(path),
        "dry_run": True,
        "caption": f"{token} birinci",
        "idempotency_key": key,
    }
    first = assert_ok(api.post("/v1/uploads", json=body), statuses=(202,))
    assert_job_shape(first)
    job_id = first["id"]
    assert first["idempotency_key"] == key, f"job.idempotency_key: {first['idempotency_key']!r}"

    # Aynı anahtar + aynı gövde -> aynı job, 200, X-Idempotent-Replay: true
    replay_resp = api.post("/v1/uploads", json=body)
    replay = assert_ok(replay_resp, statuses=(200,))
    assert replay["id"] == job_id, f"idempotent replay farklı job döndürdü: {replay['id']} != {job_id}"
    assert replay_resp.headers.get("x-idempotent-replay", "").lower() == "true", (
        f"X-Idempotent-Replay: true başlığı yok: {dict(replay_resp.headers)}"
    )
    assert replay["idempotency_key"] == key

    # Aynı anahtar + farklı gövde -> 409 IDEMPOTENCY_CONFLICT
    different = dict(body, caption=f"{token} farkli govde")
    conflict = api.post("/v1/uploads", json=different)
    assert_error(conflict, status=409, code="IDEMPOTENCY_CONFLICT", retryable=False)
    assert "x-idempotent-replay" not in {k.lower() for k in conflict.headers}, "çakışmada replay başlığı olmamalı"

    # Aynı job ikinci kez oluşturulmadı; ilk job tamamlanır
    job = wait_job(api, job_id, timeout=60)
    assert job["status"] == "done", f"idempotent job: {job['status']} error={job.get('error')}"
    assert job["result"]["dry_run"] is True
    assert job["result"]["parts"] == 2

    # Farklı dosya yolu + aynı anahtar da çakışmalı
    other_path = make_sparse_file(f"idem_other_{run_token}.bin", 1 * MIB)
    other = dict(body, file_path=str(other_path))
    assert_error(api.post("/v1/uploads", json=other), status=409, code="IDEMPOTENCY_CONFLICT", retryable=False)


# ---------------------------------------------------------------------------
# Job: get / wait / list
# ---------------------------------------------------------------------------
def test_unknown_job_404(api):
    for method, path, kwargs in (
        ("GET", "/v1/jobs/job_qa_yok", {}),
        ("GET", "/v1/jobs/job_qa_yok/wait", {"params": {"timeout_seconds": 0}}),
        ("POST", "/v1/jobs/job_qa_yok/cancel", {}),
        ("POST", "/v1/jobs/job_qa_yok/retry", {}),
    ):
        resp = api.request(method, path, **kwargs)
        assert_error(resp, status=404, code="NOT_FOUND", retryable=False)


def test_wait_short_timeout_and_completion(api, make_sparse_file, run_token):
    """Kısa timeout -> 200 + timed_out=true (job aktif); tamamlanınca timed_out=false; terminalde anında döner."""
    token = f"TGAPI QA {run_token}-wait"
    max_before, _ = snapshot_messages(api)
    path = make_sparse_file(f"wait_{run_token}.bin", 64 * MIB)
    resp = post_upload(api, path, concurrency=8)
    job = assert_ok(resp, statuses=(202,))
    job_id = job["id"]

    # timeout_seconds=0 -> hemen döner, timed_out=true, job henüz terminal değil
    r = api.get(f"/v1/jobs/{job_id}/wait", params={"timeout_seconds": 0})
    data = assert_ok(r)
    assert isinstance(data, dict) and set(("job", "timed_out")) <= set(data), f"wait verisi: {data!r}"
    assert data["timed_out"] is True, f"timeout_seconds=0 için timed_out=true beklendi: {data['timed_out']!r}"
    assert_job_shape(data["job"])
    assert data["job"]["id"] == job_id
    assert data["job"]["status"] in ACTIVE_STATUSES, (
        f"0 sn timeout'ta job hâlâ aktif olmalıydı: {data['job']['status']!r}"
    )

    # timeout_seconds=1 -> ya timed_out=true (aktif) ya da terminal (timed_out=false); ikisi de 200
    r1 = api.get(f"/v1/jobs/{job_id}/wait", params={"timeout_seconds": 1})
    d1 = assert_ok(r1)
    assert_job_shape(d1["job"])
    if d1["timed_out"] is False:
        assert d1["job"]["status"] in TERMINAL_STATUSES
    else:
        assert d1["job"]["status"] in ACTIVE_STATUSES, (
            "timed_out=true ama job terminal: status=" + str(d1["job"]["status"])
        )

    # Tamamlanana kadar bekle
    final = wait_job(api, job_id, timeout=90)
    assert final["status"] == "done", f"64 MiB dry-run: {final['status']} error={final.get('error')}"
    assert final["result"]["dry_run"] is True

    # Terminal job'da wait anında döner: timed_out=false
    t0 = time.time()
    r2 = api.get(f"/v1/jobs/{job_id}/wait", params={"timeout_seconds": 60})
    d2 = assert_ok(r2)
    assert d2["timed_out"] is False, f"terminal job için timed_out=false beklendi: {d2['timed_out']!r}"
    assert d2["job"]["status"] in TERMINAL_STATUSES
    assert d2["job"]["id"] == job_id
    assert time.time() - t0 < 10, "terminal job'da wait bekledi"
    assert final["progress"]["bytes_done"] == 64 * MIB
    assert final["progress"]["parts_done"] == 128
    # Token'lı dosya adı mesaj olarak gitmedi
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)


def test_wait_timeout_validation(api, make_file):
    path = make_file("wait-val.bin", 256)
    data = assert_ok(api.post("/v1/uploads", json={"account": "test", "file_path": str(path), "dry_run": True}), statuses=(202,))
    job_id = data["id"]
    try:
        for bad in (601, -1, "abc"):
            resp = api.get(f"/v1/jobs/{job_id}/wait", params={"timeout_seconds": bad})
            assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR",), retryable=False)
    finally:
        wait_job(api, job_id, timeout=30)


def test_jobs_list_filters(api, make_sparse_file, run_token):
    token = f"TGAPI QA {run_token}-list"
    path = make_sparse_file(f"list_{run_token}.bin", 1 * MIB)
    job = assert_ok(
        api.post(
            "/v1/uploads",
            json={"account": "test", "file_path": str(path), "dry_run": True, "caption": token},
        ),
        statuses=(202,),
    )
    job_id = job["id"]
    wait_job(api, job_id, timeout=60)

    def _list(**params):
        p = {"account": "test", "limit": 100}
        p.update(params)
        data = assert_ok(api.get("/v1/jobs", params=p))
        assert isinstance(data, dict), f"jobs verisi dict değil: {data!r}"
        items = data.get("items")
        assert isinstance(items, list), f"jobs.items list değil: {data!r}"
        count = data.get("count")
        assert isinstance(count, int), f"jobs.count int değil: {count!r}"
        assert count == len(items), f"jobs.count ({count}) != len(items) ({len(items)})"
        if "total" in data:
            assert isinstance(data["total"], int) and data["total"] >= count, f"jobs.total: {data['total']!r}"
        for it in items:
            assert_job_shape(it)
        return data, [it["id"] for it in items]

    # status=done & kind=upload & account=test -> job burada
    data, ids = _list(status="done", kind="upload")
    assert job_id in ids, f"done+upload filtresinde job yok: {job_id}"
    for it in data["items"]:
        assert it["status"] == "done" and it["kind"] == "upload" and it["account"] == "test"

    # kind=send_message -> upload job'ı içermemeli
    data, ids = _list(kind="send_message")
    assert job_id not in ids, "kind=send_message filtresi upload job'ını döndürdü"
    for it in data["items"]:
        assert it["kind"] == "send_message", f"kind filtresi: {it['kind']!r}"

    # status=canceled -> done job'ı içermemeli
    data, ids = _list(status="canceled")
    assert job_id not in ids, "status=canceled filtresi done job'ı döndürdü"
    for it in data["items"]:
        assert it["status"] == "canceled", f"status filtresi: {it['status']!r}"

    # status=queued -> yalnız queued (sayfalama sınırı olmadan tüm sayfayı değil, ilk 100'ü kontrol et)
    data, ids = _list(status="queued")
    for it in data["items"]:
        assert it["status"] == "queued", f"status filtresi: {it['status']!r}"

    # limit / offset
    data, first_ids = _list(limit=2)
    assert len(data["items"]) <= 2
    data2, second_ids = _list(limit=2, offset=1)
    assert len(data2["items"]) <= 2
    if len(first_ids) == 2 and second_ids:
        assert second_ids[0] != first_ids[0], "offset=1 ilk sayfanın ilk öğesini tekrar etti"
        assert second_ids == first_ids[1:] or second_ids[0] == first_ids[1], (
            f"offset=1 beklenen sırayı vermedi: {first_ids} vs {second_ids}"
        )

    # limit sınırları: 1..100
    for good in (1, 100):
        data, ids = _list(limit=good)
        assert len(data["items"]) <= good
    for bad in (0, 101, -5):
        resp = api.get("/v1/jobs", params={"account": "test", "limit": bad})
        assert_error(resp, status=(400, 422), code="VALIDATION_ERROR", retryable=False)

    # offset negatif -> doğrulama hatası (makul sözleşme: offset >= 0)
    resp = api.get("/v1/jobs", params={"account": "test", "offset": -1})
    assert_error(resp, status=(400, 422), code="VALIDATION_ERROR", retryable=False)


# ---------------------------------------------------------------------------
# Cancel / retry
# ---------------------------------------------------------------------------
def test_cancel_running_dry_run_then_retry(api, make_sparse_file, run_token):
    """Çalışan dry-run işi iptal: canceled, mesaj yok; retry -> yeni job (aynı istek) tamamlanır."""
    size = 96 * MIB
    parts_total = size // PART
    token = f"TGAPI QA {run_token}-cancel"
    path = make_sparse_file(f"cancel_{run_token}.bin", size)
    max_before, _ = snapshot_messages(api)

    job = assert_ok(post_upload(api, path, concurrency=8), statuses=(202,))
    job_id = job["id"]
    assert job["status"] == "queued"

    # İş gerçekten çalışmaya başlayana kadar bekle (uploading + ilk baytlar)
    deadline = time.time() + 15
    state = job
    while time.time() < deadline:
        state = assert_ok(api.get(f"/v1/jobs/{job_id}"))
        if state["status"] in TERMINAL_STATUSES:
            break
        if state["status"] == "uploading" and state["progress"]["bytes_done"] > 0:
            break
        time.sleep(0.03)
    assert state["status"] == "uploading", (
        f"İptal öncesi uploading durumu yakalanamadı: {state['status']!r}"
    )
    assert 0 < state["progress"]["bytes_done"] < size, f"iptal anı bytes_done: {state['progress']['bytes_done']}"

    cancel_resp = api.post(f"/v1/jobs/{job_id}/cancel")
    cancel_data = assert_ok(cancel_resp, statuses=(200, 202))
    assert_job_shape(cancel_data)
    assert cancel_data["id"] == job_id
    assert cancel_data["status"] in ("canceled", "uploading", "running", "sending"), (
        f"cancel yanıtı beklenmedik durum: {cancel_data['status']!r}"
    )

    canceled = wait_job(api, job_id, timeout=45)
    assert canceled["status"] == "canceled", (
        f"İptal edilen job canceled olmadı: {canceled['status']} error={canceled.get('error')}"
    )
    assert canceled["result"] is None, "canceled job'da result olmamalı"
    err = canceled["error"]
    assert isinstance(err, dict) and err.get("code") == "CANCELED", f"canceled error: {err!r}"
    assert isinstance(err.get("message"), str) and err["message"]
    assert isinstance(err.get("retryable"), bool)
    assert canceled["finished_at"] is not None
    p = canceled["progress"]
    assert p["parts_done"] < parts_total, (
        f"iptal edilen iş tüm parçaları bitirmiş görünüyor: {p['parts_done']}/{parts_total}"
    )
    assert p["in_flight"] == 0, f"canceled job'da in_flight=0 olmalı: {p['in_flight']}"
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)

    # Retry: yeni job, aynı istek, idempotency_key=retry:<kaynak_id>
    retry_resp = api.post(f"/v1/jobs/{job_id}/retry")
    retry_job = assert_ok(retry_resp, statuses=(200, 202))
    assert_job_shape(retry_job)
    assert retry_job["id"] != job_id, "retry aynı job id'sini döndürdü"
    assert retry_job["kind"] == "upload" and retry_job["account"] == "test"
    assert retry_job["request"] == canceled["request"], (
        f"retry isteği kaynakla aynı değil:\nkaynak={canceled['request']}\nretry={retry_job['request']}"
    )
    expected_key = f"retry:{job_id}"
    assert retry_job["idempotency_key"] == expected_key, (
        f"retry idempotency_key {expected_key!r} beklendi, gelen {retry_job['idempotency_key']!r}"
    )

    retried = wait_job(api, retry_job["id"], timeout=90)
    assert retried["status"] == "done", (
        f"retry job done olmadı: {retried['status']} error={retried.get('error')}"
    )
    result = retried["result"]
    assert result["dry_run"] is True
    assert result["parts"] == parts_total, f"retry parts: {result['parts']!r} (beklenen {parts_total})"
    assert result["bytes"] == size
    assert result["avg_mb_s"] >= 5.0, f"retry avg_mb_s: {result['avg_mb_s']!r}"
    assert retried["progress"]["bytes_done"] == size
    assert retried["progress"]["parts_done"] == parts_total
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)


def test_retry_idempotent_replay(api, make_sparse_file, run_token):
    """Aynı canceled job için ikinci retry: aynı retry job'ı 200 + replay başlığıyla döner."""
    token = f"TGAPI QA {run_token}-retry-idem"
    max_before, _ = snapshot_messages(api)
    path = make_sparse_file(f"retry_idem_{run_token}.bin", 32 * MIB)
    job = assert_ok(post_upload(api, path, concurrency=8), statuses=(202,))
    job_id = job["id"]
    deadline = time.time() + 15
    state = job
    while time.time() < deadline:
        state = assert_ok(api.get(f"/v1/jobs/{job_id}"))
        if state["status"] in TERMINAL_STATUSES:
            break
        if state["status"] == "uploading" and state["progress"]["bytes_done"] > 0:
            break
        time.sleep(0.03)
    if state["status"] not in TERMINAL_STATUSES:
        assert_ok(api.post(f"/v1/jobs/{job_id}/cancel"), statuses=(200, 202))
    canceled = wait_job(api, job_id, timeout=45)
    assert canceled["status"] == "canceled", f"job canceled olmadı: {canceled['status']}"

    first_resp = api.post(f"/v1/jobs/{job_id}/retry")
    first = assert_ok(first_resp, statuses=(200, 202))
    assert first["id"] != job_id
    assert first["idempotency_key"] == f"retry:{job_id}"

    # İkinci retry aynı kaynak için: idempotent replay (200, aynı job)
    second_resp = api.post(f"/v1/jobs/{job_id}/retry")
    if second_resp.status_code == 202:
        second = second_resp.json().get("data") or {}
        # Temizlik: yeni job açıldıysa terminale kadar bekle, sonra bulguyu raporla
        if second.get("id"):
            wait_job(api, second["id"], timeout=60)
        pytest.fail(
            "Aynı canceled job için ikinci retry yeni job oluşturdu (202); "
            f"idempotency_key=retry:{job_id} aynı istek özetiyle replay edilmeliydi (200 + X-Idempotent-Replay: true). "
            f"ilk={first['id']} ikinci={second.get('id')}"
        )
    second = assert_ok(second_resp, statuses=(200,))
    assert second["id"] == first["id"], (
        f"ikinci retry farklı job döndürdü: {second['id']} != {first['id']}"
    )
    assert second_resp.headers.get("x-idempotent-replay", "").lower() == "true", (
        f"X-Idempotent-Replay: true başlığı yok: {dict(second_resp.headers)}"
    )
    done = wait_job(api, first["id"], timeout=60)
    assert done["status"] == "done", f"retry job: {done['status']} error={done.get('error')}"
    assert done["result"]["dry_run"] is True
    assert done["result"]["parts"] == 64
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)


def test_terminal_job_cancel_retry_409(api, make_sparse_file, run_token):
    """Terminal (done) job: cancel -> 409 JOB_NOT_CANCELABLE; retry -> 409 JOB_NOT_RETRYABLE."""
    path = make_sparse_file(f"terminal_{run_token}.bin", 1 * MIB)
    job = assert_ok(post_upload(api, path), statuses=(202,))
    done = wait_job(api, job["id"], timeout=60)
    assert done["status"] == "done", f"job: {done['status']}"

    resp = api.post(f"/v1/jobs/{job['id']}/cancel")
    assert_error(resp, status=409, code="JOB_NOT_CANCELABLE", retryable=False)

    resp = api.post(f"/v1/jobs/{job['id']}/retry")
    assert_error(resp, status=409, code="JOB_NOT_RETRYABLE", retryable=False)


def test_retry_failed_job(api, make_sparse_file, run_token):
    """Başarısız (failed) job -> retry yeni job (aynı istek); yine failed; mesaj yok; in_flight=0.

    Deterministik failed job: B kuyrukta beklerken dosyası silinir; worker başlayınca
    `validate_file_path` FILE_NOT_FOUND verir -> job `failed` (result yok).
    """
    token = f"TGAPI QA {run_token}-failedretry"
    max_before, _ = snapshot_messages(api)
    path_a = make_sparse_file(f"failblock_{run_token}.bin", 48 * MIB)
    job_a = assert_ok(post_upload(api, path_a, concurrency=8), statuses=(202,))
    path_b = make_sparse_file(f"failme_{run_token}.bin", 1 * MIB)
    job_b = assert_ok(post_upload(api, path_b, caption=token), statuses=(202,))
    assert job_b["status"] == "queued", f"B kuyrukta olmalıydı: {job_b['status']!r}"
    path_b.unlink(missing_ok=True)  # B kuyrukta; worker başlayınca dosya bulunamayacak

    a_final = wait_job(api, job_a["id"], timeout=90)
    assert a_final["status"] == "done", f"A job: {a_final['status']} error={a_final.get('error')}"
    failed = wait_job(api, job_b["id"], timeout=60)
    assert failed["status"] == "failed", (
        f"dosyası silinen kuyruk job'ı failed olmalı: {failed['status']} result={failed.get('result')!r}"
    )
    assert failed["result"] is None, "failed job'da result olmamalı"
    assert failed["finished_at"] is not None
    err = failed["error"]
    assert isinstance(err, dict), f"failed error: {err!r}"
    assert err.get("code") == "FILE_NOT_FOUND", f"error.code: {err.get('code')!r} ({err.get('message')!r})"
    assert isinstance(err.get("message"), str) and err["message"]
    assert isinstance(err.get("retryable"), bool)
    assert failed["progress"]["in_flight"] == 0, f"failed job'da in_flight=0 olmalı: {failed['progress']!r}"
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)

    # Retry: failed -> yeni job, aynı istek
    retry_job = assert_ok(api.post(f"/v1/jobs/{job_b['id']}/retry"), statuses=(200, 202))
    assert_job_shape(retry_job)
    assert retry_job["id"] != job_b["id"], "failed retry aynı job'ı döndürdü"
    assert retry_job["kind"] == "upload" and retry_job["account"] == "test"
    assert retry_job["request"] == failed["request"], (
        f"retry isteği kaynakla aynı değil:\nkaynak={failed['request']}\nretry={retry_job['request']}"
    )
    assert retry_job["idempotency_key"] == f"retry:{job_b['id']}", (
        f"retry idempotency_key: {retry_job['idempotency_key']!r}"
    )
    again = wait_job(api, retry_job["id"], timeout=60)
    assert again["status"] == "failed", f"retry edilen job yine failed olmalı: {again['status']}"
    assert again["error"]["code"] == "FILE_NOT_FOUND", f"retry error: {again['error']!r}"
    assert again["progress"]["in_flight"] == 0, f"failed retry'da in_flight=0 olmalı: {again['progress']!r}"
    _no_message_with_token(api, token, max_before=max_before, run_token=run_token)

    # Aynı failed kaynak için ikinci retry: idempotent replay (200, aynı job, replay başlığı)
    replay_resp = api.post(f"/v1/jobs/{job_b['id']}/retry")
    if replay_resp.status_code == 202:
        data = replay_resp.json().get("data") or {}
        if data.get("id"):
            wait_job(api, data["id"], timeout=60)
        pytest.fail(
            f"Aynı failed job için ikinci retry yeni job oluşturdu (202); "
            f"idempotency_key=retry:{job_b['id']} replay edilmeliydi (200 + X-Idempotent-Replay: true). "
            f"ilk={retry_job['id']} ikinci={data.get('id')}"
        )
    replay = assert_ok(replay_resp, statuses=(200,))
    assert replay["id"] == retry_job["id"], f"ikinci retry farklı job: {replay['id']} != {retry_job['id']}"
    assert replay_resp.headers.get("x-idempotent-replay", "").lower() == "true", (
        f"X-Idempotent-Replay: true başlığı yok: {dict(replay_resp.headers)}"
    )


# ---------------------------------------------------------------------------
# Eşzamanlılık / kuyruk (hesap başına 1 iş)
# ---------------------------------------------------------------------------
def test_concurrent_two_uploads_second_queued(api, make_sparse_file, run_token):
    """Aynı hesaba eşzamanlı 2 upload: biri çalışırken diğeri queued kalır; ikisi de tamamlanır."""
    token_a = f"TGAPI QA {run_token}-conc-a"
    token_b = f"TGAPI QA {run_token}-conc-b"
    max_before, _ = snapshot_messages(api)
    path_a = make_sparse_file(f"conc_a_{run_token}.bin", 48 * MIB)
    path_b = make_sparse_file(f"conc_b_{run_token}.bin", 1 * MIB)

    job_a = assert_ok(post_upload(api, path_a, concurrency=8, caption=token_a), statuses=(202,))
    job_b_resp = post_upload(api, path_b, concurrency=4, caption=token_b)
    job_b = assert_ok(job_b_resp, statuses=(202,))
    assert job_a["id"] != job_b["id"]
    # A başlamış/çalışıyor olmalı; B kuyrukta beklemeli (hesap başına 1 eşzamanlı iş)
    a_now = assert_ok(api.get(f"/v1/jobs/{job_a['id']}"))
    assert a_now["status"] in ACTIVE_STATUSES, f"A job'ı aktif değil: {a_now['status']!r}"
    b_now = assert_ok(api.get(f"/v1/jobs/{job_b['id']}"))
    assert b_now["status"] == "queued", (
        f"A çalışırken B queued olmalıydı (hesap başına 1 iş); gelen: {b_now['status']!r} "
        f"(A: {a_now['status']!r})"
    )
    assert b_now["started_at"] is None, f"kuyruktaki B'nin started_at'i dolu: {b_now['started_at']!r}"
    assert b_now["progress"]["bytes_done"] == 0, "kuyruktaki B'de bytes_done 0 olmalı"

    # Kuyrukta bekleyen B, A bitmeden başlamamalı
    deadline = time.time() + 30
    a_done = None
    b_started_before_a_done = False
    while time.time() < deadline:
        a_cur = assert_ok(api.get(f"/v1/jobs/{job_a['id']}"))
        b_cur = assert_ok(api.get(f"/v1/jobs/{job_b['id']}"))
        if a_cur["status"] in TERMINAL_STATUSES and a_done is None:
            a_done = a_cur
        if b_cur["status"] != "queued" and a_done is None:
            b_started_before_a_done = True
        if a_cur["status"] in TERMINAL_STATUSES and b_cur["status"] in TERMINAL_STATUSES:
            break
        time.sleep(0.05)

    a_final = wait_job(api, job_a["id"], timeout=90)
    b_final = wait_job(api, job_b["id"], timeout=90)
    assert a_final["status"] == "done", f"A job: {a_final['status']} error={a_final.get('error')}"
    assert b_final["status"] == "done", f"B job: {b_final['status']} error={b_final.get('error')}"
    assert not b_started_before_a_done, "B, A terminal olmadan başladı (hesap başına 1 iş kuralı ihlali)"
    assert _ts(b_final["started_at"]) >= _ts(a_final["started_at"]), "B, A'dan önce başlamış"
    assert b_final["result"]["dry_run"] is True
    assert b_final["result"]["bytes"] == 1 * MIB
    assert b_final["result"]["parts"] == 2
    assert a_final["result"]["bytes"] == 48 * MIB
    assert a_final["result"]["parts"] == 96
    _no_message_with_token(api, token_a, max_before=max_before, run_token=run_token)
    assert not messages_containing(list_messages(api, chat="me", account="test", limit=100), token_b)


def test_cancel_queued_job(api, make_sparse_file, run_token):
    """Kuyrukta bekleyen job anında iptal edilir; başlamaz, mesaj oluşmaz; çalışan iş etkilenmez."""
    token_a = f"TGAPI QA {run_token}-qc-a"
    token_b = f"TGAPI QA {run_token}-qc-b"
    max_before, _ = snapshot_messages(api)
    path_a = make_sparse_file(f"qc_a_{run_token}.bin", 32 * MIB)
    path_b = make_sparse_file(f"qc_b_{run_token}.bin", 1 * MIB)

    job_a = assert_ok(post_upload(api, path_a, concurrency=8, caption=token_a), statuses=(202,))
    job_b = assert_ok(post_upload(api, path_b, concurrency=4, caption=token_b), statuses=(202,))
    b_now = assert_ok(api.get(f"/v1/jobs/{job_b['id']}"))
    assert b_now["status"] == "queued", f"B queued olmalıydı: {b_now['status']!r} (A: {job_a['id']})"

    cancel_resp = api.post(f"/v1/jobs/{job_b['id']}/cancel")
    cancel_data = assert_ok(cancel_resp, statuses=(200, 202))
    assert cancel_data["id"] == job_b["id"]
    assert cancel_data["status"] == "canceled", (
        f"kuyruktaki job cancel yanıtı anında canceled olmalı: {cancel_data['status']!r}"
    )
    b_final = wait_job(api, job_b["id"], timeout=30)
    assert b_final["status"] == "canceled"
    assert b_final["result"] is None
    assert b_final["started_at"] is None, f"iptal edilen kuyruk job'ı başlamış: {b_final['started_at']!r}"
    assert b_final["progress"]["bytes_done"] == 0, "iptal edilen kuyruk job'ı bayt yüklemiş"
    assert b_final["error"]["code"] == "CANCELED", f"error: {b_final['error']!r}"

    a_final = wait_job(api, job_a["id"], timeout=60)
    assert a_final["status"] == "done", f"A job: {a_final['status']} error={a_final.get('error')}"
    assert a_final["result"]["dry_run"] is True
    assert a_final["result"]["parts"] == 64
    _no_message_with_token(api, token_a, max_before=max_before, run_token=run_token)
    assert not messages_containing(list_messages(api, chat="me", account="test", limit=100), token_b)
