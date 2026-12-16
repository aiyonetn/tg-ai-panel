"""MCP stdio sunucusu testleri: `python -m clients.tgapi_mcp` alt süreç olarak (CONTRACT §6 + §10.5 + §11–§19).

Kapsam: initialize → notifications/initialized → ping → tools/list (**46 araç**:
mevcut 14 + hesap/mesaj/forward/chat admin/job/webhook araçları) → tg_health /
tg_list_accounts / tg_get_messages (salt okunur) → tg_get_messages `topic`
filtresi → tg_list_topics (forum listesi, `q`, forum olmayan sohbette hata) →
tg_search (global `Regular Show`, chat+topic `Eileen` → msg 256; boş `q` hata) →
tg_precheck_upload (salt okunur grup taraması; msg 256 caption → `exists=true`;
forum olmayan + topic → hata) → şema alanları (`tg_send_message` /
`tg_upload_file` `reply_to_message_id`, `tg_upload_file` `precheck`,
`tg_search`/`tg_precheck_upload`/`tg_download`/`tg_forward`/`tg_send_album`
parametreleri; `tg_send_album` `items` 1..10 + `target` zorunlu, öğe şeması) →
`tg_forward` doğrulama hataları (target/kaynak eksik, ikisi birlikte,
`drop_media_captions` + `hide_author=false`; `isError=true`; canlı mesaj
oluşturulmaz) → `tg_send_album` doğrulama hataları (items yok/boş/11+,
öğede file_path eksik/boş, geçersiz `as`/`topic`/`part_size_kb`/`concurrency`,
target yok; `isError=true`; canlı mesaj oluşturulmaz) → geçersiz araç ve eksik
parametre hataları (`isError=true`).
Gerçek mesaj GÖNDERİLMEZ, gerçek download/send/forward/album MCP çağrısı yapılmaz,
silme yoktur; tüm araç çağrıları salt okunurdur (GET / precheck) ve `test`
hesabıyla sınırlıdır.

`clients/tgapi_mcp` paketi yoksa veya canlı API yoksa skip + not (QA-RAPORU.md).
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

REPO_ROOT = Path(__file__).resolve().parents[3]
MCP_SERVER = REPO_ROOT / "clients" / "tgapi_mcp" / "__main__.py"
EXAMPLES_MCP_TEST = REPO_ROOT / "examples" / "mcp" / "mcp_test.py"

EXPECTED_TOOLS = [
    "tg_health",
    "tg_list_accounts",
    "tg_upload_file",
    "tg_send_message",
    "tg_get_job",
    "tg_wait_job",
    "tg_list_chats",
    "tg_get_messages",
    "tg_list_topics",
    "tg_search",
    "tg_precheck_upload",
    "tg_download",
    "tg_forward",
    "tg_send_album",
    "tg_get_account",
    "tg_add_account",
    "tg_remove_account",
    "tg_account_status",
    "tg_login_send_code",
    "tg_login_verify",
    "tg_login_qr_start",
    "tg_login_qr_status",
    "tg_logout",
    "tg_edit_message",
    "tg_delete_message",
    "tg_react_message",
    "tg_bulk_forward",
    "tg_get_chat",
    "tg_join_chat",
    "tg_leave_chat",
    "tg_list_participants",
    "tg_create_invite",
    "tg_create_topic",
    "tg_get_topic",
    "tg_update_topic",
    "tg_pin_message",
    "tg_list_jobs",
    "tg_cancel_job",
    "tg_retry_job",
    "tg_job_events",
    "tg_list_webhooks",
    "tg_create_webhook",
    "tg_get_webhook",
    "tg_update_webhook",
    "tg_test_webhook",
    "tg_list_webhook_deliveries",
]


class McpStdioClient:
    """`python -m clients.tgapi_mcp` alt sürecini satır-başına JSON-RPC ile yöneten küçük istemci."""

    def __init__(self, *, url: str, api_key: str, timeout: float = 20.0) -> None:
        self.timeout = timeout
        env = os.environ.copy()
        env["TGAPI_URL"] = url
        env["TGAPI_API_KEY"] = api_key
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(REPO_ROOT), env.get("PYTHONPATH")])
        )
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "clients.tgapi_mcp"],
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
        pytest.skip("clients/tgapi_mcp paketi yok; MCP stdio testleri atlandı")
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


def test_mcp_tools_list_has_46_tools_with_schemas(mcp):
    """CONTRACT: `tools/list` 46 araç döner (mevcut 14 + yeni 32; benzersiz adlar + şemalar)."""
    resp = mcp.request("tools/list")
    assert "error" not in resp, f"tools/list hatası: {resp}"
    result = resp["result"]
    tools = result.get("tools")
    assert isinstance(tools, list), f"tools list değil: {result}"
    names = [t.get("name") for t in tools]
    assert len(tools) == 46, f"46 araç beklendi, gelen {len(tools)}: {names}"
    assert names == EXPECTED_TOOLS or sorted(names) == sorted(EXPECTED_TOOLS), f"araç adları: {names}"
    assert len(set(names)) == 46, f"araç adları benzersiz değil: {names}"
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
    # CONTRACT §10.5: tg_list_topics (chat zorunlu; account/limit/q opsiyonel)
    topics_schema = by_name["tg_list_topics"]["inputSchema"]
    topics_props = topics_schema.get("properties") or {}
    assert "chat" in topics_props, f"tg_list_topics.chat şemada yok: {topics_schema}"
    assert "chat" in (topics_schema.get("required") or []), "tg_list_topics: chat required değil"
    assert set(topics_schema.get("required") or []) == {"chat"}, (
        f"tg_list_topics yalnız chat zorunlu olmalı: {topics_schema.get('required')!r}"
    )
    for opt in ("account", "limit", "q"):
        assert opt in topics_props, f"tg_list_topics.{opt} şemada yok: {sorted(topics_props)}"
        assert opt not in (topics_schema.get("required") or []), f"tg_list_topics.{opt} opsiyonel olmalı"
    topics_limit = topics_props["limit"]
    assert topics_limit.get("type") == "integer", f"tg_list_topics.limit: {topics_limit}"
    assert (topics_limit.get("minimum"), topics_limit.get("maximum")) == (1, 100), (
        f"tg_list_topics.limit 1..100 olmalı: {topics_limit}"
    )
    assert topics_props["q"].get("type") == "string", f"tg_list_topics.q: {topics_props['q']}"
    # CONTRACT §10.5: tg_get_messages `topic` parametresi (opsiyonel, integer >= 1)
    messages_schema = by_name["tg_get_messages"]["inputSchema"]
    messages_props = messages_schema.get("properties") or {}
    assert "topic" in messages_props, f"tg_get_messages.topic şemada yok: {sorted(messages_props)}"
    assert "topic" not in (messages_schema.get("required") or []), "tg_get_messages.topic opsiyonel olmalı"
    message_topic = messages_props["topic"]
    assert message_topic.get("type") == "integer", f"tg_get_messages.topic tipi: {message_topic}"
    assert message_topic.get("minimum") == 1, f"tg_get_messages.topic minimum 1 olmalı: {message_topic}"
    assert "chat" in (messages_schema.get("required") or []), "tg_get_messages: chat required değil"
    # CONTRACT §13 + §17: tg_search (q zorunlu 1..200; chat/topic/limit/offset_id/account opsiyonel)
    search_schema = by_name["tg_search"]["inputSchema"]
    search_props = search_schema.get("properties") or {}
    assert search_schema.get("required") == ["q"], f"tg_search yalnız q zorunlu olmalı: {search_schema.get('required')!r}"
    assert "q" in search_props and search_props["q"].get("type") == "string", f"tg_search.q: {search_props.get('q')!r}"
    assert (search_props["q"].get("minLength"), search_props["q"].get("maxLength")) == (1, 200), (
        f"tg_search.q 1..200 olmalı: {search_props['q']}"
    )
    for opt in ("chat", "topic", "limit", "offset_id", "account"):
        assert opt in search_props, f"tg_search.{opt} şemada yok: {sorted(search_props)}"
        assert opt not in (search_schema.get("required") or []), f"tg_search.{opt} opsiyonel olmalı"
    assert search_props["topic"].get("type") == "integer" and search_props["topic"].get("minimum") == 1, (
        f"tg_search.topic: {search_props['topic']}"
    )
    assert (search_props["limit"].get("minimum"), search_props["limit"].get("maximum")) == (1, 100), (
        f"tg_search.limit 1..100 olmalı: {search_props['limit']}"
    )
    # CONTRACT §14.1 + §17: tg_precheck_upload (file_path + target zorunlu; topic/caption/hash/scan_limit/account opsiyonel)
    pre_schema = by_name["tg_precheck_upload"]["inputSchema"]
    pre_props = pre_schema.get("properties") or {}
    assert set(pre_schema.get("required") or []) == {"file_path", "target"}, (
        f"tg_precheck_upload required file_path+target olmalı: {pre_schema.get('required')!r}"
    )
    for req in ("file_path", "target"):
        assert req in pre_props, f"tg_precheck_upload.{req} şemada yok: {sorted(pre_props)}"
    for opt in ("topic", "caption", "hash", "scan_limit", "account"):
        assert opt in pre_props, f"tg_precheck_upload.{opt} şemada yok: {sorted(pre_props)}"
        assert opt not in (pre_schema.get("required") or []), f"tg_precheck_upload.{opt} opsiyonel olmalı"
    assert (pre_props["scan_limit"].get("minimum"), pre_props["scan_limit"].get("maximum")) == (1, 200), (
        f"tg_precheck_upload.scan_limit 1..200 olmalı: {pre_props['scan_limit']}"
    )
    assert pre_props["topic"].get("type") == "integer" and pre_props["topic"].get("minimum") == 1, (
        f"tg_precheck_upload.topic: {pre_props['topic']}"
    )
    assert pre_props["hash"].get("type") == "string", f"tg_precheck_upload.hash: {pre_props['hash']}"
    # CONTRACT §15 + §17: tg_download (dest_dir zorunlu; kaynak message_link VEYA chat+message_id; wait_seconds)
    dl_schema = by_name["tg_download"]["inputSchema"]
    dl_props = dl_schema.get("properties") or {}
    assert set(dl_schema.get("required") or []) == {"dest_dir"}, (
        f"tg_download yalnız dest_dir zorunlu olmalı: {dl_schema.get('required')!r}"
    )
    for opt in ("message_link", "chat", "message_id", "filename", "account", "idempotency_key", "wait_seconds"):
        assert opt in dl_props, f"tg_download.{opt} şemada yok: {sorted(dl_props)}"
        assert opt not in (dl_schema.get("required") or []), f"tg_download.{opt} opsiyonel olmalı"
    assert dl_props["message_link"].get("type") == "string", f"tg_download.message_link: {dl_props['message_link']}"
    assert dl_props["message_id"].get("type") == "integer" and dl_props["message_id"].get("minimum") == 1, (
        f"tg_download.message_id: {dl_props['message_id']}"
    )
    # CONTRACT §18: tg_forward (target zorunlu; message_link VEYA chat+message_id; topic/hide_author/
    # drop_media_captions/account/idempotency_key/wait_seconds opsiyonel)
    fwd_schema = by_name["tg_forward"]["inputSchema"]
    fwd_props = fwd_schema.get("properties") or {}
    assert set(fwd_schema.get("required") or []) == {"target"}, (
        f"tg_forward yalnız target zorunlu olmalı: {fwd_schema.get('required')!r}"
    )
    for opt in (
        "message_link",
        "chat",
        "message_id",
        "topic",
        "hide_author",
        "drop_media_captions",
        "account",
        "idempotency_key",
        "wait_seconds",
    ):
        assert opt in fwd_props, f"tg_forward.{opt} şemada yok: {sorted(fwd_props)}"
        assert opt not in (fwd_schema.get("required") or []), f"tg_forward.{opt} opsiyonel olmalı"
    assert fwd_props["target"].get("type") == "string", f"tg_forward.target: {fwd_props['target']}"
    assert fwd_props["message_link"].get("type") == "string", f"tg_forward.message_link: {fwd_props['message_link']}"
    assert fwd_props["chat"].get("type") == "string", f"tg_forward.chat: {fwd_props['chat']}"
    assert fwd_props["message_id"].get("type") == "integer" and fwd_props["message_id"].get("minimum") == 1, (
        f"tg_forward.message_id: {fwd_props['message_id']}"
    )
    assert fwd_props["topic"].get("type") == "integer" and fwd_props["topic"].get("minimum") == 1, (
        f"tg_forward.topic: {fwd_props['topic']}"
    )
    assert fwd_props["hide_author"].get("type") == "boolean", f"tg_forward.hide_author: {fwd_props['hide_author']}"
    assert fwd_props["drop_media_captions"].get("type") == "boolean", (
        f"tg_forward.drop_media_captions: {fwd_props['drop_media_captions']}"
    )
    assert fwd_props["idempotency_key"].get("type") == "string", (
        f"tg_forward.idempotency_key: {fwd_props['idempotency_key']}"
    )
    # CONTRACT §19: tg_send_album (items 1..10 + target zorunlu; topic/reply_to_message_id/
    # silent/part_size_kb/concurrency/account/idempotency_key/wait_seconds opsiyonel)
    album_schema = by_name["tg_send_album"]["inputSchema"]
    album_props = album_schema.get("properties") or {}
    assert set(album_schema.get("required") or []) == {"items", "target"}, (
        f"tg_send_album items+target zorunlu olmalı: {album_schema.get('required')!r}"
    )
    for req in ("items", "target"):
        assert req in album_props, f"tg_send_album.{req} şemada yok: {sorted(album_props)}"
    for opt in (
        "topic",
        "reply_to_message_id",
        "silent",
        "part_size_kb",
        "concurrency",
        "account",
        "idempotency_key",
        "wait_seconds",
    ):
        assert opt in album_props, f"tg_send_album.{opt} şemada yok: {sorted(album_props)}"
        assert opt not in (album_schema.get("required") or []), f"tg_send_album.{opt} opsiyonel olmalı"
    assert album_props["target"].get("type") == "string", f"tg_send_album.target: {album_props['target']}"
    album_items_schema = album_props["items"]
    assert album_items_schema.get("type") == "array", f"tg_send_album.items tipi: {album_items_schema}"
    assert album_items_schema.get("minItems") == 1, f"tg_send_album.items minItems: {album_items_schema}"
    assert album_items_schema.get("maxItems") == 10, f"tg_send_album.items maxItems: {album_items_schema}"
    entry_schema = album_items_schema.get("items") or {}
    assert entry_schema.get("type") == "object", f"tg_send_album.items.items: {entry_schema}"
    assert set(entry_schema.get("required") or []) == {"file_path"}, (
        f"tg_send_album öğesinde yalnız file_path zorunlu olmalı: {entry_schema.get('required')!r}"
    )
    entry_props = entry_schema.get("properties") or {}
    assert entry_props.get("file_path", {}).get("type") == "string", (
        f"tg_send_album.items[].file_path: {entry_props.get('file_path')!r}"
    )
    for opt in ("caption", "parse_mode", "as", "supports_streaming", "thumbnail"):
        assert opt in entry_props, f"tg_send_album.items[].{opt} şemada yok: {sorted(entry_props)}"
        assert opt not in (entry_schema.get("required") or []), f"tg_send_album.items[].{opt} opsiyonel olmalı"
    assert set(entry_props["as"].get("enum") or []) == {"auto", "video", "document"}, (
        f"tg_send_album.items[].as enum: {entry_props['as']}"
    )
    assert set(entry_props["parse_mode"].get("enum") or []) == {"html", "md"}, (
        f"tg_send_album.items[].parse_mode enum: {entry_props['parse_mode']}"
    )
    assert entry_props["supports_streaming"].get("type") == "boolean", (
        f"tg_send_album.items[].supports_streaming: {entry_props['supports_streaming']}"
    )
    assert album_props["topic"].get("type") == "integer" and album_props["topic"].get("minimum") == 1, (
        f"tg_send_album.topic: {album_props['topic']}"
    )
    assert album_props["reply_to_message_id"].get("type") == "integer" and (
        album_props["reply_to_message_id"].get("minimum") == 1
    ), f"tg_send_album.reply_to_message_id: {album_props['reply_to_message_id']}"
    assert album_props["silent"].get("type") == "boolean", f"tg_send_album.silent: {album_props['silent']}"
    assert album_props["part_size_kb"].get("type") == "integer" and set(
        album_props["part_size_kb"].get("enum") or []
    ) == {128, 256, 512}, f"tg_send_album.part_size_kb: {album_props['part_size_kb']}"
    assert album_props["concurrency"].get("type") == "integer" and (
        album_props["concurrency"].get("minimum"),
        album_props["concurrency"].get("maximum"),
    ) == (1, 32), f"tg_send_album.concurrency: {album_props['concurrency']}"
    assert album_props["idempotency_key"].get("type") == "string", (
        f"tg_send_album.idempotency_key: {album_props['idempotency_key']}"
    )
    # CONTRACT §12 + §14.2: reply_to_message_id (send + upload), precheck (upload)
    upload_schema = by_name["tg_upload_file"]["inputSchema"]
    upload_props = upload_schema.get("properties") or {}
    assert upload_props.get("reply_to_message_id", {}).get("type") == "integer", (
        f"tg_upload_file.reply_to_message_id: {upload_props.get('reply_to_message_id')!r}"
    )
    assert upload_props["reply_to_message_id"].get("minimum") == 1, (
        f"tg_upload_file.reply_to_message_id minimum 1: {upload_props['reply_to_message_id']}"
    )
    assert "reply_to_message_id" not in (upload_schema.get("required") or []), (
        "tg_upload_file.reply_to_message_id opsiyonel olmalı"
    )
    assert upload_props.get("precheck", {}).get("type") == "boolean", f"tg_upload_file.precheck: {upload_props.get('precheck')!r}"
    assert "precheck" not in (upload_schema.get("required") or []), "tg_upload_file.precheck opsiyonel olmalı"
    send_props = send_schema.get("properties") or {}
    assert send_props.get("reply_to_message_id", {}).get("type") == "integer", (
        f"tg_send_message.reply_to_message_id: {send_props.get('reply_to_message_id')!r}"
    )
    assert send_props["reply_to_message_id"].get("minimum") == 1, (
        f"tg_send_message.reply_to_message_id minimum 1: {send_props['reply_to_message_id']}"
    )
    assert "reply_to_message_id" not in (send_schema.get("required") or []), (
        "tg_send_message.reply_to_message_id opsiyonel olmalı"
    )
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


def _reply_targets(item: dict) -> set[int]:
    """Mesaj `reply_to` alanındaki konu/mesaj ID'leri."""
    reply_to = item.get("reply_to")
    if isinstance(reply_to, dict):
        out: set[int] = set()
        for key in ("reply_to_msg_id", "reply_to_top_id"):
            value = reply_to.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                out.add(value)
        return out
    if isinstance(reply_to, int) and not isinstance(reply_to, bool):
        return {reply_to}
    return set()


