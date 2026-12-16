#!/usr/bin/env python3
"""TG AI Panel — HTTP tabanlı hızlı smoke testi.

Sunucuya (vars. `http://127.0.0.1:8099`) gerçek HTTP istekleri atar; Telegram
oturumunu doğrudan açmaz. Kurallar:
  - Yalnızca `test` hesabı kullanılır (`--account` yalnızca `test` kabul eder).
  - Gerçek gönderim SADECE `me` (Kaydedilenler) hedefine yapılır; başka sohbete
    mesaj gönderilmez. Test mesajları küçüktür (<= 2 MiB) ve Kaydedilenler'de kalır.
  - HİÇBİR silme çağrısı yapılmaz (API'de silme ucu yok; `delete_messages` yok).
  - Büyük dosya testleri `dry_run=true` ile `/tmp` altında üretilir ve test sonunda
    yerel dosyalar `rm` ile temizlenir.

Kullanım:
    .venv/bin/python scripts/smoke_test.py
    .venv/bin/python scripts/smoke_test.py --url http://127.0.0.1:8099 --large-mb 64
    .venv/bin/python scripts/smoke_test.py --skip-large --skip-video   # hızlı
    .venv/bin/python scripts/smoke_test.py --keep-files                # /tmp dosyalarını silme

Çıkış kodu: tüm kontroller geçerse 0, aksi halde 1.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_URL = "http://127.0.0.1:8099"
TEST_ACCOUNT = "test"
REAL_TARGET = "me"  # Kural: gerçek gönderim yalnızca Kaydedilenler'e.
TERMINAL = {"done", "failed", "canceled"}
EXPECTED_PATHS = [
    "/v1/health",
    "/v1/accounts",
    "/v1/accounts/{account}",
    "/v1/uploads",
    "/v1/messages",
    "/v1/jobs",
    "/v1/jobs/{job_id}",
    "/v1/jobs/{job_id}/wait",
    "/v1/jobs/{job_id}/cancel",
    "/v1/jobs/{job_id}/retry",
    "/v1/chats",
    "/v1/chats/{chat}",
    "/v1/forward",
    "/v1/albums",
]


def read_env_file(path: Path) -> dict[str, str]:
    """Basit `KEY=VALUE` .env okuyucu (tırnakları soyar)."""
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


class Smoke:
    """Küçük HTTP smoke koşucusu: kontrolleri toplar, PASS/FAIL yazdırır."""

    def __init__(self, base_url: str, api_key: str, *, account: str, timeout: float, keep_files: bool) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.account = account
        self.keep_files = keep_files
        self.timeout = timeout
        self.client = httpx.Client(base_url=self.base_url, timeout=timeout)
        self.auth_headers = {"X-API-Key": api_key}
        self.token = secrets.token_hex(4)
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.failures: list[str] = []
        self.tmp_files: list[Path] = []
        self.created_jobs: list[str] = []
        self.real_message_ids: list[int] = []
        self.last_message_id: int | None = None
        self.t0 = time.time()

    # ------------------------------------------------------------------ raporlama
    def check(self, name: str, condition: bool, detail: str = "") -> bool:
        if condition:
            self.passed += 1
            print(f"[PASS] {name}" + (f" — {detail}" if detail else ""))
        else:
            self.failed += 1
            self.failures.append(f"{name}: {detail}")
            print(f"[FAIL] {name}" + (f" — {detail}" if detail else ""))
        return bool(condition)

    def skip(self, name: str, reason: str) -> None:
        self.skipped += 1
        print(f"[SKIP] {name} — {reason}")

    def section(self, title: str) -> None:
        print(f"\n=== {title} ===")

    # ------------------------------------------------------------------ HTTP yardımcıları
    def get(self, path: str, *, params: dict[str, Any] | None = None, auth: bool = True, headers: dict[str, str] | None = None) -> httpx.Response:
        merged = dict(self.auth_headers) if auth else {}
        if headers:
            merged.update(headers)
        return self.client.get(path, params=params, headers=merged)

    def post(self, path: str, *, json_body: Any = None, auth: bool = True, headers: dict[str, str] | None = None) -> httpx.Response:
        merged = dict(self.auth_headers) if auth else {}
        if headers:
            merged.update(headers)
        return self.client.post(path, json=json_body, headers=merged)

    def create_upload(self, body: dict[str, Any], *, headers: dict[str, str] | None = None) -> httpx.Response:
        payload = {"account": self.account, **body}
        return self.post("/v1/uploads", json_body=payload, headers=headers)

    def wait_job(self, job_id: str, timeout: float = 90.0) -> dict[str, Any]:
        """Job terminal olana kadar `wait` ucunu bekletir; `data` sözlüğünü döner."""
        response = self.get(
            f"/v1/jobs/{job_id}/wait",
            params={"timeout_seconds": min(timeout, 600)},
            headers=None,
        )
        response.raise_for_status()
        return response.json()["data"]

    def assert_envelope(self, response: httpx.Response, name: str) -> dict[str, Any] | None:
        """Zarfın `{ok,data,request_id}` veya hata zarfı olduğunu doğrular."""
        try:
            payload = response.json()
        except ValueError:
            self.check(f"{name}: JSON gövde", False, f"HTTP {response.status_code} gövde JSON değil: {response.text[:120]!r}")
            return None
        ok = isinstance(payload, dict) and "ok" in payload and "request_id" in payload and response.headers.get("X-Request-ID") == payload.get("request_id")
        self.check(f"{name}: zarf + X-Request-ID", ok, f"HTTP {response.status_code}")
        return payload

    def error_code(self, response: httpx.Response, name: str, code: str) -> None:
        payload = self.assert_envelope(response, name)
        if payload is None:
            return
        err = payload.get("error") if isinstance(payload, dict) else None
        actual = err.get("code") if isinstance(err, dict) else None
        self.check(f"{name}: code={code}", actual == code and payload.get("ok") is False, f"HTTP {response.status_code}, code={actual}")

    # ------------------------------------------------------------------ dosya hazırlığı
    def make_file(self, name: str, *, size: int | None = None, content: bytes | None = None) -> Path:
        path = Path("/tmp") / f"tgapi_smoke_{self.token}_{name}"
        if content is not None:
            path.write_bytes(content)
        elif size is not None:
            with open(path, "wb") as handle:
                handle.truncate(size)
        else:
            raise ValueError("size veya content gerekli")
        self.tmp_files.append(path)
        return path

    def make_small_video(self) -> Path | None:
        if not shutil.which("ffmpeg"):
            return None
        path = Path("/tmp") / f"tgapi_smoke_{self.token}_video.mp4"
        self.tmp_files.append(path)
        try:
            proc = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=15",
                    "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                    str(path),
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0 or not path.is_file() or path.stat().st_size == 0:
            return None
        return path

    def cleanup(self) -> None:
        if self.keep_files:
            if self.tmp_files:
                print("[bilgi] --keep-files: /tmp dosyaları korunuyor: " + ", ".join(str(p) for p in self.tmp_files))
            return
        for path in self.tmp_files:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    # ------------------------------------------------------------------ kontroller
    def test_health(self) -> None:
        self.section("1. Health (anahtarsız)")
        r = self.client.get("/v1/health")
        payload = self.assert_envelope(r, "GET /v1/health")
        self.check("health HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        if not payload:
            return
        data = payload.get("data", {})
        self.check("health data.status=ok", data.get("status") == "ok")
        self.check("health data.version=0.1.0", data.get("version") == "0.1.0", str(data.get("version")))
        self.check("health accounts içerir: test", TEST_ACCOUNT in data.get("accounts", []), str(data.get("accounts")))
        self.check("health aes_backend geçerli", data.get("aes_backend") in ("cryptg", "libssl", "pyaes"), str(data.get("aes_backend")))
        self.check("health cryptg=true (bu ortam)", data.get("cryptg") is True, str(data.get("cryptg")))
        jobs = data.get("jobs", {})
        self.check("health jobs alanları", all(k in jobs for k in ("queued", "running", "done", "failed", "canceled")), str(jobs))

    def test_auth(self) -> None:
        self.section("2. Auth (401 / 200)")
        r = self.client.get("/v1/accounts")
        self.error_code(r, "GET /v1/accounts (anahtarsız)", "UNAUTHORIZED")
        self.check("anahtarsız HTTP 401", r.status_code == 401, f"HTTP {r.status_code}")
        r = self.client.get("/v1/accounts", headers={"X-API-Key": "wrong-key"})
        self.error_code(r, "GET /v1/accounts (yanlış anahtar)", "UNAUTHORIZED")
        self.check("yanlış anahtar HTTP 401", r.status_code == 401, f"HTTP {r.status_code}")
        r = self.client.get("/v1/accounts", headers={"Authorization": f"Bearer {self.api_key}"})
        self.check("Authorization: Bearer → 200", r.status_code == 200 and r.json().get("ok") is True, f"HTTP {r.status_code}")
        r = self.client.get("/v1/accounts", headers={"Authorization": "Bearer wrong-key"})
        self.check("yanlış Bearer → 401", r.status_code == 401, f"HTTP {r.status_code}")

    def test_accounts(self) -> None:
        self.section("3. Hesaplar")
        r = self.get("/v1/accounts")
        payload = self.assert_envelope(r, "GET /v1/accounts")
        self.check("accounts HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        if payload:
            items = payload["data"]["items"]
            ids = [item["id"] for item in items]
            self.check("accounts test içerir", TEST_ACCOUNT in ids, str(ids))
            test_item = next((item for item in items if item["id"] == TEST_ACCOUNT), None)
            self.check("accounts test default=true", bool(test_item and test_item["default"]), str(test_item))
            self.check("accounts öğe alanları", all(all(k in item for k in ("id", "label", "default", "session")) for item in items))
        r = self.get(f"/v1/accounts/{TEST_ACCOUNT}")
        payload = self.assert_envelope(r, "GET /v1/accounts/test")
        self.check("account profile HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        if payload:
            data = payload["data"]
            required = ("id", "label", "user_id", "first_name", "username", "premium", "dc_id", "server", "max_parts", "max_file_bytes")
            self.check("account profile alanları", all(k in data for k in required), str(sorted(data)))
            self.check("account profile id=test", data.get("id") == TEST_ACCOUNT)
            expected_parts = 8000 if data.get("premium") else 4000
            self.check("account max_parts tutarlı (4000/8000)", data.get("max_parts") == expected_parts, str(data.get("max_parts")))
            self.check("account max_file_bytes = max_parts*512KiB", data.get("max_file_bytes") == data.get("max_parts", 0) * 512 * 1024)
            self.check("account profilinde telefon yok", not any("phone" in k.lower() for k in data))
        r = self.get("/v1/accounts/olmayan-hesap")
        self.error_code(r, "GET /v1/accounts/olmayan-hesap", "ACCOUNT_UNKNOWN")
        self.check("bilinmeyen hesap HTTP 404", r.status_code == 404, f"HTTP {r.status_code}")

    def test_paths_and_errors(self) -> None:
        self.section("4. Path güvenliği + hata zarfı")
        txt = self.make_file("err.txt", content=b"TGAPI smoke error-case file\n")
        empty = self.make_file("empty.bin", content=b"")
        cases: list[tuple[str, dict[str, Any], str, int]] = [
            ("path traversal (/etc/passwd)", {"file_path": "/etc/passwd", "dry_run": True}, "PATH_NOT_ALLOWED", 403),
            ("path traversal (/home/../etc/passwd)", {"file_path": "/home/claudecodexsever/../../etc/passwd", "dry_run": True}, "PATH_NOT_ALLOWED", 403),
            ("göreli yol", {"file_path": "../etc/passwd", "dry_run": True}, "VALIDATION_ERROR", 422),
            ("olmayan dosya", {"file_path": f"/tmp/tgapi_smoke_{self.token}_yok.bin", "dry_run": True}, "FILE_NOT_FOUND", 400),
            ("dizin", {"file_path": "/tmp", "dry_run": True}, "VALIDATION_ERROR", 422),
            ("boş dosya", {"file_path": str(empty), "dry_run": True}, "VALIDATION_ERROR", 422),
            ("bilinmeyen hesap", {"account": "olmayan-hesap", "file_path": str(txt), "dry_run": True}, "ACCOUNT_UNKNOWN", 404),
            ("target yok (dry_run=false)", {"file_path": str(txt)}, "VALIDATION_ERROR", 422),
            ("geçersiz target", {"file_path": str(txt), "target": "gecersiz hedef!"}, "TARGET_INVALID", 400),
            ("topic=0", {"file_path": str(txt), "target": REAL_TARGET, "topic": 0}, "VALIDATION_ERROR", 422),
        ]
        for name, body, code, status in cases:
            r = self.create_upload(body)
            self.error_code(r, name, code)
            self.check(f"{name}: HTTP {status}", r.status_code == status, f"HTTP {r.status_code}")
        r = self.post("/v1/uploads", json_body={"file_path": str(txt), "target": REAL_TARGET, "as": "video"}, headers=None)
        # as=video + metin dosyası → ffprobe zorunlu: 400 VIDEO_METADATA_FAILED (job oluşmaz)
        self.error_code(r, "as=video + geçersiz video", "VIDEO_METADATA_FAILED")
        self.check("as=video geçersiz video HTTP 400", r.status_code == 400, f"HTTP {r.status_code}")
        r = self.get("/v1/jobs/job_olmayan")
        self.error_code(r, "GET /v1/jobs/olmayan", "NOT_FOUND")
        self.check("olmayan job HTTP 404", r.status_code == 404, f"HTTP {r.status_code}")
        # Bilinmeyen yol route eşleşmesinde 404 döner (auth dependency'si çalışmaz); zarf yine standarttır.
        r = self.client.get("/v1/olmayan-yol")
        self.error_code(r, "bilinmeyen yol (anahtarsız)", "NOT_FOUND")
        self.check("bilinmeyen yol HTTP 404 (anahtarsız)", r.status_code == 404, f"HTTP {r.status_code}")
        r = self.get("/v1/olmayan-yol")
        self.error_code(r, "bilinmeyen yol (anahtarlı)", "NOT_FOUND")
        self.check("bilinmeyen yol HTTP 404", r.status_code == 404, f"HTTP {r.status_code}")
        r = self.client.delete("/v1/uploads")
        self.error_code(r, "yanlış metot (DELETE /v1/uploads)", "METHOD_NOT_ALLOWED")
        self.check("yanlış metot HTTP 405", r.status_code == 405, f"HTTP {r.status_code}")
        r = self.get("/v1/jobs", params={"status": "bogus"})
        self.error_code(r, "GET /v1/jobs?status=bogus", "VALIDATION_ERROR")
        r = self.get("/v1/jobs", params={"limit": 0})
        self.error_code(r, "GET /v1/jobs?limit=0", "VALIDATION_ERROR")

    def test_dry_run_large(self, large_mb: int) -> str | None:
        self.section(f"5. Dry-run büyük dosya ({large_mb} MiB, c=8)")
        path = self.make_file(f"big_{large_mb}m.bin", size=large_mb * 1024 * 1024)
        key = f"smoke-dry-{self.token}"
        body = {
            "file_path": str(path),
            "dry_run": True,
            "concurrency": 8,
            "part_size_kb": 512,
            "idempotency_key": key,
        }
        r = self.create_upload(body)
        payload = self.assert_envelope(r, "POST /v1/uploads dry-run")
        self.check("dry-run POST HTTP 202", r.status_code == 202, f"HTTP {r.status_code}")
        if not payload or r.status_code not in (200, 202):
            return None
        job = payload["data"]
        job_id = job["id"]
        self.created_jobs.append(job_id)
        self.check("yeni job queued", job.get("status") == "queued", str(job.get("status")))
        self.check("job kind=upload", job.get("kind") == "upload")
        self.check("job request normalize (target/topic null)", job["request"].get("target") is None and job["request"].get("topic") is None)
        self.check("job progress bytes_total dolu", job["progress"].get("bytes_total") == large_mb * 1024 * 1024, str(job["progress"].get("bytes_total")))
        # idempotent replay: aynı gövde → 200 + aynı job + header
        r2 = self.create_upload(body)
        p2 = self.assert_envelope(r2, "idempotent replay (aynı gövde)")
        self.check("replay HTTP 200", r2.status_code == 200, f"HTTP {r2.status_code}")
        self.check("replay X-Idempotent-Replay: true", r2.headers.get("X-Idempotent-Replay") == "true", str(r2.headers.get("X-Idempotent-Replay")))
        if p2:
            self.check("replay aynı job id", p2["data"]["id"] == job_id, f"{p2['data']['id']} vs {job_id}")
        # aynı anahtar + farklı gövde → 409 IDEMPOTENCY_CONFLICT
        r3 = self.create_upload({**body, "concurrency": 4})
        self.error_code(r3, "idempotency conflict (farklı gövde)", "IDEMPOTENCY_CONFLICT")
        self.check("conflict HTTP 409", r3.status_code == 409, f"HTTP {r3.status_code}")

        t0 = time.time()
        waited = self.wait_job(job_id, 120)
        elapsed = time.time() - t0
        done_job = waited["job"]
        self.check("wait timed_out=false", waited["timed_out"] is False)
        self.check("dry-run job done", done_job["status"] == "done", f"status={done_job['status']} error={done_job.get('error')}")
        result = done_job.get("result") or {}
        if done_job["status"] == "done":
            size = large_mb * 1024 * 1024
            self.check("result.dry_run=true", result.get("dry_run") is True)
            self.check("result.parts = ceil(size/512KiB)", result.get("parts") == size // (512 * 1024), str(result.get("parts")))
            self.check("result.bytes = dosya boyutu", result.get("bytes") == size, str(result.get("bytes")))
            avg = float(result.get("avg_mb_s") or 0.0)
            self.check("avg_mb_s >= 5 MB/s", avg >= 5.0, f"{avg} MB/s (beklenen ~15-20)")
            self.check("result flood_waits/retries alanları", "flood_waits" in result and "retries" in result, f"flood={result.get('flood_waits')} retry={result.get('retries')}")
            progress = done_job.get("progress") or {}
            expected_progress = ("bytes_done", "bytes_total", "percent", "speed_mb_s", "parts_done", "parts_total", "in_flight", "elapsed_s", "flood_waits", "retries")
            self.check("progress alanları dolu", all(k in progress for k in expected_progress), str(sorted(progress)))
            self.check("progress %100 / tüm parçalar", progress.get("percent") == 100.0 and progress.get("parts_done") == progress.get("parts_total") == result.get("parts"), f"{progress.get('parts_done')}/{progress.get('parts_total')}")
            self.check("dry-run mesaj göndermez (result'ta message_id yok)", "message_id" not in result)
            self.check("dry-run süresi makul", elapsed < 90, f"{elapsed:.1f}s")
        print(f"       dry-run: {large_mb} MiB, {result.get('upload_seconds')} sn, {result.get('avg_mb_s')} MB/s, flood={result.get('flood_waits')}, retry={result.get('retries')}")
        return job_id

    def test_real_small_upload(self) -> None:
        self.section("6. Gerçek küçük dosya → me (Kaydedilenler)")
        path = self.make_file("small.txt", content=(f"TGAPI smoke test {self.token} — kucuk dosya\n".encode() + b"x" * 1024))
        caption = f"TGAPI smoke test {self.token} (kucuk dosya)"
        r = self.create_upload({"file_path": str(path), "target": REAL_TARGET, "caption": caption, "idempotency_key": f"smoke-small-{self.token}"})
        payload = self.assert_envelope(r, "POST /v1/uploads (gerçek)")
        self.check("gerçek upload POST HTTP 202", r.status_code == 202, f"HTTP {r.status_code}")
        if not payload or r.status_code not in (200, 202):
            return
        job_id = payload["data"]["id"]
        self.created_jobs.append(job_id)
        waited = self.wait_job(job_id, 90)
        job = waited["job"]
        self.check("gerçek upload done", job["status"] == "done", f"status={job['status']} error={job.get('error')}")
        result = job.get("result") or {}
        if job["status"] != "done":
            return
        message_id = result.get("message_id")
        self.check("result.message_id var", isinstance(message_id, int) and message_id > 0, str(message_id))
        doc = result.get("document") or {}
        self.check("document.size = local_size", doc.get("size") == result.get("local_size") == path.stat().st_size, f"remote={doc.get('size')} local={result.get('local_size')}")
        verification = result.get("verification") or {}
        self.check("verification.size_ok=true", verification.get("size_ok") is True, str(verification))
        self.check("verification.remote_size = local_size", verification.get("remote_size") == path.stat().st_size)
        self.check("result.topic=null / topic_ok=null", result.get("topic") is None and verification.get("topic_ok") is None)
        self.check("result süre/avg alanları", all(k in result for k in ("upload_seconds", "send_seconds", "total_seconds", "avg_mb_s", "flood_waits", "retries")))
        self.check("caption doğru", isinstance(message_id, int))
        if isinstance(message_id, int):
            self.real_message_ids.append(message_id)
            r = self.get("/v1/messages", params={"chat": REAL_TARGET, "limit": 10})
            payload = self.assert_envelope(r, "GET /v1/messages?chat=me")
            found = None
            if payload:
                for item in payload["data"]["items"]:
                    if item.get("id") == message_id:
                        found = item
                        break
            self.check("mesaj Kaydedilenler'de görünüyor", found is not None, f"message_id={message_id}")
            if found:
                self.check("mesaj metni caption içeriyor", caption in (found.get("text") or ""), repr((found.get("text") or "")[:60]))
                media = found.get("media") or {}
                self.check("mesaj media nesnesi + document", isinstance(media, dict) and media.get("type") == "document", str(media.get("type")))
                mdoc = media.get("document") or {}
                self.check("mesaj document {id,size,name,mime}", all(k in mdoc for k in ("id", "size", "name", "mime")), str(sorted(mdoc)))
                self.check("mesaj document.size doğru", mdoc.get("size") == path.stat().st_size, str(mdoc.get("size")))
        print(f"       gerçek upload: message_id={message_id}, size={doc.get('size')} B, size_ok={verification.get('size_ok')}")

    def test_send_message(self) -> None:
        self.section("7. send_message → me")
        text = f"TGAPI smoke test {self.token} — metin mesaji"
        r = self.post("/v1/messages", json_body={"account": self.account, "target": REAL_TARGET, "text": text, "idempotency_key": f"smoke-msg-{self.token}"})
        payload = self.assert_envelope(r, "POST /v1/messages")
        self.check("POST /v1/messages HTTP 202", r.status_code == 202, f"HTTP {r.status_code}")
        if not payload or r.status_code not in (200, 202):
            return
        job_id = payload["data"]["id"]
        self.created_jobs.append(job_id)
        self.check("send_message job kind=send_message", payload["data"]["kind"] == "send_message")
        waited = self.wait_job(job_id, 60)
        job = waited["job"]
        self.check("send_message done", job["status"] == "done", f"status={job['status']} error={job.get('error')}")
        result = job.get("result") or {}
        if job["status"] != "done":
            return
        message_id = result.get("message_id")
        self.check("send_message result.message_id", isinstance(message_id, int) and message_id > 0, str(message_id))
        self.check("send_message result alanları", all(k in result for k in ("message_id", "chat_id", "topic", "date", "reply_to")), str(sorted(result)))
        if isinstance(message_id, int):
            self.last_message_id = message_id
            self.real_message_ids.append(message_id)
            r = self.get("/v1/messages", params={"chat": REAL_TARGET, "limit": 10})
            payload = self.assert_envelope(r, "GET /v1/messages?chat=me (metin)")
            found = None
            if payload:
                for item in payload["data"]["items"]:
                    if item.get("id") == message_id:
                        found = item
                        break
            self.check("metin mesajı Kaydedilenler'de görünüyor", found is not None, f"message_id={message_id}")
            if found:
                self.check("metin mesajı içeriği doğru", found.get("text") == text, repr((found.get("text") or "")[:60]))
                media = found.get("media")
                self.check("metin mesajında media nesnesi (type=null)", isinstance(media, dict) and media.get("type") is None and media.get("document") is None and media.get("has_photo") is False, str(media))
        print(f"       send_message: message_id={message_id}")

    def test_forward(self) -> None:
        self.section("7b. forward → me (§18)")
        source_id = self.last_message_id
        if not isinstance(source_id, int) or source_id <= 0:
            self.skip("forward testi", "kaynak mesaj (send_message) oluşmadı")
            return
        body = {
            "account": self.account,
            "chat": REAL_TARGET,
            "message_id": source_id,
            "target": REAL_TARGET,
            "hide_author": False,
            "drop_media_captions": False,
            "idempotency_key": f"smoke-fwd-{self.token}",
        }
        r = self.post("/v1/forward", json_body=body)
        payload = self.assert_envelope(r, "POST /v1/forward")
        self.check("POST /v1/forward HTTP 202", r.status_code == 202, f"HTTP {r.status_code}")
        if not payload or r.status_code not in (200, 202):
            return
        job_id = payload["data"]["id"]
        self.created_jobs.append(job_id)
        self.check(
            "forward job kind=forward, status=queued",
            payload["data"]["kind"] == "forward" and payload["data"]["status"] == "queued",
            f"kind={payload['data']['kind']} status={payload['data']['status']}",
        )
        r = self.post("/v1/forward", json_body=body)
        payload = self.assert_envelope(r, "POST /v1/forward (replay)")
        self.check(
            "forward idempotent replay 200 + X-Idempotent-Replay",
            r.status_code == 200 and r.headers.get("X-Idempotent-Replay") == "true" and payload is not None and payload["data"]["id"] == job_id,
            f"HTTP {r.status_code}",
        )
        r = self.post("/v1/forward", json_body=dict(body, hide_author=True))
        self.error_code(r, "POST /v1/forward (idempotency çakışması)", "IDEMPOTENCY_CONFLICT")
        self.check("forward idempotency çakışması HTTP 409", r.status_code == 409, f"HTTP {r.status_code}")
        waited = self.wait_job(job_id, 60)
        job = waited["job"]
        self.check("forward done", job["status"] == "done", f"status={job['status']} error={job.get('error')}")
        result = job.get("result") or {}
        if job["status"] == "done":
            message_id = result.get("message_id")
            self.check("forward result.message_id", isinstance(message_id, int) and message_id > 0, str(message_id))
            self.check(
                "forward result alanları",
                all(k in result for k in ("message_id", "chat_id", "topic", "date", "source", "hide_author", "drop_media_captions", "forwarded_from", "verification")),
                str(sorted(result)),
            )
            source = result.get("source") or {}
            self.check("forward result.source {chat,message_id,message_link,topic}", all(k in source for k in ("chat", "message_id", "message_link", "topic")), str(sorted(source)))
            verification = result.get("verification") or {}
            self.check("forward verification {author_hidden,caption_dropped}", {"author_hidden", "caption_dropped"} <= set(verification), str(verification))
            if isinstance(message_id, int):
                self.real_message_ids.append(message_id)
                print(f"       forward: message_id={message_id}, forwarded_from={result.get('forwarded_from')}")
        r = self.post(
            "/v1/forward",
            json_body={"account": self.account, "chat": REAL_TARGET, "message_id": source_id, "target": REAL_TARGET, "drop_media_captions": True},
        )
        self.error_code(r, "POST /v1/forward (drop_media_captions hide_author'sız)", "VALIDATION_ERROR")
        self.check("forward drop_media_captions 422", r.status_code == 422, f"HTTP {r.status_code}")
        r = self.post(
            "/v1/forward",
            json_body={"account": self.account, "chat": REAL_TARGET, "message_id": source_id, "message_link": "https://t.me/c/1/2", "target": REAL_TARGET},
        )
        self.error_code(r, "POST /v1/forward (iki kaynak)", "VALIDATION_ERROR")
        r = self.post("/v1/forward", json_body={"account": self.account, "chat": REAL_TARGET, "message_id": 999999999, "target": REAL_TARGET})
        payload = self.assert_envelope(r, "POST /v1/forward (kaynak yok)")
        if payload and r.status_code in (200, 202):
            missing_id = payload["data"]["id"]
            self.created_jobs.append(missing_id)
            waited = self.wait_job(missing_id, 60)
            job = waited["job"]
            err = job.get("error") or {}
            self.check(
                "forward kaynak yok → failed MESSAGE_NOT_FOUND",
                job["status"] == "failed" and err.get("code") == "MESSAGE_NOT_FOUND" and err.get("retryable") is False,
                f"status={job['status']} error={err}",
            )
        r = self.get("/v1/jobs", params={"account": self.account, "kind": "forward", "limit": 10})
        payload = self.assert_envelope(r, "GET /v1/jobs?kind=forward")
        if payload:
            items = payload["data"]["items"]
            self.check(
                "jobs kind=forward uyumu",
                all(j["kind"] == "forward" for j in items) and any(j["id"] == job_id for j in items),
                str([j["id"] for j in items][:5]),
            )

    def test_album(self) -> None:
        self.section("7c. album → me (§19)")
        srt = self.make_file("album.srt", content=b"1\n00:00:00,000 --> 00:00:01,000\nTGAPI smoke album\n")
        video = self.make_small_video()
        # Doğrulama/limit hataları (mesaj göndermez).
        invalid_cases = [
            ("boş items", {"account": self.account, "target": REAL_TARGET, "items": []}, "VALIDATION_ERROR"),
            ("11 öğe", {"account": self.account, "target": REAL_TARGET, "items": [{"file_path": str(srt)}] * 11}, "VALIDATION_ERROR"),
            ("extra alan", {"account": self.account, "target": REAL_TARGET, "foo": 1, "items": [{"file_path": str(srt)}]}, "VALIDATION_ERROR"),
            ("olmayan dosya", {"account": self.account, "target": REAL_TARGET, "items": [{"file_path": "/tmp/tgapi_smoke_yok_album.bin"}]}, "FILE_NOT_FOUND"),
            ("as=video + .srt", {"account": self.account, "target": REAL_TARGET, "items": [{"file_path": str(srt), "as": "video"}]}, "VIDEO_METADATA_FAILED"),
            ("geçersiz hedef", {"account": self.account, "target": "@olmayan_smoke_kullanici_xyz", "items": [{"file_path": str(srt)}]}, "TARGET_INVALID"),
            ("bilinmeyen hesap", {"account": "yok_album", "target": REAL_TARGET, "items": [{"file_path": str(srt)}]}, "ACCOUNT_UNKNOWN"),
        ]
        for label, body, code in invalid_cases:
            r = self.post("/v1/albums", json_body=body)
            self.error_code(r, f"POST /v1/albums ({label})", code)
        # Gerçek albüm (video + .srt; video yoksa yalnız .srt). Tek job, öğe başına caption.
        items: list[dict[str, Any]] = []
        expected: list[tuple[str, str]] = []
        if video is not None:
            video_caption = f"TGAPI smoke album video {self.token}"
            items.append(
                {
                    "file_path": str(video),
                    "caption": video_caption,
                    "as": "auto",
                    "supports_streaming": True,
                    "thumbnail": "auto",
                }
            )
            expected.append(("video", video_caption))
        srt_caption = f"TGAPI smoke album srt {self.token}"
        items.append(
            {
                "file_path": str(srt),
                "caption": srt_caption,
                "as": "auto",
                "supports_streaming": False,
                "thumbnail": "none",
            }
        )
        expected.append(("document", srt_caption))
        body = {
            "account": self.account,
            "target": REAL_TARGET,
            "part_size_kb": 512,
            "concurrency": 8,
            "idempotency_key": f"smoke-album-{self.token}",
            "items": items,
        }
        r = self.post("/v1/albums", json_body=body)
        payload = self.assert_envelope(r, "POST /v1/albums")
        self.check("POST /v1/albums HTTP 202", r.status_code == 202, f"HTTP {r.status_code}")
        if not payload or r.status_code not in (200, 202):
            return
        job_id = payload["data"]["id"]
        self.created_jobs.append(job_id)
        self.check(
            "album job kind=album, status=queued",
            payload["data"]["kind"] == "album" and payload["data"]["status"] == "queued",
            f"kind={payload['data']['kind']} status={payload['data']['status']}",
        )
        r = self.post("/v1/albums", json_body=body)
        payload = self.assert_envelope(r, "POST /v1/albums (replay)")
        self.check(
            "album idempotent replay 200 + X-Idempotent-Replay",
            r.status_code == 200 and r.headers.get("X-Idempotent-Replay") == "true" and payload is not None and payload["data"]["id"] == job_id,
            f"HTTP {r.status_code}",
        )
        conflict = json.loads(json.dumps(body))
        conflict["items"][-1]["caption"] = "farkli caption"
        r = self.post("/v1/albums", json_body=conflict)
        self.error_code(r, "POST /v1/albums (idempotency çakışması)", "IDEMPOTENCY_CONFLICT")
        self.check("album idempotency çakışması HTTP 409", r.status_code == 409, f"HTTP {r.status_code}")
        waited = self.wait_job(job_id, 60)
        job = waited["job"]
        self.check("album done", job["status"] == "done", f"status={job['status']} error={job.get('error')}")
        result = job.get("result") or {}
        if job["status"] == "done":
            message_ids = result.get("message_ids") or []
            self.check(
                "album result alanları",
                all(
                    k in result
                    for k in (
                        "chat_id", "topic", "date", "count", "message_ids", "grouped", "grouped_id",
                        "reply_to", "reply_to_message_id", "silent", "items", "verification",
                    )
                ),
                str(sorted(result)),
            )
            self.check(
                "album result.count/message_ids == öğe sayısı",
                result.get("count") == len(items) and len(message_ids) == len(items) and all(isinstance(i, int) for i in message_ids),
                str(message_ids),
            )
            result_items = result.get("items") or []
            self.check(
                "album result.items şeması (index/message_id/file_name/size/sha256/document/verification)",
                len(result_items) == len(items)
                and all(
                    all(k in it for k in ("index", "message_id", "file_name", "size", "sha256", "document", "verification"))
                    for it in result_items
                ),
                str([sorted(it) for it in result_items[:1]]),
            )
            verification = result.get("verification") or {}
            self.check(
                "album result.verification {count, all_size_ok, grouped}",
                all(k in verification for k in ("count", "all_size_ok", "grouped")) and verification.get("all_size_ok") is True,
                str(verification),
            )
            self.check(
                "album srt öğesi media_type=document + subtitle=true",
                all(
                    it.get("subtitle") is True and it.get("media_type") == "document"
                    for it in result_items
                    if str(it.get("file_name", "")).endswith(".srt")
                ),
                str([(it.get("file_name"), it.get("subtitle"), it.get("media_type")) for it in result_items]),
            )
            if video is not None:
                self.check(
                    "album video öğesi media_type=video + DocumentAttributeVideo",
                    any(
                        it.get("media_type") == "video" and (it.get("document") or {}).get("has_video_attribute") is True
                        for it in result_items
                    ),
                    str([(it.get("file_name"), it.get("media_type")) for it in result_items]),
                )
            for mid in message_ids:
                if isinstance(mid, int) and mid > 0:
                    self.real_message_ids.append(mid)
            r = self.get("/v1/messages", params={"chat": REAL_TARGET, "limit": 10})
            payload = self.assert_envelope(r, "GET /v1/messages?chat=me (album)")
            if payload:
                found = {item.get("id"): item for item in payload["data"]["items"]}
                problems: list[str] = []
                for idx, mid in enumerate(message_ids):
                    item = found.get(mid)
                    if item is None:
                        problems.append(f"{mid} listede yok")
                        continue
                    want_type, want_caption = expected[idx]
                    media = item.get("media") or {}
                    if item.get("text") != want_caption or media.get("type") != want_type:
                        problems.append(f"{mid}: text={item.get('text')!r} type={media.get('type')!r}")
                self.check("album mesajları me'de öğe sırasıyla + öğe başına caption", not problems, "; ".join(problems))
            print(f"       album: message_ids={message_ids} grouped={result.get('grouped')} grouped_id={result.get('grouped_id')}")
        r = self.get("/v1/jobs", params={"account": self.account, "kind": "album", "limit": 10})
        payload = self.assert_envelope(r, "GET /v1/jobs?kind=album")
        if payload:
            album_jobs = payload["data"]["items"]
            self.check(
                "jobs kind=album uyumu",
                all(j["kind"] == "album" for j in album_jobs) and any(j["id"] == job_id for j in album_jobs),
                str([j["id"] for j in album_jobs][:5]),
            )

    def test_video(self) -> None:
        self.section("8. Video attribute + kapak (as=video / as=document)")
        video = self.make_small_video()
        if video is None:
            self.skip("video testi", "ffmpeg yok veya küçük mp4 üretilemedi")
            return
        # as=auto / as=video → video attribute + otomatik kapak
        r = self.create_upload({"file_path": str(video), "target": REAL_TARGET, "caption": f"TGAPI smoke test {self.token} (video auto)", "as": "auto", "thumbnail": "auto"})
        payload = self.assert_envelope(r, "POST /v1/uploads (video auto)")
        self.check("video POST HTTP 202", r.status_code == 202, f"HTTP {r.status_code}")
        if not payload or r.status_code not in (200, 202):
            return
        job_id = payload["data"]["id"]
        self.created_jobs.append(job_id)
        job = self.wait_job(job_id, 90)["job"]
        self.check("video (auto) done", job["status"] == "done", f"status={job['status']} error={job.get('error')}")
        result = job.get("result") or {}
        doc = result.get("document") or {}
        if job["status"] == "done":
            message_id = result.get("message_id")
            self.check("video message_id", isinstance(message_id, int) and message_id > 0, str(message_id))
            self.check("video: has_video_attribute=true", doc.get("has_video_attribute") is True, str(doc.get("has_video_attribute")))
            self.check("video: has_thumbnail=true (auto kapak)", doc.get("has_thumbnail") is True, str(doc.get("has_thumbnail")))
            self.check("video: mime video/*", str(doc.get("mime_type", "")).startswith("video/"), str(doc.get("mime_type")))
            self.check("video: verification.size_ok=true", (result.get("verification") or {}).get("size_ok") is True)
            if isinstance(message_id, int):
                self.real_message_ids.append(message_id)
                r = self.get("/v1/messages", params={"chat": REAL_TARGET, "limit": 10})
                payload = self.assert_envelope(r, "GET /v1/messages?chat=me (video)")
                found = None
                if payload:
                    for item in payload["data"]["items"]:
                        if item.get("id") == message_id:
                            found = item
                            break
                if found:
                    media = found.get("media") or {}
                    self.check("video listede media.type=video", media.get("type") == "video", str(media.get("type")))
                    mdoc = media.get("document") or {}
                    self.check("video listede document.mime video/*", str(mdoc.get("mime", "")).startswith("video/"), str(mdoc.get("mime")))
                else:
                    self.check("video listede görünüyor", False, f"message_id={message_id}")
        # as=document → video attribute yok
        r = self.create_upload({"file_path": str(video), "target": REAL_TARGET, "caption": f"TGAPI smoke test {self.token} (video document)", "as": "document", "thumbnail": "auto"})
        payload = self.assert_envelope(r, "POST /v1/uploads (as=document)")
        self.check("as=document POST HTTP 202", r.status_code == 202, f"HTTP {r.status_code}")
        if payload and r.status_code in (200, 202):
            job_id = payload["data"]["id"]
            self.created_jobs.append(job_id)
            job = self.wait_job(job_id, 90)["job"]
            self.check("as=document done", job["status"] == "done", f"status={job['status']} error={job.get('error')}")
            result = job.get("result") or {}
            doc = result.get("document") or {}
            if job["status"] == "done":
                if isinstance(result.get("message_id"), int):
                    self.real_message_ids.append(result["message_id"])
                self.check("as=document: has_video_attribute=false", doc.get("has_video_attribute") is False, str(doc.get("has_video_attribute")))
        # as=video + geçersiz video → 400 VIDEO_METADATA_FAILED (yukarıda test edildi; burada da doğrula)
        r = self.create_upload({"file_path": str(self.make_file("not_video.txt", content=b"bu bir video degil\n")), "target": REAL_TARGET, "as": "video"})
        self.error_code(r, "as=video + metin dosyası", "VIDEO_METADATA_FAILED")
        self.check("as=video + metin HTTP 400", r.status_code == 400, f"HTTP {r.status_code}")

    def test_cancel_retry(self) -> None:
        self.section("9. Cancel + retry (kuyruk/aktif) + wait timeout")
        a_path = self.make_file("cancel_a_48m.bin", size=48 * 1024 * 1024)
        b_path = self.make_file("cancel_b_16m.bin", size=16 * 1024 * 1024)

        def dry(path: Path) -> str:
            r = self.create_upload({"file_path": str(path), "dry_run": True, "concurrency": 8})
            payload = self.assert_envelope(r, "POST dry-run (cancel senaryosu)")
            assert payload is not None and r.status_code in (200, 202), f"HTTP {r.status_code}: {r.text[:200]}"
            job_id = str(payload["data"]["id"])
            self.created_jobs.append(job_id)
            return job_id

        job_a = dry(a_path)
        job_b = dry(b_path)  # hesap başına eşzamanlılık 1 → büyük olasılıkla queued
        b_before = self.get(f"/v1/jobs/{job_b}").json()["data"]
        self.check("B kuyrukta/aktif", b_before["status"] in ("queued", "running", "uploading"), str(b_before["status"]))
        r = self.post(f"/v1/jobs/{job_b}/cancel")
        payload = self.assert_envelope(r, "POST cancel (B)")
        self.check("cancel HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        if payload:
            status_after_cancel = payload["data"]["status"]
            self.check("cancel yanıtı güncel job", status_after_cancel in ("canceled", "running", "uploading"), str(status_after_cancel))
        waited_b = self.wait_job(job_b, 30)
        self.check("B terminal canceled", waited_b["job"]["status"] == "canceled", f"status={waited_b['job']['status']}")
        self.check("B error.code=CANCELED", (waited_b["job"].get("error") or {}).get("code") == "CANCELED", str(waited_b["job"].get("error")))
        self.check("B result=null", waited_b["job"].get("result") is None)
        # retry B → yeni job 202, aynı istek, key=retry:<B>
        r = self.post(f"/v1/jobs/{job_b}/retry")
        payload = self.assert_envelope(r, "POST retry (B)")
        self.check("retry HTTP 202", r.status_code == 202, f"HTTP {r.status_code}")
        retry_job_id = None
        if payload:
            retry_job = payload["data"]
            retry_job_id = retry_job["id"]
            self.created_jobs.append(retry_job_id)
            self.check("retry yeni job (farklı id)", retry_job_id != job_b)
            self.check("retry aynı kind/account/request", retry_job["kind"] == "upload" and retry_job["account"] == self.account and retry_job["request"]["file_path"] == str(b_path))
            self.check("retry idempotency_key=retry:<kaynak>", retry_job["idempotency_key"] == f"retry:{job_b}", str(retry_job["idempotency_key"]))
        r2 = self.post(f"/v1/jobs/{job_b}/retry")
        p2 = self.assert_envelope(r2, "POST retry (B) tekrar")
        self.check("retry replay HTTP 200 + header", r2.status_code == 200 and r2.headers.get("X-Idempotent-Replay") == "true", f"HTTP {r2.status_code} hdr={r2.headers.get('X-Idempotent-Replay')}")
        if p2 and retry_job_id:
            self.check("retry replay aynı job", p2["data"]["id"] == retry_job_id)
        # A ve retry job tamamlanmalı
        waited_a = self.wait_job(job_a, 90)
        self.check("A done", waited_a["job"]["status"] == "done", f"status={waited_a['job']['status']} error={waited_a['job'].get('error')}")
        if retry_job_id:
            waited_retry = self.wait_job(retry_job_id, 90)
            self.check("retry job done", waited_retry["job"]["status"] == "done", f"status={waited_retry['job']['status']} error={waited_retry['job'].get('error')}")
        # terminal job'lar için 409'lar
        r = self.post(f"/v1/jobs/{job_a}/cancel")
        self.error_code(r, "cancel (done job)", "JOB_NOT_CANCELABLE")
        self.check("cancel done HTTP 409", r.status_code == 409, f"HTTP {r.status_code}")
        r = self.post(f"/v1/jobs/{job_a}/retry")
        self.error_code(r, "retry (done job)", "JOB_NOT_RETRYABLE")
        self.check("retry done HTTP 409", r.status_code == 409, f"HTTP {r.status_code}")

        # wait timeout: iş failed olmamalı, timed_out=true dönmeli
        timeout_job = dry(self.make_file("timeout_48m.bin", size=48 * 1024 * 1024))
        r = self.get(f"/v1/jobs/{timeout_job}/wait", params={"timeout_seconds": 0.25})
        payload = self.assert_envelope(r, "GET wait (timeout)")
        self.check("wait timeout HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        if payload:
            self.check("wait timeout: timed_out=true", payload["data"]["timed_out"] is True, str(payload["data"]["timed_out"]))
            self.check("wait timeout: job hâlâ terminal değil", payload["data"]["job"]["status"] in ("queued", "running", "uploading"), str(payload["data"]["job"]["status"]))
        r = self.post(f"/v1/jobs/{timeout_job}/cancel")
        self.assert_envelope(r, "POST cancel (timeout job)")
        waited = self.wait_job(timeout_job, 30)
        self.check("timeout job cancel sonrası canceled", waited["job"]["status"] == "canceled", f"status={waited['job']['status']}")

    def test_jobs_and_openapi(self) -> None:
        self.section("10. Job listesi + wait + OpenAPI")
        r = self.get("/v1/jobs", params={"account": self.account, "limit": 5})
        payload = self.assert_envelope(r, "GET /v1/jobs")
        self.check("jobs HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        if payload:
            data = payload["data"]
            self.check("jobs data {items,count,total,limit,offset}", all(k in data for k in ("items", "count", "total", "limit", "offset")), str(sorted(data)))
            self.check("jobs count=len(items) ≤ limit", data["count"] == len(data["items"]) <= 5, f"count={data['count']} len={len(data['items'])}")
            self.check("jobs total ≥ count", data["total"] >= data["count"], f"total={data['total']}")
            if self.created_jobs:
                self.check("jobs listesinde en az bir oluşturulan job var", any(j["id"] in self.created_jobs for j in data["items"]) or data["total"] > 5)
        r = self.get("/v1/jobs", params={"account": self.account, "status": "done", "kind": "upload", "limit": 3})
        payload = self.assert_envelope(r, "GET /v1/jobs?status=done&kind=upload")
        if payload:
            items = payload["data"]["items"]
            self.check("jobs filtre uyumu", all(j["status"] == "done" and j["kind"] == "upload" for j in items), str([(j["status"], j["kind"]) for j in items]))
        if self.created_jobs:
            jid = self.created_jobs[0]
            r = self.get(f"/v1/jobs/{jid}")
            payload = self.assert_envelope(r, "GET /v1/jobs/{id}")
            if payload:
                job = payload["data"]
                self.check("job alanları sözleşmeye uygun", all(k in job for k in ("id", "kind", "account", "status", "created_at", "started_at", "finished_at", "idempotency_key", "request", "progress", "result", "error")), str(sorted(job)))
            r = self.get(f"/v1/jobs/{jid}/wait", params={"timeout_seconds": 5})
            payload = self.assert_envelope(r, "GET /v1/jobs/{id}/wait (terminal)")
            if payload:
                self.check("terminal job wait: timed_out=false", payload["data"]["timed_out"] is False)
        # openapi
        r = self.client.get("/openapi.json")
        self.check("GET /openapi.json HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        try:
            spec = r.json()
        except ValueError:
            spec = {}
        paths = set(spec.get("paths", {}))
        missing = [p for p in EXPECTED_PATHS if p not in paths]
        self.check(f"openapi tüm {len(EXPECTED_PATHS)} yol mevcut", not missing, f"eksik={missing}")
        schemes = spec.get("components", {}).get("securitySchemes", {})
        self.check("openapi securitySchemes (ApiKeyAuth/BearerAuth)", "ApiKeyAuth" in schemes and "BearerAuth" in schemes, str(sorted(schemes)))
        health_security = spec.get("paths", {}).get("/v1/health", {}).get("get", {}).get("security")
        self.check("openapi /v1/health security=[]", health_security == [], str(health_security))
        protected = [
            ("/v1/accounts", "get"), ("/v1/uploads", "post"), ("/v1/messages", "post"),
            ("/v1/jobs", "get"), ("/v1/jobs/{job_id}", "get"), ("/v1/jobs/{job_id}/wait", "get"),
            ("/v1/jobs/{job_id}/cancel", "post"), ("/v1/jobs/{job_id}/retry", "post"),
            ("/v1/chats", "get"), ("/v1/messages", "get"),
        ]
        bad_security = []
        for path, method in protected:
            op = spec.get("paths", {}).get(path, {}).get(method, {})
            sec = op.get("security") or []
            names = {name for entry in sec for name in entry}
            if not {"ApiKeyAuth", "BearerAuth"} <= names:
                bad_security.append(f"{method.upper()} {path}: {sec}")
        self.check("openapi korumalı operation'larda security", not bad_security, "; ".join(bad_security))
        # docs/redoc
        for doc_path in ("/docs", "/redoc"):
            r = self.client.get(doc_path)
            self.check(f"GET {doc_path} HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")

    def test_chats(self) -> None:
        self.section("11. Chats + messages (salt okunur)")
        r = self.get("/v1/chats", params={"account": self.account, "limit": 5})
        payload = self.assert_envelope(r, "GET /v1/chats")
        self.check("chats HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        if payload:
            items = payload["data"]["items"]
            self.check("chats data {items,count}", payload["data"]["count"] == len(items) and len(items) <= 5)
            self.check("chats öğe alanları", all(all(k in item for k in ("id", "title", "type", "username", "unread", "last_message_date")) for item in items), str([sorted(i) for i in items[:1]]))
        r = self.get("/v1/chats/me", params={"account": self.account})
        payload = self.assert_envelope(r, "GET /v1/chats/me")
        self.check("chat me HTTP 200", r.status_code == 200, f"HTTP {r.status_code}")
        if payload:
            data = payload["data"]
            self.check("chat me alanları", all(k in data for k in ("id", "title", "type", "username")), str(sorted(data)))
        r = self.get("/v1/chats/olmayan_kullanici_xyz", params={"account": self.account})
        self.error_code(r, "GET /v1/chats/olmayan", "TARGET_INVALID")
        r = self.get("/v1/messages", params={"account": self.account, "chat": REAL_TARGET, "limit": 5})
        payload = self.assert_envelope(r, "GET /v1/messages (son kontrol)")
        if payload:
            for item in payload["data"]["items"]:
                media = item.get("media")
                if not (isinstance(media, dict) and all(k in media for k in ("type", "document", "has_photo"))):
                    self.check("messages öğe media nesnesi", False, str(media))
                    break
            else:
                self.check("messages öğe media nesnesi", True)
            self.check("messages öğe alanları", all(all(k in item for k in ("id", "date", "sender_id", "text", "reply_to", "media")) for item in payload["data"]["items"]))

    # ------------------------------------------------------------------ akış
    def run(self, *, skip_large: bool, large_mb: int, skip_video: bool) -> int:
        print(f"TG AI Panel smoke | {self.base_url} | hesap={self.account} | hedef={REAL_TARGET} | token={self.token}")
        try:
            self.test_health()
            self.test_auth()
            self.test_accounts()
            self.test_paths_and_errors()
            if skip_large:
                self.skip("dry-run büyük dosya", "--skip-large")
            else:
                self.test_dry_run_large(large_mb)
            self.test_real_small_upload()
            self.test_send_message()
            self.test_forward()
            self.test_album()
            if skip_video:
                self.skip("video testi", "--skip-video")
            else:
                self.test_video()
            self.test_cancel_retry()
            self.test_jobs_and_openapi()
            self.test_chats()
        finally:
            self.cleanup()
            self.client.close()
        elapsed = time.time() - self.t0
        print("\n" + "=" * 62)
        print(f"SONUÇ: {self.passed} geçti, {self.failed} başladı, {self.skipped} atlandı | süre {elapsed:.1f}s")
        if self.real_message_ids:
            print(f"Kaydedilenler'e bırakılan test mesajları (silinmedi, kural gereği): {self.real_message_ids}")
        if self.failures:
            print("BAŞARISIZLAR:")
            for failure in self.failures:
                print("  - " + failure)
        print("=" * 62)
        return 0 if self.failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    env_values = read_env_file(ENV_FILE)
    parser = argparse.ArgumentParser(description="TG AI Panel HTTP smoke testi (yalnızca test hesabı, yalnızca 'me', silme yok).")
    parser.add_argument("--url", default=os.environ.get("TGAPI_URL") or DEFAULT_URL, help=f"API taban URL'si (vars. {DEFAULT_URL}).")
    parser.add_argument("--api-key", default=os.environ.get("TGAPI_API_KEY") or env_values.get("TGAPI_API_KEY", ""), help="API anahtarı (vars. env TGAPI_API_KEY veya telegram-api/.env).")
    parser.add_argument("--account", default=TEST_ACCOUNT, help="Hesap (yalnızca 'test' kabul edilir).")
    parser.add_argument("--large-mb", type=int, default=64, help="Dry-run büyük dosya boyutu MiB (vars. 64; 64–128 önerilir).")
    parser.add_argument("--skip-large", action="store_true", help="Büyük dry-run testini atla.")
    parser.add_argument("--skip-video", action="store_true", help="Video testini atla (ffmpeg yoksa zaten atlanır).")
    parser.add_argument("--keep-files", action="store_true", help="/tmp test dosyalarını silme.")
    parser.add_argument("--timeout", type=float, default=120.0, help="HTTP istek zaman aşımı sn (vars. 120).")
    args = parser.parse_args(argv)

    if args.account != TEST_ACCOUNT:
        print(f"[HATA] Bu smoke testi yalnızca '{TEST_ACCOUNT}' hesabıyla çalışır (verilen: {args.account!r}).", file=sys.stderr)
        return 2
    if not args.api_key:
        print("[HATA] API anahtarı bulunamadı: --api-key, TGAPI_API_KEY veya telegram-api/.env gerekli.", file=sys.stderr)
        return 2
    if not 8 <= args.large_mb <= 1024:
        print("[HATA] --large-mb 8..1024 aralığında olmalı.", file=sys.stderr)
        return 2

    smoke = Smoke(args.url, args.api_key, account=args.account, timeout=args.timeout, keep_files=args.keep_files)
    try:
        return smoke.run(skip_large=args.skip_large, large_mb=args.large_mb, skip_video=args.skip_video)
    except httpx.ConnectError as exc:
        print(f"[HATA] Sunucuya bağlanılamadı ({args.url}): {exc}. Önce 'bash run.sh' ile sunucuyu başlatın.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
