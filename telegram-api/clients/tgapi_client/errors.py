"""Kullanıcı dostu hata sınıfları ve mesaj biçimleri."""

from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional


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