def test_mcp_tg_get_messages_topic_call(mcp):
    """CONTRACT §10.5: `tg_get_messages` `topic=154` → yalnız Sezon 06 mesajları (salt okunur)."""
    result = mcp.call_tool(
        "tg_get_messages",
        {"account": "test", "chat": "-1003930719892", "topic": 154, "limit": 3},
    )
    assert result.get("isError") in (False, None), f"tg_get_messages(topic) hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_get_messages(topic) zarfı: {payload}"
    data = payload.get("data")
    assert isinstance(data, dict), f"tg_get_messages(topic) data: {data!r}"
    assert set(data.keys()) == {"items", "count"}, f"yanıt şekli {{items, count}} olmalı: {sorted(data)}"
    items = data.get("items")
    assert isinstance(items, list), f"tg_get_messages(topic).items list değil: {data!r}"
    assert [item.get("id") for item in items] == [255, 254, 179], (
        f"topic=154 ilk 3 mesaj [255, 254, 179] beklendi: {[i.get('id') for i in items]}"
    )
    assert data.get("count") == len(items), f"count ({data.get('count')}) != len(items) ({len(items)})"
    for item in items:
        targets = _reply_targets(item)
        assert 154 in targets, f"mesaj {item.get('id')} reply_to'su 154 değil: {item.get('reply_to')!r}"
        assert targets <= {154}, f"mesaj {item.get('id')} reply_to'sunda başka konu var: {item.get('reply_to')!r}"


