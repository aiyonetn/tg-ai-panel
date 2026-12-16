"""Canlı API: health, auth, request_id, hesaplar (CONTRACT §4.1, §4.2, §8.1-2)."""
from __future__ import annotations

import re
from datetime import datetime

import pytest

from qa_helpers import REQUEST_ID_RE, assert_error, assert_ok

pytestmark = [pytest.mark.integration]

AUTH_HEADERS = {"X-API-Key": "yanlis-anahtar-qa-0000"}
BEARER_BAD = {"Authorization": "Bearer yanlis-anahtar-qa-0000"}

PROTECTED_ENDPOINTS = [
    ("GET", "/v1/accounts", None),
    ("GET", "/v1/accounts/test", None),
    ("GET", "/v1/jobs", None),
    ("GET", "/v1/jobs/job_qa_yok", None),
    ("GET", "/v1/jobs/job_qa_yok/wait", None),
    ("POST", "/v1/jobs/job_qa_yok/cancel", None),
    ("POST", "/v1/jobs/job_qa_yok/retry", None),
    ("GET", "/v1/chats", None),
    ("GET", "/v1/chats/me", None),
    ("GET", "/v1/messages", {"chat": "me"}),
    ("POST", "/v1/uploads", {"file_path": "/tmp/qa_yok.bin", "target": "me"}),
    ("POST", "/v1/messages", {"target": "me", "text": "TGAPI QA auth probe"}),
]


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
def test_health_without_auth_200_and_envelope(http):
    resp = http.get("/v1/health")
    data = assert_ok(resp)
    assert data.get("status") == "ok", f"health.status: {data.get('status')!r}"
    assert data.get("version") == "0.1.0", f"health.version: {data.get('version')!r}"
    assert isinstance(data.get("time"), str) and data["time"], "health.time yok"
    parsed = datetime.fromisoformat(data["time"].replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"health.time timezone'suz: {data['time']!r}"
    assert isinstance(data.get("uptime_s"), (int, float)) and data["uptime_s"] >= 0, "uptime_s geçersiz"
    assert data.get("aes_backend") in ("cryptg", "libssl", "pyaes"), f"aes_backend: {data.get('aes_backend')!r}"
    assert isinstance(data.get("cryptg"), bool), "cryptg bool değil"
    assert data.get("default_account") == "test", f"default_account: {data.get('default_account')!r}"
    accounts = data.get("accounts")
    assert isinstance(accounts, list) and "test" in accounts, f"accounts: {accounts!r}"
    assert all(isinstance(a, str) for a in accounts), f"accounts id listesi değil: {accounts!r}"
    jobs = data.get("jobs")
    assert isinstance(jobs, dict), f"health.jobs dict değil: {jobs!r}"
    for key in ("queued", "running", "done", "failed", "canceled"):
        assert key in jobs, f"health.jobs.{key} yok: {jobs!r}"
        assert isinstance(jobs[key], int) and jobs[key] >= 0, f"health.jobs.{key} geçersiz: {jobs[key]!r}"


def test_health_cryptg_backend_active(http):
    """cryptg bu ortamda kurulu; aes_backend 'cryptg' ve cryptg=true olmalı."""
    data = assert_ok(http.get("/v1/health"))
    assert data.get("cryptg") is True, f"cryptg kurulu ama health.cryptg={data.get('cryptg')!r}"
    assert data.get("aes_backend") == "cryptg", f"aes_backend: {data.get('aes_backend')!r}"


def test_health_does_not_require_auth_but_protected_does(http):
    """Aynı anahtarsız istemci: health 200, korumalı uç 401."""
    assert http.get("/v1/health").status_code == 200
    assert http.get("/v1/accounts").status_code == 401


# ---------------------------------------------------------------------------
# request_id davranışı
# ---------------------------------------------------------------------------
def test_request_id_custom_header_echoed(http):
    rid = "qa-req-0001"
    resp = http.get("/v1/health", headers={"X-Request-ID": rid})
    data = assert_ok(resp)
    body = resp.json()
    assert body["request_id"] == rid, f"X-Request-ID yankılanmadı: {body['request_id']!r}"
    assert resp.headers.get("x-request-id") == rid
    assert isinstance(data, dict)


def test_request_id_unsafe_header_sanitized(http):
    unsafe = "qa bad!<script>alert(1)</script>"
    resp = http.get("/v1/health", headers={"X-Request-ID": unsafe})
    body = resp.json()
    assert body.get("ok") is True
    rid = body.get("request_id")
    assert isinstance(rid, str) and rid
    assert unsafe not in rid and "<" not in rid and " " not in rid, f"güvensiz request_id yankılandı: {rid!r}"
    assert re.fullmatch(r"req_[0-9a-f]{8}", rid) or REQUEST_ID_RE.fullmatch(rid), f"request_id biçimi: {rid!r}"
    assert resp.headers.get("x-request-id") == rid


# ---------------------------------------------------------------------------
# Auth: anahtarsız / yanlış anahtar / X-API-Key / Bearer
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("method,path,json_body", PROTECTED_ENDPOINTS)
def test_auth_missing_key_401(http, method, path, json_body):
    kwargs = {"json": json_body} if json_body is not None else {}
    resp = http.request(method, path, **kwargs)
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)


