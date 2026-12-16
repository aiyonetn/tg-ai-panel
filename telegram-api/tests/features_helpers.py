"""CONTRACT §11–§16 feature QA yardımcıları (webhook alıcı, SSE ayrıştırma, dry-run job).

`test_api_events.py` (webhook/SSE) ve `test_api_features.py` (media/reply/search/
precheck/download) tarafından kullanılır. Bu modül test toplamaz; yalnız yardımcı
sınıf/fonksiyonlar içerir.

Kurallar: webhook alıcısı yalnız `127.0.0.1` üzerinde rastgele portta dinler; dış
ağa çıkılmaz. Dry-run job'ları `me`'ye mesaj göndermez. Hiçbir yerde silme çağrısı
yoktur; webhook'lar teardown'da yalnız `PATCH enabled:false` ile devre dışı bırakılır.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable

from qa_helpers import assert_ok, wait_job

ACCOUNT = "test"
TARGET = "me"

# Yerel webhook alıcısı için varsayılan yanıt kodu (plan boşsa).
DEFAULT_WEBHOOK_STATUS = 200


# ---------------------------------------------------------------------------
# Webhook alıcısı: stdlib ThreadingHTTPServer, 127.0.0.1 rastgele port
# ---------------------------------------------------------------------------
class WebhookReceiver:
    """`127.0.0.1:<rastgele port>` üzerinde webhook POST'larını kaydeden alıcı.

    - `requests(path)` → gelen isteklerin kopyaları: `{method, path, headers (küçük
      harf anahtarlar), body (raw bytes), received_at}`.
    - `set_plan(path, [500, 200])` → o path'e sıradaki yanıt kodları; plan bitince
      `DEFAULT_WEBHOOK_STATUS` (200).
    - `wait_for(path, count, timeout)` → en az `count` istek gelene kadar bekler.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: list[dict[str, Any]] = []
        self._plans: dict[str, list[int]] = {}
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:  # noqa: N802
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except (TypeError, ValueError):
                    length = 0
                raw = self.rfile.read(length) if length > 0 else b""
                headers = {k.lower(): v for k, v in self.headers.items()}
                record = {
                    "method": "POST",
                    "path": self.path,
                    "headers": headers,
                    "body": raw,
                    "received_at": time.time(),
                }
                with outer._lock:
                    outer._requests.append(record)
                    plan = outer._plans.get(self.path) or []
                    status = plan.pop(0) if plan else DEFAULT_WEBHOOK_STATUS
                payload = b'{"ok": true}' if 200 <= status < 300 else b'{"ok": false}'
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(payload)
                self.close_connection = True

            def do_GET(self) -> None:  # noqa: N802
                body = b'{"ok": false}'
                self.send_response(405)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                self.close_connection = True

            def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A002
                return  # test çıktısını kirletme

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self.port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
            name="tgapi-webhook-receiver",
        )
        self._thread.start()

    def url(self, path: str = "/hook") -> str:
        return self.base_url + path

    def set_plan(self, path: str, statuses: Iterable[int]) -> None:
        with self._lock:
            self._plans[path] = [int(code) for code in statuses]

    def requests(self, path: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = [dict(r) for r in self._requests if path is None or r["path"] == path]
        return items

    def count(self, path: str | None = None) -> int:
        return len(self.requests(path))

    def wait_for(self, path: str, count: int = 1, *, timeout: float = 8.0) -> list[dict[str, Any]]:
        deadline = time.time() + timeout
        matched = self.requests(path)
        while len(matched) < count and time.time() < deadline:
            time.sleep(0.05)
            matched = self.requests(path)
        return matched

    def close(self) -> None:
        try:
            self._server.shutdown()
        finally:
            self._server.server_close()
        self._thread.join(timeout=3.0)


# ---------------------------------------------------------------------------
# Webhook imza / gövde / kayıt yardımcıları
# ---------------------------------------------------------------------------
def expected_signature(secret: str, raw_body: bytes) -> str:
    """`X-TGAI-Signature` beklenen değeri: `sha256=<HMAC-SHA256(secret, raw_body)>`."""
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(secret: str, raw_body: bytes, header: str | None) -> str:
    expected = expected_signature(secret, raw_body)
    assert header == expected, (
        f"X-TGAI-Signature uyuşmuyor: beklenen {expected!r}, gelen {header!r} "
        f"(raw body {len(raw_body)} bayt)"
    )
    return expected


def json_body(record: dict[str, Any]) -> dict[str, Any]:
    """Alıcı kaydının raw gövdesini JSON nesnesine çevirir (UTF-8)."""
    raw = record.get("body") or b""
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # pragma: no cover - teşhis
        raise AssertionError(f"webhook gövdesi JSON değil ({exc}): {raw[:300]!r}") from exc
    assert isinstance(parsed, dict), f"webhook gövdesi JSON nesnesi değil: {parsed!r}"
    return parsed


def assert_iso_datetime(value: Any, *, field: str) -> None:
    """ISO-8601 (UTC, `Z` veya offset) zaman damgası doğrular."""
    assert isinstance(value, str) and value, f"{field} ISO zaman damgası değil: {value!r}"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AssertionError(f"{field} ISO-8601 değil: {value!r}") from exc
    assert parsed.tzinfo is not None, f"{field} saat dilimi bilgisi içermiyor: {value!r}"


def disable_webhook(api, webhook_id: str) -> dict[str, Any] | None:
    """Webhook'u `PATCH {enabled:false}` ile devre dışı bırakır (DELETE ucu yoktur).

    Teardown için en iyi çaba: hata durumunda `None` döner, testi bozmaz.
    """
    try:
        resp = api.patch(f"/v1/webhooks/{webhook_id}", json={"enabled": False})
    except Exception:
        return None
    if resp.status_code != 200:
        return None
    try:
        data = (resp.json() or {}).get("data")
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def list_deliveries(api, webhook_id: str, *, limit: int = 20) -> dict[str, Any]:
    """`GET /v1/webhooks/{id}/deliveries` → `{items, count}` doğrulanmış veri."""
    resp = api.get(f"/v1/webhooks/{webhook_id}/deliveries", params={"limit": limit})
    data = assert_ok(resp)
    assert isinstance(data, dict), f"deliveries verisi dict değil: {data!r}"
    assert isinstance(data.get("items"), list), f"deliveries.items list değil: {data!r}"
    assert isinstance(data.get("count"), int) and not isinstance(data.get("count"), bool), (
        f"deliveries.count int değil: {data!r}"
    )
    for item in data["items"]:
        assert isinstance(item, dict), f"delivery kaydı dict değil: {item!r}"
        for key in (
            "id",
            "event",
            "job_id",
            "status",
            "attempts",
            "last_status_code",
            "last_error",
            "created_at",
            "delivered_at",
        ):
            assert key in item, f"delivery kaydında {key} yok: {item!r}"
        assert item["status"] in ("pending", "delivered", "failed"), f"delivery.status: {item['status']!r}"
        assert isinstance(item["attempts"], int) and not isinstance(item["attempts"], bool), (
            f"delivery.attempts int değil: {item!r}"
        )
        assert item["last_status_code"] is None or isinstance(item["last_status_code"], int), (
            f"delivery.last_status_code: {item['last_status_code']!r}"
        )
    return data


def wait_delivery(
    api,
    webhook_id: str,
    *,
    delivery_id: str | None = None,
    job_id: str | None = None,
    want_status: str = "delivered",
    timeout: float = 8.0,
) -> dict[str, Any]:
    """`deliveries` listesinde istenen kaydın `want_status`'a ulaşmasını bekler."""
    deadline = time.time() + timeout
    last: dict[str, Any] = {"items": [], "count": 0}
    while True:
        data = list_deliveries(api, webhook_id, limit=100)
        last = data
        for item in data["items"]:
            if delivery_id is not None and item.get("id") == delivery_id and item.get("status") == want_status:
                return item
            if delivery_id is None and job_id is not None and item.get("job_id") == job_id and item.get("status") == want_status:
                return item
        if time.time() >= deadline:
            raise AssertionError(
                f"delivery (id={delivery_id!r}, job_id={job_id!r}) {want_status} durumuna {timeout:.0f} sn içinde ulaşmadı; "
                f"son kayıtlar: {json.dumps(last, ensure_ascii=False)[:900]}"
            )
        time.sleep(0.1)


# ---------------------------------------------------------------------------
# SSE ayrıştırma
# ---------------------------------------------------------------------------
def iter_sse_events(lines: Iterable[str | bytes]):
    """SSE satır akışından `{event, data}` sözlükleri üretir.

    `:` ile başlayan yorum satırları (`: ping`) atlanır; `event:`/`data:` alanları
    boş satırla sonlanan olaylara dönüştürülür. `data` birden çok satırdan
    oluşabilir (`\\n` ile birleştirilir).
    """
    event: str | None = None
    data_lines: list[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw
        line = line.rstrip("\r\n")
        if line == "":
            if event is not None or data_lines:
                yield {"event": event or "message", "data": "\n".join(data_lines)}
            event = None
            data_lines = []
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event = line[len("event:"):].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:"):].lstrip(" "))
    if event is not None or data_lines:
        yield {"event": event or "message", "data": "\n".join(data_lines)}


def parse_sse_json(event: dict[str, str]) -> dict[str, Any]:
    """SSE olayının `data` alanını JSON nesnesi olarak ayrıştırır."""
    try:
        parsed = json.loads(event.get("data") or "")
    except ValueError as exc:
        raise AssertionError(f"SSE data JSON değil ({exc}): {event.get('data')!r}") from exc
    assert isinstance(parsed, dict), f"SSE data JSON nesnesi değil: {parsed!r}"
    return parsed


# ---------------------------------------------------------------------------
# Dry-run upload job'ı (mesaj göndermez)
# ---------------------------------------------------------------------------
def start_dry_run_upload(
    api,
    make_sparse_file,
    name: str,
    size_mb: int = 16,
    *,
    concurrency: int = 8,
    extra: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], Path]:
    """Dry-run upload job'ı başlatır ve (job, dosya yolu) döndürür; mesaj göndermez."""
    path = make_sparse_file(name, size_mb * 1024 * 1024)
    body: dict[str, Any] = {
        "account": ACCOUNT,
        "file_path": str(path),
        "dry_run": True,
        "concurrency": concurrency,
    }
    if extra:
        body.update(extra)
    resp = api.post("/v1/uploads", json=body)
    job = assert_ok(resp, statuses=(202,))
    assert isinstance(job, dict), f"dry-run upload job dict değil: {job!r}"
    assert job.get("kind") == "upload", f"dry-run upload job.kind: {job.get('kind')!r}"
    assert isinstance(job.get("id"), str) and job["id"], f"job.id: {job.get('id')!r}"
    return job, path


def run_dry_run_upload(
    api,
    make_sparse_file,
    name: str,
    size_mb: int = 16,
    *,
    concurrency: int = 8,
    extra: dict[str, Any] | None = None,
    timeout: float = 120.0,
) -> tuple[dict[str, Any], Path]:
    """Dry-run upload'ı başlatır, terminale kadar bekler; (terminal job, dosya) döndürür."""
    job, path = start_dry_run_upload(api, make_sparse_file, name, size_mb, concurrency=concurrency, extra=extra)
    final = wait_job(api, job["id"], timeout=timeout)
    assert final["status"] == "done", (
        f"dry-run job done olmadı: {final['status']} error={final.get('error')!r} result={final.get('result')!r}"
    )
    assert final.get("error") is None, f"done dry-run job'da error: {final.get('error')!r}"
    result = final.get("result")
    assert isinstance(result, dict) and result.get("dry_run") is True, (
        f"dry-run sonucu dry_run=true değil: {result!r}"
    )
    return final, path
