#!/usr/bin/env python3
"""TG AI Panel — bağımlılıksız Python istemcisi ve komut satırı aracı.

Yalnızca Python standart kütüphanesini kullanır (`urllib.request`). Hem bir
kütüphane (`TGAPIClient`) hem de CLI olarak kullanılabilir:

    python tgapi_client.py health
    python tgapi_client.py accounts
    python tgapi_client.py upload --path /tmp/test.bin --dry-run --wait
    python tgapi_client.py upload --path /tmp/kucuk.txt --target me --caption "merhaba" --wait
    python tgapi_client.py send --target me --text "TGAPI smoke test" --wait
    python tgapi_client.py wait job_1a2b3c4d5e6f --timeout 60
    python tgapi_client.py jobs --limit 5
    python tgapi_client.py chats --limit 5
    python tgapi_client.py messages --chat me --limit 5
    python tgapi_client.py job job_1a2b3c4d5e6f --json

Yapılandırma (öncelik: gerçek ortam değişkeni > `.env` > varsayılan):
    TGAPI_URL       API taban adresi (varsayılan: http://127.0.0.1:8099)
    TGAPI_API_KEY   API anahtarı (health dışındaki tüm uçlar için gerekli)
`.env` dosyası önce betiğin bulunduğu dizinde, sonra çalışma dizininde aranır.

Çıkış kodları:
    0  başarılı
    1  API / ağ hatası (veya `wait`/`--wait` sonunda iş `failed`/`canceled`
       ya da bekleme zaman aşımına uğradı)
    2  kullanım / yapılandırma hatası (geçersiz argüman, eksik API anahtarı)

`--json` verildiğinde başarılı ve hatalı yanıtların tümü (hata zarfı dahil)
tek satırlık JSON olarak stdout'a yazılır; aksi halde başarılı yanıtın `data`
alanı okunaklı JSON, hatalar ise insan dostu metin olarak stderr'e yazılır.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

__version__ = "0.1.0"
CLIENT_NAME = "tgapi-client"
DEFAULT_BASE_URL = "http://127.0.0.1:8099"

EXIT_OK = 0
EXIT_API_ERROR = 1
EXIT_USAGE = 2

TERMINAL_STATUSES = frozenset({"done", "failed", "canceled"})
#: `/v1/jobs/{id}/wait` için sunucunun izin verdiği en uzun tek bekleme (sn).
MAX_WAIT_CHUNK_S = 600
#: `--wait` döngüsünde tek bir `/wait` çağrısının süresi (sn).
DEFAULT_WAIT_CHUNK_S = 60

_PROJECT_DIR = Path(__file__).resolve().parent
_ENV_CACHE: Optional[Dict[str, str]] = None


# ---------------------------------------------------------------------------
# Yapılandırma (.env + ortam değişkenleri)
# ---------------------------------------------------------------------------


def _parse_env_file(path: Path) -> Dict[str, str]:
    """Basit `.env` ayrıştırıcı: `KEY=VALUE`, `#` yorumları, tırnaklar."""
    values: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def dotenv_values() -> Dict[str, str]:
    """Proje `.env` (ve varsa çalışma dizini `.env`) değerlerini döndürür."""
    global _ENV_CACHE
    if _ENV_CACHE is not None:
        return _ENV_CACHE
    merged: Dict[str, str] = {}
    seen = set()
    # Önce çalışma dizini, sonra proje dizini: proje `.env`'i önceliklidir.
    for candidate in (Path.cwd() / ".env", _PROJECT_DIR / ".env"):
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        merged.update(_parse_env_file(resolved))
    _ENV_CACHE = merged
    return merged


def get_setting(name: str, default: Optional[str] = None) -> Optional[str]:
    """Ayarları sırayla ortam değişkeni → `.env` → varsayılan olarak okur."""
    env_value = os.environ.get(name)
    if env_value is not None and env_value.strip() != "":
        return env_value.strip()
    file_value = dotenv_values().get(name)
    if file_value is not None and file_value.strip() != "":
        return file_value.strip()
    return default


# ---------------------------------------------------------------------------
# Hata tipleri
# ---------------------------------------------------------------------------


class UsageError(Exception):
    """Kullanım / yapılandırma hatası (çıkış kodu 2)."""


class ApiError(Exception):
    """API hata zarfı veya ağ/aktarım hatası (çıkış kodu 1)."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: Optional[int] = None,
        retryable: bool = False,
        details: Optional[Mapping[str, Any]] = None,
        request_id: Optional[str] = None,
        kind: str = "api",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = bool(retryable)
        self.details: Dict[str, Any] = dict(details or {})
        self.request_id = request_id
        self.kind = kind  # "api" | "network" | "protocol"

    def envelope(self) -> Dict[str, Any]:
        """API hata zarfı biçiminde sözlük döndürür."""
        return {
            "ok": False,
            "error": {
                "code": self.code,
                "message": self.message,
                "retryable": self.retryable,
                "details": self.details,
            },
            "request_id": self.request_id,
        }

    def format_human(self) -> str:
        """Hata zarfını insan dostu çok satırlı metne çevirir."""
        header = "API hatası" if self.kind == "api" else "Bağlantı hatası"
        line = f"{header}: {self.code}"
        if self.status is not None:
            line += f" (HTTP {self.status})"
        lines = [line, f"  mesaj      : {self.message}"]
        if self.retryable:
            lines.append("  retryable  : evet — aynı istek güvenle tekrar denenebilir")
        else:
            lines.append("  retryable  : hayır — isteği düzeltmeden tekrar denemeyin")
        if self.request_id:
            lines.append(f"  request_id : {self.request_id}")
        if self.details:
            lines.append(
                "  detaylar   : "
                + json.dumps(self.details, ensure_ascii=False, sort_keys=True)
            )
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# İstemci
# ---------------------------------------------------------------------------


