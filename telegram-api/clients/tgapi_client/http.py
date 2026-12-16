"""`urllib.request` tabanlı ince HTTP istemcisi."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Mapping, Optional

from .errors import ApiError, UsageError
from .settings import CLIENT_NAME, DEFAULT_BASE_URL, __version__, get_setting
from .sse import SSEMixin


def _quote(value: str) -> str:
    """Yol parçası için güvenli URL kaçışı."""
    return urllib.parse.quote(str(value), safe="")


class TGAPIClient(SSEMixin):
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
        topic: Optional[int] = None,
    ) -> Dict[str, Any]:
        """`GET /v1/messages` — mesaj listesi (salt okunur).

        `topic` verilirse sohbet forum grubu olmalıdır ve yalnızca o konunun
        mesajları döner (`NOT_A_FORUM` / `TOPIC_NOT_FOUND` olası API hataları).
        """
        return self.request(
            "GET",
            "/v1/messages",
            params={
                "account": account,
                "chat": chat,
                "limit": limit,
                "offset_id": offset_id,
                "topic": topic,
            },
        )["data"]

    def search(
        self,
        q: str,
        *,
        account: Optional[str] = None,
        chat: Optional[str] = None,
        topic: Optional[int] = None,
        limit: Optional[int] = None,
        offset_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """`GET /v1/search` — sohbetlerde/sohbette/forum konusunda mesaj arar (salt okunur).

        `chat` verilmezse tüm sohbetlerde (global) arar; `chat`+`topic` yalnızca
        forum gruplarında geçerlidir (değilse `NOT_A_FORUM`).
        """
        return self.request(
            "GET",
            "/v1/search",
            params={
                "q": q,
                "account": account,
                "chat": chat,
                "topic": topic,
                "limit": limit,
                "offset_id": offset_id,
            },
        )["data"]

    def precheck_upload(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/uploads/precheck` — mükerrer yükleme ön kontrolü (salt okunur, job oluşturmaz)."""
        return self.request("POST", "/v1/uploads/precheck", body=body)["data"]

    def create_download(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/downloads` — indirme job'ı oluşturur (202 job döndürür)."""
        return self.request("POST", "/v1/downloads", body=body)["data"]

    def create_forward(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/forward` — iletme (Telegram forward) job'ı oluşturur (202 job döndürür)."""
        return self.request("POST", "/v1/forward", body=body)["data"]

    def create_album(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/albums` — albüm/çoklu dosya job'ı oluşturur (202 job döndürür)."""
        return self.request("POST", "/v1/albums", body=body)["data"]

    def topics(
        self,
        chat: str,
        *,
        account: Optional[str] = None,
        limit: Optional[int] = None,
        q: Optional[str] = None,
    ) -> Dict[str, Any]:
        """`GET /v1/chats/{chat}/topics` — forum konu listesi (salt okunur)."""
        params: Dict[str, Any] = {"account": account, "limit": limit}
        if q is not None and str(q).strip():
            params["q"] = str(q)
        return self.request(
            "GET", f"/v1/chats/{_quote(chat)}/topics", params=params
        )["data"]

    def topic(
        self, chat: str, topic_id: int, *, account: Optional[str] = None
    ) -> Dict[str, Any]:
        """`GET /v1/chats/{chat}/topics/{topic_id}` — tek forum konusu."""
        return self.request(
            "GET",
            f"/v1/chats/{_quote(chat)}/topics/{_quote(str(int(topic_id)))}",
            params={"account": account},
        )["data"]

    # -- webhook'lar (REST; MCP aracı yok) ----------------------------------

    def webhooks(self) -> Dict[str, Any]:
        """`GET /v1/webhooks` — kayıtlı webhook'lar (secret gizli)."""
        return self.request("GET", "/v1/webhooks")["data"]

    def create_webhook(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/webhooks` — webhook kaydı; `secret` yalnız bu yanıtta düz metin döner."""
        return self.request("POST", "/v1/webhooks", body=body)["data"]

    def webhook(self, webhook_id: str) -> Dict[str, Any]:
        """`GET /v1/webhooks/{webhook_id}` — tek webhook (secret gizli)."""
        return self.request("GET", f"/v1/webhooks/{_quote(webhook_id)}")["data"]

    def update_webhook(
        self, webhook_id: str, body: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """`PATCH /v1/webhooks/{webhook_id}` — güncelle (`enabled:false` = devre dışı; DELETE yok)."""
        return self.request(
            "PATCH", f"/v1/webhooks/{_quote(webhook_id)}", body=body
        )["data"]

    def test_webhook(self, webhook_id: str) -> Dict[str, Any]:
        """`POST /v1/webhooks/{webhook_id}/test` — `webhook.test` olayı ile tek deneme POST atar."""
        return self.request(
            "POST", f"/v1/webhooks/{_quote(webhook_id)}/test"
        )["data"]

    def webhook_deliveries(
        self, webhook_id: str, *, limit: Optional[int] = None
    ) -> Dict[str, Any]:
        """`GET /v1/webhooks/{webhook_id}/deliveries` — son teslimat kayıtları."""
        return self.request(
            "GET",
            f"/v1/webhooks/{_quote(webhook_id)}/deliveries",
            params={"limit": limit},
        )["data"]

    # -- hesap yaşam döngüsü ve login (REST) ---------------------------------

    def create_account(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/accounts` — hesap ekler (yeni session yolu opsiyonel)."""
        return self.request("POST", "/v1/accounts", body=body)["data"]

    def remove_account(
        self, account: str, *, delete_session: bool = False
    ) -> Dict[str, Any]:
        """`POST /v1/accounts/{account}/remove` — hesabı kaldırır."""
        return self.request(
            "POST",
            f"/v1/accounts/{_quote(account)}/remove",
            body={"delete_session": bool(delete_session)},
        )["data"]

    def account_status(self, account: str) -> Dict[str, Any]:
        """`GET /v1/accounts/{account}/status` — canlı hesap durumu."""
        return self.request(
            "GET", f"/v1/accounts/{_quote(account)}/status"
        )["data"]

    def login_send_code(
        self, account: str, *, phone: Optional[str] = None
    ) -> Dict[str, Any]:
        """`POST /v1/accounts/{account}/login/send-code` — login kodu gönderir."""
        body: Dict[str, Any] = {}
        if phone is not None:
            body["phone"] = phone
        return self.request(
            "POST",
            f"/v1/accounts/{_quote(account)}/login/send-code",
            body=body,
        )["data"]

    def login_verify(
        self,
        account: str,
        code: str,
        password: Optional[str] = None,
    ) -> Dict[str, Any]:
        """`POST /v1/accounts/{account}/login/verify` — kodu (ve 2FA parolasını) doğrular."""
        body: Dict[str, Any] = {"code": code}
        if password is not None:
            body["password"] = password
        return self.request(
            "POST",
            f"/v1/accounts/{_quote(account)}/login/verify",
            body=body,
        )["data"]

    def login_qr_start(self, account: str) -> Dict[str, Any]:
        """`POST /v1/accounts/{account}/login/qr/start` — QR login başlatır."""
        return self.request(
            "POST", f"/v1/accounts/{_quote(account)}/login/qr/start"
        )["data"]

    def login_qr_status(self, account: str, login_id: str) -> Dict[str, Any]:
        """`GET /v1/accounts/{account}/login/qr/{login_id}` — QR login durumu."""
        return self.request(
            "GET",
            f"/v1/accounts/{_quote(account)}/login/qr/{_quote(login_id)}",
        )["data"]

    def logout(self, account: str) -> Dict[str, Any]:
        """`POST /v1/accounts/{account}/logout` — Telegram oturumunu kapatır."""
        return self.request(
            "POST", f"/v1/accounts/{_quote(account)}/logout"
        )["data"]

    # -- mesaj eylemleri (senkron REST) ---------------------------------------

    def edit_message(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/messages/edit` — mesaj metnini düzenler."""
        return self.request("POST", "/v1/messages/edit", body=body)["data"]

    def delete_message(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/messages/delete` — mesajı siler (geri alınamaz)."""
        return self.request("POST", "/v1/messages/delete", body=body)["data"]

    def react_message(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/messages/react` — reaction ekler veya temizler."""
        return self.request("POST", "/v1/messages/react", body=body)["data"]

    def bulk_forward(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/forward/bulk` — 1..50 öğeli toplu forward job'ları oluşturur."""
        return self.request("POST", "/v1/forward/bulk", body=body)["data"]

    # -- sohbet yönetimi (REST) ----------------------------------------------

    def join_chat(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/chats/join` — davet/ID/kullanıcıadı ile sohbete katılır."""
        return self.request("POST", "/v1/chats/join", body=body)["data"]

    def leave_chat(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/chats/leave` — sohbetten ayrılır."""
        return self.request("POST", "/v1/chats/leave", body=body)["data"]

    def chat_participants(
        self,
        chat: str,
        *,
        account: Optional[str] = None,
        limit: Optional[int] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        """`GET /v1/chats/{chat}/participants` — katılımcıları listeler/arar."""
        params: Dict[str, Any] = {}
        if account is not None:
            params["account"] = account
        if limit is not None:
            params["limit"] = limit
        if search is not None:
            params["search"] = search
        return self.request(
            "GET",
            f"/v1/chats/{_quote(chat)}/participants",
            params=params,
        )["data"]

    def create_chat_invite(
        self, chat: str, body: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """`POST /v1/chats/{chat}/invite` — davet linki oluşturur."""
        return self.request(
            "POST",
            f"/v1/chats/{_quote(chat)}/invite",
            body=body,
        )["data"]

    def create_topic(self, chat: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/chats/{chat}/topics` — forum konusu oluşturur."""
        return self.request(
            "POST",
            f"/v1/chats/{_quote(chat)}/topics",
            body=body,
        )["data"]

    def update_topic(
        self, chat: str, topic_id: int, body: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """`PATCH /v1/chats/{chat}/topics/{topic_id}` — forum konusunu günceller."""
        return self.request(
            "PATCH",
            f"/v1/chats/{_quote(chat)}/topics/{_quote(topic_id)}",
            body=body,
        )["data"]

    def pin_message(self, chat: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /v1/chats/{chat}/pin` — mesajı sabitler veya sabitten kaldırır."""
        return self.request(
            "POST",
            f"/v1/chats/{_quote(chat)}/pin",
            body=body,
        )["data"]