def test_auth_wrong_x_api_key_401(http):
    resp = http.get("/v1/accounts", headers=AUTH_HEADERS)
    body = assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)
    assert body["ok"] is False


def test_auth_wrong_bearer_401(http):
    resp = http.get("/v1/accounts", headers=BEARER_BAD)
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)


def test_auth_wrong_key_on_write_endpoints_401(http):
    resp = http.post("/v1/uploads", headers=AUTH_HEADERS, json={"file_path": "/tmp/qa_yok.bin", "target": "me"})
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)
    resp = http.post("/v1/messages", headers=AUTH_HEADERS, json={"target": "me", "text": "TGAPI QA"})
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)


def test_auth_x_api_key_ok(api):
    data = assert_ok(api.get("/v1/accounts"))
    assert isinstance(data.get("items"), list)


def test_auth_bearer_ok(bearer):
    data = assert_ok(bearer.get("/v1/accounts"))
    assert isinstance(data.get("items"), list)


def test_auth_bearer_works_on_write_validation(api_key, base_url, server_ready):
    """Bearer ile korumalı yazma ucu: auth geçer, gövde doğrulaması 422 döner (401 değil)."""
    import httpx

    with httpx.Client(
        base_url=base_url,
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        timeout=30.0,
    ) as client:
        resp = client.post("/v1/uploads", json={"file_path": "/tmp/qa_yok.bin", "dry_run": "evet"})
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR", "PATH_NOT_ALLOWED", "FILE_NOT_FOUND"))


# ---------------------------------------------------------------------------
# Hesaplar
# ---------------------------------------------------------------------------
def test_accounts_list(api):
    data = assert_ok(api.get("/v1/accounts"))
    items = data.get("items")
    assert isinstance(items, list) and items, f"accounts.items boş değil olmalı: {data!r}"
    ids = [item.get("id") for item in items]
    assert "test" in ids, f"test hesabı listede yok: {ids!r}"
    defaults = []
    for item in items:
        assert isinstance(item, dict), f"hesap öğesi dict değil: {item!r}"
        for key in ("id", "label", "default", "session"):
            assert key in item, f"hesap öğesinde {key} yok: {item!r}"
        assert isinstance(item["id"], str) and item["id"]
        assert isinstance(item["label"], str) and item["label"]
        assert isinstance(item["default"], bool), f"default bool değil: {item!r}"
        assert isinstance(item["session"], str) and item["session"], f"session yolu boş: {item!r}"
        if item["default"]:
            defaults.append(item["id"])
        # Sır/telefon dönmemeli
        assert not any("phone" in k.lower() for k in item), f"hesap listesinde telefon alanı: {item!r}"
    assert defaults == ["test"], f"varsayılan hesap tek ve 'test' olmalı: {defaults!r}"


def test_account_detail_test(api):
    data = assert_ok(api.get("/v1/accounts/test"))
    assert data.get("id") == "test", f"id: {data.get('id')!r}"
    assert isinstance(data.get("label"), str) and data["label"]
    assert isinstance(data.get("user_id"), int) and data["user_id"] > 0, "user_id int>0 değil"
    assert isinstance(data.get("first_name"), str), "first_name str değil"
    assert data.get("username") is None or isinstance(data["username"], str), "username str|null değil"
    assert isinstance(data.get("premium"), bool), "premium bool değil"
    assert isinstance(data.get("dc_id"), int) and data["dc_id"] > 0, "dc_id int>0 değil"
    assert isinstance(data.get("server"), str) and data["server"], "server str değil"
    max_parts = data.get("max_parts")
    assert max_parts in (4000, 8000), f"max_parts 4000|8000 olmalı: {max_parts!r}"
    max_file_bytes = data.get("max_file_bytes")
    assert max_file_bytes == max_parts * 512 * 1024, (
        f"max_file_bytes = max_parts*512*1024 olmalı: {max_file_bytes!r} vs {max_parts * 512 * 1024}"
    )
    # Telefon numarası dönmemeli
    assert not any("phone" in k.lower() for k in data), f"hesap detayında telefon alanı: {sorted(data)}"
    for key, value in data.items():
        assert not (isinstance(value, str) and value.startswith("+") and value[1:].isdigit()), (
            f"telefon benzeri değer döndü: {key}"
        )


def test_account_unknown_404(api):
    resp = api.get("/v1/accounts/qa-olmayan-hesap")
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)


def test_account_unknown_on_protected_subresources(api):
    """Bilinmeyen hesap: chats/messages 404 ACCOUNT_UNKNOWN; jobs DB filtresi olduğundan 200 boş olabilir."""
    for path, params in (
        ("/v1/chats", {"account": "qa-olmayan-hesap", "limit": 5}),
        ("/v1/messages", {"account": "qa-olmayan-hesap", "chat": "me", "limit": 5}),
    ):
        resp = api.get(path, params=params)
        assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)

    # /v1/jobs: DB filtreli uç; geçerli sözleşme davranışı ya 404 ACCOUNT_UNKNOWN ya da 200 boş listedir.
    resp = api.get("/v1/jobs", params={"account": "qa-olmayan-hesap"})
    assert resp.status_code in (200, 404), f"jobs bilinmeyen hesap: HTTP {resp.status_code}"
    if resp.status_code == 404:
        assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)
    else:
        data = assert_ok(resp)
        assert data.get("items") == [], f"bilinmeyen hesap için job dönmemeli: {data!r}"