def test_mcp_tg_list_topics_call(mcp):
    """CONTRACT §10.5: `tg_list_topics` (chat, limit=3) → isError=false, items [180, 154, 117]."""
    result = mcp.call_tool(
        "tg_list_topics", {"account": "test", "chat": "-1003930719892", "limit": 3}
    )
    assert result.get("isError") in (False, None), f"tg_list_topics hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_list_topics zarfı: {payload}"
    assert isinstance(payload.get("request_id"), str) and payload["request_id"], "request_id yok"
    data = payload.get("data")
    assert isinstance(data, dict), f"tg_list_topics data: {data!r}"
    chat = data.get("chat")
    assert isinstance(chat, dict) and chat.get("id") == -1003930719892, f"tg_list_topics.chat: {chat!r}"
    assert chat.get("is_forum") is True, f"chat.is_forum: {chat.get('is_forum')!r}"
    items = data.get("items")
    assert isinstance(items, list), f"tg_list_topics.items list değil: {data!r}"
    assert len(items) == 3, f"limit=3 ile 3 öğe beklendi: {len(items)}"
    assert data.get("count") == 8, f"toplam konu sayısı (count) 8 beklendi: {data.get('count')!r}"
    assert [item.get("id") for item in items] == [180, 154, 117], (
        f"topic sırası [180, 154, 117] beklendi: {[i.get('id') for i in items]}"
    )
    for item in items:
        for key in (
            "id",
            "title",
            "top_message",
            "unread_count",
            "closed",
            "pinned",
            "hidden",
            "date",
            "icon_color",
        ):
            assert key in item, f"tg_list_topics öğesinde {key} yok: {item!r}"
        assert isinstance(item["title"], str) and item["title"], f"topic.title: {item['title']!r}"
        for key in ("id", "top_message", "unread_count", "icon_color"):
            assert isinstance(item[key], int) and not isinstance(item[key], bool), (
                f"topic.{key} int değil: {item[key]!r}"
            )
        for key in ("closed", "pinned", "hidden"):
            assert isinstance(item[key], bool), f"topic.{key} bool değil: {item[key]!r}"
        assert item["date"] is None or isinstance(item["date"], str), f"topic.date: {item['date']!r}"
    assert items[0]["title"] == "🎬 Sezon 07", f"180 başlığı: {items[0]['title']!r}"


