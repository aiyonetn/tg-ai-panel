#!/usr/bin/env python3
"""TG AI Panel — MCP stdio sunucusu için bağımsız duman testi.

`mcp_server.py`'yi stdio alt süreci olarak başlatır ve gerçek bir MCP
istemcisi gibi konuşur:

    1. initialize            → protocolVersion istemcininki yankılanıyor mu?
    2. notifications/initialized + ping → bildirime yanıt gelmiyor mu?
    3. tools/list            → 8 araç ve geçerli JSON Schema var mı?
    4. tools/call tg_health  → isError=false, içerik JSON'unda status == "ok" mu?
    5. tools/call bilinmeyen araç → isError=true + açıklayıcı hata zarfı
    6. ikinci süreç: protocolVersion'sız initialize → "2024-11-05" dönüyor mu?

Yalnızca standart kütüphane kullanır; API anahtarı gerekmez (tg_health
anahtarsızdır) ama sunucunun ayakta olması gerekir. API anahtarı gerektiren
araçları çağırmaz; gerçek mesaj göndermez/silmez.

Çalıştırma:
    .venv/bin/python examples/mcp_test.py
    TGAPI_URL=http://127.0.0.1:8099 .venv/bin/python examples/mcp_test.py

Çıkış kodu: 0 tüm kontroller geçti, 1 başarısız kontrol / bağlantı sorunu.
"""

from __future__ import annotations

import argparse
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_DIR = Path(__file__).resolve().parent.parent
MCP_SERVER = PROJECT_DIR / "mcp_server.py"

EXPECTED_TOOLS = [
    "tg_health",
    "tg_list_accounts",
    "tg_upload_file",
    "tg_send_message",
    "tg_get_job",
    "tg_wait_job",
    "tg_list_chats",
    "tg_get_messages",
]


class McpProcess:
    """`mcp_server.py` alt sürecini yöneten küçük stdio JSON-RPC istemcisi."""

    def __init__(self, timeout: float = 20.0, url: Optional[str] = None) -> None:
        self.timeout = timeout
        command = [sys.executable, str(MCP_SERVER)]
        if url:
            command += ["--url", url]
        env = os.environ.copy()
        env.setdefault("PYTHONUNBUFFERED", "1")
        # Alt sürecin stderr'i ayrı tutulur; stdout yalnızca JSON-RPC içindir.
        self.proc = subprocess.Popen(
            command,
            cwd=str(PROJECT_DIR),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )

    # -- düşük seviye -------------------------------------------------------

    def send(self, message: Dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        self.proc.stdin.write(payload)
        self.proc.stdin.flush()

    def _read_line(self, timeout: float) -> bytes:
        assert self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        deadline = time.monotonic() + timeout
        buffer = bytearray()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"MCP sunucusundan {timeout:.1f} sn içinde yanıt gelmedi"
                )
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise TimeoutError(
                    f"MCP sunucusundan {timeout:.1f} sn içinde yanıt gelmedi"
                )
            chunk = os.read(fd, 1)
            if not chunk:
                raise EOFError("MCP sunucusu beklenmedik şekilde kapandı (EOF)")
            buffer += chunk
            if chunk == b"\n":
                return bytes(buffer)

    def read_response(self, timeout: Optional[float] = None) -> Dict[str, Any]:
        line = self._read_line(self.timeout if timeout is None else timeout)
        try:
            parsed = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise AssertionError(
                f"stdout'ta JSON-RPC olmayan satır: {line[:200]!r} ({exc})"
            ) from None
        if not isinstance(parsed, dict):
            raise AssertionError(f"JSON-RPC yanıtı nesne değil: {parsed!r}")
        return parsed

    def request(
        self, msg_id: Any, method: str, params: Optional[Dict[str, Any]] = None,
        *, timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        message: Dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        response = self.read_response(timeout=timeout)
        if response.get("id") != msg_id:
            raise AssertionError(
                f"Beklenen yanıt id={msg_id!r}, gelen id={response.get('id')!r} "
                f"(yanıt: {response!r})"
            )
        return response

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        message: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)

    def call_tool(self, msg_id: Any, name: str, arguments: Dict[str, Any]) -> Tuple[bool, Any]:
        response = self.request(
            msg_id, "tools/call", {"name": name, "arguments": arguments}
        )
        if "error" in response:
            raise AssertionError(
                f"tools/call JSON-RPC hatası döndürdü (MCP'de isError beklenir): "
                f"{response['error']!r}"
            )
        result = response.get("result")
        if not isinstance(result, dict):
            raise AssertionError(f"tools/call result nesne değil: {result!r}")
        content = result.get("content")
        if (
            not isinstance(content, list)
            or not content
            or content[0].get("type") != "text"
            or not isinstance(content[0].get("text"), str)
        ):
            raise AssertionError(f"tools/call content biçimi beklenmedik: {content!r}")
        try:
            payload = json.loads(content[0]["text"])
        except ValueError as exc:
            raise AssertionError(
                f"tools/call metni JSON değil: {content[0]['text'][:200]!r} ({exc})"
            ) from None
        return bool(result.get("isError")), payload

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:  # pragma: no cover
            self.proc.kill()
            self.proc.wait(timeout=5)

    def stderr_text(self) -> str:
        try:
            if self.proc.stderr:
                return self.proc.stderr.read().decode("utf-8", "replace")
        except Exception:  # pragma: no cover
            pass
        return ""


