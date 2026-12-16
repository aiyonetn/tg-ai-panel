"""MCP stdio sunucusu testleri: `mcp_server.py` alt süreç olarak (CONTRACT §6).

Kapsam: initialize → notifications/initialized → ping → tools/list (8 araç) →
tg_health / tg_list_accounts / tg_get_messages (salt okunur) → geçersiz araç ve
eksik parametre hataları (`isError=true`). Gerçek mesaj gönderilmez, silme yoktur.

`mcp_server.py` yoksa veya canlı API yoksa skip + not (QA-RAPORU.md).
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from qa_helpers import REQUEST_ID_RE

pytestmark = [pytest.mark.integration]

REPO_ROOT = Path(__file__).resolve().parent.parent
MCP_SERVER = REPO_ROOT / "mcp_server.py"
EXAMPLES_MCP_TEST = REPO_ROOT / "examples" / "mcp_test.py"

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


class McpStdioClient:
    """`mcp_server.py` alt sürecini satır-başına JSON-RPC ile yöneten küçük istemci."""

    def __init__(self, *, url: str, api_key: str, timeout: float = 20.0) -> None:
        self.timeout = timeout
        env = os.environ.copy()
        env["TGAPI_URL"] = url
        env["TGAPI_API_KEY"] = api_key
        env["PYTHONIOENCODING"] = "utf-8"
        self.proc = subprocess.Popen(
            [sys.executable, str(MCP_SERVER)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(REPO_ROOT),
            env=env,
        )
        self._responses: queue.Queue = queue.Queue()
        self._stderr_lines: list[str] = []
        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._reader.start()
        self._err_reader = threading.Thread(target=self._read_stderr, daemon=True)
        self._err_reader.start()
        self._next_id = 0

    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        for raw in iter(self.proc.stdout.readline, b""):
            line = raw.strip()
            if not line:
                continue
            try:
                self._responses.put(json.loads(line.decode("utf-8")))
            except Exception as exc:  # pragma: no cover - teşhis için
                self._responses.put({"_parse_error": f"{exc}: {line[:200]!r}"})

    def _read_stderr(self) -> None:
        assert self.proc.stderr is not None
        for raw in iter(self.proc.stderr.readline, b""):
            self._stderr_lines.append(raw.decode("utf-8", "replace").rstrip())

    def stderr_text(self) -> str:
        return "\n".join(self._stderr_lines[-40:])

    def send(self, obj: dict) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def notify(self, method: str, params: dict | None = None) -> None:
        msg: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)

    def request(self, method: str, params: dict | None = None, *, timeout: float | None = None) -> dict:
        self._next_id += 1
        rid = self._next_id
        msg: dict = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        deadline = time.time() + (timeout or self.timeout)
        while time.time() < deadline:
            remaining = max(0.05, deadline - time.time())
            try:
                incoming = self._responses.get(timeout=remaining)
            except queue.Empty:
                break
            if incoming.get("_parse_error"):
                pytest.fail(f"MCP stdout'ta JSON olmayan çıktı: {incoming['_parse_error']}\nstderr:\n{self.stderr_text()}")
            # Bildirimleri (id'siz) atla
            if "id" not in incoming:
                continue
            if incoming.get("id") != rid:
                pytest.fail(f"Beklenmeyen JSON-RPC yanıt id'si: {incoming.get('id')} != {rid}: {incoming}")
            return incoming
        pytest.fail(
            f"MCP {method} yanıtı {timeout or self.timeout:.0f} sn içinde gelmedi; "
            f"süreç yaşıyor={self.proc.poll() is None}; stderr:\n{self.stderr_text()}"
        )

    def call_tool(self, name: str, arguments: dict | None = None, *, timeout: float | None = None) -> dict:
        resp = self.request(
            "tools/call",
            {"name": name, "arguments": arguments if arguments is not None else {}},
            timeout=timeout,
        )
        assert "error" not in resp, f"tools/call {name} JSON-RPC hatası döndürdü: {resp['error']}"
        result = resp.get("result")
        assert isinstance(result, dict), f"tools/call {name} result dict değil: {resp}"
        return result

    def tool_payload(self, result: dict) -> dict:
        """MCP `content:[{type:'text',text:<JSON>}]` içeriğini ayrıştırır."""
        content = result.get("content")
        assert isinstance(content, list) and content, f"content boş değil olmalı: {result}"
        text_chunks = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        assert text_chunks, f"content içinde type=text yok: {result}"
        text = "\n".join(text_chunks)
        try:
            return json.loads(text)
        except ValueError:
            pytest.fail(f"araç içeriği JSON değil: {text[:400]!r}")

    def close(self) -> None:
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=3)


@pytest.fixture(scope="module")
def mcp(base_url, server_ready, api_key):
    if not MCP_SERVER.is_file():
        pytest.skip("mcp_server.py yok; MCP stdio testleri atlandı")
    client = McpStdioClient(url=base_url, api_key=api_key)
    try:
        init = client.request(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "tgapi-qa", "version": "0.1.0"},
            },
        )
        assert "result" in init, f"initialize hata döndürdü: {init}"
        client.notify("notifications/initialized")
        client._init_result = init["result"]  # type: ignore[attr-defined]
        yield client
    finally:
        client.close()


# ---------------------------------------------------------------------------
# initialize / ping / tools/list
# ---------------------------------------------------------------------------
def test_mcp_initialize_result(mcp):
    result = mcp._init_result
    assert isinstance(result, dict), f"initialize result: {result!r}"
    assert result.get("protocolVersion") in ("2024-11-05", "2025-03-26"), f"protocolVersion: {result.get('protocolVersion')!r}"
    server_info = result.get("serverInfo") or {}
    assert server_info.get("name") == "tg-ai-panel", f"serverInfo: {server_info}"
    assert server_info.get("version") == "0.1.0", f"serverInfo: {server_info}"
    caps = result.get("capabilities") or {}
    assert isinstance(caps, dict) and "tools" in caps, f"capabilities.tools yok: {caps}"


def test_mcp_ping(mcp):
    resp = mcp.request("ping")
    assert "error" not in resp, f"ping hatası: {resp}"
    assert isinstance(resp.get("result"), dict), f"ping result: {resp}"


def test_mcp_tools_list_has_eight_tools_with_schemas(mcp):
    resp = mcp.request("tools/list")
    assert "error" not in resp, f"tools/list hatası: {resp}"
    result = resp["result"]
    tools = result.get("tools")
    assert isinstance(tools, list), f"tools list değil: {result}"
    names = [t.get("name") for t in tools]
    assert len(tools) == 8, f"8 araç beklendi, gelen {len(tools)}: {names}"
    assert names == EXPECTED_TOOLS or sorted(names) == sorted(EXPECTED_TOOLS), f"araç adları: {names}"
    assert len(set(names)) == 8, f"araç adları benzersiz değil: {names}"
    by_name = {t["name"]: t for t in tools}
    for name, tool in by_name.items():
        assert isinstance(tool.get("description"), str) and tool["description"], f"{name}: açıklama yok"
        schema = tool.get("inputSchema")
        assert isinstance(schema, dict), f"{name}: inputSchema yok"
        assert schema.get("type") == "object", f"{name}: inputSchema.type object değil: {schema}"
        assert isinstance(schema.get("properties", {}), dict)
    # Zorunlu parametreler şemada görünmeli
    upload_schema = by_name["tg_upload_file"]["inputSchema"]
    assert "file_path" in upload_schema.get("properties", {}), f"tg_upload_file.file_path şemada yok: {upload_schema}"
    assert "file_path" in (upload_schema.get("required") or []), "tg_upload_file: file_path required değil"
    send_schema = by_name["tg_send_message"]["inputSchema"]
    for req in ("target", "text"):
        assert req in send_schema.get("properties", {}), f"tg_send_message.{req} şemada yok"
        assert req in (send_schema.get("required") or []), f"tg_send_message: {req} required değil"
    job_schema = by_name["tg_get_job"]["inputSchema"]
    assert "job_id" in job_schema.get("properties", {}), f"tg_get_job.job_id şemada yok: {job_schema}"
    assert "job_id" in (job_schema.get("required") or []), "tg_get_job: job_id required değil"
    assert by_name["tg_health"]["inputSchema"].get("properties", {}) == {} or not by_name["tg_health"]["inputSchema"].get("required"), (
        "tg_health parametre gerektirmemeli"
    )


# ---------------------------------------------------------------------------
# tools/call — başarılı salt okunur çağrılar
# ---------------------------------------------------------------------------
def test_mcp_tg_health_call(mcp):
    result = mcp.call_tool("tg_health", {})
    assert result.get("isError") in (False, None), f"tg_health hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_health zarfı: {payload}"
    assert isinstance(payload.get("request_id"), str) and payload["request_id"], f"request_id yok: {payload}"
    data = payload.get("data")
    assert isinstance(data, dict), f"tg_health data: {data!r}"
    assert data.get("status") == "ok", f"tg_health status: {data.get('status')!r}"
    assert data.get("version") == "0.1.0", f"tg_health version: {data.get('version')!r}"
    assert data.get("aes_backend") == "cryptg", f"tg_health aes_backend: {data.get('aes_backend')!r}"
    assert data.get("default_account") == "test"
    for key in ("time", "uptime_s", "cryptg", "accounts", "jobs"):
        assert key in data, f"tg_health data.{key} yok: {sorted(data)}"


def test_mcp_tg_list_accounts_call(mcp, run_token):
    # run_token parametresi sadece bu testin koşuya ait olduğunu belirtir; mesaj/mutation yok.
    result = mcp.call_tool("tg_list_accounts", {})
    assert result.get("isError") in (False, None), f"tg_list_accounts hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_list_accounts zarfı: {payload}"
    data = payload.get("data")
    assert isinstance(data, dict), f"tg_list_accounts data: {data!r}"
    items = data.get("items")
    assert isinstance(items, list) and items, f"hesap listesi boş: {data!r}"
    ids = [item.get("id") for item in items]
    assert "test" in ids, f"test hesabı listede yok: {ids}"
    serialized = json.dumps(data, ensure_ascii=False).lower()
    assert "phone" not in serialized, "tg_list_accounts telefon alanı sızdırıyor"


def test_mcp_tg_get_messages_call(mcp):
    result = mcp.call_tool("tg_get_messages", {"account": "test", "chat": "me", "limit": 3})
    assert result.get("isError") in (False, None), f"tg_get_messages hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_get_messages zarfı: {payload}"
    data = payload.get("data")
    assert isinstance(data, dict), f"tg_get_messages data: {data!r}"
    items = data.get("items")
    assert isinstance(items, list), f"tg_get_messages.items list değil: {data!r}"
    assert len(items) <= 3, f"limit=3 aşıldı: {len(items)}"
    for item in items:
        assert isinstance(item, dict) and "id" in item and "text" in item, f"mesaj öğesi: {item!r}"


def test_mcp_tg_get_job_unknown_is_error(mcp):
    """Bilinmeyen job: API 404 NOT_FOUND -> araç isError=true + hata zarfı."""
    result = mcp.call_tool("tg_get_job", {"job_id": "job_qa_yok_000000"})
    assert result.get("isError") is True, f"bilinmeyen job isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code") == "NOT_FOUND", f"error: {err!r}"
    assert isinstance(payload.get("request_id"), str) and payload["request_id"]


# ---------------------------------------------------------------------------
# tools/call — hata durumları (isError=true)
# ---------------------------------------------------------------------------
def test_mcp_unknown_tool_is_error(mcp):
    result = mcp.call_tool("tg_nonexistent_tool", {})
    assert result.get("isError") is True, f"bilinmeyen araç isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"bilinmeyen araç zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code"), f"error.code yok: {payload}"
    assert "UNKNOWN_TOOL" in str(err.get("code")) or "TOOL" in str(err.get("code")), f"error.code: {err.get('code')!r}"


@pytest.mark.parametrize(
    "tool,arguments",
    [
        ("tg_get_job", {}),
        ("tg_upload_file", {}),
        ("tg_send_message", {}),
        ("tg_send_message", {"target": "me"}),
        ("tg_get_messages", {}),
    ],
)
def test_mcp_missing_required_params_is_error(mcp, tool, arguments):
    result = mcp.call_tool(tool, arguments)
    assert result.get("isError") is True, f"{tool} eksik parametre isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"{tool} hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict), f"{tool} error dict değil: {payload}"
    assert isinstance(err.get("code"), str) and err["code"], f"{tool} error.code yok: {err}"
    assert isinstance(err.get("message"), str) and err["message"], f"{tool} error.message yok: {err}"
    assert "request_id" in payload, f"{tool} hata zarfında request_id yok: {payload}"


def test_mcp_invalid_argument_type_is_error(mcp):
    """Yanlış tip (limit: 'abc') -> isError=true; sunucuya zarar vermez."""
    result = mcp.call_tool("tg_get_messages", {"chat": "me", "limit": "abc"})
    assert result.get("isError") is True, f"geçersiz limit isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False
    assert isinstance(payload.get("error", {}).get("code"), str)


def test_mcp_upload_missing_file_does_not_create_job(mcp):
    """tg_upload_file eksik/olmayan dosya: isError=true; job oluşmamaz, mesaj gitmez."""
    result = mcp.call_tool("tg_upload_file", {"file_path": "/tmp/qa_mcp_olmayan_dosya_zzz.bin", "dry_run": True})
    assert result.get("isError") is True, f"olmayan dosya isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    code = (payload.get("error") or {}).get("code")
    assert code in ("FILE_NOT_FOUND", "PATH_NOT_ALLOWED", "VALIDATION_ERROR"), f"error.code: {code!r}"


# ---------------------------------------------------------------------------
# examples/mcp_test.py (api-docs'un bağımsız duman testi) — salt okunur çağrılar
# ---------------------------------------------------------------------------
def test_examples_mcp_test_script(base_url, server_ready, api_key):
    if not EXAMPLES_MCP_TEST.is_file():
        pytest.skip("examples/mcp_test.py yok; atlandı")
    env = os.environ.copy()
    env["TGAPI_URL"] = base_url
    env["TGAPI_API_KEY"] = api_key
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(EXAMPLES_MCP_TEST)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 0, (
        f"examples/mcp_test.py başarısız (exit {proc.returncode}):\nstdout:\n{proc.stdout[-1500:]}\nstderr:\n{proc.stderr[-1500:]}"
    )