def test_mcp_tg_list_topics_q_filter(mcp):
    """`tg_list_topics` `q` parametresi MCP üzerinden API'ye iletilir: `q="Sezon 07"` → [180]."""
    result = mcp.call_tool(
        "tg_list_topics",
        {"account": "test", "chat": "-1003930719892", "q": "Sezon 07"},
    )
    assert result.get("isError") in (False, None), f"tg_list_topics(q) hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_list_topics(q) zarfı: {payload}"
    data = payload.get("data")
    assert isinstance(data, dict), f"tg_list_topics(q) data: {data!r}"
    items = data.get("items")
    assert isinstance(items, list), f"tg_list_topics(q).items: {data!r}"
    assert [item.get("id") for item in items] == [180], f"q=Sezon 07 sonucu: {[i.get('id') for i in items]}"
    assert data.get("count") == 1, f"q=Sezon 07 count: {data.get('count')!r}"


def test_mcp_tg_list_topics_non_forum_is_error(mcp):
    """`me` forum değil → `tg_list_topics` isError=true + NOT_A_FORUM zarfı."""
    result = mcp.call_tool("tg_list_topics", {"account": "test", "chat": "me"})
    assert result.get("isError") is True, f"me için isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code") == "NOT_A_FORUM", f"error: {err!r}"
    assert err.get("retryable") is False, f"NOT_A_FORUM retryable=false olmalı: {err!r}"
    assert isinstance(payload.get("request_id"), str) and payload["request_id"]


