"""QA test paketi için saf yardımcılar (zarf, job bekleme, mesaj listesi).

Bu modül testler tarafından import edilir; conftest.py de buradan yararlanır.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any, Iterable

import pytest

ACTIVE_STATUSES = ("queued", "running", "uploading", "downloading", "sending")
TERMINAL_STATUSES = ("done", "failed", "canceled")
JOB_STATUSES = ("queued", "running", "uploading", "downloading", "sending", "done", "failed", "canceled")
JOB_KINDS = ("upload", "send_message", "download", "forward", "album")
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


# --------------------------------------------------------------------------
# Zarf doğrulayıcıları
# --------------------------------------------------------------------------
def assert_ok(resp, *, statuses: Iterable[int] = (200, 201, 202)) -> Any:
    """Başarı zarfını doğrular ve `data` alanını döndürür."""
    allowed = tuple(statuses)
    assert resp.status_code in allowed, (
        f"Beklenen HTTP {allowed}, gelen {resp.status_code}: {resp.text[:800]}"
    )
    try:
        body = resp.json()
    except Exception as exc:  # pragma: no cover - hata mesajı için
        pytest.fail(f"Yanıt JSON değil ({exc}): {resp.text[:800]}")
    assert isinstance(body, dict), f"Zarf dict değil: {body!r}"
    assert body.get("ok") is True, f"ok=true değil: {body}"
    assert "data" in body, f"Başarı zarfında 'data' yok: {body}"
    rid = body.get("request_id")
    assert isinstance(rid, str) and rid, f"request_id yok/geçersiz: {body}"
    header_rid = resp.headers.get("x-request-id")
    assert header_rid == rid, (
        f"X-Request-ID başlığı ({header_rid!r}) gövdedeki request_id ({rid!r}) ile uyuşmuyor"
    )
    return body["data"]


def assert_error(
    resp,
    *,
    status: int | tuple[int, ...] | None = None,
    codes: Iterable[str] | None = None,
    code: str | None = None,
    retryable: bool | None = None,
) -> dict:
    """Hata zarfını doğrular: ok=false, error.{code,message,retryable,details}, request_id."""
    body = resp.json()
    assert isinstance(body, dict), f"Hata zarfı dict değil: {body!r}"
    assert body.get("ok") is False, (
        f"ok=false değil (HTTP {resp.status_code}): {json.dumps(body, ensure_ascii=False)[:600]}"
    )
    assert "data" not in body or body.get("data") is None, f"Hata zarfında data dolu: {body}"
    err = body.get("error")
    assert isinstance(err, dict), f"error alanı dict değil: {body}"
    assert isinstance(err.get("code"), str) and err["code"], f"error.code yok: {err}"
    assert isinstance(err.get("message"), str) and err["message"], f"error.message yok: {err}"
    assert isinstance(err.get("retryable"), bool), f"error.retryable bool değil: {err}"
    if "details" in err and err["details"] is not None:
        assert isinstance(err["details"], dict), f"error.details dict değil: {err}"
    rid = body.get("request_id")
    assert isinstance(rid, str) and rid, f"Hata zarfında request_id yok: {body}"
    header_rid = resp.headers.get("x-request-id")
    assert header_rid == rid, (
        f"X-Request-ID başlığı ({header_rid!r}) gövdedeki request_id ({rid!r}) ile uyuşmuyor"
    )
    if status is not None:
        allowed = (status,) if isinstance(status, int) else tuple(status)
        assert resp.status_code in allowed, (
            f"Beklenen HTTP {allowed}, gelen {resp.status_code}: {json.dumps(body, ensure_ascii=False)[:600]}"
        )
    assert 400 <= resp.status_code <= 599, f"Hata zarfı için HTTP {resp.status_code} beklenmez"
    if code is not None:
        assert err["code"] == code, f"error.code {code!r} beklendi, gelen {err['code']!r}"
    if codes is not None:
        allowed_codes = tuple(codes)
        assert err["code"] in allowed_codes, (
            f"error.code {allowed_codes} içinde değil, gelen {err['code']!r} (message: {err['message']!r})"
        )
    if retryable is not None:
        assert err["retryable"] is retryable, f"error.retryable {retryable} beklendi: {err}"
    return body


def assert_job_shape(job: dict) -> None:
    """CONTRACT §4.3 job nesnesi alanlarını doğrular."""
    assert isinstance(job, dict), f"job dict değil: {job!r}"
    for key in (
        "id",
        "kind",
        "account",
        "status",
        "created_at",
        "started_at",
        "finished_at",
        "idempotency_key",
        "request",
        "progress",
        "result",
        "error",
    ):
        assert key in job, f"job alanı eksik: {key} (job: {json.dumps(job, ensure_ascii=False)[:600]})"
    assert isinstance(job["id"], str) and job["id"], f"job.id geçersiz: {job['id']!r}"
    assert job["kind"] in JOB_KINDS, f"job.kind geçersiz: {job['kind']!r}"
    assert job["status"] in JOB_STATUSES, f"job.status geçersiz: {job['status']!r}"
    assert isinstance(job["account"], str) and job["account"], "job.account boş"
    assert isinstance(job["request"], dict), "job.request dict değil"
    assert job["status"] != "done" or job["result"] is not None, "done job'da result yok"
    assert job["status"] not in ("failed", "canceled") or job["error"] is not None, (
        "failed/canceled job'da error yok"
    )


def assert_progress_shape(progress: dict) -> None:
    """CONTRACT §4.3 progress alanlarını doğrular."""
    assert isinstance(progress, dict), f"progress dict değil: {progress!r}"
    for key in (
        "bytes_done",
        "bytes_total",
        "percent",
        "speed_mb_s",
        "parts_done",
        "parts_total",
        "in_flight",
        "elapsed_s",
        "flood_waits",
        "retries",
    ):
        assert key in progress, f"progress alanı eksik: {key} ({progress!r})"
    for key in ("bytes_done", "bytes_total", "parts_done", "parts_total", "in_flight", "flood_waits", "retries"):
        assert isinstance(progress[key], int) and progress[key] >= 0, f"progress.{key} geçersiz: {progress[key]!r}"
    for key in ("percent", "speed_mb_s", "elapsed_s"):
        assert isinstance(progress[key], (int, float)), f"progress.{key} sayı değil: {progress[key]!r}"
    assert 0 <= progress["parts_done"] <= max(progress["parts_total"], progress["parts_done"])


# --------------------------------------------------------------------------
# Job / mesaj yardımcıları
# --------------------------------------------------------------------------
def job_status(raw: str) -> str:
    return raw


def get_job(api, job_id: str) -> dict:
    resp = api.get(f"/v1/jobs/{job_id}")
    return assert_ok(resp)


def wait_job(api, job_id: str, *, timeout: float = 120.0, poll: float = 0.2) -> dict:
    """`GET /v1/jobs/{id}/wait` ile job terminal olana kadar bekler."""
    deadline = time.time() + timeout
    last_job = None
    while time.time() < deadline:
        remaining = max(1, int(min(30.0, deadline - time.time())))
        resp = api.get(f"/v1/jobs/{job_id}/wait", params={"timeout_seconds": remaining})
        data = assert_ok(resp)
        assert isinstance(data, dict) and "job" in data and "timed_out" in data, f"wait verisi beklenmedik: {data}"
        assert isinstance(data["timed_out"], bool), f"timed_out bool değil: {data}"
        last_job = data["job"]
        assert_job_shape(last_job)
        if last_job["status"] in TERMINAL_STATUSES:
            return last_job
        time.sleep(poll)
    raise AssertionError(f"job {job_id} {timeout:.0f}s içinde terminal olmadı; son durum: {last_job}")


def wait_idle(api, *, timeout: float = 60.0) -> None:
    """Hesapta aktif iş kalmayana kadar bekler (en iyi çaba; hata testi bozmaz)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        active: list[dict] = []
        try:
            for status in ACTIVE_STATUSES:
                resp = api.get("/v1/jobs", params={"status": status, "limit": 100})
                if resp.status_code != 200:
                    return
                body = resp.json()
                if not isinstance(body, dict) or body.get("ok") is not True:
                    return
                items = (body.get("data") or {}).get("items") or []
                active.extend(j for j in items if isinstance(j, dict) and j.get("status") in ACTIVE_STATUSES)
        except Exception:
            return
        if not active:
            return
        time.sleep(0.3)


