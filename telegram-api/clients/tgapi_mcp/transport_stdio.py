"""stdio taşıması: satır başına JSON veya Content-Length çerçeveleme.

stdout'a yalnızca JSON-RPC mesajları yazılır; tüm loglar stderr'e gider.
"""

from __future__ import annotations

import json
import sys
from typing import Any, BinaryIO, List, Optional, Tuple

from .server import MCPServer, jsonrpc_error, log


class MessageParseError(Exception):
    """Girdi çerçevesi/JSON ayrıştırma hatası."""


class MessageReader:
    """stdio akışından JSON-RPC mesajı okur: satır başına JSON veya Content-Length."""

    def __init__(self, stream: BinaryIO) -> None:
        self.stream = stream

    def _readline(self) -> bytes:
        try:
            return self.stream.readline()
        except (OSError, ValueError) as exc:
            raise MessageParseError(f"stdin okunamadı: {exc}") from None

    def _read_exact(self, length: int) -> bytes:
        chunks: List[bytes] = []
        remaining = length
        while remaining > 0:
            chunk = self.stream.read(remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def read(self) -> Tuple[Optional[Any], str]:
        """Sıradaki mesajı `(nesne, çerçeveleme)` olarak döndürür; EOF'ta `(None, ...)`."""
        while True:
            line = self._readline()
            if not line:
                return None, "newline"
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith(b"content-length:"):
                try:
                    length = int(stripped.split(b":", 1)[1].strip())
                except (IndexError, ValueError):
                    raise MessageParseError(
                        f"geçersiz Content-Length başlığı: {stripped!r}"
                    ) from None
                if length < 0 or length > 32 * 1024 * 1024:
                    raise MessageParseError(f"geçersiz Content-Length değeri: {length}")
                # Kalan başlıkları boş satıra kadar tüket.
                while True:
                    header = self._readline()
                    if not header or not header.strip():
                        break
                payload = self._read_exact(length)
                if len(payload) != length:
                    raise MessageParseError(
                        f"eksik gövde: {length} bayt bekleniyordu, {len(payload)} geldi"
                    )
                try:
                    return json.loads(payload.decode("utf-8")), "content-length"
                except (ValueError, UnicodeDecodeError) as exc:
                    raise MessageParseError(f"geçersiz JSON: {exc}") from None
            try:
                return json.loads(stripped.decode("utf-8")), "newline"
            except (ValueError, UnicodeDecodeError) as exc:
                raise MessageParseError(f"geçersiz JSON: {exc}") from None


def write_message(stream: BinaryIO, payload: Any, framing: str = "newline") -> None:
    """JSON-RPC yanıtını stdout'a yazar (satır başına JSON veya Content-Length)."""
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    data = text.encode("utf-8")
    if framing == "content-length":
        stream.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii"))
        stream.write(data)
    else:
        stream.write(data + b"\n")
    stream.flush()


def serve_stdio(
    server: MCPServer,
    *,
    in_stream: Optional[BinaryIO] = None,
    out_stream: Optional[BinaryIO] = None,
) -> int:
    """stdin/stdout üzerinden MCP JSON-RPC döngüsü çalıştırır; çıkış kodunu döndürür."""
    input_stream = in_stream if in_stream is not None else sys.stdin.buffer
    output_stream = out_stream if out_stream is not None else sys.stdout.buffer
    reader = MessageReader(input_stream)

    key_state = "var" if server.client.api_key else "YOK (yalnızca tg_health çalışır)"
    log(
        f"{server.server_name} {server.server_version} stdio MCP sunucusu hazır — "
        f"API: {server.client.base_url} — TGAPI_API_KEY: {key_state}"
    )

    while True:
        try:
            message, framing = reader.read()
        except MessageParseError as exc:
            log(f"girdi hatası: {exc}")
            try:
                write_message(
                    output_stream,
                    jsonrpc_error(None, -32700, f"Parse error: {exc}"),
                    "newline",
                )
            except (BrokenPipeError, OSError):
                return 0
            continue
        if message is None:
            break
        try:
            response = server.handle_message(message)
        except Exception as exc:  # pragma: no cover - savunma amaçlı
            log(f"mesaj işlenirken beklenmeyen hata: {type(exc).__name__}: {exc}")
            response = jsonrpc_error(
                None, -32603, f"Internal error: {type(exc).__name__}: {exc}"
            )
        if response is not None:
            try:
                write_message(output_stream, response, framing)
            except (BrokenPipeError, OSError):
                return 0
    log("stdin kapandı; çıkılıyor")
    return 0