def test_mcp_tg_list_topics_unknown_chat_is_error(mcp):
    """Bilinmeyen sohbet hedefi MCP üzerinden hata zarfı döner: isError=true."""
    result = mcp.call_tool("tg_list_topics", {"account": "test", "chat": "-1009999999999"})
    assert result.get("isError") is True, f"bilinmeyen chat isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code") in ("TARGET_INVALID", "NOT_FOUND"), f"error: {err!r}"
    assert isinstance(payload.get("request_id"), str) and payload["request_id"]


def test_mcp_tg_get_messages_topic_non_forum_is_error(mcp):
    """`tg_get_messages` `topic` ile `me` hedefi: isError=true + NOT_A_FORUM."""
    result = mcp.call_tool(
        "tg_get_messages", {"account": "test", "chat": "me", "topic": 1, "limit": 3}
    )
    assert result.get("isError") is True, f"me+topic isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code") == "NOT_A_FORUM", f"error: {err!r}"


@pytest.mark.parametrize(
    "arguments",
    [
        {"chat": "-1003930719892", "topic": 0, "limit": 3},
        {"chat": "-1003930719892", "topic": "abc", "limit": 3},
    ],
)
def test_mcp_tg_get_messages_invalid_topic_is_error(mcp, arguments):
    """`tg_get_messages` `topic` 0/metin → MCP tarafında doğrulama hatası, isError=true."""
    result = mcp.call_tool("tg_get_messages", arguments)
    assert result.get("isError") is True, f"geçersiz topic isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code") == "VALIDATION_ERROR", f"error: {err!r}"


