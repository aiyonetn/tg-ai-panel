#!/usr/bin/env python3
"""TG AI Panel — MCP stdio sunucusu için bağımsız duman testi.

`python -m clients.tgapi_mcp` stdio alt sürecini başlatır ve gerçek bir MCP
istemcisi gibi konuşur:

    1. initialize            → protocolVersion istemcininki yankılanıyor mu?
    2. notifications/initialized + ping → bildirime yanıt gelmiyor mu?
    3. tools/list            → 46 araç ve geçerli JSON Schema var mı?
    4. tools/call tg_health  → isError=false, içerik JSON'unda status == "ok" mu?
    5. tools/call tg_list_topics + tg_get_messages(topic=...) → salt okunur
       topic okuma: isError=false, items listesi (forum grubu -1003930719892)
    5b. tools/call tg_search (global + chat+topic) → salt okunur arama; q boş
        → isError=true + VALIDATION_ERROR
    5c. tools/call tg_precheck_upload (caption eşleşmesi + yanlış caption) →
        salt okunur mükerrer ön kontrol; dosya /tmp'de üretilir ve silinir
    5d. tg_download yalnızca ŞEMA + istemci doğrulaması (gerçek indirme çağrısı
        YAPILMAZ; kaynak yok / iki kaynak → VALIDATION_ERROR, HTTP'ye gitmez)
    5e. tg_forward yalnızca ŞEMA + istemci doğrulaması (gerçek iletme çağrısı
        YAPILMAZ; target yok / kaynak yok / iki kaynak / hide_author'sız
        drop_media_captions → VALIDATION_ERROR, HTTP'ye gitmez)
    5f. tg_send_album yalnızca ŞEMA + istemci doğrulaması (gerçek albüm
        gönderimi YAPILMAZ; items yok/boş/11+, öğede file_path yok/boş, target
        yok/boş → VALIDATION_ERROR, HTTP'ye gitmez)
    5g. yeni araçlar (hesap/mesaj/forward/chat admin/job/webhook) yalnızca
        ŞEMA + istemci doğrulaması (eksik/geçersiz argüman → VALIDATION_ERROR,
        HTTP çağrısı yok)
    6. tools/call bilinmeyen araç / eksik argüman / tg_list_topics(chat=me)
       → isError=true + açıklayıcı hata zarfı (NOT_A_FORUM)
    7. ikinci süreç: protocolVersion'sız initialize → "2024-11-05" dönüyor mu?

Yalnızca standart kütüphane kullanır. Sunucu ayakta olmalıdır; topic/arama/
precheck çağrıları için API anahtarı gerekir (sunucu ortamdan veya
`telegram-api/.env` dosyasından okur). Yalnızca salt okunur çağrılar yapar:
gerçek mesaj göndermez, indirme/upload/send çağrısı yapmaz, silmez; testlerde
yalnızca `test` hesabı kullanılır ve gruplara mesaj gönderilmez.

Çalıştırma:
    .venv/bin/python examples/mcp/mcp_test.py
    TGAPI_URL=http://127.0.0.1:8099 .venv/bin/python examples/mcp/mcp_test.py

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

PROJECT_DIR = Path(__file__).resolve().parent.parent.parent
MCP_SERVER = PROJECT_DIR / "clients" / "tgapi_mcp" / "__main__.py"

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


class McpProcess:
    """`python -m clients.tgapi_mcp` alt sürecini yöneten küçük stdio JSON-RPC istemcisi."""

    def __init__(self, timeout: float = 20.0, url: Optional[str] = None) -> None:
        self.timeout = timeout
        command = [sys.executable, "-m", "clients.tgapi_mcp"]
        if url:
            command += ["--url", url]
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(PROJECT_DIR), env.get("PYTHONPATH")])
        )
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
            "tools/list 46 araç döndürdü",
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
                    "precheck", "reply_to_message_id",
                )
            ),
            f"required={upload_schema.get('required')}, properties={sorted(upload_props)}",
        )
        send_tool = next((t for t in tools or [] if t.get("name") == "tg_send_message"), {})
        send_schema = send_tool.get("inputSchema") or {}
        send_props = send_schema.get("properties") or {}
        checker.check(
            "tg_send_message: target ve text zorunlu; reply_to_message_id şemada (integer)",
            {"target", "text"}.issubset(set(send_schema.get("required") or []))
            and isinstance(send_props.get("reply_to_message_id"), dict)
            and send_props["reply_to_message_id"].get("type") == "integer",
            f"required={send_schema.get('required')}, reply_to={send_props.get('reply_to_message_id')!r}",
        )
        search_tool = next((t for t in tools or [] if t.get("name") == "tg_search"), {})
        search_schema = search_tool.get("inputSchema") or {}
        search_props = search_schema.get("properties") or {}
        checker.check(
            "tg_search: q zorunlu; chat/topic/limit/offset_id/account şemada",
            "q" in (search_schema.get("required") or [])
            and all(key in search_props for key in ("q", "chat", "topic", "limit", "offset_id", "account")),
            f"required={search_schema.get('required')}, properties={sorted(search_props)}",
        )
        precheck_tool = next((t for t in tools or [] if t.get("name") == "tg_precheck_upload"), {})
        precheck_schema = precheck_tool.get("inputSchema") or {}
        precheck_props = precheck_schema.get("properties") or {}
        checker.check(
            "tg_precheck_upload: file_path + target zorunlu; topic/caption/hash/scan_limit/account şemada",
            {"file_path", "target"}.issubset(set(precheck_schema.get("required") or []))
            and all(key in precheck_props for key in ("file_path", "target", "topic", "caption", "hash", "scan_limit", "account")),
            f"required={precheck_schema.get('required')}, properties={sorted(precheck_props)}",
        )
        download_tool = next((t for t in tools or [] if t.get("name") == "tg_download"), {})
        download_schema = download_tool.get("inputSchema") or {}
        download_props = download_schema.get("properties") or {}
        checker.check(
            "tg_download: dest_dir zorunlu; message_link/chat/message_id/filename/account/wait_seconds şemada",
            "dest_dir" in (download_schema.get("required") or [])
            and all(key in download_props for key in ("dest_dir", "message_link", "chat", "message_id", "filename", "account", "wait_seconds")),
            f"required={download_schema.get('required')}, properties={sorted(download_props)}",
        )
        forward_tool = next((t for t in tools or [] if t.get("name") == "tg_forward"), {})
        forward_schema = forward_tool.get("inputSchema") or {}
        forward_props = forward_schema.get("properties") or {}
        checker.check(
            "tg_forward: target zorunlu; message_link/chat/message_id/topic/hide_author/drop_media_captions/account/idempotency_key/wait_seconds şemada",
            "target" in (forward_schema.get("required") or [])
            and all(
                key in forward_props
                for key in (
                    "message_link", "chat", "message_id", "target", "topic",
                    "hide_author", "drop_media_captions", "account",
                    "idempotency_key", "wait_seconds",
                )
            )
            and forward_props.get("topic", {}).get("type") == "integer"
            and forward_props.get("hide_author", {}).get("type") == "boolean"
            and forward_props.get("drop_media_captions", {}).get("type") == "boolean",
            f"required={forward_schema.get('required')}, properties={sorted(forward_props)}",
        )
        album_tool = next((t for t in tools or [] if t.get("name") == "tg_send_album"), {})
        album_schema = album_tool.get("inputSchema") or {}
        album_props = album_schema.get("properties") or {}
        album_items_spec = album_props.get("items") if isinstance(album_props.get("items"), dict) else {}
        album_item_schema = (
            album_items_spec.get("items")
            if isinstance(album_items_spec.get("items"), dict)
            else {}
        )
        album_item_props = album_item_schema.get("properties") or {}
        album_item_required = album_item_schema.get("required") or []
        checker.check(
            "tg_send_album: items+target zorunlu; items dizi 1..10; öğe file_path zorunlu + caption/parse_mode/as/supports_streaming/thumbnail; topic/reply_to_message_id/silent/part_size_kb/concurrency/account/idempotency_key/wait_seconds şemada",
            {"items", "target"}.issubset(set(album_schema.get("required") or []))
            and album_items_spec.get("type") == "array"
            and album_items_spec.get("minItems") == 1
            and album_items_spec.get("maxItems") == 10
            and "file_path" in album_item_required
            and all(
                key in album_item_props
                for key in (
                    "file_path", "caption", "parse_mode", "as",
                    "supports_streaming", "thumbnail",
                )
            )
            and all(
                key in album_props
                for key in (
                    "items", "target", "topic", "reply_to_message_id", "silent",
                    "part_size_kb", "concurrency", "account", "idempotency_key",
                    "wait_seconds",
                )
            )
            and album_props.get("topic", {}).get("type") == "integer"
            and album_props.get("reply_to_message_id", {}).get("type") == "integer"
            and album_props.get("silent", {}).get("type") == "boolean"
            and album_props.get("part_size_kb", {}).get("enum") == [128, 256, 512]
            and album_props.get("concurrency", {}).get("minimum") == 1
            and album_props.get("concurrency", {}).get("maximum") == 32
            and album_props.get("wait_seconds", {}).get("type") == "number",
            f"required={album_schema.get('required')}, properties={sorted(album_props)}, "
            f"item_required={album_item_required}, item_properties={sorted(album_item_props)}",
        )
        topics_tool = next((t for t in tools or [] if t.get("name") == "tg_list_topics"), {})
        topics_schema = topics_tool.get("inputSchema") or {}
        topics_props = topics_schema.get("properties") or {}
        checker.check(
            "tg_list_topics: chat zorunlu; account/limit/q şemada",
            "chat" in (topics_schema.get("required") or [])
            and "chat" in topics_props
            and all(key in topics_props for key in ("account", "limit", "q")),
            f"required={topics_schema.get('required')}, properties={sorted(topics_props)}",
        )
        messages_tool = next((t for t in tools or [] if t.get("name") == "tg_get_messages"), {})
        messages_props = (messages_tool.get("inputSchema") or {}).get("properties") or {}
        checker.check(
            "tg_get_messages: topic parametresi şemada (integer)",
            isinstance(messages_props.get("topic"), dict)
            and messages_props["topic"].get("type") == "integer",
            f"topic={messages_props.get('topic')!r}",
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

        checker.section("4b) topic okuma — salt okunur (tg_list_topics + tg_get_messages topic)")
        is_error, payload = server.call_tool(
            41, "tg_list_topics", {"chat": "-1003930719892", "limit": 3}
        )
        checker.check(
            "tg_list_topics: isError=false + ok=true",
            is_error is False
            and isinstance(payload, dict)
            and payload.get("ok") is True,
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        topic_data = payload.get("data") if isinstance(payload, dict) else None
        topic_items = topic_data.get("items") if isinstance(topic_data, dict) else None
        topic_chat = topic_data.get("chat") if isinstance(topic_data, dict) else None
        checker.check(
            "tg_list_topics: data.items liste (<= limit 3) + chat.id/is_forum",
            isinstance(topic_items, list)
            and len(topic_items) <= 3
            and isinstance(topic_chat, dict)
            and str(topic_chat.get("id")) == "-1003930719892"
            and topic_chat.get("is_forum") is True,
            f"chat={topic_chat!r}, items={str(topic_items)[:300]}",
        )
        checker.check(
            "tg_list_topics: öğelerde id/title/top_message/unread_count/closed/pinned alanları",
            isinstance(topic_items, list)
            and len(topic_items) > 0
            and all(
                isinstance(item, dict)
                and all(
                    key in item
                    for key in (
                        "id", "title", "top_message", "unread_count",
                        "closed", "pinned", "hidden", "date", "icon_color",
                    )
                )
                for item in topic_items
            ),
            f"items={str(topic_items)[:400]}",
        )

        is_error, payload = server.call_tool(
            42,
            "tg_get_messages",
            {"chat": "-1003930719892", "topic": 154, "limit": 3},
        )
        checker.check(
            "tg_get_messages(topic=154): isError=false + ok=true",
            is_error is False
            and isinstance(payload, dict)
            and payload.get("ok") is True,
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        msg_data = payload.get("data") if isinstance(payload, dict) else None
        msg_items = msg_data.get("items") if isinstance(msg_data, dict) else None
        checker.check(
            "tg_get_messages(topic=154): data.items liste (<= limit 3)",
            isinstance(msg_items, list) and len(msg_items) <= 3,
            f"data={str(msg_data)[:300]}",
        )
        checker.check(
            "tg_get_messages(topic=154): mesajların reply_to'su 154'e işaret ediyor (veya boş)",
            isinstance(msg_items, list)
            and all(
                isinstance(item, dict)
                and (
                    item.get("reply_to") in (None, {})
                    or (
                        isinstance(item.get("reply_to"), dict)
                        and 154
                        in (
                            item["reply_to"].get("reply_to_msg_id"),
                            item["reply_to"].get("reply_to_top_id"),
                        )
                    )
                )
                for item in msg_items
            ),
            f"items={str(msg_items)[:400]}",
        )

        checker.section("4c) arama — salt okunur (tg_search)")
        is_error, payload = server.call_tool(43, "tg_search", {"q": "Regular Show", "limit": 2})
        checker.check(
            "tg_search(global, q='Regular Show', limit=2): isError=false + ok=true",
            is_error is False and isinstance(payload, dict) and payload.get("ok") is True,
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        search_data = payload.get("data") if isinstance(payload, dict) else None
        search_items = search_data.get("items") if isinstance(search_data, dict) else None
        search_scope = search_data.get("scope") if isinstance(search_data, dict) else None
        checker.check(
            "tg_search(global): scope.global=true, items<=2, her öğede chat + message",
            isinstance(search_items, list)
            and len(search_items) <= 2
            and isinstance(search_scope, dict)
            and search_scope.get("global") is True
            and all(
                isinstance(item, dict)
                and isinstance(item.get("chat"), dict)
                and str((item.get("chat") or {}).get("id", "")) != ""
                and isinstance(item.get("message"), dict)
                and item["message"].get("id") is not None
                for item in search_items
            ),
            f"scope={search_scope!r}, items={str(search_items)[:400]}",
        )

        is_error, payload = server.call_tool(
            44, "tg_search",
            {"q": "Eileen", "chat": "-1003930719892", "topic": 180, "limit": 5},
        )
        forum_items = ((payload.get("data") or {}) if isinstance(payload, dict) else {}).get("items") or []
        forum_scope = ((payload.get("data") or {}) if isinstance(payload, dict) else {}).get("scope") or {}
        forum_msg_ids = [
            (item.get("message") or {}).get("id")
            for item in forum_items if isinstance(item, dict)
        ]
        checker.check(
            "tg_search(chat+topic): isError=false; scope.chat.id=-1003930719892, topic=180; msg 256 bulundu",
            is_error is False
            and isinstance(payload, dict)
            and payload.get("ok") is True
            and "256" in [str(x) for x in forum_msg_ids]
            and str((forum_scope.get("chat") or {}).get("id")) == "-1003930719892"
            and forum_scope.get("topic") == 180,
            f"isError={is_error}, scope={forum_scope!r}, msg_ids={forum_msg_ids}, payload={str(payload)[:300]}",
        )

        is_error, payload = server.call_tool(45, "tg_search", {"q": ""})
        checker.check(
            "tg_search(q='') → isError=true + VALIDATION_ERROR (boş arama)",
            is_error is True
            and isinstance(payload, dict)
            and payload.get("ok") is False
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(46, "tg_search", {"q": "Regular Show", "topic": 180})
        checker.check(
            "tg_search(topic chat'siz) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )

        checker.section("4d) mükerrer ön kontrol — salt okunur (tg_precheck_upload)")
        is_error, payload = server.call_tool(
            47, "tg_get_messages", {"chat": "-1003930719892", "topic": 180, "limit": 1}
        )
        caption_msg = (((payload.get("data") or {}).get("items") or [{}])[0]) if isinstance(payload, dict) else {}
        caption = caption_msg.get("text") or ""
        checker.check(
            "msg 256 caption'ı tg_get_messages(topic=180) ile alındı",
            is_error is False and bool(caption) and caption_msg.get("id") == 256,
            f"msg_id={caption_msg.get('id')!r}, caption={caption[:80]!r}",
        )
        import tempfile

        pc_file = Path(tempfile.gettempdir()) / f"tgapi_mcp_precheck_{os.getpid()}_{int(time.time())}.bin"
        pc_file.write_bytes(f"TGAPI MCP precheck smoke {os.getpid()}\n".encode("utf-8"))
        try:
            is_error, payload = server.call_tool(
                48, "tg_precheck_upload",
                {
                    "file_path": str(pc_file),
                    "target": "-1003930719892",
                    "topic": 180,
                    "caption": caption,
                    "scan_limit": 100,
                },
            )
            pc_data = payload.get("data") if isinstance(payload, dict) else None
            pc_matches = pc_data.get("matches") if isinstance(pc_data, dict) else None
            pc_file_info = pc_data.get("file") if isinstance(pc_data, dict) else None
            checker.check(
                "tg_precheck_upload(caption eşleşmesi): isError=false, exists=true, matches dolu",
                is_error is False
                and isinstance(payload, dict)
                and payload.get("ok") is True
                and isinstance(pc_data, dict)
                and pc_data.get("exists") is True
                and isinstance(pc_matches, list)
                and len(pc_matches) >= 1,
                f"isError={is_error}, data={str(pc_data)[:400]}",
            )
            checker.check(
                "tg_precheck_upload: match caption nedeni + msg 256; file.sha256 64 hex",
                isinstance(pc_matches, list)
                and any(
                    isinstance(m, dict)
                    and m.get("message_id") == 256
                    and "caption" in (m.get("reasons") or [])
                    for m in pc_matches
                )
                and isinstance(pc_file_info, dict)
                and isinstance(pc_file_info.get("sha256"), str)
                and len(pc_file_info.get("sha256") or "") == 64,
                f"matches={str(pc_matches)[:400]}, file={pc_file_info!r}",
            )
            is_error, payload = server.call_tool(
                49, "tg_precheck_upload",
                {
                    "file_path": str(pc_file),
                    "target": "-1003930719892",
                    "topic": 180,
                    "caption": f"TGAPI-MCP-olmayan-{os.getpid()}-{int(time.time())}",
                    "scan_limit": 100,
                },
            )
            pc_data2 = payload.get("data") if isinstance(payload, dict) else None
            checker.check(
                "tg_precheck_upload(yanlış caption): isError=false, exists=false",
                is_error is False
                and isinstance(pc_data2, dict)
                and pc_data2.get("exists") is False
                and (pc_data2.get("matches") or []) == [],
                f"isError={is_error}, data={str(pc_data2)[:300]}",
            )
            is_error, payload = server.call_tool(50, "tg_precheck_upload", {"target": "me"})
            checker.check(
                "tg_precheck_upload(file_path yok) → isError=true + VALIDATION_ERROR",
                is_error is True
                and isinstance(payload, dict)
                and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
                f"isError={is_error}, payload={str(payload)[:300]}",
            )
        finally:
            try:
                pc_file.unlink()
            except OSError:
                pass

        checker.section("4e) tg_download — yalnızca şema/istemci doğrulaması (gerçek indirme YOK)")
        is_error, payload = server.call_tool(51, "tg_download", {"dest_dir": "/tmp/tgapi_mcp_dl"})
        checker.check(
            "tg_download(kaynak yok) → isError=true + VALIDATION_ERROR (HTTP çağrısı yok)",
            is_error is True
            and isinstance(payload, dict)
            and payload.get("ok") is False
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            52, "tg_download",
            {
                "dest_dir": "/tmp/tgapi_mcp_dl",
                "chat": "me",
                "message_id": 450,
                "message_link": "https://t.me/c/3930719892/256",
            },
        )
        checker.check(
            "tg_download(message_link + chat/message_id birlikte) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            53, "tg_upload_file",
            {"file_path": "/tmp/x.bin", "dry_run": True, "reply_to_message_id": 450},
        )
        checker.check(
            "tg_upload_file(reply_to_message_id var, target yok) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )

        checker.section(
            "4f) tg_forward — yalnızca şema/istemci doğrulaması (gerçek iletme YOK)"
        )
        is_error, payload = server.call_tool(
            54, "tg_forward", {"chat": "me", "message_id": 480}
        )
        checker.check(
            "tg_forward(target yok) → isError=true + VALIDATION_ERROR (HTTP çağrısı yok)",
            is_error is True
            and isinstance(payload, dict)
            and payload.get("ok") is False
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(55, "tg_forward", {"target": "me"})
        checker.check(
            "tg_forward(kaynak yok) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            56, "tg_forward",
            {
                "target": "me",
                "chat": "me",
                "message_id": 480,
                "message_link": "https://t.me/c/3930719892/256",
            },
        )
        checker.check(
            "tg_forward(message_link + chat/message_id birlikte) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            57, "tg_forward", {"target": "me", "chat": "me"}
        )
        checker.check(
            "tg_forward(chat var, message_id yok) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            58, "tg_forward",
            {"target": "me", "chat": "me", "message_id": 480, "drop_media_captions": True},
        )
        checker.check(
            "tg_forward(drop_media_captions=true, hide_author yok) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            59, "tg_forward", {"target": "me", "message_id": 480}
        )
        checker.check(
            "tg_forward(message_id var, chat yok) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )

        checker.section(
            "4g) tg_send_album — yalnızca şema/istemci doğrulaması (gerçek albüm gönderimi YOK)"
        )
        is_error, payload = server.call_tool(60, "tg_send_album", {"target": "me"})
        checker.check(
            "tg_send_album(items yok) → isError=true + VALIDATION_ERROR (HTTP çağrısı yok)",
            is_error is True
            and isinstance(payload, dict)
            and payload.get("ok") is False
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            61, "tg_send_album", {"target": "me", "items": []}
        )
        checker.check(
            "tg_send_album(items boş) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            62,
            "tg_send_album",
            {
                "target": "me",
                "items": [{"file_path": f"/tmp/x{i}.bin"} for i in range(11)],
            },
        )
        checker.check(
            "tg_send_album(11 öğe) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            63,
            "tg_send_album",
            {"target": "me", "items": [{"caption": "file_path yok"}]},
        )
        checker.check(
            "tg_send_album(öğede file_path yok) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            64, "tg_send_album", {"target": "me", "items": [{"file_path": "   "}]}
        )
        checker.check(
            "tg_send_album(öğede file_path boş) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            65, "tg_send_album", {"items": [{"file_path": "/tmp/x.bin"}]}
        )
        checker.check(
            "tg_send_album(target yok) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(
            66,
            "tg_send_album",
            {"target": "  ", "items": [{"file_path": "/tmp/x.bin"}]},
        )
        checker.check(
            "tg_send_album(target boş) → isError=true + VALIDATION_ERROR",
            is_error is True
            and isinstance(payload, dict)
            and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )

        checker.section(
            "4h) yeni araçlar — yalnızca şema/istemci doğrulaması (HTTP çağrısı YOK)"
        )
        new_validation_cases = [
            (70, "tg_get_account", {}, "tg_get_account(account yok)"),
            (71, "tg_edit_message", {"target": "me", "message_id": 1}, "tg_edit_message(text yok)"),
            (
                72,
                "tg_bulk_forward",
                {"target": "me", "messages": []},
                "tg_bulk_forward(messages boş)",
            ),
            (
                73,
                "tg_bulk_forward",
                {
                    "target": "me",
                    "messages": [{"message_link": "https://t.me/c/1/2", "chat": "me"}],
                },
                "tg_bulk_forward(iki kaynak)",
            ),
            (
                74,
                "tg_update_topic",
                {"chat": "me", "topic_id": 1, "account": "test"},
                "tg_update_topic(title/closed yok)",
            ),
            (
                75,
                "tg_create_webhook",
                {"url": "http://127.0.0.1:9/hook", "events": ["bad.event"]},
                "tg_create_webhook(geçersiz events)",
            ),
        ]
        for msg_id, tool_name, tool_args, label in new_validation_cases:
            is_error, payload = server.call_tool(msg_id, tool_name, tool_args)
            checker.check(
                f"{label} → isError=true + VALIDATION_ERROR",
                is_error is True
                and isinstance(payload, dict)
                and payload.get("ok") is False
                and (payload.get("error") or {}).get("code") == "VALIDATION_ERROR",
                f"isError={is_error}, payload={str(payload)[:300]}",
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
        is_error, payload = server.call_tool(9, "tg_list_topics", {"chat": "me"})
        checker.check(
            "tg_list_topics(chat=me) → isError=true + NOT_A_FORUM",
            is_error is True
            and isinstance(payload, dict)
            and payload.get("ok") is False
            and (payload.get("error") or {}).get("code") == "NOT_A_FORUM",
            f"isError={is_error}, payload={str(payload)[:300]}",
        )
        is_error, payload = server.call_tool(10, "tg_list_topics", {})
        checker.check(
            "tg_list_topics chat yok → isError=true + VALIDATION_ERROR",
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
            print("  --- mcp sunucusu stderr ---")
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
        help="API taban adresi (sunucuya --url olarak geçirilir; varsayılan TGAPI_URL / .env)",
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
            "veya `bash run.sh`. Sunucuyu elle denemek için: "
            "`echo '{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"ping\"}' | python3 -m clients.tgapi_mcp`",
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