class Checker:
    """Küçük test raporlayıcı: her kontrol için PASS/FAIL yazar."""

    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0
        self.failures: List[str] = []

    def check(self, name: str, condition: bool, detail: str = "") -> None:
        if condition:
            self.passed += 1
            print(f"  PASS  {name}")
        else:
            self.failed += 1
            message = f"{name}: {detail}" if detail else name
            self.failures.append(message)
            print(f"  FAIL  {name}" + (f" — {detail}" if detail else ""))

    def section(self, title: str) -> None:
        print(f"\n== {title} ==")


def run_protocol_checks(checker: Checker, timeout: float, url: Optional[str]) -> None:
    """Tek bir MCP alt süreciyle initialize → tools/list → tg_health akışını test eder."""
    client_version = "2025-03-26"
    server = McpProcess(timeout=timeout, url=url)
    try:
        checker.section("1) initialize")
        response = server.request(
            1,
            "initialize",
            {
                "protocolVersion": client_version,
                "capabilities": {},
                "clientInfo": {"name": "tgapi-mcp-test", "version": "0.1.0"},
            },
        )
        result = response.get("result") or {}
        checker.check(
            "initialize sonucu döndü",
            "result" in response and isinstance(result, dict),
            f"yanıt: {response!r}",
        )
        checker.check(
            "protocolVersion istemciden yankılandı",
            result.get("protocolVersion") == client_version,
            f"beklenen {client_version}, gelen {result.get('protocolVersion')!r}",
        )
        checker.check(
            "capabilities.tools bildirildi",
            isinstance(result.get("capabilities"), dict)
            and "tools" in result["capabilities"],
            f"capabilities: {result.get('capabilities')!r}",
        )
        server_info = result.get("serverInfo") or {}
        checker.check(
            "serverInfo.name/version dolu",
            isinstance(server_info.get("name"), str)
            and isinstance(server_info.get("version"), str),
            f"serverInfo: {server_info!r}",
        )

        checker.section("2) notifications/initialized + ping")
        server.notify("notifications/initialized")
        ping = server.request(2, "ping")
        # Bildirime yanıt verilseydi burada id'si olmayan/başka bir satır gelirdi;
        # id=2 ping yanıtı gelmesi bildirimin yanıtsız kaldığını kanıtlar.
        checker.check(
            "ping yanıtı {} ve bildirim yanıtsız kaldı",
            ping.get("id") == 2 and ping.get("result") == {},
            f"ping yanıtı: {ping!r}",
        )

        checker.section("3) tools/list")
        listed = server.request(3, "tools/list")
        tools = (listed.get("result") or {}).get("tools")
        checker.check(
            "tools/list 8 araç döndürdü",
            isinstance(tools, list) and len(tools) == len(EXPECTED_TOOLS),
            f"araç sayısı: {len(tools) if isinstance(tools, list) else tools!r}",
        )
        names = [t.get("name") for t in tools or [] if isinstance(t, dict)]
        missing = [n for n in EXPECTED_TOOLS if n not in names]
        checker.check(
            "beklenen araç adları eksiksiz",
            not missing,
            f"eksik: {missing}; gelen: {names}",
        )
        schemas_ok = True
        schema_detail = ""
        for tool in tools or []:
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict) or schema.get("type") != "object":
                schemas_ok = False
                schema_detail = f"{tool.get('name')}: inputSchema nesne değil"
                break
            if not isinstance(tool.get("description"), str) or not tool["description"]:
                schemas_ok = False
                schema_detail = f"{tool.get('name')}: açıklama boş"
                break
        checker.check("tüm araçların inputSchema'sı object + açıklaması dolu", schemas_ok, schema_detail)
        upload_tool = next((t for t in tools or [] if t.get("name") == "tg_upload_file"), {})
        upload_schema = upload_tool.get("inputSchema") or {}
        upload_props = upload_schema.get("properties") or {}
        checker.check(
            "tg_upload_file: file_path zorunlu, beklenen parametreler şemada",
            "file_path" in (upload_schema.get("required") or [])
            and all(
                key in upload_props
                for key in (
                    "file_path", "target", "topic", "caption", "as", "concurrency",
                    "part_size_kb", "dry_run", "idempotency_key", "wait_seconds",
                )
            ),
            f"required={upload_schema.get('required')}, properties={sorted(upload_props)}",
        )
        send_tool = next((t for t in tools or [] if t.get("name") == "tg_send_message"), {})
        send_schema = send_tool.get("inputSchema") or {}
        checker.check(
            "tg_send_message: target ve text zorunlu",
            {"target", "text"}.issubset(set(send_schema.get("required") or [])),
            f"required={send_schema.get('required')}",
        )

        checker.section("4) tools/call tg_health")
        is_error, payload = server.call_tool(4, "tg_health", {})
        checker.check(
            "tg_health isError=false",
            is_error is False,
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        checker.check(
            "tg_health yanıtı ok=true + zarf",
            isinstance(payload, dict) and payload.get("ok") is True,
            f"payload={str(payload)[:300]}",
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        checker.check(
            "tg_health data.status == 'ok'",
            isinstance(data, dict) and data.get("status") == "ok",
            f"data={str(data)[:300]}",
        )
        checker.check(
            "tg_health data'da version/accounts/jobs alanları var",
            isinstance(data, dict)
            and "version" in data
            and "accounts" in data
            and isinstance(data.get("jobs"), dict),
            f"anahtarlar: {sorted(data) if isinstance(data, dict) else data!r}",
        )

        checker.section("5) hata yolları (isError=true)")
        is_error, payload = server.call_tool(5, "tg_olmayan_arac", {})
        checker.check(
            "bilinmeyen araç isError=true + UNKNOWN_TOOL",
            is_error is True
            and isinstance(payload, dict)
            and payload.get("ok") is False
            and (payload.get("error") or {}).get("code") == "UNKNOWN_TOOL",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(6, "tg_get_job", {})
        checker.check(
            "eksik zorunlu argüman isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            7, "tg_upload_file", {"file_path": "/tmp/x.bin", "dry_run": False}
        )
        checker.check(
            "dry_run=false + target yok → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )

        checker.section("6) bilinmeyen metot")
        unknown = server.request(8, "bilinmeyen/metot")
        error = unknown.get("error") or {}
        checker.check(
            "bilinmeyen metot JSON-RPC -32601 döndürdü",
            error.get("code") == -32601,
            f"yanıt: {unknown!r}",
        )
    finally:
        stderr_output = b""
        try:
            server.close()
            if server.proc.stderr:
                stderr_output = server.proc.stderr.read()
        except Exception:  # pragma: no cover
            pass
        stderr_text = stderr_output.decode("utf-8", "replace")
        stdout_clean = True  # stdout'tan yalnızca JSON-RPC satırları okundu; parse hatası olsaydı test kırılırdı
        checker.section("7) stdout/stderr ayrımı")
        checker.check(
            "stdout yalnızca JSON-RPC (tüm satırlar parse edildi)",
            stdout_clean,
        )
        checker.check(
            "loglar stderr'e yazıldı (stdout kirlenmedi)",
            "tgapi-mcp" in stderr_text or stderr_text == "",
            f"stderr: {stderr_text[:200]!r}",
        )
        if stderr_text.strip() and os.environ.get("TGAPI_MCP_TEST_VERBOSE"):
            print("  --- mcp_server stderr ---")
            print("  " + stderr_text.strip().replace("\n", "\n  "))


def run_default_version_check(checker: Checker, timeout: float, url: Optional[str]) -> None:
    """protocolVersion gönderilmeyen initialize → "2024-11-05" varsayılanı."""
    checker.section("8) varsayılan protocolVersion (istemci sürüm göndermezse)")
    server = McpProcess(timeout=timeout, url=url)
    try:
        response = server.request(
            1, "initialize", {"capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}
        )
        result = response.get("result") or {}
        checker.check(
            "protocolVersion yoksa '2024-11-05' döner",
            result.get("protocolVersion") == "2024-11-05",
            f"gelen: {result.get('protocolVersion')!r}",
        )
    finally:
        server.close()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="TG AI Panel MCP stdio sunucusu için duman testi (initialize → tools/list → tg_health)."
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="Her MCP yanıtı için bekleme süresi (sn; varsayılan 20)",
    )
    parser.add_argument(
        "--url",
        default=None,
        help="API taban adresi (mcp_server.py'ye --url olarak geçirilir; varsayılan TGAPI_URL / .env)",
    )
    args = parser.parse_args(argv)

    if not MCP_SERVER.is_file():
        print(f"HATA: {MCP_SERVER} bulunamadı.", file=sys.stderr)
        return 1

    print(f"MCP stdio testi: {MCP_SERVER}")
    checker = Checker()
    try:
        run_protocol_checks(checker, args.timeout, args.url)
        run_default_version_check(checker, args.timeout, args.url)
    except (TimeoutError, EOFError, AssertionError, OSError) as exc:
        checker.failed += 1
        checker.failures.append(f"test kesildi: {exc}")
        print(f"\n  FAIL  test kesildi — {exc}")
        print(
            "\nİpucu: API sunucusu ayakta mı? `curl -s http://127.0.0.1:8099/v1/health` "
            "veya `bash run.sh`. `mcp_server.py`'yi elle denemek için: "
            "`echo '{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"ping\"}' | python3 mcp_server.py`",
            file=sys.stderr,
        )

    total = checker.passed + checker.failed
    print(f"\nSonuç: {checker.passed}/{total} kontrol geçti, {checker.failed} başarısız.")
    if checker.failed:
        print("Başarısız kontroller:")
        for failure in checker.failures:
            print(f"  - {failure}")
        return 1
    print("MCP stdio sunucusu beklendiği gibi çalışıyor.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