# ---------------------------------------------------------------------------
# tools/call — CONTRACT §13/§14 yeni araçlar (salt okunur: search + precheck)
# ---------------------------------------------------------------------------
def test_mcp_tg_search_call(mcp):
    """`tg_search` global arama (`q="Regular Show"`, `limit=2`) → isError=false; scope.global=true; items 1..2."""
    result = mcp.call_tool("tg_search", {"q": "Regular Show", "limit": 2})
    assert result.get("isError") in (False, None), f"tg_search hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_search zarfı: {payload}"
    assert isinstance(payload.get("request_id"), str) and payload["request_id"]
    data = payload.get("data")
    assert isinstance(data, dict), f"tg_search data: {data!r}"
    assert data.get("query") == "Regular Show", f"query: {data.get('query')!r}"
    scope = data.get("scope") or {}
    assert scope.get("global") is True, f"scope.global: {scope.get('global')!r}"
    assert scope.get("chat") is None and scope.get("topic") is None, f"scope: {scope!r}"
    items = data.get("items")
    assert isinstance(items, list) and 1 <= len(items) <= 2, f"tg_search items: {items!r}"
    assert data.get("count") == len(items), f"count: {data.get('count')!r}"
    for item in items:
        chat = item.get("chat")
        message = item.get("message")
        assert isinstance(chat, dict), f"search item chat: {chat!r}"
        assert isinstance(chat.get("id"), int) and chat["id"] != 0, f"chat.id: {chat.get('id')!r}"
        assert isinstance(chat.get("title"), str) and chat["title"], f"chat.title: {chat!r}"
        assert isinstance(chat.get("type"), str) and chat["type"], f"chat.type: {chat!r}"
        assert isinstance(message, dict), f"search item message: {message!r}"
        for key in ("id", "date", "sender_id", "text", "reply_to", "media"):
            assert key in message, f"search message.{key} yok: {sorted(message)}"
        assert isinstance(message["id"], int) and message["id"] > 0
    assert any("regular show" in (it["message"].get("text") or "").lower() for it in items), (
        "tg_search 'Regular Show' sonuçlarında metinde 'Regular Show' geçen öğe yok"
    )


def test_mcp_tg_search_chat_topic_call(mcp):
    """`tg_search` chat+topic (RS 180, `q="Eileen"`) → msg 256; scope.chat forum + scope.topic=180."""
    result = mcp.call_tool(
        "tg_search",
        {"account": "test", "chat": "-1003930719892", "topic": 180, "q": "Eileen", "limit": 5},
    )
    assert result.get("isError") in (False, None), f"tg_search(chat+topic) hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_search(chat+topic) zarfı: {payload}"
    data = payload.get("data") or {}
    scope = data.get("scope") or {}
    assert scope.get("global") is False, f"scope.global: {scope.get('global')!r}"
    assert (scope.get("chat") or {}).get("id") == -1003930719892, f"scope.chat: {scope.get('chat')!r}"
    assert (scope.get("chat") or {}).get("is_forum") is True, f"scope.chat.is_forum: {scope.get('chat')!r}"
    assert scope.get("topic") == 180, f"scope.topic: {scope.get('topic')!r}"
    items = data.get("items")
    assert isinstance(items, list) and items, f"tg_search items: {items!r}"
    ids = [it.get("message", {}).get("id") for it in items]
    assert 256 in ids, f"topic 180 'Eileen' aramasında msg 256 yok: {ids!r}"
    msg256 = [it for it in items if it["message"]["id"] == 256][0]
    assert "eileen" in (msg256["message"].get("text") or "").lower(), f"msg 256 text: {msg256['message'].get('text')!r}"


def test_mcp_tg_search_empty_q_is_error(mcp):
    """`tg_search` boş `q` → isError=true + `VALIDATION_ERROR` zarfı (salt okunur; API'ye zarar vermez)."""
    result = mcp.call_tool("tg_search", {"q": ""})
    assert result.get("isError") is True, f"boş q isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code") == "VALIDATION_ERROR", f"error: {err!r}"
    assert isinstance(err.get("message"), str) and err["message"], f"error.message: {err!r}"


def test_mcp_tg_search_non_forum_topic_is_error(mcp):
    """`tg_search` forum olmayan sohbet + `topic` → isError=true + `NOT_A_FORUM` zarfı."""
    result = mcp.call_tool("tg_search", {"account": "test", "chat": "-1004394009245", "topic": 5, "q": "x"})
    assert result.get("isError") is True, f"non-forum+topic isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code") == "NOT_A_FORUM", f"error: {err!r}"
    assert err.get("retryable") is False, f"NOT_A_FORUM retryable=false olmalı: {err!r}"


