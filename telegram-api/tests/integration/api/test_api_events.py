"""Feature QA — Webhook (§16.1–16.2) ve SSE (§16.3) testleri.

Kapsam:
- Webhook CRUD: `POST /v1/webhooks` (201, secret yalnız oluşturmada), `GET /v1/webhooks`
  (secret yok, `secret_set`), `GET /v1/webhooks/{id}`, `PATCH` (`enabled`, `events`,
  `account`, `secret` rotasyonu; yanıt maskeli), bilinmeyen id 404, auth'suz 401,
  doğrulama 422 (`url`, `events`, `secret`, boş PATCH), bilinmeyen hesap 404.
- Yerel alıcı (`127.0.0.1` rastgele port, stdlib `http.server`; bkz. `features_helpers.py`)
  üzerinden dry-run upload job'ı `job.done` teslimatı: başlıklar (`X-TGAI-Event`,
  `X-TGAI-Delivery`, `X-TGAI-Signature`), raw body + secret ile HMAC-SHA256, gövde
  `{event, delivery_id, created_at, job}`, `job` = `GET /v1/jobs/{id}` public job,
  `deliveries` kaydı (`delivered`, attempts, last_status_code), başarılı teslimde
  tekrar yok.
- `POST /v1/webhooks/{id}/test`: alıcı 500 → `delivered=false` (tek deneme, retry yok);
  alıcı 200 → `delivered=true`, `status_code=200`, `webhook.test` gövdesi (`job:null`),
  yeni (rotate edilmiş) secret ile imza.
- `PATCH enabled:false` sonrası dry-run job → teslimat yok; `events:["job.failed"]`
  aboneliğinde `done` job → teslimat yok; `account:"a"` webhook'u `test` job'ına
  tetiklenmez; alıcı ilk isteğe 500, ikinciye 200 → retry (~1 sn), aynı
  `delivery_id`/gövde/imza, `attempts>=2`, sonuç `delivered`, 200 sonrası ek deneme yok;
  `job.failed` olayı başarısız job ile doğrulanır.
- SSE: `GET /v1/jobs/{job_id}/events` → `event: job` + `event: end`
  (`{job_id,status}`), son job `status=done`; auth'suz 401 (JSON zarf); olmayan job
  404 (JSON zarf); `timeout_seconds=1` → `end` veya `timeout`; iptal edilen job'da
  `end` `canceled`; `timeout_seconds` 0/301/-1/abc → 422.

Kurallar: Gruplara mesaj GÖNDERİLMEZ; `me`'ye mesaj gönderilmez (tüm job'lar dry-run
veya başarısız hedefli); silme yok; `a` hesabıyla işlem yapılmaz (yalnız abonelik
filtresi için webhook kaydı denenir, 404 olursa skip); server başlatılmaz/durdurulmaz;
büyük dosya yok (dry-run 16–64 MiB sparse `/tmp`). Oluşturulan tüm webhook'lar
teardown'da `PATCH enabled:false` ile devre dışı bırakılır (DELETE ucu yoktur).
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any

import httpx
import pytest

from features_helpers import (
    ACCOUNT,
    WebhookReceiver,
    assert_iso_datetime,
    disable_webhook,
    iter_sse_events,
    json_body,
    list_deliveries,
    parse_sse_json,
    run_dry_run_upload,
    start_dry_run_upload,
    verify_webhook_signature,
    wait_delivery,
)
from qa_helpers import assert_error, assert_ok, wait_job

pytestmark = [pytest.mark.integration]

CREATED_WEBHOOKS: list[str] = []
VALID_URL = "http://127.0.0.1:9/hook"
ALL_EVENTS = {"job.done", "job.failed", "job.canceled"}
TERMINAL_STATUSES = ("done", "failed", "canceled")
JOB_STATUSES = ("queued", "running", "uploading", "downloading", "sending", "done", "failed", "canceled")


# ---------------------------------------------------------------------------
# Hazırlık fixture'ları: uçlar canlı değilse skip (endpoint yoksa skip kuralı)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def webhook_live(api):
    """Webhook uçları canlı mı? `GET /v1/webhooks` 404 ise (eski sunucu) skip."""
    resp = api.get("/v1/webhooks")
    if resp.status_code == 404:
        pytest.skip("Webhook uçları (/v1/webhooks) henüz canlı değil (404); Faz 2 bekleniyor")
    if resp.status_code != 200:
        pytest.fail(f"/v1/webhooks probe beklenmedik yanıt: HTTP {resp.status_code} {resp.text[:300]}")
    try:
        body = resp.json()
    except ValueError:
        pytest.fail(f"/v1/webhooks yanıtı JSON değil: {resp.text[:300]!r}")
    assert body.get("ok") is True and isinstance(body.get("data"), dict), f"/v1/webhooks zarfı: {resp.text[:300]}"
    assert isinstance(body["data"].get("items"), list), f"/v1/webhooks data.items: {body['data']!r}"
    return True


@pytest.fixture(scope="session")
def sse_live(api):
    """SSE ucu canlı mı? Mevcut bir job üzerinden `text/event-stream` yanıtı yoksa skip."""
    jobs = assert_ok(api.get("/v1/jobs", params={"limit": 1}))
    items = jobs.get("items") if isinstance(jobs, dict) else None
    if not items:
        # Hiç job yoksa openapi'den yol varlığına bak (canlı sunucu genelde job'ları tutar).
        try:
            spec = api.get("/openapi.json").json()
            if "/v1/jobs/{job_id}/events" in (spec.get("paths") or {}):
                return True
        except Exception:
            pass
        pytest.skip("SSE probe için job bulunamadı; uç canlılığı doğrulanamadı")
    jid = items[0]["id"]
    resp = api.get(
        f"/v1/jobs/{jid}/events",
        params={"timeout_seconds": 1},
        headers={"Accept": "text/event-stream"},
        timeout=30.0,
    )
    if resp.status_code == 404:
        pytest.skip("SSE ucu (/v1/jobs/{job_id}/events) henüz canlı değil (404); Faz 2 bekleniyor")
    assert resp.status_code == 200, f"SSE probe beklenmedik: HTTP {resp.status_code} {resp.text[:300]}"
    ctype = resp.headers.get("content-type", "")
    assert ctype.startswith("text/event-stream"), f"SSE content-type text/event-stream değil: {ctype!r}"
    assert "event: job" in resp.text, f"SSE probe ilk olayda 'event: job' yok: {resp.text[:300]!r}"
    return True


@pytest.fixture(scope="module")
def receiver():
    """Tek yerel webhook alıcısı (127.0.0.1 rastgele port); her webhook farklı path kullanır."""
    recv = WebhookReceiver()
    try:
        yield recv
    finally:
        recv.close()


@pytest.fixture
def create_hook(api, webhook_live, receiver):
    """Webhook oluşturur; test sonunda (başarısız olsa bile) `PATCH enabled:false` uygular."""
    created: list[str] = []

    def _create(
        *,
        path: str,
        secret: str,
        events: list[str] | None = None,
        account: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"url": receiver.url(path), "secret": secret}
        if events is not None:
            body["events"] = events
        if account is not None:
            body["account"] = account
        if enabled is not None:
            body["enabled"] = enabled
        resp = api.post("/v1/webhooks", json=body)
        data = assert_ok(resp, statuses=(201,))
        assert isinstance(data, dict) and isinstance(data.get("id"), str), f"webhook oluşturma verisi: {data!r}"
        created.append(data["id"])
        CREATED_WEBHOOKS.append(data["id"])
        return data

    yield _create
    for wh_id in created:
        disable_webhook(api, wh_id)


# ===========================================================================
# Webhook kaydı: auth / doğrulama / CRUD / 404
# ===========================================================================
@pytest.mark.parametrize(
    "method,path,json_body",
    [
        ("GET", "/v1/webhooks", None),
        ("POST", "/v1/webhooks", {"url": VALID_URL, "secret": "test-secret-1234"}),
        ("GET", "/v1/webhooks/wh_qa_yok_000000", None),
        ("PATCH", "/v1/webhooks/wh_qa_yok_000000", {"enabled": False}),
        ("POST", "/v1/webhooks/wh_qa_yok_000000/test", None),
        ("GET", "/v1/webhooks/wh_qa_yok_000000/deliveries", None),
    ],
)
def test_webhook_endpoints_require_auth_401(http, webhook_live, method, path, json_body):
    """Webhook uçlarının tamamı anahtarsız 401 `UNAUTHORIZED` döner (JSON zarf)."""
    kwargs: dict[str, Any] = {"json": json_body} if json_body is not None else {}
    resp = http.request(method, path, **kwargs)
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)


@pytest.mark.parametrize(
    "body,note",
    [
        ({"secret": "test-secret-1234"}, "url yok"),
        ({"url": "", "secret": "test-secret-1234"}, "url boş"),
        ({"url": "ftp://127.0.0.1:9/hook", "secret": "test-secret-1234"}, "ftp şeması"),
        ({"url": "127.0.0.1:9/hook", "secret": "test-secret-1234"}, "şemasız url"),
        ({"url": "http://", "secret": "test-secret-1234"}, "host yok"),
        ({"url": "http://127.0.0.1:9/" + "a" * 2050, "secret": "test-secret-1234"}, "url > 2048"),
        ({"url": VALID_URL, "events": ["bilinmeyen"], "secret": "test-secret-1234"}, "bilinmeyen event"),
        ({"url": VALID_URL, "events": ["job.done", "bilinmeyen"], "secret": "test-secret-1234"}, "karışık event"),
        ({"url": VALID_URL, "events": "job.done", "secret": "test-secret-1234"}, "events tip hatası"),
        ({"url": VALID_URL, "secret": "kisa"}, "secret < 8"),
        ({"url": VALID_URL, "secret": "1234567"}, "secret 7 karakter"),
        ({"url": VALID_URL, "secret": "test-secret-1234", "enabled": "evet"}, "enabled tip hatası"),
    ],
)
def test_webhook_create_validation_422(api, webhook_live, body, note):
    """Geçersiz webhook kaydı 422 `VALIDATION_ERROR` döner; webhook/job oluşmaz."""
    before = assert_ok(api.get("/v1/webhooks"))
    before_ids = {it.get("id") for it in before["items"]}
    resp = api.post("/v1/webhooks", json=body)
    assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)
    after = assert_ok(api.get("/v1/webhooks"))
    after_ids = {it.get("id") for it in after["items"]}
    assert after_ids == before_ids, f"geçersiz kayıt ({note}) webhook oluşturdu: {sorted(after_ids - before_ids)}"


def test_webhook_unknown_account_404(api, webhook_live):
    """Bilinmeyen `account` ile webhook kaydı 404 `ACCOUNT_UNKNOWN` döner."""
    resp = api.post(
        "/v1/webhooks",
        json={"url": VALID_URL, "secret": "test-secret-1234", "account": "qa-olmayan-hesap"},
    )
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)


def test_webhook_bearer_auth_allowed(bearer, webhook_live):
    """Bearer ile `GET /v1/webhooks` 200 döner (X-API-Key alternatifi)."""
    data = assert_ok(bearer.get("/v1/webhooks"))
    assert isinstance(data.get("items"), list) and isinstance(data.get("count"), int), f"liste verisi: {data!r}"


def test_webhook_unknown_id_404(api, webhook_live):
    """Olmayan webhook id: GET/PATCH/test/deliveries → 404 `NOT_FOUND`."""
    fake = "wh_qa_olmayan_000000"
    assert_error(api.get(f"/v1/webhooks/{fake}"), status=404, code="NOT_FOUND", retryable=False)
    assert_error(
        api.patch(f"/v1/webhooks/{fake}", json={"enabled": False}),
        status=404,
        code="NOT_FOUND",
        retryable=False,
    )
    assert_error(api.post(f"/v1/webhooks/{fake}/test"), status=404, code="NOT_FOUND", retryable=False)
    assert_error(api.get(f"/v1/webhooks/{fake}/deliveries"), status=404, code="NOT_FOUND", retryable=False)


def test_webhook_crud_secret_mask_and_patch(api, create_hook, receiver, run_token):
    """CRUD: 201 + secret yalnız oluşturmada; liste/detay/PATCH maskeli; PATCH alanları uygulanır."""
    secret = f"test-secret-{run_token}"
    new_secret = f"test-secret-rot-{run_token}"
    path = "/hook/crud"
    wh = create_hook(path=path, secret=secret)
    wh_id = wh["id"]
    assert wh_id.startswith("wh_"), f"webhook id biçimi: {wh_id!r}"
    assert wh["url"] == receiver.url(path), f"url: {wh.get('url')!r}"
    assert set(wh["events"]) == ALL_EVENTS, f"varsayılan events: {wh.get('events')!r}"
    assert wh["account"] is None, f"varsayılan account null olmalı: {wh.get('account')!r}"
    assert wh["enabled"] is True, f"varsayılan enabled: {wh.get('enabled')!r}"
    assert wh["secret"] == secret, "oluşturma yanıtında düz metin secret dönmeli"
    assert wh["secret_set"] is True
    assert_iso_datetime(wh["created_at"], field="created_at")
    assert_iso_datetime(wh["updated_at"], field="updated_at")

    # Liste: secret gizli, count == len(items), öğe şekli sözleşmeye uygun
    resp = api.get("/v1/webhooks")
    data = assert_ok(resp)
    assert set(data.keys()) >= {"items", "count"}, f"liste verisi: {sorted(data)}"
    items = data["items"]
    assert isinstance(items, list), f"items: {data!r}"
    assert data["count"] == len(items), f"count ({data['count']}) != len(items) ({len(items)})"
    assert secret not in resp.text, "liste yanıtı düz metin secret sızdırıyor"
    mine = [it for it in items if it.get("id") == wh_id]
    assert len(mine) == 1, f"oluşturulan webhook listede yok: {wh_id}"
    item = mine[0]
    assert "secret" not in item, f"liste öğesinde 'secret' anahtarı olmamalı: {item!r}"
    assert item["secret_set"] is True
    for key in ("id", "url", "events", "account", "enabled", "secret_set", "created_at", "updated_at"):
        assert key in item, f"liste öğesinde {key} yok: {item!r}"
    assert item["url"] == receiver.url(path) and item["enabled"] is True and set(item["events"]) == ALL_EVENTS
    assert item["account"] is None

    # Detay: secret yok
    resp = api.get(f"/v1/webhooks/{wh_id}")
    detail = assert_ok(resp)
    assert detail.get("id") == wh_id and "secret" not in detail and detail["secret_set"] is True
    assert secret not in resp.text, "detay yanıtı düz metin secret sızdırıyor"

    # PATCH enabled:false → maskeli yanıt; GET de false
    resp = api.patch(f"/v1/webhooks/{wh_id}", json={"enabled": False})
    patched = assert_ok(resp)
    assert patched.get("enabled") is False, f"PATCH enabled:false: {patched.get('enabled')!r}"
    assert "secret" not in patched and patched.get("secret_set") is True
    assert secret not in resp.text, "PATCH yanıtı düz metin secret sızdırıyor"
    assert assert_ok(api.get(f"/v1/webhooks/{wh_id}")).get("enabled") is False

    # PATCH enabled:true + events + account → uygulanır
    resp = api.patch(f"/v1/webhooks/{wh_id}", json={"enabled": True, "events": ["job.done"], "account": "test"})
    patched = assert_ok(resp)
    assert patched.get("enabled") is True
    assert patched.get("events") == ["job.done"], f"PATCH events: {patched.get('events')!r}"
    assert patched.get("account") == "test", f"PATCH account: {patched.get('account')!r}"
    assert patched.get("url") == receiver.url(path), "PATCH url'yi değiştirmemeli"

    # PATCH secret rotasyonu: yanıt maskeli; düz metin yeni sır dönmez
    resp = api.patch(f"/v1/webhooks/{wh_id}", json={"secret": new_secret})
    patched = assert_ok(resp)
    assert "secret" not in patched and patched.get("secret_set") is True
    assert new_secret not in resp.text, "PATCH secret yanıtı yeni sırrı düz metin sızdırıyor"
    resp = api.get(f"/v1/webhooks/{wh_id}")
    assert_ok(resp)
    assert new_secret not in resp.text and secret not in resp.text, "GET yanıtı sır sızdırıyor"


def test_webhook_patch_validation_422(api, create_hook, receiver, run_token):
    """PATCH: boş gövde / bilinmeyen event / kısa secret / geçersiz url → 422; kayıt değişmez."""
    secret = f"test-secret-{run_token}"
    path = "/hook/patchval"
    wh = create_hook(path=path, secret=secret)
    wh_id = wh["id"]
    cases: list[tuple[dict[str, Any], str]] = [
        ({}, "boş gövde (en az bir alan)"),
        ({"events": ["bilinmeyen"]}, "bilinmeyen event"),
        ({"events": ["job.done", "bilinmeyen"]}, "karışık event"),
        ({"secret": "kisa"}, "secret < 8"),
        ({"url": "ftp://127.0.0.1:9/hook"}, "geçersiz url"),
        ({"url": ""}, "boş url"),
        ({"account": "qa-olmayan-hesap"}, "bilinmeyen hesap"),
    ]
    for body, note in cases:
        resp = api.patch(f"/v1/webhooks/{wh_id}", json=body)
        if body == {"account": "qa-olmayan-hesap"}:
            assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)
        else:
            assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)
    after = assert_ok(api.get(f"/v1/webhooks/{wh_id}"))
    assert after.get("enabled") is True, f"geçersiz PATCH sonrası enabled: {after.get('enabled')!r}"
    assert after.get("url") == receiver.url(path), f"geçersiz PATCH sonrası url değişti: {after.get('url')!r}"
    assert set(after.get("events") or []) == ALL_EVENTS, f"geçersiz PATCH sonrası events: {after.get('events')!r}"
    assert after.get("account") is None, f"geçersiz PATCH sonrası account: {after.get('account')!r}"
    assert "secret" not in after and after.get("secret_set") is True


# ===========================================================================
# Webhook test olayı: `POST /v1/webhooks/{id}/test`
# ===========================================================================
def test_webhook_test_event_and_failed_attempt(api, create_hook, receiver, run_token):
    """`/test`: alıcı 500 → delivered=false (tek deneme, retry yok); 200 → delivered=true.

    Ayrıca secret PATCH rotasyonu sonrası imzanın yeni sırla üretildiği doğrulanır.
    """
    old_secret = f"test-secret-{run_token}"
    new_secret = f"test-secret-rot-{run_token}"
    path = "/hook/test"
    wh = create_hook(path=path, secret=old_secret)
    wh_id = wh["id"]

    # Secret rotasyonu: PATCH yanıtı düz metin sır döndürmez.
    resp = api.patch(f"/v1/webhooks/{wh_id}", json={"secret": new_secret})
    patched = assert_ok(resp)
    assert "secret" not in patched and patched.get("secret_set") is True
    assert new_secret not in resp.text, "PATCH secret yanıtı yeni sırrı sızdırıyor"

    # 1) Alıcı 500: /test tek deneme; delivered=false, status_code=500, retry yok.
    receiver.set_plan(path, [500])
    resp = api.post(f"/v1/webhooks/{wh_id}/test")
    result = assert_ok(resp)
    assert result.get("delivered") is False, f"alıcı 500'de delivered=false olmalı: {result!r}"
    assert result.get("status_code") == 500, f"status_code 500 olmalı: {result!r}"
    assert result.get("event") == "webhook.test", f"event: {result.get('event')!r}"
    assert isinstance(result.get("delivery_id"), str) and result["delivery_id"].startswith("dl_"), (
        f"delivery_id: {result.get('delivery_id')!r}"
    )
    assert isinstance(result.get("duration_ms"), int) and not isinstance(result.get("duration_ms"), bool), (
        f"duration_ms: {result.get('duration_ms')!r}"
    )
    assert result.get("duration_ms") >= 0
    assert result.get("error") is None or isinstance(result.get("error"), str), f"error: {result.get('error')!r}"
    got = receiver.requests(path)
    assert len(got) == 1, f"/test tek deneme olmalı (retry yok); alıcıya {len(got)} istek geldi"
    rec = got[0]
    headers = rec["headers"]
    body = json_body(rec)
    assert rec["method"] == "POST"
    assert headers.get("content-type", "").startswith("application/json"), f"content-type: {headers.get('content-type')!r}"
    assert headers.get("user-agent") == "TG-AI-Panel-Webhook/0.1", f"user-agent: {headers.get('user-agent')!r}"
    assert headers.get("x-tgai-event") == "webhook.test", f"X-TGAI-Event: {headers.get('x-tgai-event')!r}"
    assert headers.get("x-tgai-delivery") == result["delivery_id"], (
        f"X-TGAI-Delivery ({headers.get('x-tgai-delivery')!r}) != delivery_id ({result['delivery_id']!r})"
    )
    verify_webhook_signature(new_secret, rec["body"], headers.get("x-tgai-signature"))
    assert body.get("event") == "webhook.test", f"gövde event: {body.get('event')!r}"
    assert body.get("delivery_id") == result["delivery_id"], f"gövde delivery_id: {body.get('delivery_id')!r}"
    assert body.get("job") is None, f"webhook.test gövdesinde job null olmalı: {body.get('job')!r}"
    assert_iso_datetime(body.get("created_at"), field="body.created_at")

    # 2) Alıcı 200: delivered=true, status_code=200, error=null; yine tek istek.
    resp = api.post(f"/v1/webhooks/{wh_id}/test")
    result = assert_ok(resp)
    assert result.get("delivered") is True, f"alıcı 200'de delivered=true olmalı: {result!r}"
    assert result.get("status_code") == 200, f"status_code 200 olmalı: {result!r}"
    assert result.get("error") is None, f"başarılı /test'te error null olmalı: {result!r}"
    assert result.get("event") == "webhook.test"
    assert isinstance(result.get("duration_ms"), int) and result["duration_ms"] >= 0
    assert isinstance(result.get("delivery_id"), str) and result["delivery_id"].startswith("dl_")
    got = receiver.requests(path)
    assert len(got) == 2, f"ikinci /test tek istek olmalı; toplam {len(got)} istek"
    rec = got[1]
    headers = rec["headers"]
    body = json_body(rec)
    verify_webhook_signature(new_secret, rec["body"], headers.get("x-tgai-signature"))
    assert headers.get("x-tgai-event") == "webhook.test" and body.get("event") == "webhook.test"
    assert body.get("job") is None
    assert headers.get("x-tgai-delivery") == result["delivery_id"] == body.get("delivery_id")
    # Başarılı /test sonrası kısa bekleme: ek deneme/istek yok.
    time.sleep(0.8)
    assert receiver.count(path) == 2, f"başarılı /test sonrası ek istek geldi: {receiver.count(path)}"


# ===========================================================================
# job.done teslimatı: dry-run upload → yerel alıcı, HMAC, deliveries
# ===========================================================================
def test_webhook_job_done_delivery_hmac_and_deliveries(api, create_hook, receiver, run_token, make_sparse_file):
    """Dry-run upload `done` → `job.done` teslimatı: başlık/imza/gövde/deliveries; tek istek."""
    secret = f"test-secret-{run_token}"
    path = "/hook/done"
    wh = create_hook(path=path, secret=secret, events=["job.done"])
    wh_id = wh["id"]

    job, _ = run_dry_run_upload(api, make_sparse_file, f"wh_done_{run_token}.bin", 16)
    job_id = job["id"]
    got = receiver.wait_for(path, 1, timeout=8.0)
    assert got, (
        f"job.done teslimatı 8 sn içinde alıcıya gelmedi (job={job_id}); "
        f"deliveries={json.dumps(list_deliveries(api, wh_id), ensure_ascii=False)[:600]}"
    )
    rec = got[0]
    headers = rec["headers"]
    raw = rec["body"]
    body = json_body(rec)
    assert rec["method"] == "POST", f"webhook metodu: {rec['method']!r}"
    assert headers.get("content-type", "").startswith("application/json"), f"content-type: {headers.get('content-type')!r}"
    assert headers.get("user-agent") == "TG-AI-Panel-Webhook/0.1", f"user-agent: {headers.get('user-agent')!r}"
    assert headers.get("x-tgai-event") == "job.done", f"X-TGAI-Event: {headers.get('x-tgai-event')!r}"
    delivery_id = headers.get("x-tgai-delivery")
    assert isinstance(delivery_id, str) and delivery_id.startswith("dl_"), f"X-TGAI-Delivery: {delivery_id!r}"
    verify_webhook_signature(secret, raw, headers.get("x-tgai-signature"))

    # Gövde: {event, delivery_id, created_at, job}; job = GET /v1/jobs/{id} public job
    assert set(body.keys()) >= {"event", "delivery_id", "created_at", "job"}, f"gövde anahtarları: {sorted(body)}"
    assert body["event"] == "job.done", f"gövde event: {body['event']!r}"
    assert body["delivery_id"] == delivery_id, f"gövde delivery_id: {body['delivery_id']!r}"
    assert_iso_datetime(body["created_at"], field="body.created_at")
    webhook_job = body["job"]
    assert isinstance(webhook_job, dict), f"gövde job dict değil: {webhook_job!r}"
    live_job = assert_ok(api.get(f"/v1/jobs/{job_id}"))
    for key in ("id", "kind", "account", "status", "request", "result", "error"):
        assert key in webhook_job, f"webhook job.{key} yok: {sorted(webhook_job)}"
        assert webhook_job[key] == live_job[key], (
            f"webhook job.{key} GET /v1/jobs ile aynı değil: {webhook_job[key]!r} != {live_job[key]!r}"
        )
    assert webhook_job["id"] == job_id, f"webhook job.id: {webhook_job['id']!r}"
    assert webhook_job["kind"] == "upload" and webhook_job["account"] == ACCOUNT and webhook_job["status"] == "done"
    assert isinstance(webhook_job.get("progress"), dict), "webhook job.progress yok"
    assert webhook_job["result"].get("dry_run") is True, f"webhook job.result dry_run=true değil: {webhook_job['result']!r}"

    # deliveries: delivered kaydı; attempts, last_status_code=200, job_id, event
    record = wait_delivery(api, wh_id, delivery_id=delivery_id, timeout=8.0)
    assert record["id"] == delivery_id, f"delivery.id: {record['id']!r}"
    assert record["event"] == "job.done", f"delivery.event: {record['event']!r}"
    assert record["job_id"] == job_id, f"delivery.job_id: {record['job_id']!r} != {job_id!r}"
    assert record["status"] == "delivered", f"delivery.status: {record['status']!r}"
    assert isinstance(record["attempts"], int) and record["attempts"] >= 1, f"attempts: {record['attempts']!r}"
    assert record["last_status_code"] == 200, f"last_status_code: {record['last_status_code']!r}"
    assert record.get("last_error") is None, f"last_error: {record.get('last_error')!r}"
    assert_iso_datetime(record["created_at"], field="delivery.created_at")
    assert_iso_datetime(record["delivered_at"], field="delivery.delivered_at")

    # Başarılı teslim tek istek; kısa bekleme sonrası yeni istek/deneme yok.
    time.sleep(1.2)
    assert receiver.count(path) == 1, f"başarılı teslimde tek istek beklenir; {receiver.count(path)} istek geldi"
    deliveries = list_deliveries(api, wh_id)
    assert deliveries["count"] == len(deliveries["items"]) >= 1, f"deliveries sayımı: {deliveries!r}"
    assert [d["id"] for d in deliveries["items"]].count(delivery_id) == 1, "aynı delivery kaydı birden çok kez listelendi"


def test_webhook_disabled_no_delivery(api, create_hook, receiver, run_token, make_sparse_file):
    """`PATCH enabled:false` sonrası dry-run job → alıcıya teslimat ve delivery kaydı yok."""
    secret = f"test-secret-{run_token}"
    path = "/hook/disabled"
    wh = create_hook(path=path, secret=secret, events=["job.done"])
    wh_id = wh["id"]
    patched = assert_ok(api.patch(f"/v1/webhooks/{wh_id}", json={"enabled": False}))
    assert patched.get("enabled") is False, f"PATCH enabled:false: {patched.get('enabled')!r}"

    job, _ = run_dry_run_upload(api, make_sparse_file, f"wh_disabled_{run_token}.bin", 16)
    time.sleep(3.0)  # teslimat hemen (job terminal anında) yapılır; 3 sn güvenlik payı
    assert receiver.count(path) == 0, (
        f"devre dışı webhook'a teslimat geldi: {[(r['headers'].get('x-tgai-event'), r['headers'].get('x-tgai-delivery')) for r in receiver.requests(path)]!r}"
    )
    deliveries = list_deliveries(api, wh_id)
    leaked = [d for d in deliveries["items"] if d.get("job_id") == job["id"]]
    assert not leaked, f"devre dışı webhook için delivery kaydı oluşmuş: {leaked!r}"
    assert deliveries["count"] == 0, f"devre dışı webhook'ta deliveries boş olmalı: {deliveries!r}"


def test_webhook_event_filter_failed_only_no_done_delivery(api, create_hook, receiver, run_token, make_sparse_file):
    """`events:["job.failed"]` aboneliğinde `done` job → teslimat yok (event filtresi)."""
    secret = f"test-secret-{run_token}"
    path = "/hook/failed-only"
    wh = create_hook(path=path, secret=secret, events=["job.failed"])
    wh_id = wh["id"]
    job, _ = run_dry_run_upload(api, make_sparse_file, f"wh_failedonly_{run_token}.bin", 16)
    time.sleep(3.0)
    assert receiver.count(path) == 0, (
        f"job.failed aboneliğine done job teslimatı geldi: {[(r['headers'].get('x-tgai-event'), r['headers'].get('x-tgai-delivery')) for r in receiver.requests(path)]!r}"
    )
    deliveries = list_deliveries(api, wh_id)
    leaked = [d for d in deliveries["items"] if d.get("job_id") == job["id"] or d.get("event") == "job.done"]
    assert not leaked, f"job.failed aboneliğinde job.done delivery kaydı: {leaked!r}"
    assert deliveries["count"] == 0, f"job.failed aboneliğinde deliveries boş olmalı: {deliveries!r}"


def test_webhook_job_failed_event_delivery(api, create_hook, receiver, run_token):
    """Başarısız job → `job.failed` teslimatı (events:["job.failed"]); mesaj gönderilmez.

    Tetikleyici: `POST /v1/messages` `reply_to_message_id=999999999` → job `failed`
    `MESSAGE_NOT_FOUND` (gönderim öncesi `ensure_message_exists`; mesaj gitmez).
    İstek job oluşturmadan 400/404 reddedilirse (backend'e göre) test skip edilir.
    """
    secret = f"test-secret-{run_token}"
    path = "/hook/failed"
    wh = create_hook(path=path, secret=secret, events=["job.failed"])
    wh_id = wh["id"]
    token = f"TGAPI FEAT {run_token} failed-event"
    resp = api.post(
        "/v1/messages",
        json={"account": ACCOUNT, "target": "me", "text": token, "reply_to_message_id": 999999999},
    )
    if resp.status_code in (400, 404):
        assert_error(
            resp,
            status=(400, 404),
            codes=("MESSAGE_NOT_FOUND", "NOT_FOUND", "TARGET_INVALID"),
            retryable=False,
        )
        pytest.skip("Geçersiz reply_to_message_id isteği job oluşturmadan reddedildi; job.failed olayı bu yolla tetiklenemedi")
    job = assert_ok(resp, statuses=(202,))
    final = wait_job(api, job["id"], timeout=60)
    assert final["status"] == "failed", f"geçersiz reply job'ı failed olmalı: {final['status']} error={final.get('error')!r}"
    err = final.get("error")
    assert isinstance(err, dict), f"failed job error dict değil: {err!r}"
    assert err.get("code") in ("MESSAGE_NOT_FOUND", "NOT_FOUND", "TARGET_INVALID"), f"failed job error.code: {err.get('code')!r}"
    assert err.get("retryable") is False, f"MESSAGE_NOT_FOUND retryable=false olmalı: {err!r}"
    assert final.get("result") is None, f"failed job'da result null olmalı: {final.get('result')!r}"
    # Başarısız job mesaj göndermemeli: metin `me` listesinde görünmemeli.
    recent = assert_ok(api.get("/v1/messages", params={"chat": "me", "account": ACCOUNT, "limit": 20}))
    recent_items = recent.get("items") if isinstance(recent, dict) else None
    assert isinstance(recent_items, list), f"messages verisi: {recent!r}"
    sent_hits = [m for m in recent_items if token in (m.get("text") or "")]
    assert not sent_hits, f"failed reply job'a rağmen mesaj gönderilmiş: {[(m.get('id'), m.get('text')) for m in sent_hits]!r}"

    got = receiver.wait_for(path, 1, timeout=8.0)
    assert got, (
        f"job.failed teslimatı 8 sn içinde gelmedi (job={job['id']}); "
        f"deliveries={json.dumps(list_deliveries(api, wh_id), ensure_ascii=False)[:600]}"
    )
    rec = got[0]
    headers = rec["headers"]
    body = json_body(rec)
    assert headers.get("x-tgai-event") == "job.failed", f"X-TGAI-Event: {headers.get('x-tgai-event')!r}"
    delivery_id = headers.get("x-tgai-delivery")
    assert isinstance(delivery_id, str) and delivery_id.startswith("dl_"), f"X-TGAI-Delivery: {delivery_id!r}"
    verify_webhook_signature(secret, rec["body"], headers.get("x-tgai-signature"))
    assert body.get("event") == "job.failed", f"gövde event: {body.get('event')!r}"
    assert body.get("delivery_id") == delivery_id
    wjob = body.get("job")
    assert isinstance(wjob, dict) and wjob.get("id") == job["id"], f"webhook job: {wjob!r}"
    assert wjob.get("status") == "failed", f"webhook job.status: {wjob.get('status')!r}"
    assert wjob.get("error", {}).get("code") == final["error"]["code"], "webhook job.error kodu GET ile aynı değil"
    record = wait_delivery(api, wh_id, delivery_id=delivery_id, timeout=8.0)
    assert record["event"] == "job.failed" and record["job_id"] == job["id"] and record["status"] == "delivered"
    assert record["last_status_code"] == 200


def test_webhook_retry_500_then_200(api, create_hook, receiver, run_token, make_sparse_file):
    """Alıcı ilk isteğe 500, ikinciye 200 → en az 2 deneme (retry ~1 sn), sonuç delivered."""
    secret = f"test-secret-{run_token}"
    path = "/hook/retry"
    wh = create_hook(path=path, secret=secret, events=["job.done"])
    wh_id = wh["id"]
    receiver.set_plan(path, [500, 200])

    job, _ = run_dry_run_upload(api, make_sparse_file, f"wh_retry_{run_token}.bin", 16)
    got = receiver.wait_for(path, 2, timeout=10.0)
    assert len(got) >= 2, (
        f"500→200 retry: 10 sn içinde 2 deneme gelmedi ({len(got)}); "
        f"deliveries={json.dumps(list_deliveries(api, wh_id), ensure_ascii=False)[:700]}"
    )
    first, second = got[0], got[1]
    h1, h2 = first["headers"], second["headers"]
    assert h1.get("x-tgai-event") == "job.done" and h2.get("x-tgai-event") == "job.done", (
        f"retry X-TGAI-Event: {h1.get('x-tgai-event')!r} / {h2.get('x-tgai-event')!r}"
    )
    d1, d2 = h1.get("x-tgai-delivery"), h2.get("x-tgai-delivery")
    assert isinstance(d1, str) and d1.startswith("dl_"), f"X-TGAI-Delivery: {d1!r}"
    assert d1 == d2, f"retry aynı delivery_id ile gelmeli: {d1!r} / {d2!r}"
    assert first["body"] == second["body"], "retry gövdesi aynı olmalı (raw body birebir)"
    verify_webhook_signature(secret, first["body"], h1.get("x-tgai-signature"))
    verify_webhook_signature(secret, second["body"], h2.get("x-tgai-signature"))
    body = json_body(second)
    assert body.get("event") == "job.done" and body.get("delivery_id") == d1
    assert isinstance(body.get("job"), dict) and body["job"].get("id") == job["id"]
    assert body["job"].get("status") == "done"
    # retry aralığı ~1 sn: ikinci deneme ilkine göre makul aralıkla gelir (çok hızlı değil).
    gap = second["received_at"] - first["received_at"]
    assert gap >= 0.4, f"retry aralığı beklenenden kısa ({gap:.2f} sn); ilk deneme 500 sonrası ~1 sn beklenir"

    record = wait_delivery(api, wh_id, delivery_id=d1, timeout=8.0)
    assert record["event"] == "job.done" and record["job_id"] == job["id"]
    assert record["status"] == "delivered", f"retry sonrası delivery.status: {record['status']!r}"
    assert isinstance(record["attempts"], int) and record["attempts"] >= 2, (
        f"retry sonrası attempts >= 2 olmalı: {record['attempts']!r}"
    )
    assert record["last_status_code"] == 200, f"last_status_code: {record['last_status_code']!r}"
    assert record.get("last_error") is None, f"başarılı retry sonrası last_error null olmalı: {record.get('last_error')!r}"
    assert_iso_datetime(record["delivered_at"], field="delivery.delivered_at")
    # 200 sonrası ek deneme olmamalı.
    time.sleep(1.8)
    assert receiver.count(path) == 2, f"200 sonrası ek deneme olmamalı; {receiver.count(path)} istek geldi"


def test_webhook_account_filter_mismatch(api, receiver, run_token, make_sparse_file):
    """`account:"a"` webhook'u `test` job'ına tetiklenmez (job.account eşleşmesi).

    `a` hesabıyla hiçbir API işlemi yapılmaz; yalnız abonelik kaydı denenir. Kayıt
    `ACCOUNT_UNKNOWN` (404) ile reddedilirse (hesap yok) test skip edilir.
    """
    secret = f"test-secret-{run_token}"
    path = "/hook/account-a"
    resp = api.post(
        "/v1/webhooks",
        json={"url": receiver.url(path), "secret": secret, "events": ["job.done"], "account": "a"},
    )
    if resp.status_code == 404:
        assert_error(resp, status=404, code="ACCOUNT_UNKNOWN", retryable=False)
        pytest.skip("account 'a' kayıtlı değil (ACCOUNT_UNKNOWN); account filtresi 'a' ile test edilemedi")
    wh = assert_ok(resp, statuses=(201,))
    wh_id = wh["id"]
    CREATED_WEBHOOKS.append(wh_id)
    try:
        assert wh.get("account") == "a", f"webhook account: {wh.get('account')!r}"
        job, _ = run_dry_run_upload(api, make_sparse_file, f"wh_accounta_{run_token}.bin", 16)
        time.sleep(3.0)
        assert receiver.count(path) == 0, (
            f"account='a' webhook'u 'test' job'ına tetiklendi: "
            f"{[(r['headers'].get('x-tgai-event'), r['headers'].get('x-tgai-delivery')) for r in receiver.requests(path)]!r}"
        )
        deliveries = list_deliveries(api, wh_id)
        leaked = [d for d in deliveries["items"] if d.get("job_id") == job["id"]]
        assert not leaked, f"account='a' webhook için delivery kaydı oluşmuş: {leaked!r}"
        assert deliveries["count"] == 0, f"account='a' webhook deliveries boş olmalı: {deliveries!r}"
    finally:
        disabled = disable_webhook(api, wh_id)
        assert disabled is not None and disabled.get("enabled") is False, (
            f"account='a' webhook disable edilemedi: {disabled!r}"
        )


# ===========================================================================
# SSE — `GET /v1/jobs/{job_id}/events` (§16.3)
# ===========================================================================
def test_sse_auth_required_401(http, sse_live):
    """SSE anahtarsız → 401 `UNAUTHORIZED` (JSON zarf; stream başlamaz)."""
    resp = http.get(
        "/v1/jobs/job_qa_yok_000000/events",
        headers={"Accept": "text/event-stream"},
        timeout=10.0,
    )
    assert_error(resp, status=401, code="UNAUTHORIZED", retryable=False)
    assert resp.headers.get("content-type", "").startswith("application/json"), (
        f"401 content-type JSON olmalı: {resp.headers.get('content-type')!r}"
    )


def test_sse_unknown_job_404_json(api, sse_live):
    """Olmayan job için SSE → stream başlamadan 404 `NOT_FOUND` JSON zarfı."""
    resp = api.get(
        "/v1/jobs/job_qa_olmayan_000000/events",
        headers={"Accept": "text/event-stream"},
        timeout=10.0,
    )
    assert_error(resp, status=404, code="NOT_FOUND", retryable=False)
    assert resp.headers.get("content-type", "").startswith("application/json"), (
        f"404 content-type JSON olmalı: {resp.headers.get('content-type')!r}"
    )


def test_sse_timeout_seconds_validation_422(api, sse_live):
    """`timeout_seconds` 1..300 dışı / tip hatası → 422 `VALIDATION_ERROR`."""
    jobs = assert_ok(api.get("/v1/jobs", params={"limit": 1}))
    items = jobs.get("items") if isinstance(jobs, dict) else None
    jid = items[0]["id"] if items else "job_qa_yok_000000"
    for bad in (0, 301, -1, "abc"):
        resp = api.get(
            f"/v1/jobs/{jid}/events",
            params={"timeout_seconds": bad},
            headers={"Accept": "text/event-stream"},
            timeout=10.0,
        )
        assert_error(resp, status=422, code="VALIDATION_ERROR", retryable=False)


def test_sse_stream_job_events_and_end(api, sse_live, run_token, make_sparse_file):
    """Dry-run upload akışı: `event: job` olayları + son `event: end` (`done`); stream kapanır."""
    job, _ = start_dry_run_upload(api, make_sparse_file, f"sse_stream_{run_token}.bin", 48)
    job_id = job["id"]
    events: list[dict[str, str]] = []
    with api.stream(
        "GET",
        f"/v1/jobs/{job_id}/events",
        params={"timeout_seconds": 60},
        headers={"Accept": "text/event-stream"},
        timeout=90.0,
    ) as resp:
        assert resp.status_code == 200, f"SSE HTTP {resp.status_code}: {resp.read()[:300]!r}"
        ctype = resp.headers.get("content-type", "")
        assert ctype.startswith("text/event-stream"), f"SSE content-type: {ctype!r}"
        for ev in iter_sse_events(resp.iter_lines()):
            events.append(ev)
            if ev["event"] in ("end", "timeout"):
                break
    assert events, "SSE hiç olay döndürmedi"
    kinds = [e["event"] for e in events]
    assert kinds[0] == "job", f"ilk SSE olayı 'job' olmalı: {kinds}"
    assert "end" in kinds, f"SSE 'end' olayı gelmedi; olaylar: {kinds}"
    assert "timeout" not in kinds, f"timeout_seconds=60 yeterliydi ama 'timeout' geldi: {kinds}"
    job_events = [parse_sse_json(e) for e in events if e["event"] == "job"]
    assert job_events, f"SSE 'job' olayı yok: {kinds}"
    for je in job_events:
        assert je.get("id") == job_id, f"SSE job.id: {je.get('id')!r} != {job_id!r}"
        assert je.get("kind") == "upload", f"SSE job.kind: {je.get('kind')!r}"
        assert isinstance(je.get("progress"), dict), f"SSE job.progress yok: {sorted(je)}"
        assert je.get("status") in JOB_STATUSES, f"SSE job.status: {je.get('status')!r}"
    assert job_events[-1]["status"] == "done", (
        f"son SSE job status 'done' değil: {job_events[-1]['status']!r}; olaylar: {kinds}"
    )
    end_events = [parse_sse_json(e) for e in events if e["event"] == "end"]
    assert len(end_events) == 1, f"tek 'end' olayı beklendi: {len(end_events)}"
    end = end_events[0]
    assert end.get("job_id") == job_id, f"end.job_id: {end!r}"
    assert end.get("status") == "done", f"end.status: {end!r}"
    assert end_events[0].get("job_id") == job_id and end_events[0].get("status") == "done"
    final = wait_job(api, job_id, timeout=30)
    assert final["status"] == "done", f"job terminal durumu: {final['status']!r}"


def test_sse_timeout_seconds_1_end_or_timeout(api, sse_live, run_token, make_sparse_file):
    """`timeout_seconds=1`: 64 MiB dry-run'da `timeout` (ya da çok hızlıysa `end`) olayı; job yine `done` olur.

    QA probe: 16 MiB dry-run 0.30 sn'de bitince `end`; 64 MiB dry-run'da 1 sn'de
    `event: timeout` + `data: {"job_id":..., "status":"uploading"}` gözlendi, job
    sonra `done` oldu. Test iki sonucu da kabul eder (deterministik değil).
    """
    job, _ = start_dry_run_upload(api, make_sparse_file, f"sse_timeout_{run_token}.bin", 64)
    job_id = job["id"]
    events: list[dict[str, str]] = []
    with api.stream(
        "GET",
        f"/v1/jobs/{job_id}/events",
        params={"timeout_seconds": 1},
        headers={"Accept": "text/event-stream"},
        timeout=30.0,
    ) as resp:
        assert resp.status_code == 200, f"SSE HTTP {resp.status_code}: {resp.read()[:300]!r}"
        ctype = resp.headers.get("content-type", "")
        assert ctype.startswith("text/event-stream"), f"SSE content-type: {ctype!r}"
        for ev in iter_sse_events(resp.iter_lines()):
            events.append(ev)
            if ev["event"] in ("end", "timeout"):
                break
    assert events, "SSE hiç olay döndürmedi"
    kinds = [e["event"] for e in events]
    assert kinds[0] == "job", f"ilk SSE olayı 'job' olmalı: {kinds}"
    assert kinds[-1] in ("end", "timeout"), f"son SSE olayı 'end' veya 'timeout' olmalı: {kinds}"
    assert kinds.count("end") + kinds.count("timeout") == 1, f"tek terminal olay beklendi: {kinds}"
    last = parse_sse_json(events[-1])
    assert last.get("job_id") == job_id, f"son olay job_id: {last!r}"
    assert last.get("status") in JOB_STATUSES, f"son olay status: {last!r}"
    if kinds[-1] == "end":
        assert last.get("status") == "done", f"end.status: {last!r}"
    else:
        # timeout: akış job terminal olmadan süre doldu; job yine de tamamlanmalı.
        assert last.get("status") not in TERMINAL_STATUSES or last.get("status") == "done", (
            f"timeout olayında beklenmedik status: {last!r}"
        )
    final = wait_job(api, job_id, timeout=120)
    assert final["status"] == "done", f"timeout/end sonrası job done olmalı: {final['status']!r} error={final.get('error')!r}"


def test_sse_canceled_job_end_canceled(api, sse_live, run_token, make_sparse_file, base_url, api_key):
    """İptal edilen dry-run job: SSE `event: end` `status=canceled`; job `canceled`/`CANCELED`."""
    job, _ = start_dry_run_upload(api, make_sparse_file, f"sse_cancel_{run_token}.bin", 64)
    job_id = job["id"]
    cancel_result: dict[str, Any] = {}

    def _cancel() -> None:
        time.sleep(0.45)
        try:
            with httpx.Client(
                base_url=base_url,
                headers={"X-API-Key": api_key, "Accept": "application/json"},
                timeout=30.0,
            ) as client:
                r = client.post(f"/v1/jobs/{job_id}/cancel")
                cancel_result["status"] = r.status_code
                try:
                    cancel_result["body"] = r.json()
                except Exception:
                    cancel_result["body"] = r.text[:300]
        except Exception as exc:  # pragma: no cover - teşhis
            cancel_result["error"] = f"{type(exc).__name__}: {exc}"

    canceller = threading.Thread(target=_cancel, daemon=True, name="tgapi-sse-cancel")
    canceller.start()
    events: list[dict[str, str]] = []
    try:
        with api.stream(
            "GET",
            f"/v1/jobs/{job_id}/events",
            params={"timeout_seconds": 60},
            headers={"Accept": "text/event-stream"},
            timeout=90.0,
        ) as resp:
            assert resp.status_code == 200, f"SSE HTTP {resp.status_code}: {resp.read()[:300]!r}"
            ctype = resp.headers.get("content-type", "")
            assert ctype.startswith("text/event-stream"), f"SSE content-type: {ctype!r}"
            for ev in iter_sse_events(resp.iter_lines()):
                events.append(ev)
                if ev["event"] in ("end", "timeout"):
                    break
    finally:
        canceller.join(timeout=20)
    assert "error" not in cancel_result, f"cancel isteği hata verdi: {cancel_result.get('error')!r}"
    assert cancel_result.get("status") == 200, (
        f"cancel HTTP {cancel_result.get('status')!r}: {cancel_result.get('body')!r}"
    )
    cancel_body = cancel_result.get("body") or {}
    assert cancel_body.get("ok") is True, f"cancel zarfı: {cancel_body!r}"
    assert events, "SSE hiç olay döndürmedi"
    kinds = [e["event"] for e in events]
    assert kinds[0] == "job", f"ilk SSE olayı 'job' olmalı: {kinds}"
    assert "timeout" not in kinds, f"iptal edilen job'da 'timeout' olmamalı: {kinds}"
    assert kinds[-1] == "end", f"iptal edilen job'da son olay 'end' olmalı: {kinds}"
    job_events = [parse_sse_json(e) for e in events if e["event"] == "job"]
    assert job_events and job_events[-1]["status"] == "canceled", (
        f"son SSE job status 'canceled' değil: {job_events[-1]['status'] if job_events else None!r}; olaylar: {kinds}"
    )
    end = parse_sse_json(events[-1])
    assert end.get("job_id") == job_id, f"end.job_id: {end!r}"
    assert end.get("status") == "canceled", f"end.status: {end!r}"
    final = wait_job(api, job_id, timeout=30)
    assert final["status"] == "canceled", f"job terminal durumu: {final['status']!r}"
    assert isinstance(final.get("error"), dict) and final["error"].get("code") == "CANCELED", (
        f"canceled job error: {final.get('error')!r}"
    )
    assert final.get("result") is None, f"canceled job'da result null olmalı: {final.get('result')!r}"


# ===========================================================================
# Temizlik: bu koşuda oluşturulan tüm webhook'lar devre dışı bırakılmış olmalı
# ===========================================================================
def test_webhooks_cleanup_all_created_disabled(api, webhook_live):
    """Bu koşuda oluşturulan webhook'ların tamamı `enabled=false` ve sırları maskeli (DELETE yok)."""
    for wh_id in CREATED_WEBHOOKS:
        wh = assert_ok(api.get(f"/v1/webhooks/{wh_id}"))
        assert wh.get("enabled") is False, f"webhook {wh_id} hâlâ enabled (teardown disable başarısız): {wh!r}"
        assert "secret" not in wh and wh.get("secret_set") is True, f"webhook {wh_id} sır maskesi bozuk: {wh!r}"
    all_hooks = assert_ok(api.get("/v1/webhooks"))
    by_id = {it.get("id"): it for it in all_hooks["items"]}
    for wh_id in CREATED_WEBHOOKS:
        assert wh_id in by_id, f"oluşturulan webhook {wh_id} listede yok"
        assert by_id[wh_id].get("enabled") is False, f"{wh_id} listede enabled görünüyor"