def list_messages(api, *, chat: str = "me", account: str = "test", limit: int = 100, offset_id: int | None = None) -> list[dict]:
    params: dict[str, Any] = {"chat": chat, "account": account, "limit": limit}
    if offset_id is not None:
        params["offset_id"] = offset_id
    resp = api.get("/v1/messages", params=params)
    data = assert_ok(resp)
    assert isinstance(data, dict), f"messages verisi dict değil: {data!r}"
    items = data.get("items")
    assert isinstance(items, list), f"messages.items list değil: {data!r}"
    for item in items:
        assert isinstance(item, dict), f"mesaj öğesi dict değil: {item!r}"
        for key in ("id", "date", "sender_id", "text", "reply_to", "media"):
            assert key in item, f"mesaj öğesinde {key} yok: {item!r}"
        # media şekli (nesne mi/null mu, document.mime mi mime_type mı) sözleşme testi
        # test_api_reads.test_messages_media_shape_and_document_fields içinde katı doğrulanır;
        # burada yardımcı fonksiyon diğer testleri gereksiz kırmasın diye yalnızca tip kontrolü yapılır.
        media = item["media"]
        assert media is None or isinstance(media, dict), f"media dict|null değil: {item!r}"
    return items


def max_message_id(items: Iterable[dict]) -> int:
    ids = [int(m["id"]) for m in items if isinstance(m.get("id"), int)]
    return max(ids) if ids else 0


def messages_containing(items: Iterable[dict], token: str) -> list[dict]:
    return [m for m in items if token in json.dumps(m, ensure_ascii=False)]


def unique_id() -> str:
    """Aynı token ile tekrar koşularda idempotency anahtarlarının çakışmaması için kısa benzersiz ek."""
    return uuid.uuid4().hex[:8]


def snapshot_messages(api, *, chat: str = "me", account: str = "test") -> tuple[int, list[dict]]:
    """(max_id, items) anlık görüntüsü."""
    items = list_messages(api, chat=chat, account=account, limit=100)
    return max_message_id(items), items


def new_messages_since(api, max_before: int, *, chat: str = "me", account: str = "test") -> list[dict]:
    items = list_messages(api, chat=chat, account=account, limit=100)
    return sorted((m for m in items if int(m["id"]) > max_before), key=lambda m: int(m["id"]))


def extract_error_text(body: dict) -> str:
    err = body.get("error") or {}
    return f"{err.get('code')}: {err.get('message')} details={json.dumps(err.get('details') or {}, ensure_ascii=False)}"