class TGAPIClient:
    """TG AI Panel için `urllib.request` tabanlı ince istemci.

    Örnek:
        client = TGAPIClient()                       # TGAPI_URL / TGAPI_API_KEY
        print(client.health()["status"])
        job = client.create_upload({"file_path": "/tmp/a.bin", "dry_run": True})
        job = wait_for_job(client, job["id"], total_timeout=120)[0]
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        *,
        timeout: float = 60.0,
        user_agent: Optional[str] = None,
    ) -> None:
        self.base_url = (
            base_url or get_setting("TGAPI_URL", DEFAULT_BASE_URL) or DEFAULT_BASE_URL
        ).rstrip("/")
        self.api_key = api_key if api_key is not None else get_setting("TGAPI_API_KEY")
        self.timeout = float(timeout)
        self.user_agent = user_agent or f"{CLIENT_NAME}/{__version__}"
        self.last_request_id: Optional[str] = None

    # -- düşük seviye -------------------------------------------------------

    def _build_url(self, path: str, params: Optional[Mapping[str, Any]] = None) -> str:
        path = "/" + path.lstrip("/")
        url = self.base_url + path
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        return url

    def _raise_from_error_envelope(
        self,
        envelope: Mapping[str, Any],
        *,
        status: Optional[int],
        fallback_request_id: Optional[str],
    ) -> None:
        raw_error = envelope.get("error")
        if isinstance(raw_error, Mapping):
            details = raw_error.get("details")
            raise ApiError(
                code=str(raw_error.get("code") or f"HTTP_{status or 'ERROR'}"),
                message=str(raw_error.get("message") or "Bilinmeyen API hatası"),
                status=status,
                retryable=bool(raw_error.get("retryable", False)),
                details=details if isinstance(details, Mapping) else {},
                request_id=envelope.get("request_id") or fallback_request_id,
            )
        raise ApiError(
            code=f"HTTP_{status or 'ERROR'}",
            message=str(raw_error) if raw_error is not None else "Bilinmeyen API hatası",
            status=status,
            retryable=True,
            request_id=envelope.get("request_id") or fallback_request_id,
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        body: Optional[Mapping[str, Any]] = None,
        require_key: bool = True,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """İstek gönderir ve `{"ok": True, "data": ..., "request_id": ...}` döndürür.

        HTTP hataları, ağ hataları ve `ok: false` zarfları `ApiError` olarak
        yükseltilir. `require_key=False` yalnızca `/v1/health` gibi anahtarsız
        uçlar için kullanılır.
        """
        if require_key and not self.api_key:
            raise UsageError(
                "TGAPI_API_KEY bulunamadı. Ortam değişkeni olarak ayarlayın "
                "veya telegram-api/.env dosyasına ekleyin."
            )

        url = self._build_url(path, params)
        headers: Dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }
        if self.api_key:
            headers["X-API-Key"] = self.api_key

        data: Optional[bytes] = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"

        request = urllib.request.Request(
            url, data=data, headers=headers, method=method.upper()
        )
        effective_timeout = self.timeout if timeout is None else float(timeout)
        status: Optional[int] = None
        header_request_id: Optional[str] = None

        try:
            with urllib.request.urlopen(request, timeout=effective_timeout) as response:
                status = getattr(response, "status", None) or response.getcode()
                header_request_id = response.headers.get("X-Request-ID")
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            header_request_id = exc.headers.get("X-Request-ID") if exc.headers else None
            try:
                raw = exc.read()
            except Exception:  # pragma: no cover - savunma amaçlı
                raw = b""
            parsed: Any = None
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                parsed = None
            if isinstance(parsed, Mapping) and (
                "error" in parsed or parsed.get("ok") is False
            ):
                self._raise_from_error_envelope(
                    parsed, status=status, fallback_request_id=header_request_id
                )
            text = raw.decode("utf-8", "replace").strip()
            raise ApiError(
                code=f"HTTP_{status}",
                message=text[:500] if text else f"Sunucu HTTP {status} döndürdü",
                status=status,
                retryable=status >= 500,
                request_id=header_request_id,
            )
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise ApiError(
                code="CONNECTION_ERROR",
                message=(
                    f"{self.base_url} adresine bağlanılamadı: {reason}. "
                    "Sunucu ayakta mı? (`bash run.sh`; sağlık: GET /v1/health)"
                ),
                retryable=True,
                kind="network",
            ) from None
        except TimeoutError:
            raise ApiError(
                code="TIMEOUT",
                message=(
                    f"İstek {effective_timeout:.0f} sn içinde yanıtlanmadı: "
                    f"{method.upper()} {url}"
                ),
                retryable=True,
                kind="network",
            ) from None
        except OSError as exc:
            raise ApiError(
                code="CONNECTION_ERROR",
                message=(
                    f"{self.base_url} adresine bağlanılamadı: {exc}. "
                    "Sunucu ayakta mı? (`bash run.sh`)"
                ),
                retryable=True,
                kind="network",
            ) from None

        if not raw:
            raise ApiError(
                code="INVALID_RESPONSE",
                message=f"Sunucu boş yanıt döndürdü (HTTP {status})",
                status=status,
                retryable=True,
                request_id=header_request_id,
                kind="protocol",
            )
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            snippet = raw.decode("utf-8", "replace").strip()[:300]
            raise ApiError(
                code="INVALID_RESPONSE",
                message=f"Sunucu JSON olmayan yanıt döndürdü (HTTP {status}): {snippet!r}",
                status=status,
                retryable=True,
                request_id=header_request_id,
                kind="protocol",
            )

        if isinstance(parsed, Mapping) and "ok" in parsed:
            if parsed.get("ok") is False:
                self._raise_from_error_envelope(
                    parsed, status=status, fallback_request_id=header_request_id
                )
            request_id = parsed.get("request_id") or header_request_id
            self.last_request_id = request_id
            return {
                "ok": True,
                "data": parsed.get("data"),
                "request_id": request_id,
            }

        # Sözleşme dışı ham gövde: veri olarak kabul et (ileriye dönük tolerans).
        self.last_request_id = header_request_id
        return {"ok": True, "data": parsed, "request_id": header_request_id}

    # -- uçlar --------------------------------------------------------------

    def health(self) -> Dict[str, Any]:
        """`GET /v1/health` — anahtarsız sağlık bilgisi."""
        return self.request("GET", "/v1/health", require_key=False)["data"]

    def accounts(self) -> Dict[str, Any]:
        """`GET /v1/accounts` — hesap listesi."""
        return self.request("GET", "/v1/accounts")["data"]

    def account(self, account: str) -> Dict[str, Any]:
        """`GET /v1/accounts/{account}` — hesap profili (bağlanır)."""
        return self.request("GET", f"/v1/accounts/{_quote(account)}")["data"]

    def create_upload(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/uploads` — upload job'ı oluşturur (job döndürür)."""
        return self.request("POST", "/v1/uploads", body=body)["data"]

    def create_message(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/messages` — metin mesajı job'ı oluşturur (job döndürür)."""
        return self.request("POST", "/v1/messages", body=body)["data"]

    def job(self, job_id: str) -> Dict[str, Any]:
        """`GET /v1/jobs/{job_id}` — job durumu."""
        return self.request("GET", f"/v1/jobs/{_quote(job_id)}")["data"]

    def jobs(
        self,
        *,
        account: Optional[str] = None,
        status: Optional[str] = None,
        kind: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> Dict[str, Any]:
        """`GET /v1/jobs` — job listesi (filtreli)."""
        return self.request(
            "GET",
            "/v1/jobs",
            params={
                "account": account,
                "status": status,
                "kind": kind,
                "limit": limit,
                "offset": offset,
            },
        )["data"]

    def wait_job(self, job_id: str, timeout_seconds: int = 60) -> Dict[str, Any]:
        """`GET /v1/jobs/{job_id}/wait` — tek çağrıda terminal duruma kadar bekler.

        Dönen `data`: `{"job": <job>, "timed_out": <bool>}`. HTTP zaman aşımı,
        sunucunun bekleme süresinden biraz uzun tutulur.
        """
        timeout_seconds = int(timeout_seconds)
        http_timeout = max(self.timeout, timeout_seconds + 20.0)
        return self.request(
            "GET",
            f"/v1/jobs/{_quote(job_id)}/wait",
            params={"timeout_seconds": timeout_seconds},
            timeout=http_timeout,
        )["data"]

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        """`POST /v1/jobs/{job_id}/cancel` — işi iptal eder."""
        return self.request("POST", f"/v1/jobs/{_quote(job_id)}/cancel")["data"]

    def retry_job(self, job_id: str) -> Dict[str, Any]:
        """`POST /v1/jobs/{job_id}/retry` — failed/canceled işi yeniden dener."""
        return self.request("POST", f"/v1/jobs/{_quote(job_id)}/retry")["data"]

    def chats(
        self,
        *,
        account: Optional[str] = None,
        limit: Optional[int] = None,
        query: Optional[str] = None,
    ) -> Dict[str, Any]:
        """`GET /v1/chats` — diyalog listesi."""
        return self.request(
            "GET",
            "/v1/chats",
            params={"account": account, "limit": limit, "query": query},
        )["data"]

    def chat(self, chat: str, *, account: Optional[str] = None) -> Dict[str, Any]:
        """`GET /v1/chats/{chat}` — sohbet çözümle."""
        return self.request(
            "GET", f"/v1/chats/{_quote(chat)}", params={"account": account}
        )["data"]

    def messages(
        self,
        *,
        account: Optional[str] = None,
        chat: Optional[str] = None,
        limit: Optional[int] = None,
        offset_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """`GET /v1/messages` — mesaj listesi (salt okunur)."""
        return self.request(
            "GET",
            "/v1/messages",
            params={
                "account": account,
                "chat": chat,
                "limit": limit,
                "offset_id": offset_id,
            },
        )["data"]


def _quote(value: str) -> str:
    """Yol parçası için güvenli URL kaçışı."""
    return urllib.parse.quote(str(value), safe="")


# ---------------------------------------------------------------------------
# Bekleme yardımcıları
# ---------------------------------------------------------------------------


def wait_for_job(
    client: TGAPIClient,
    job_id: str,
    *,
    total_timeout: float = 1800.0,
    chunk: float = DEFAULT_WAIT_CHUNK_S,
) -> Tuple[Dict[str, Any], bool, Dict[str, Any]]:
    """Job terminal olana kadar `/v1/jobs/{id}/wait` çağrılarını döngüde yapar.

    `total_timeout` toplam bekleme bütçesidir (saniye); `0` veya negatif
    değer sınırsız demektir. Her HTTP çağrısı en fazla `chunk` (en çok 600)
    saniye bekler; sunucu `timed_out=true` döndürse bile bütçe varsa döngü
    devam eder.

    Döndürür: `(job, timed_out, last_data)` — `last_data`, son `/wait`
    yanıtının `data` alanıdır (`{"job": ..., "timed_out": ...}`).
    """
    chunk = float(min(max(chunk, 1.0), MAX_WAIT_CHUNK_S))
    unlimited = total_timeout is None or float(total_timeout) <= 0
    deadline = None if unlimited else time.monotonic() + float(total_timeout)
    job: Optional[Dict[str, Any]] = None
    last_data: Dict[str, Any] = {}
    timed_out = False

    while True:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0 and job is not None:
                timed_out = True
                break
            wait_for = int(max(1, min(chunk, remaining))) if remaining > 0 else 1
        else:
            wait_for = int(chunk)

        data = client.wait_job(job_id, timeout_seconds=wait_for)
        if isinstance(data, Mapping):
            last_data = dict(data)
            maybe_job = data.get("job")
            if isinstance(maybe_job, Mapping):
                job = dict(maybe_job)
            timed_out = bool(data.get("timed_out", False))
        if job is None:
            # /wait beklenmedik biçimde job döndürmediyse düz GET'e düş.
            job = client.job(job_id)
            last_data = {"job": job, "timed_out": timed_out}
        if job.get("status") in TERMINAL_STATUSES:
            timed_out = False
            break
        if deadline is not None and time.monotonic() >= deadline:
            timed_out = True
            break
        if not timed_out:
            # Sunucu terminal olmayan yanıtı timed_out=false ile döndürdüyse
            # sıkı döngüye girmemek için kısa bir nefes al.
            time.sleep(0.25)

    if job is None:  # pragma: no cover - savunma amaçlı
        job = client.job(job_id)
    return job, bool(timed_out), last_data


# ---------------------------------------------------------------------------
# CLI: gövde kurucular
# ---------------------------------------------------------------------------


def build_upload_body(args: argparse.Namespace) -> Dict[str, Any]:
    """`upload` komutunun argümanlarından `POST /v1/uploads` gövdesini kurar."""
    file_path = str(Path(args.path).expanduser().resolve())
    dry_run = bool(args.dry_run)
    target = args.target
    if not dry_run and not target:
        raise UsageError(
            "--target zorunlu (dry_run=true değilken). Test için: --target me"
        )
    if args.topic is not None and not target:
        raise UsageError("--topic verildiğinde --target de zorunludur")

    body: Dict[str, Any] = {"file_path": file_path}
    if args.account:
        body["account"] = args.account
    if target:
        body["target"] = target
    if args.topic is not None:
        body["topic"] = int(args.topic)
    if args.caption is not None:
        body["caption"] = args.caption
    if args.parse_mode:
        body["parse_mode"] = args.parse_mode
    if args.upload_as:
        body["as"] = args.upload_as
    if args.no_streaming:
        body["supports_streaming"] = False
    if args.thumbnail is not None:
        body["thumbnail"] = args.thumbnail
    if args.concurrency is not None:
        body["concurrency"] = int(args.concurrency)
    if args.part_size_kb is not None:
        body["part_size_kb"] = int(args.part_size_kb)
    if dry_run:
        body["dry_run"] = True
    if args.idempotency_key:
        body["idempotency_key"] = args.idempotency_key
    return body


def build_message_body(args: argparse.Namespace) -> Dict[str, Any]:
    """`send` komutunun argümanlarından `POST /v1/messages` gövdesini kurar."""
    body: Dict[str, Any] = {"target": args.target, "text": args.text}
    if args.account:
        body["account"] = args.account
    if args.topic is not None:
        body["topic"] = int(args.topic)
    if args.parse_mode:
        body["parse_mode"] = args.parse_mode
    if args.silent:
        body["silent"] = True
    if args.idempotency_key:
        body["idempotency_key"] = args.idempotency_key
    return body


# ---------------------------------------------------------------------------
# CLI: çıktı yardımcıları
# ---------------------------------------------------------------------------


def _emit_success(args: argparse.Namespace, client: TGAPIClient, data: Any) -> None:
    """Başarılı `data`'yı `--json` moduna göre yazdırır."""
    if args.json:
        envelope = {"ok": True, "data": data, "request_id": client.last_request_id}
        print(json.dumps(envelope, ensure_ascii=False))
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _emit_error(args: argparse.Namespace, error: ApiError) -> None:
    """Hata zarfını `--json` moduna göre yazdırır (stdout: JSON, stderr: metin)."""
    if args.json:
        print(json.dumps(error.envelope(), ensure_ascii=False))
    else:
        print(error.format_human(), file=sys.stderr)


def _note(message: str) -> None:
    print(message, file=sys.stderr)


def _job_outcome_exit(job: Mapping[str, Any], *, timed_out: bool = False) -> int:
    """Job sonucuna göre çıkış kodu: `done` → 0, diğerleri → 1."""
    if timed_out:
        return EXIT_API_ERROR
    return EXIT_OK if job.get("status") == "done" else EXIT_API_ERROR


def _describe_job_failure(job: Mapping[str, Any], *, timed_out: bool) -> str:
    """İnsan modunda iş başarısız/zaman aşımı notu üretir."""
    if timed_out:
        return (
            f"İş terminal duruma ulaşmadı; bekleme süresi doldu "
            f"(job={job.get('id')}, status={job.get('status')})."
        )
    error = job.get("error") if isinstance(job.get("error"), Mapping) else {}
    code = error.get("code") or "UNKNOWN"
    message = error.get("message") or "iş başarısız"
    retryable = " (retryable=true; `retry` ile yeniden denenebilir)" if error.get("retryable") else ""
    return f"İş tamamlanamadı: {job.get('status')} — {code}: {message}{retryable}"


# ---------------------------------------------------------------------------
# CLI: komutlar
# ---------------------------------------------------------------------------


def _configured_client(args: argparse.Namespace) -> TGAPIClient:
    base_url = getattr(args, "url", None) or None
    return TGAPIClient(base_url=base_url)


def cmd_health(args: argparse.Namespace, client: TGAPIClient) -> int:
    data = client.health()
    _emit_success(args, client, data)
    return EXIT_OK


def cmd_accounts(args: argparse.Namespace, client: TGAPIClient) -> int:
    if args.account:
        data = client.account(args.account)
    else:
        data = client.accounts()
    _emit_success(args, client, data)
    return EXIT_OK


def _finish_job_wait(
    args: argparse.Namespace, client: TGAPIClient, job: Mapping[str, Any]
) -> int:
    """`upload/send --wait` sonucunu yazdırır ve çıkış kodunu belirler."""
    _emit_success(args, client, job)
    status = job.get("status")
    if status == "done":
        return EXIT_OK
    timed_out = status not in TERMINAL_STATUSES
    if not args.json:
        _note(_describe_job_failure(job, timed_out=timed_out))
    return _job_outcome_exit(job, timed_out=timed_out)


def cmd_upload(args: argparse.Namespace, client: TGAPIClient) -> int:
    body = build_upload_body(args)
    job = client.create_upload(body)
    if not args.wait:
        _emit_success(args, client, job)
        return EXIT_OK
    if not isinstance(job, Mapping) or not job.get("id"):
        _emit_success(args, client, job)
        _note("Sunucu geçerli bir job döndürmedi; bekleme yapılamadı.")
        return EXIT_API_ERROR
    final_job, timed_out, _ = wait_for_job(
        client,
        str(job["id"]),
        total_timeout=float(args.wait_timeout),
    )
    if timed_out:
        # Bütçe doldu: son bilinen job'ı yazdır, hata notu düş.
        _emit_success(args, client, final_job)
        if not args.json:
            _note(_describe_job_failure(final_job, timed_out=True))
        return EXIT_API_ERROR
    return _finish_job_wait(args, client, final_job)


def cmd_send(args: argparse.Namespace, client: TGAPIClient) -> int:
    body = build_message_body(args)
    job = client.create_message(body)
    if not args.wait:
        _emit_success(args, client, job)
        return EXIT_OK
    if not isinstance(job, Mapping) or not job.get("id"):
        _emit_success(args, client, job)
        _note("Sunucu geçerli bir job döndürmedi; bekleme yapılamadı.")
        return EXIT_API_ERROR
    final_job, timed_out, _ = wait_for_job(
        client,
        str(job["id"]),
        total_timeout=float(args.wait_timeout),
    )
    if timed_out:
        _emit_success(args, client, final_job)
        if not args.json:
            _note(_describe_job_failure(final_job, timed_out=True))
        return EXIT_API_ERROR
    return _finish_job_wait(args, client, final_job)


def cmd_job(args: argparse.Namespace, client: TGAPIClient) -> int:
    _emit_success(args, client, client.job(args.job_id))
    return EXIT_OK


def cmd_wait(args: argparse.Namespace, client: TGAPIClient) -> int:
    data = client.wait_job(args.job_id, timeout_seconds=int(args.timeout))
    _emit_success(args, client, data)
    job = data.get("job") if isinstance(data, Mapping) else None
    if not isinstance(job, Mapping):
        return EXIT_API_ERROR
    timed_out = bool(data.get("timed_out")) or job.get("status") not in TERMINAL_STATUSES
    if job.get("status") == "done" and not timed_out:
        return EXIT_OK
    if not args.json:
        _note(_describe_job_failure(job, timed_out=timed_out))
    return EXIT_API_ERROR


def cmd_jobs(args: argparse.Namespace, client: TGAPIClient) -> int:
    data = client.jobs(
        account=args.account,
        status=args.status,
        kind=args.kind,
        limit=args.limit,
        offset=args.offset,
    )
    _emit_success(args, client, data)
    return EXIT_OK


def cmd_cancel(args: argparse.Namespace, client: TGAPIClient) -> int:
    _emit_success(args, client, client.cancel_job(args.job_id))
    return EXIT_OK


def cmd_retry(args: argparse.Namespace, client: TGAPIClient) -> int:
    _emit_success(args, client, client.retry_job(args.job_id))
    return EXIT_OK


def cmd_chats(args: argparse.Namespace, client: TGAPIClient) -> int:
    if args.chat:
        data = client.chat(args.chat, account=args.account)
    else:
        data = client.chats(account=args.account, limit=args.limit, query=args.query)
    _emit_success(args, client, data)
    return EXIT_OK


def cmd_messages(args: argparse.Namespace, client: TGAPIClient) -> int:
    data = client.messages(
        account=args.account,
        chat=args.chat,
        limit=args.limit,
        offset_id=args.offset_id,
    )
    _emit_success(args, client, data)
    return EXIT_OK


COMMANDS = {
    "health": cmd_health,
    "accounts": cmd_accounts,
    "upload": cmd_upload,
    "send": cmd_send,
    "job": cmd_job,
    "wait": cmd_wait,
    "jobs": cmd_jobs,
    "cancel": cmd_cancel,
    "retry": cmd_retry,
    "chats": cmd_chats,
    "messages": cmd_messages,
}


# ---------------------------------------------------------------------------
# CLI: argüman ayrıştırıcı
# ---------------------------------------------------------------------------


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    """Alt komutlarda da kabul edilen genel bayraklar (`--json`, `--url`).

    `default=argparse.SUPPRESS` sayesinde alt komutta verilmeyen bayrak, üst
    ayrıştırıcıda verilen değeri ezmez.
    """
    parser.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Yanıtı (hata zarfı dahil) tek satır JSON olarak stdout'a yazdır",
    )
    parser.add_argument(
        "--url",
        default=argparse.SUPPRESS,
        metavar="URL",
        help="API taban adresi (varsayılan: TGAPI_URL veya http://127.0.0.1:8099)",
    )


def build_parser() -> argparse.ArgumentParser:
    """CLI argüman ayrıştırıcısını kurar."""
    common = argparse.ArgumentParser(add_help=False)
    _add_common_flags(common)

    parser = argparse.ArgumentParser(
        prog="tgapi_client.py",
        description=(
            "TG AI Panel için bağımlılıksız Python istemcisi: sağlık, hesap, "
            "yükleme, mesaj, job, sohbet ve mesaj uçları."
        ),
        epilog=(
            "Örnekler:\n"
            "  tgapi_client.py health\n"
            "  tgapi_client.py accounts\n"
            "  tgapi_client.py upload --path /tmp/test.bin --dry-run --wait\n"
            "  tgapi_client.py upload --path /tmp/kucuk.txt --target me --caption 'merhaba' --wait\n"
            "  tgapi_client.py send --target me --text 'TGAPI smoke test' --wait\n"
            "  tgapi_client.py wait job_1a2b3c4d5e6f --timeout 60\n"
            "  tgapi_client.py jobs --status failed --limit 5\n"
            "  tgapi_client.py chats --limit 10 --query test\n"
            "  tgapi_client.py messages --chat me --limit 5\n"
            "\n"
            "Çıkış kodları: 0 başarılı, 1 API/ağ/iş hatası, 2 kullanım hatası.\n"
            "Ortam: TGAPI_URL (vars. http://127.0.0.1:8099), TGAPI_API_KEY (env veya .env)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Yanıtı (hata zarfı dahil) tek satır JSON olarak stdout'a yazdır",
    )
    parser.add_argument(
        "--url",
        default=None,
        metavar="URL",
        help="API taban adresi (varsayılan: TGAPI_URL veya http://127.0.0.1:8099)",
    )

    subparsers = parser.add_subparsers(
        dest="command", metavar="KOMUT", required=True
    )

    def add_sub(name: str, help_text: str) -> argparse.ArgumentParser:
        return subparsers.add_parser(
            name,
            parents=[common],
            help=help_text,
            description=help_text,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )

    # health
    p_health = add_sub("health", "Sağlık durumu (anahtarsız): GET /v1/health")
    p_health.set_defaults(func=cmd_health)

    # accounts
    p_accounts = add_sub(
        "accounts", "Hesap listesi (GET /v1/accounts) veya --account ile profil"
    )
    p_accounts.add_argument(
        "--account", metavar="HESAP", help="Profilini getir (GET /v1/accounts/{account})"
    )
    p_accounts.set_defaults(func=cmd_accounts)

    # upload
    p_upload = add_sub(
        "upload",
        "Dosya yükleme job'ı oluştur (POST /v1/uploads). Test için --dry-run kullanın.",
    )
    p_upload.add_argument(
        "--path", required=True, metavar="DOSYA",
        help="Yüklenecek yerel dosya (mutlak yol; izinli kök altında olmalı)",
    )
    p_upload.add_argument(
        "--target",
        metavar="HEDEF",
        help="Hedef sohbet: 'me', sayısal ID veya @kullanıcıadı (dry_run değilken zorunlu)",
    )
    p_upload.add_argument("--topic", type=int, metavar="N", help="Forum konu ID'si (target ile)")
    p_upload.add_argument("--caption", metavar="METİN", help="Mesaj başlığı (varsayılan boş)")
    p_upload.add_argument(
        "--as",
        dest="upload_as",
        choices=["auto", "video", "document"],
        metavar="{auto,video,document}",
        help="Gönderim türü (varsayılan: auto)",
    )
    p_upload.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_upload.add_argument(
        "--concurrency", type=int, metavar="1-32", help="Paralel parça sayısı (1..32; vars. 8)"
    )
    p_upload.add_argument(
        "--part-size-kb",
        type=int,
        choices=[128, 256, 512],
        metavar="{128,256,512}",
        help="Parça boyutu KiB (varsayılan 512)",
    )
    p_upload.add_argument(
        "--thumbnail",
        metavar="auto|none|YOL",
        help="Kapak: auto (varsayılan), none veya izinli kök altında JPG yolu",
    )
    p_upload.add_argument(
        "--no-streaming", action="store_true", help="supports_streaming=false gönder"
    )
    p_upload.add_argument(
        "--parse-mode", choices=["html", "md"], metavar="{html,md}", help="Caption ayrıştırma modu"
    )
    p_upload.add_argument(
        "--dry-run",
        action="store_true",
        help="Yükleme hızını ölç, mesaj gönderme (target gerekmez)",
    )
    p_upload.add_argument(
        "--idempotency-key",
        metavar="ANAHTAR",
        help="Tekrar gönderimi önleyen 1..128 karakterlik anahtar",
    )
    p_upload.add_argument(
        "--wait",
        action="store_true",
        help="Job terminal olana kadar /v1/jobs/{id}/wait ile bekle; son job'ı yazdır",
    )
    p_upload.add_argument(
        "--wait-timeout",
        type=float,
        default=1800.0,
        metavar="SN",
        help="--wait için toplam bekleme bütçesi (varsayılan 1800 sn; 0 = sınırsız)",
    )
    p_upload.set_defaults(func=cmd_upload)

    # send
    p_send = add_sub("send", "Metin mesajı gönder (POST /v1/messages)")
    p_send.add_argument(
        "--target", required=True, metavar="HEDEF",
        help="Hedef sohbet: 'me', sayısal ID veya @kullanıcıadı (testlerde: me)",
    )
    p_send.add_argument("--text", required=True, metavar="METİN", help="Mesaj metni")
    p_send.add_argument("--topic", type=int, metavar="N", help="Forum konu ID'si")
    p_send.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_send.add_argument(
        "--parse-mode", choices=["html", "md"], metavar="{html,md}", help="Metin ayrıştırma modu"
    )
    p_send.add_argument("--silent", action="store_true", help="Sessiz gönderim")
    p_send.add_argument(
        "--idempotency-key", metavar="ANAHTAR", help="Tekrar gönderimi önleyen anahtar"
    )
    p_send.add_argument(
        "--wait",
        action="store_true",
        help="Job terminal olana kadar bekle; son job'ı yazdır",
    )
    p_send.add_argument(
        "--wait-timeout",
        type=float,
        default=300.0,
        metavar="SN",
        help="--wait için toplam bekleme bütçesi (varsayılan 300 sn; 0 = sınırsız)",
    )
    p_send.set_defaults(func=cmd_send)

    # job
    p_job = add_sub("job", "Job durumu: GET /v1/jobs/{job_id}")
    p_job.add_argument("job_id", metavar="JOB_ID", help="Job ID'si (örn. job_1a2b3c4d5e6f)")
    p_job.set_defaults(func=cmd_job)

    # wait
    p_wait = add_sub(
        "wait",
        "Job terminal olana kadar bekle: GET /v1/jobs/{job_id}/wait (tek çağrı)",
    )
    p_wait.add_argument("job_id", metavar="JOB_ID", help="Job ID'si")
    p_wait.add_argument(
        "--timeout",
        type=int,
        default=60,
        metavar="SN",
        help="Sunucuda beklenecek en uzun süre, 0..600 sn (varsayılan 60)",
    )
    p_wait.set_defaults(func=cmd_wait)

    # jobs
    p_jobs = add_sub("jobs", "Job listesi: GET /v1/jobs")
    p_jobs.add_argument("--account", metavar="HESAP", help="Hesap filtresi")
    p_jobs.add_argument(
        "--status",
        choices=["queued", "running", "uploading", "sending", "done", "failed", "canceled"],
        metavar="DURUM",
        help="Durum filtresi",
    )
    p_jobs.add_argument(
        "--kind", choices=["upload", "send_message"], metavar="TÜR", help="İş türü filtresi"
    )
    p_jobs.add_argument("--limit", type=int, metavar="1-100", help="Sayfa boyutu (vars. 20)")
    p_jobs.add_argument("--offset", type=int, metavar="N", help="Başlangıç ofseti")
    p_jobs.set_defaults(func=cmd_jobs)

    # cancel
    p_cancel = add_sub("cancel", "Job iptal: POST /v1/jobs/{job_id}/cancel")
    p_cancel.add_argument("job_id", metavar="JOB_ID", help="Job ID'si")
    p_cancel.set_defaults(func=cmd_cancel)

    # retry
    p_retry = add_sub("retry", "Başarısız/iptal job'ı yeniden dene: POST /v1/jobs/{job_id}/retry")
    p_retry.add_argument("job_id", metavar="JOB_ID", help="Job ID'si")
    p_retry.set_defaults(func=cmd_retry)

    # chats
    p_chats = add_sub(
        "chats",
        "Sohbet listesi (GET /v1/chats) veya --chat ile tek sohbet çözümleme",
    )
    p_chats.add_argument("--account", metavar="HESAP", help="Hesap ID'si")
    p_chats.add_argument("--limit", type=int, metavar="N", help="Liste boyutu (vars. 30)")
    p_chats.add_argument("--query", metavar="METİN", help="Başlık/kullanıcı adı araması")
    p_chats.add_argument(
        "--chat", metavar="SOHBET", help="Tek sohbet çözümle (GET /v1/chats/{chat})"
    )
    p_chats.set_defaults(func=cmd_chats)

    # messages
    p_messages = add_sub("messages", "Mesaj listesi (salt okunur): GET /v1/messages")
    p_messages.add_argument(
        "--chat",
        required=True,
        metavar="SOHBET",
        help="Sohbet (zorunlu): 'me', sayısal ID veya @kullanıcıadı",
    )
    p_messages.add_argument("--account", metavar="HESAP", help="Hesap ID'si")
    p_messages.add_argument("--limit", type=int, metavar="N", help="Liste boyutu (vars. 20)")
    p_messages.add_argument("--offset-id", type=int, metavar="ID", help="Bu mesaj ID'sinden öncesi")
    p_messages.set_defaults(func=cmd_messages)

    return parser


# ---------------------------------------------------------------------------
# Giriş noktası
# ---------------------------------------------------------------------------


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI giriş noktası; çıkış kodunu döndürür."""
    parser = build_parser()
    args = parser.parse_args(argv)
    json_mode = bool(getattr(args, "json", False))
    if not hasattr(args, "func"):
        parser.print_help()
        return EXIT_USAGE

    try:
        client = _configured_client(args)
        return int(args.func(args, client))
    except UsageError as exc:
        if json_mode:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": {
                            "code": "USAGE_ERROR",
                            "message": str(exc),
                            "retryable": False,
                            "details": {},
                        },
                        "request_id": None,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(f"Kullanım hatası: {exc}", file=sys.stderr)
            print(
                "İpucu: `python tgapi_client.py --help` veya "
                "`python tgapi_client.py <komut> --help`",
                file=sys.stderr,
            )
        return EXIT_USAGE
    except ApiError as exc:
        _emit_error(args, exc)
        return EXIT_API_ERROR
    except KeyboardInterrupt:
        _note("İptal edildi (Ctrl-C).")
        return EXIT_API_ERROR
    except BrokenPipeError:  # pragma: no cover - `| head` gibi kullanımlar
        return EXIT_OK
    except Exception as exc:  # pragma: no cover - beklenmeyen hata
        if os.environ.get("TGAPI_DEBUG"):
            import traceback

            traceback.print_exc()
        if json_mode:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": {
                            "code": "CLIENT_ERROR",
                            "message": f"{type(exc).__name__}: {exc}",
                            "retryable": False,
                            "details": {},
                        },
                        "request_id": None,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(f"Beklenmeyen hata: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_API_ERROR


if __name__ == "__main__":
    sys.exit(main())