def test_mcp_tg_precheck_upload_call(mcp, tmp_path):
    """`tg_precheck_upload` salt okunur grup taraması: RS topic 180 + msg 256 caption → exists=true, msg 256."""
    local = tmp_path / "mcp_precheck_kucuk.bin"
    local.write_bytes(b"TGAPI MCP precheck local file\n" * 8)
    caption = "🎬 Regular Show - S07E14: The Eileen Plan\n🇹🇷 Türkçe Dublaj | 1080p/720p"
    result = mcp.call_tool(
        "tg_precheck_upload",
        {
            "account": "test",
            "target": "-1003930719892",
            "topic": 180,
            "caption": caption,
            "file_path": str(local),
            "scan_limit": 100,
        },
    )
    assert result.get("isError") in (False, None), f"tg_precheck_upload hata döndürdü: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is True, f"tg_precheck_upload zarfı: {payload}"
    assert isinstance(payload.get("request_id"), str) and payload["request_id"]
    data = payload.get("data")
    assert isinstance(data, dict), f"tg_precheck_upload data: {data!r}"
    assert data.get("exists") is True, f"msg 256 caption eşleşmesi: {data!r}"
    matches = data.get("matches")
    assert isinstance(matches, list) and matches, f"matches: {matches!r}"
    hits = [m for m in matches if m.get("source") == "telegram" and m.get("message_id") == 256]
    assert len(hits) == 1, f"telegram msg 256 eşleşmesi yok: {matches!r}"
    assert "caption" in (hits[0].get("reasons") or []), f"reasons: {hits[0].get('reasons')!r}"
    assert (hits[0].get("document") or {}).get("size") == 130249653, f"msg 256 document: {hits[0].get('document')!r}"
    scanned = data.get("scanned") or {}
    assert isinstance(scanned.get("telegram_messages"), int) and 1 <= scanned["telegram_messages"] <= 100
    file_info = data.get("file") or {}
    assert file_info.get("name") == local.name and file_info.get("size") == local.stat().st_size
    assert isinstance(file_info.get("sha256"), str) and len(file_info["sha256"]) == 64, f"file.sha256: {file_info.get('sha256')!r}"
    assert data.get("target", {}).get("is_forum") is True and data.get("topic") == 180
    # Salt okunur: job oluşmaz, me'ye mesaj gitmez.
    fetched = mcp.call_tool("tg_get_messages", {"account": "test", "chat": "me", "limit": 10})
    assert fetched.get("isError") in (False, None), f"tg_get_messages: {fetched}"
    me_items = (mcp.tool_payload(fetched).get("data") or {}).get("items") or []
    assert not any((m.get("text") or "") == caption for m in me_items), "precheck me'ye mesaj göndermiş olmamalı"


def test_mcp_tg_precheck_upload_non_forum_is_error(mcp, tmp_path):
    """`tg_precheck_upload` `me` + topic → isError=true + `NOT_A_FORUM` (taranmaz)."""
    local = tmp_path / "mcp_precheck_me.bin"
    local.write_bytes(b"TGAPI MCP precheck me file\n" * 4)
    result = mcp.call_tool(
        "tg_precheck_upload",
        {"account": "test", "target": "me", "topic": 2, "caption": "x", "file_path": str(local)},
    )
    assert result.get("isError") is True, f"non-forum+topic isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict) and err.get("code") == "NOT_A_FORUM", f"error: {err!r}"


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
        ("tg_list_topics", {}),
        ("tg_search", {}),
        ("tg_precheck_upload", {}),
        ("tg_precheck_upload", {"file_path": "/tmp/qa_mcp_eksik_target.bin"}),
        ("tg_download", {}),
        ("tg_forward", {}),
        ("tg_send_album", {}),
        ("tg_get_account", {}),
        ("tg_add_account", {}),
        ("tg_remove_account", {}),
        ("tg_account_status", {}),
        ("tg_login_send_code", {}),
        ("tg_login_verify", {}),
        ("tg_login_qr_start", {}),
        ("tg_login_qr_status", {}),
        ("tg_logout", {}),
        ("tg_edit_message", {}),
        ("tg_delete_message", {}),
        ("tg_react_message", {}),
        ("tg_bulk_forward", {}),
        ("tg_get_chat", {}),
        ("tg_join_chat", {}),
        ("tg_leave_chat", {}),
        ("tg_list_participants", {}),
        ("tg_create_invite", {}),
        ("tg_create_topic", {}),
        ("tg_get_topic", {}),
        ("tg_update_topic", {}),
        ("tg_pin_message", {}),
        ("tg_cancel_job", {}),
        ("tg_retry_job", {}),
        ("tg_job_events", {}),
        ("tg_create_webhook", {}),
        ("tg_get_webhook", {}),
        ("tg_update_webhook", {}),
        ("tg_test_webhook", {}),
        ("tg_list_webhook_deliveries", {}),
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


