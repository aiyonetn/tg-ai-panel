"""Job olayları / SSE tüketici."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterator, Mapping, Optional

from .errors import ApiError, UsageError


def _quote(value: str) -> str:
    """Yol parçası için güvenli URL kaçışı."""
    return urllib.parse.quote(str(value), safe="")


class SSEMixin:
    """`GET /v1/jobs/{job_id}/events` SSE akışı tüketicisi."""

    def job_events(
        self,
        job_id: str,
        *,
        timeout_seconds: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> Iterator[str]:
        """`GET /v1/jobs/{job_id}/events` — SSE akışını satır satır üretir.

        `text/event-stream` yanıtındaki satırları (`event: ...`, `data: ...`,
        boş satır, `: ping` yorumları) olduğu gibi döndürür; akış sunucu
        tarafından kapatılınca biter. HTTP hataları `ApiError` yükseltir.
        """
        if not self.api_key:
            raise UsageError(
                "TGAPI_API_KEY bulunamadı. Ortam değişkeni olarak ayarlayın "
                "veya telegram-api/.env dosyasına ekleyin."
            )
        params = (
            {"timeout_seconds": int(timeout_seconds)}
            if timeout_seconds is not None
            else None
        )
        url = self._build_url(f"/v1/jobs/{_quote(job_id)}/events", params)
        headers = {
            "Accept": "text/event-stream",
            "User-Agent": self.user_agent,
            "X-API-Key": self.api_key,
        }
        request = urllib.request.Request(url, headers=headers, method="GET")
        base_timeout = self.timeout if timeout is None else float(timeout)
        # Sunucu akışı `timeout_seconds` sonunda kapatır; HTTP okuma zaman aşımı
        # bundan uzun tutulur ki normal kapanış hata gibi görünmesin.
        read_timeout = max(base_timeout, float(timeout_seconds or 0) + 20.0)
        try:
            response = urllib.request.urlopen(request, timeout=read_timeout)
        except urllib.error.HTTPError as exc:
            status = exc.code
            fallback = exc.headers.get("X-Request-ID") if exc.headers else None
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
                    parsed, status=status, fallback_request_id=fallback
                )
            text = raw.decode("utf-8", "replace").strip()
            raise ApiError(
                code=f"HTTP_{status}",
                message=text[:500] if text else f"Sunucu HTTP {status} döndürdü",
                status=status,
                retryable=status >= 500,
                request_id=fallback,
            )
        except urllib.error.URLError as exc:
            raise ApiError(
                code="CONNECTION_ERROR",
                message=(
                    f"{self.base_url} adresine bağlanılamadı: "
                    f"{getattr(exc, 'reason', exc)}. Sunucu ayakta mı? "
                    "(`bash run.sh`; sağlık: GET /v1/health)"
                ),
                retryable=True,
                kind="network",
            ) from None
        except TimeoutError:
            raise ApiError(
                code="TIMEOUT",
                message=f"SSE bağlantısı {read_timeout:.0f} sn içinde açılamadı: {url}",
                retryable=True,
                kind="network",
            ) from None
        try:
            for raw_line in response:
                yield raw_line.decode("utf-8", "replace").rstrip("\r\n")
        except (TimeoutError, OSError) as exc:
            raise ApiError(
                code="TIMEOUT",
                message=f"SSE akışı okunurken bağlantı kesildi: {exc}",
                retryable=True,
                kind="network",
            ) from None
        finally:
            try:
                response.close()
            except Exception:  # pragma: no cover
                pass
