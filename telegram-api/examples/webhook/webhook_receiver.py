#!/usr/bin/env python3
"""TG AI Panel — yerel webhook alıcısı (stdlib; test / Stremio tetikleme örneği).

`/v1/webhooks` uçlarının teslimatlarını karşılamak için `127.0.0.1` üzerinde
çalışan küçük bir HTTP sunucusudur. Her POST'ta:

1. `X-TGAI-Signature: sha256=<hex>` başlığını gövdenin ham baytları + paylaşılan
   sır ile HMAC-SHA256 olarak doğrular (`hmac.compare_digest`); sır verilmişse
   imza geçersizse isteği **401** ile reddeder.
2. `event` (`job.done` / `job.failed` / `job.canceled` / `webhook.test`),
   `delivery_id`, `job` alanlarını yazar.
3. `job.done` + `kind=upload|download` ise bir **Stremio indeks tetikleme**
   örneği basar: dosya adı, boyut, süre/çözünürlük, kaynak sohbet/mesaj ve
   (varsa) indirme yolu. Gerçek Stremio entegrasyonu burada bir yer tutucudur;
   kendi HTTP çağrınızı / kuyruğunuza eklemeyi bu satırların yerine koyun.

Kurallar: bu betik yalnızca **alıcıdır**; Telegram'a mesaj göndermez, bir şey
silmez. `--register` seçeneği verilirse API'de bir webhook kaydı oluşturur
(`enabled:true`) ve çıkışta bunu `PATCH {enabled:false}` ile devre dışı
bırakır — silme ucu yoktur, kayıt listede devre dışı kalır.

Kullanım:
    # 1) Alıcıyı başlat (kendi webhook'unuzun sırrıyla):
    python3 examples/webhook/webhook_receiver.py --port 8765 --secret 'en-az-8-karakter'

    # 2) Ayrı terminalde webhook'u kaydet (secret'ı create yanıtından alın):
    .venv/bin/python -m clients.tgapi_client webhook create \\
        --hook-url http://127.0.0.1:8765/hook --events job.done --secret 'en-az-8-karakter'

    # 3) Bir job tetikleyin (örn. dry-run upload) → alıcıya teslimat gelir.

    # Tek komutta: alıcıyı başlat + webhook'u kaydet + çıkışta devre dışı bırak:
    .venv/bin/python examples/webhook/webhook_receiver.py --register --events job.done --timeout 60

    # Sunucusuz kendini test et (imza doğrulama + yanıt kodu):
    .venv/bin/python examples/webhook/webhook_receiver.py --self-test

Seçenekler:
    --port N          Dinlenecek port (vars. 8765; 0 = boş port seç)
    --path YOL        Kabul edilen POST yolu (vars. /hook; boş = hepsi)
    --secret SIR      HMAC sırrı (yoksa TGAI_WEBHOOK_SECRET ortam değişkeni)
    --register        API'de webhook kaydı oluştur (çıkışta enabled:false yap)
    --events LISTE    --register için olaylar (virgüllü/tekrarlı; vars. job.done)
    --account HESAP   --register için hesap filtresi (vars. yok = tüm hesaplar)
    --fail-first N    İlk N teslimata HTTP 500 dön (yeniden deneme/3 deneme
                      davranışını görmek için; 2. ve 3. deneme ~1 sn ve ~5 sn sonra)
    --once            İlk teslimattan sonra çık
    --timeout SN      En fazla SN saniye dinle, sonra çık
    --self-test       Sunucusuz imza/teslimat testi çalıştır ve çık
    --url URL         API taban adresi (--register için; vars. TGAPI_URL)
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from clients.tgapi_client import ApiError, TGAPIClient, UsageError  # noqa: E402

USER_AGENT = "tgapi-webhook-receiver/0.1.0"


def _log(message: str) -> None:
    print(message, flush=True)


def verify_signature(secret: str, raw_body: bytes, signature_header: Optional[str]) -> bool:
    """`X-TGAI-Signature: sha256=<hex>` değerini HMAC-SHA256 ile doğrular."""
    if not secret or not signature_header:
        return False
    value = signature_header.strip()
    if value.lower().startswith("sha256="):
        value = value[len("sha256="):].strip()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, value.lower())


def sign_payload(secret: str, raw_body: bytes) -> str:
    """Örnek/test için `sha256=<hex>` imza başlığı üretir."""
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class ReceiverState:
    """Alıcı durumu: sır, sayaçlar, yapılandırma."""

    def __init__(
        self,
        *,
        secret: Optional[str] = None,
        fail_first: int = 0,
        once: bool = False,
        expected_path: str = "/hook",
        quiet: bool = False,
    ) -> None:
        self.secret = secret or ""
        self.fail_first = max(0, int(fail_first))
        self.once = bool(once)
        self.expected_path = expected_path or ""
        self.quiet = bool(quiet)
        self.received = 0
        self.delivered = 0
        self.failed = 0
        self.signature_ok: Optional[bool] = None
        self.last_event: Optional[str] = None
        self.last_delivery_id: Optional[str] = None
        self.last_status_code: Optional[int] = None
        self.shutdown_cb: Optional[Any] = None
        self._lock = threading.Lock()

    # -- işleme -------------------------------------------------------------

    def process(
        self, raw_body: bytes, headers: Dict[str, str], path: str
    ) -> Tuple[int, Dict[str, Any]]:
        """Bir teslimatı işler; `(http_status, yanıt_gövdesi)` döndürür."""
        signature = headers.get("x-tgai-signature")
        event_header = headers.get("x-tgai-event")
        delivery_header = headers.get("x-tgai-delivery")
        user_agent = headers.get("user-agent")
        with self._lock:
            self.received += 1
            attempt_no = self.received
        sig_ok: Optional[bool]
        if self.secret:
            sig_ok = verify_signature(self.secret, raw_body, signature)
        else:
            sig_ok = None
        self.signature_ok = sig_ok
        self.last_event = event_header

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            payload = None
        if not isinstance(payload, dict):
            payload = {}

        event = payload.get("event") or event_header
        delivery_id = payload.get("delivery_id") or delivery_header
        self.last_delivery_id = delivery_id
        job = payload.get("job") if isinstance(payload.get("job"), dict) else None

        invalid_signature = self.secret and sig_ok is False
        fail = (not invalid_signature) and attempt_no <= self.fail_first
        if invalid_signature:
            status = 401
        elif fail:
            status = 500
        else:
            status = 200
        self.last_status_code = status
        with self._lock:
            if status == 200:
                self.delivered += 1
            else:
                self.failed += 1

        if not self.quiet:
            _log("")
            _log(f"== Teslimat #{attempt_no}: POST {path} ==")
            _log(f"  event          : {event}")
            _log(f"  delivery_id    : {delivery_id}")
            _log(f"  user-agent     : {user_agent}")
            if sig_ok is None:
                _log(
                    "  imza           : DOĞRULANMADI (sır verilmedi; "
                    "X-TGAI-Signature başlığını --secret ile doğrulayın)"
                )
            else:
                _log(
                    "  imza           : "
                    + ("GEÇERLİ (HMAC-SHA256)" if sig_ok else "GEÇERSİZ — isteği reddedin!")
                )
            if job:
                _log(
                    f"  job            : id={job.get('id')} kind={job.get('kind')} "
                    f"status={job.get('status')} account={job.get('account')}"
                )
                result = job.get("result") if isinstance(job.get("result"), dict) else {}
                _stremio_demo(event, job, result)
            else:
                _log("  job            : yok (webhook.test olayı)")
            if invalid_signature:
                _log(f"  yanıt          : HTTP {status} — imza geçersiz, teslimat reddedildi")
            elif fail:
                _log(f"  yanıt          : HTTP {status} (--fail-first {self.fail_first}; "
                     "API 3 denemeye kadar tekrar dener)")
            else:
                _log("  yanıt          : HTTP 200 {\"ok\":true}")

        response = {"ok": status == 200, "attempt": attempt_no, "received": True}
        if status == 200 and self.once and self.shutdown_cb is not None:
            threading.Thread(target=self._stop_later, daemon=True).start()
        return status, response

    def _stop_later(self) -> None:
        time.sleep(0.2)
        if self.shutdown_cb is not None:
            self.shutdown_cb()


def _stremio_demo(event: Any, job: Dict[str, Any], result: Dict[str, Any]) -> None:
    """`job.done` upload/download için Stremio indeks tetikleme örneği basar.

    Gerçek entegrasyonda bu satırların yerine kendi indeksleyicinizi çağırın
    (ör. bir HTTP endpoint'e POST, kuyruğa yazma veya dosyayı kütüphaneye ekleme).
    """
    if event != "job.done":
        return
    kind = job.get("kind")
    if kind not in ("upload", "download"):
        return
    if result.get("dry_run"):
        _log("  [stremio] dry_run job — mesaj oluşmadı; indeks tetiklenmez (örnek atlandı).")
        return
    verification = result.get("verification") if isinstance(result.get("verification"), dict) else {}
    document = result.get("document") if isinstance(result.get("document"), dict) else {}
    file_name = (
        result.get("file_name")
        or result.get("path")
        or document.get("name")
        or result.get("caption")
        or "(ad yok)"
    )
    size = result.get("size") or result.get("bytes") or document.get("size")
    duration = result.get("duration") or document.get("duration")
    width = result.get("width") or document.get("width")
    height = result.get("height") or document.get("height")
    target = result.get("target")
    chat = result.get("chat_id") or result.get("chat") or (
        (result.get("source") or {}).get("chat") if isinstance(result.get("source"), dict) else None
    )
    message_id = result.get("message_id") or (
        (result.get("source") or {}).get("message_id")
        if isinstance(result.get("source"), dict)
        else None
    )
    _log("  [stremio] indeks tetikleniyor (örnek):")
    _log(f"    kind={kind} dosya={file_name!r} size={size} süre={duration} "
         f"çözünürlük={width}x{height}")
    if kind == "upload":
        _log(f"    hedef={target} chat_id={chat} message_id={message_id} "
             f"size_ok={verification.get('size_ok')} sha256={result.get('file_sha256')}")
    else:
        _log(f"    kaynak_chat={chat} message_id={message_id} path={result.get('path')!r} "
             f"sha256={result.get('sha256')} size_ok={verification.get('size_ok')}")
    _log("    → burada kendi Stremio/indeks HTTP çağrınızı veya kuyruk yazımınızı yapın.")


def make_handler(state: ReceiverState) -> type:
    """Durum nesnesine bağlı `BaseHTTPRequestHandler` sınıfı üretir."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "tgapi-webhook-receiver/0.1"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:  # sessiz varsayılan log
            return

        def _send(self, status: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self) -> None:  # noqa: N802 (http.server API)
            path = self.path.split("?", 1)[0]
            if state.expected_path and path != state.expected_path:
                self._send(404, {"ok": False, "error": f"bilinmeyen yol: {path}"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            raw_body = self.rfile.read(length) if length > 0 else b""
            headers = {key.lower(): value for key, value in self.headers.items()}
            status, response = state.process(raw_body, headers, path)
            self._send(status, response)

        def do_GET(self) -> None:  # noqa: N802
            self._send(200, {"ok": True, "service": "tgapi-webhook-receiver", "received": state.received})

    return Handler


def make_server(port: int, state: ReceiverState) -> ThreadingHTTPServer:
    """`ThreadingHTTPServer` örneği oluşturur (port=0 → boş port)."""
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), make_handler(state))
    server.daemon_threads = True
    state.shutdown_cb = server.shutdown
    return server


# ---------------------------------------------------------------------------
# Self-test (sunucusuz; imza + yanıt kodu + --fail-first)
# ---------------------------------------------------------------------------

def run_self_test() -> int:
    """Alıcıyı boş portta başlatıp imzalı örnek teslimatlar göndererek doğrular."""
    secret = "self-test-secret-0123456789"
    checks: List[Tuple[str, bool]] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        checks.append((name, bool(condition)))
        _log(f"  [{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

    # 1) HMAC yardımcıları
    raw = b'{"event":"webhook.test"}'
    sig = sign_payload(secret, raw)
    check("imza üretimi sha256= ile başlar", sig.startswith("sha256=") and len(sig) == 71)
    check("doğru imza kabul", verify_signature(secret, raw, sig))
    check("yanlış sır reddedilir", not verify_signature("baska-secret-123", raw, sig))
    check("değiştirilmiş gövde reddedilir", not verify_signature(secret, raw + b" ", sig))
    check("eksik imza reddedilir", not verify_signature(secret, raw, None))

    # 2) Gerçek HTTP teslimatı (yerel, boş port)
    state = ReceiverState(secret=secret, fail_first=1, once=False, quiet=True)
    server = make_server(0, state)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/hook"

    def post(body: Dict[str, Any], *, signature: Optional[str] = None, path: str = "/hook") -> Tuple[int, Dict[str, Any]]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "TG-AI-Panel-Webhook/0.1",
            "X-TGAI-Event": str(body.get("event")),
            "X-TGAI-Delivery": str(body.get("delivery_id")),
            "X-TGAI-Signature": signature if signature is not None else sign_payload(secret, data),
        }
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw_err = exc.read()
            try:
                parsed = json.loads(raw_err.decode("utf-8"))
            except ValueError:
                parsed = {}
            return exc.code, parsed

    try:
        payload = {
            "event": "job.done",
            "delivery_id": "dl_selftest_1",
            "created_at": "2026-12-16T00:00:00Z",
            "job": {
                "id": "job_selftest",
                "kind": "upload",
                "status": "done",
                "account": "test",
                "target": "me",
                "result": {
                    "message_id": 450,
                    "chat_id": "me",
                    "file_name": "ornek.mp4",
                    "size": 1024,
                    "duration": 12.5,
                    "width": 1280,
                    "height": 720,
                    "file_sha256": "a" * 64,
                    "verification": {"size_ok": True},
                },
            },
        }
        # İlk istek --fail-first=1 nedeniyle 500 döner (API yeniden dener).
        status1, _ = post(payload)
        check("ilk teslimat (--fail-first 1) HTTP 500", status1 == 500, f"HTTP {status1}")
        status2, body2 = post(payload)
        check("ikinci teslimat HTTP 200", status2 == 200 and body2.get("ok") is True, f"HTTP {status2}")
        check("imza doğrulandı", state.signature_ok is True)
        check("olay/delivery/kayıt işlendi", state.last_event == "job.done" and state.last_delivery_id == "dl_selftest_1" and state.received == 2)
        check("alıcı durumu: 1 hata (500) + 1 teslim", state.failed == 1 and state.delivered == 1)

        # Geçersiz imza: alıcı 401 döner ve teslim sayılmaz (API yeniden dener).
        bad_sig = "sha256=" + "0" * 64
        status3, _ = post({"event": "webhook.test", "delivery_id": "dl_bad", "job": None}, signature=bad_sig)
        check("geçersiz imza HTTP 401 ile reddedilir", state.signature_ok is False and status3 == 401, f"HTTP {status3}")
        check("401 teslim sayılmadı (hata +1)", state.failed == 2 and state.delivered == 1)

        # webhook.test gövdesi (job=null) kabul edilir
        status4, _ = post({"event": "webhook.test", "delivery_id": "dl_test", "job": None})
        check("webhook.test (job=null) HTTP 200", status4 == 200 and state.last_event == "webhook.test")

        # yanlış yol → 404
        status5, _ = post({"event": "webhook.test", "delivery_id": "dl_404"}, path="/yanlis")
        check("yanlış yol HTTP 404", status5 == 404, f"HTTP {status5}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    failed = [name for name, ok in checks if not ok]
    _log("")
    _log(f"Self-test: {len(checks) - len(failed)}/{len(checks)} kontrol geçti.")
    if failed:
        _log("Başarısız: " + ", ".join(failed))
        return 1
    return 0


# ---------------------------------------------------------------------------
# Ana akış
# ---------------------------------------------------------------------------


def _parse_events(values: Optional[List[str]]) -> List[str]:
    events: List[str] = []
    for value in values or ["job.done"]:
        for part in str(value).split(","):
            part = part.strip()
            if part and part not in events:
                events.append(part)
    return events or ["job.done"]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "TG AI Panel yerel webhook alıcısı (stdlib): HMAC-SHA256 imza doğrulama, "
            "teslimat kaydı ve Stremio indeks tetikleme örneği. Varsayılan: yalnızca "
            "dinler; --register ile webhook kaydı oluşturur ve çıkışta enabled:false yapar."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Örnek: python3 examples/webhook/webhook_receiver.py --register --events job.done --timeout 60\n"
            "       python3 examples/webhook/webhook_receiver.py --self-test\n"
            "       python3 examples/webhook/webhook_receiver.py --port 8765 --secret 'en-az-8-karakter'"
        ),
    )
    parser.add_argument("--port", type=int, default=8765, metavar="N", help="Dinlenecek port (vars. 8765; 0 = boş port)")
    parser.add_argument("--path", default="/hook", metavar="YOL", help="Kabul edilen POST yolu (vars. /hook; boş = hepsi)")
    parser.add_argument("--secret", default=None, metavar="SIR", help="HMAC sırrı (yoksa TGAI_WEBHOOK_SECRET)")
    parser.add_argument("--register", action="store_true", help="API'de webhook kaydı oluştur (çıkışta enabled:false)")
    parser.add_argument("--events", action="append", metavar="OLAY", help="--register olayları (virgüllü/tekrarlı; vars. job.done)")
    parser.add_argument("--account", default=None, metavar="HESAP", help="--register hesap filtresi (vars. tüm hesaplar)")
    parser.add_argument("--fail-first", type=int, default=0, metavar="N", help="İlk N teslimata HTTP 500 dön (yeniden deneme demosu)")
    parser.add_argument("--once", action="store_true", help="İlk teslimattan sonra çık")
    parser.add_argument("--timeout", type=float, default=0.0, metavar="SN", help="En fazla SN saniye dinle (0 = sınırsız)")
    parser.add_argument("--self-test", action="store_true", help="Sunucusuz imza/teslimat testi çalıştır ve çık")
    parser.add_argument("--url", default=None, metavar="URL", help="API taban adresi (--register; vars. TGAPI_URL)")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()

    secret = args.secret or os.environ.get("TGAI_WEBHOOK_SECRET") or ""
    if args.register and not secret:
        secret = secrets.token_hex(16)
    state = ReceiverState(
        secret=secret,
        fail_first=args.fail_first,
        once=args.once,
        expected_path=args.path,
    )
    try:
        server = make_server(args.port, state)
    except OSError as exc:
        print(f"HATA: 127.0.0.1:{args.port} dinlenemedi: {exc}", file=sys.stderr)
        return 1
    actual_port = server.server_address[1]
    hook_url = f"http://127.0.0.1:{actual_port}{args.path or '/hook'}"

    client: Optional[TGAPIClient] = None
    webhook_id: Optional[str] = None
    if args.register:
        client = TGAPIClient(base_url=args.url)
        events = _parse_events(args.events)
        body: Dict[str, Any] = {"url": hook_url, "events": events, "secret": secret}
        if args.account:
            body["account"] = args.account
        try:
            created = client.create_webhook(body)
        except (ApiError, UsageError) as exc:
            server.server_close()
            if isinstance(exc, ApiError):
                print(exc.format_human(), file=sys.stderr)
            else:
                print(f"Yapılandırma hatası: {exc}", file=sys.stderr)
            return 1
        webhook_id = str(created.get("id"))
        emitted_secret = created.get("secret") or secret
        _log("Webhook kaydı oluşturuldu (secret yalnız create yanıtında düz metin döner):")
        _log(f"  id      : {webhook_id}")
        _log(f"  url     : {created.get('url')}")
        _log(f"  events  : {created.get('events')}")
        _log(f"  hesap   : {created.get('account')}")
        _log(f"  secret  : {emitted_secret}")
        _log("  Not: secret'ı bu çıktıdan kopyalayın; sonraki GET/PATCH yanıtlarında gizlenir.")
    else:
        _log(f"Webhook alıcısı dinliyor: {hook_url}")
        _log("  (Telegram'a mesaj gönderilmez/silinmez; yalnızca gelen webhook POST'ları işlenir.)")
        if not secret:
            _log("  UYARI: --secret / TGAI_WEBHOOK_SECRET verilmedi; imza doğrulanmayacak.")
        else:
            _log("  HMAC-SHA256 imza doğrulaması açık (X-TGAI-Signature: sha256=...).")
        _log("  Webhook kaydı için: python -m clients.tgapi_client webhook create --hook-url " + hook_url +
             " --events job.done --secret '<ayni-sir>'")
    if args.fail_first:
        _log(f"  --fail-first {args.fail_first}: ilk {args.fail_first} teslimata HTTP 500 dönülecek.")
    if args.timeout and args.timeout > 0:
        _log(f"  {args.timeout:g} sn sonra otomatik kapanacak.")
    _log("  Durdurmak için Ctrl-C.")

    stop_timer: Optional[threading.Timer] = None
    if args.timeout and args.timeout > 0:
        stop_timer = threading.Timer(float(args.timeout), server.shutdown)
        stop_timer.daemon = True
        stop_timer.start()

    exit_code = 0
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        _log("\nCtrl-C: alıcı kapatılıyor.")
    finally:
        if stop_timer is not None:
            stop_timer.cancel()
        try:
            server.server_close()
        except OSError:
            pass
        if webhook_id and client is not None:
            try:
                client.update_webhook(webhook_id, {"enabled": False})
                _log(f"Webhook devre dışı bırakıldı (enabled:false): {webhook_id} (silme yok; listede kalır).")
            except (ApiError, UsageError) as exc:
                exit_code = 1
                if isinstance(exc, ApiError):
                    print(exc.format_human(), file=sys.stderr)
                else:
                    print(f"Yapılandırma hatası: {exc}", file=sys.stderr)
        _log(f"Alıcı kapandı: {state.received} istek, {state.delivered} teslim, {state.failed} hata.")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