@pytest.mark.parametrize(
    "arguments,note",
    [
        ({}, "target yok"),
        ({"target": "me"}, "kaynak yok"),
        ({"target": "me", "chat": "me"}, "chat var message_id yok"),
        ({"target": "me", "message_id": 1}, "message_id var chat yok"),
        (
            {"target": "me", "message_link": "https://t.me/c/3930719892/256", "chat": "me", "message_id": 256},
            "message_link + chat/message_id birlikte",
        ),
        (
            {"target": "me", "chat": "me", "message_id": 1, "drop_media_captions": True},
            "drop_media_captions=true hide_author=false",
        ),
        ({"target": "me", "chat": "me", "message_id": 0}, "message_id 0 (<1)"),
    ],
)
def test_mcp_tg_forward_validation_errors_is_error(mcp, arguments, note):
    """CONTRACT §18: tg_forward geçersiz argümanlar → `isError=true` + `VALIDATION_ERROR`; job/mesaj oluşmaz."""
    result = mcp.call_tool("tg_forward", arguments)
    assert result.get("isError") is True, f"tg_forward ({note}): isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"tg_forward ({note}) hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict), f"tg_forward ({note}) error dict değil: {payload}"
    assert err.get("code") == "VALIDATION_ERROR", f"tg_forward ({note}) error.code: {err.get('code')!r}"
    assert isinstance(err.get("message"), str) and err["message"], f"tg_forward ({note}) error.message yok: {err}"
    # Yerel argüman doğrulaması HTTP'ye gitmediği için request_id null olabilir; anahtar bulunmalı.
    assert "request_id" in payload, f"tg_forward ({note}) hata zarfında request_id anahtarı yok: {payload}"


@pytest.mark.parametrize(
    "arguments,note",
    [
        ({}, "target ve items yok"),
        ({"target": "me"}, "items yok"),
        ({"items": [{"file_path": "/tmp/qa_album_mcp.bin"}]}, "target yok"),
        ({"target": "me", "items": []}, "items boş"),
        (
            {"target": "me", "items": [{"file_path": f"/tmp/qa_album_mcp_{i}.bin"} for i in range(11)]},
            "11 öğe (>10)",
        ),
        ({"target": "me", "items": [{}]}, "öğede file_path yok"),
        ({"target": "me", "items": [{"file_path": ""}]}, "öğede file_path boş"),
        (
            {"target": "me", "items": [{"file_path": "/tmp/qa_album_mcp.bin", "as": "audio"}]},
            "öğede as geçersiz",
        ),
        ({"target": "me", "items": [{"file_path": "/tmp/qa_album_mcp.bin"}], "topic": 0}, "topic 0 (<1)"),
        (
            {"target": "me", "items": [{"file_path": "/tmp/qa_album_mcp.bin", "caption": 123}]},
            "öğede caption string değil",
        ),
        (
            {"target": "me", "items": [{"file_path": "/tmp/qa_album_mcp.bin"}], "part_size_kb": 300},
            "part_size_kb 300 (128/256/512 değil)",
        ),
        (
            {"target": "me", "items": [{"file_path": "/tmp/qa_album_mcp.bin"}], "concurrency": 0},
            "concurrency 0 (<1)",
        ),
        (
            {"target": "me", "items": [{"file_path": "/tmp/qa_album_mcp.bin"}], "reply_to_message_id": 0},
            "reply_to_message_id 0 (<1)",
        ),
        (
            {"target": "me", "items": [{"file_path": "/tmp/qa_album_mcp.bin"}], "dry_run": True},
            "dry_run desteklenmez",
        ),
    ],
)
def test_mcp_tg_send_album_validation_errors_is_error(mcp, arguments, note):
    """CONTRACT §19: tg_send_album geçersiz argümanlar → `isError=true` + `VALIDATION_ERROR`; job/mesaj oluşmaz."""
    result = mcp.call_tool("tg_send_album", arguments)
    assert result.get("isError") is True, f"tg_send_album ({note}): isError=true olmalı: {result}"
    payload = mcp.tool_payload(result)
    assert payload.get("ok") is False, f"tg_send_album ({note}) hata zarfı: {payload}"
    err = payload.get("error")
    assert isinstance(err, dict), f"tg_send_album ({note}) error dict değil: {payload}"
    assert err.get("code") == "VALIDATION_ERROR", f"tg_send_album ({note}) error.code: {err.get('code')!r}"
    assert isinstance(err.get("message"), str) and err["message"], f"tg_send_album ({note}) error.message yok: {err}"
    # Yerel argüman doğrulaması HTTP'ye gitmediği için request_id null olabilir; anahtar bulunmalı.
    assert "request_id" in payload, f"tg_send_album ({note}) hata zarfında request_id anahtarı yok: {payload}"


# ---------------------------------------------------------------------------
# examples/mcp/mcp_test.py (api-docs'un bağımsız duman testi) — salt okunur çağrılar
# ---------------------------------------------------------------------------
def test_examples_mcp_test_script(base_url, server_ready, api_key):
    if not EXAMPLES_MCP_TEST.is_file():
        pytest.skip("examples/mcp/mcp_test.py yok; atlandı")
    env = os.environ.copy()
    env["TGAPI_URL"] = base_url
    env["TGAPI_API_KEY"] = api_key
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(REPO_ROOT), env.get("PYTHONPATH")])
    )
    proc = subprocess.run(
        [sys.executable, str(EXAMPLES_MCP_TEST)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 0, (
        f"examples/mcp/mcp_test.py başarısız (exit {proc.returncode}):\nstdout:\n{proc.stdout[-1500:]}\nstderr:\n{proc.stderr[-1500:]}"
    )
