"""MCP araç şemaları için ortak yardımcılar."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..hints import MAX_WAIT_SECONDS


def schema(
    properties: Dict[str, Any], required: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Kök `inputSchema` nesnesini üretir (`additionalProperties: false`)."""
    result: Dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        result["required"] = list(required)
    return result


ACCOUNT_PROP = {
    "type": "string",
    "description": "Hesap ID'si (örn. 'test'). Verilmezse sunucunun varsayılan hesabı kullanılır.",
}

ACCOUNT_REQUIRED_PROP = {
    "type": "string",
    "description": "Hesap ID'si (zorunlu; örn. 'test').",
}

WAIT_SECONDS_PROP = {
    "type": "number",
    "minimum": 0,
    "maximum": MAX_WAIT_SECONDS,
    "description": (
        "0'dan büyükse iş terminal (done/failed/canceled) olana kadar en fazla "
        "bu kadar saniye beklenir ve sonuç {'job': ..., 'timed_out': bool} olur; "
        "0 veya yoksa yalnızca job oluşturulur ve hemen döner."
    ),
}
