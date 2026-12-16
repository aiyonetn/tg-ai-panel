"""TG AI Panel — MCP JSON-RPC sunucu çekirdeği ve giriş noktası.

Taşıma katmanından bağımsız `MCPServer` (JSON-RPC 2.0 / MCP dispatch) ile
`main` giriş noktasını içerir. stdout'a YALNIZCA JSON-RPC mesajları yazılır;
tüm loglar stderr'e gider.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Mapping, Optional

from clients.tgapi_client import (
    DEFAULT_BASE_URL,
    ApiError,
    TGAPIClient,
    UsageError,
    get_setting,
)

from .hints import HINTS, ToolValidationError, error_envelope
from .tools.registry import TOOL_HANDLERS
from .tools.schemas import TOOLS

SERVER_NAME = "tg-ai-panel"
SERVER_VERSION = "0.1.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

_INSTRUCTIONS = (
    "TG AI Panel (yerel Telegram kullanıcı hesabı) için MCP araçları. "
    "Önce tg_health ile sunucunun ayakta olduğunu doğrulayın; hesapları "
    "tg_list_accounts ile görün. Yükleme: büyük dosyalarda önce "
    "tg_upload_file(dry_run=true) ile hız ölçün, sonra gerçek gönderim için "
    "target='me' (Kaydedilenler) kullanın; iş async'tir, `wait_seconds` ile "
    "bekleyebilir veya tg_get_job/tg_wait_job kullanabilirsiniz. Mükerrer "
    "yüklemeden kaçınmak için tg_precheck_upload ile salt okunur ön kontrol "
    "yapın veya tg_upload_file(precheck=true) kullanın (eşleşmede 409 "
    "DUPLICATE_UPLOAD, job oluşmaz). Mesaj aramak için tg_search (global, "
    "sohbet veya forum konusu; salt okunur); bulunan mesajı yanıtlamak için "
    "tg_send_message/tg_upload_file `reply_to_message_id` alanını kullanın. "
    "Forum gruplarında konuları tg_list_topics ile listeleyin, seçtiğiniz "
    "konunun mesajlarını tg_get_messages(topic=ID) ile okuyun; gönderimde "
    "`topic` verebilirsiniz. Medya/dosya indirmek için tg_download "
    "(message_link veya chat+message_id, dest_dir zorunlu; salt okuma) "
    "kullanın. Bir mesajı Telegram forward olarak iletmek için tg_forward "
    "(kaynak message_link veya chat+message_id, target zorunlu; içerik "
    "yeniden yüklenmez; `hide_author` orijinal göndereni gizler; "
    "`drop_media_captions` caption'ı atar ve hide_author=true ister) "
    "kullanın. Birden fazla dosyayı (1..10 öğe) TEK job'da göndermek için "
    "tg_send_album kullanın: aynı medya sınıfındaki öğeler (tümü video veya "
    "tümü belge) tek Telegram medya grubunda birleşir (`grouped=true`, ortak "
    "`grouped_id`); karışık sınıf (ör. video + `.srt`/`.vtt` altyazı) ayrı "
    "ardışık mesajlarda gider (`grouped=false`, `result.groups`) ama yine tek "
    "job'dur (ikinci job/kuyruk yok; Telegram karışık medya sınıfını aynı "
    "grupta kabul etmez). `items` 1..10 öğedir, `dry_run` yoktur, öğeler "
    "sırayla yüklenir, `.srt`/`.vtt`/`.ass`/`.ssa` auto'da doküman olur; "
    "altyazının Telegram istemcisinde videoya otomatik bağlanması doğrulanmadı "
    "(ürün vaadi değildir). Webhook yönetimi için tg_list_webhooks/"
    "tg_create_webhook/tg_get_webhook/tg_update_webhook/tg_test_webhook/"
    "tg_list_webhook_deliveries; job listeleme/iptal/retry ve SSE olayları için "
    "tg_list_jobs/tg_cancel_job/tg_retry_job/tg_job_events; hesap yaşam döngüsü "
    "için tg_get_account/tg_add_account/tg_remove_account/tg_account_status/"
    "tg_login_send_code/tg_login_verify/tg_login_qr_start/tg_login_qr_status/"
    "tg_logout; mesaj düzenleme/silme/reaction için tg_edit_message/"
    "tg_delete_message/tg_react_message; toplu iletme için tg_bulk_forward; "
    "sohbet yönetimi için tg_get_chat/tg_join_chat/tg_leave_chat/"
    "tg_list_participants/tg_create_invite/tg_create_topic/tg_get_topic/"
    "tg_update_topic/tg_pin_message kullanın. Testlerde gruplara mesaj "
    "GÖNDERMEYİN; yalnızca `test` hesabı ve `me` hedefi kullanılır. Silme, "
    "oturum kapatma, hesap kaldırma gibi yıkıcı işlemleri onaysız çalıştırmayın. "
    "Ayrıntı: docs/AI_KULLANIM.md."
)


def log(message: str) -> None:
    """Logları yalnızca stderr'e yazar (stdout JSON-RPC'ye ayrılmıştır)."""
    try:
        sys.stderr.write(f"[tgapi-mcp] {message}\n")
        sys.stderr.flush()
    except Exception:  # pragma: no cover - stderr kapalıysa sessizce geç
        pass


# ---------------------------------------------------------------------------
# JSON-RPC 2.0 / MCP katmanı
# ---------------------------------------------------------------------------


class JsonRpcError(Exception):
    """JSON-RPC hata yanıtı üretmek için kullanılan iç istisna."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def jsonrpc_error(msg_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": int(code), "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": error}


def tool_result(envelope: Mapping[str, Any], *, is_error: bool) -> Dict[str, Any]:
    """MCP `tools/call` sonucu: metin içinde JSON zarf."""
    return {
        "content": [
            {"type": "text", "text": json.dumps(envelope, ensure_ascii=False)}
        ],
        "isError": bool(is_error),
    }


class MCPServer:
    """MCP JSON-RPC mesajlarını işleyen, taşımadan bağımsız sunucu çekirdeği."""

    def __init__(
        self,
        client: Optional[TGAPIClient] = None,
        *,
        server_name: str = SERVER_NAME,
        server_version: str = SERVER_VERSION,
    ) -> None:
        self.client = client if client is not None else TGAPIClient()
        self.server_name = server_name
        self.server_version = server_version
        self.protocol_version = DEFAULT_PROTOCOL_VERSION
        self.initialized = False

    # -- mesaj işleme -------------------------------------------------------

    def handle_message(self, message: Any) -> Any:
        """Tek bir mesajı (veya batch listesini) işler; yanıt yoksa None döner."""
        if isinstance(message, list):
            if not message:
                return jsonrpc_error(None, -32600, "Invalid Request: boş batch")
            responses: List[Dict[str, Any]] = []
            for item in message:
                response = self._handle_single(item)
                if response is not None:
                    responses.append(response)
            return responses if responses else None
        return self._handle_single(message)

    def _handle_single(self, message: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(message, Mapping):
            return jsonrpc_error(
                None, -32600, "Invalid Request: mesaj bir JSON nesnesi olmalı"
            )
        has_id = "id" in message and message.get("id") is not None
        msg_id = message.get("id")
        method = message.get("method")
        if not isinstance(method, str) or not method:
            if has_id:
                return jsonrpc_error(
                    msg_id, -32600, "Invalid Request: 'method' eksik veya metin değil"
                )
            return None

        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, Mapping):
            if has_id:
                return jsonrpc_error(
                    msg_id, -32602, "Invalid params: 'params' bir nesne olmalı"
                )
            return None

        if not has_id:
            # Bildirim (notification): yanıt yazılmaz.
            self._handle_notification(method, params)
            return None

        try:
            result = self._dispatch(method, params)
        except JsonRpcError as exc:
            return jsonrpc_error(msg_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # pragma: no cover - savunma amaçlı
            log(f"iç hata ({method}): {type(exc).__name__}: {exc}")
            return jsonrpc_error(
                msg_id, -32603, f"Internal error: {type(exc).__name__}: {exc}"
            )
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _handle_notification(self, method: str, params: Mapping[str, Any]) -> None:
        if method in ("notifications/initialized", "initialized"):
            self.initialized = True
            return
        # Diğer bildirimler (örn. notifications/cancelled) sessizce yok sayılır.
        return

    def _dispatch(self, method: str, params: Mapping[str, Any]) -> Any:
        if method == "initialize":
            client_version = params.get("protocolVersion")
            protocol = (
                client_version.strip()
                if isinstance(client_version, str) and client_version.strip()
                else DEFAULT_PROTOCOL_VERSION
            )
            self.protocol_version = protocol
            return {
                "protocolVersion": protocol,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {
                    "name": self.server_name,
                    "version": self.server_version,
                },
                "instructions": _INSTRUCTIONS,
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            return self._call_tool(params)
        if method == "resources/list":
            return {"resources": []}
        if method == "resources/templates/list":
            return {"resourceTemplates": []}
        if method == "prompts/list":
            return {"prompts": []}
        raise JsonRpcError(-32601, f"Method not found: {method}")

    def _call_tool(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or not name:
            return tool_result(
                error_envelope(
                    "INVALID_ARGUMENTS", "tools/call için 'name' (araç adı) zorunludur"
                ),
                is_error=True,
            )
        if not isinstance(arguments, Mapping):
            return tool_result(
                error_envelope(
                    "INVALID_ARGUMENTS", "'arguments' bir JSON nesnesi olmalı"
                ),
                is_error=True,
            )
        handler = TOOL_HANDLERS.get(name)
        if handler is None:
            valid = ", ".join(TOOL_HANDLERS)
            return tool_result(
                error_envelope(
                    "UNKNOWN_TOOL", f"Bilinmeyen araç: {name}. Geçerli araçlar: {valid}"
                ),
                is_error=True,
            )

        try:
            data = handler(self.client, arguments)
        except ToolValidationError as exc:
            return tool_result(
                error_envelope(
                    "VALIDATION_ERROR",
                    str(exc),
                    details={"argument_error": True, "argument": str(exc)},
                ),
                is_error=True,
            )
        except UsageError as exc:
            return tool_result(
                error_envelope("CONFIG_ERROR", str(exc)), is_error=True
            )
        except ApiError as exc:
            envelope = exc.envelope()
            hint = HINTS.get(exc.code)
            if hint:
                envelope["hint"] = hint
            if exc.kind != "api":
                log(f"araç '{name}' ağ hatası: {exc.code}: {exc.message}")
            return tool_result(envelope, is_error=True)
        except Exception as exc:  # pragma: no cover - savunma amaçlı
            log(f"araç '{name}' beklenmeyen hata: {type(exc).__name__}: {exc}")
            return tool_result(
                error_envelope(
                    "INTERNAL",
                    f"Beklenmeyen hata: {type(exc).__name__}: {exc}",
                    retryable=True,
                ),
                is_error=True,
            )

        envelope = {
            "ok": True,
            "data": data,
            "request_id": self.client.last_request_id,
        }
        return tool_result(envelope, is_error=False)


# ---------------------------------------------------------------------------
# Giriş noktası
# ---------------------------------------------------------------------------


def main(argv: Optional[List[str]] = None) -> int:
    """MCP stdio sunucusu giriş noktası."""
    parser = argparse.ArgumentParser(
        prog="python -m clients.tgapi_mcp",
        description=(
            "TG AI Panel için stdlib MCP stdio sunucusu (JSON-RPC 2.0). "
            "Genellikle bir MCP istemcisi tarafından alt süreç olarak başlatılır; "
            "elle çalıştırıldığında stdin'den JSON-RPC mesajları okur."
        ),
        epilog=(
            "Ortam: TGAPI_URL (vars. http://127.0.0.1:8099), TGAPI_API_KEY "
            "(env yoksa telegram-api/.env). stdout'a yalnızca JSON-RPC yazılır."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {SERVER_VERSION}"
    )
    parser.add_argument(
        "--url",
        default=None,
        metavar="URL",
        help="API taban adresi (varsayılan: TGAPI_URL veya http://127.0.0.1:8099)",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        metavar="ANAHTAR",
        help="API anahtarı (varsayılan: TGAPI_API_KEY ortam değişkeni veya .env)",
    )
    args = parser.parse_args(argv)

    base_url = args.url or get_setting("TGAPI_URL", DEFAULT_BASE_URL) or DEFAULT_BASE_URL
    client = TGAPIClient(base_url=base_url, api_key=args.api_key)
    server = MCPServer(client)
    from .transport_stdio import serve_stdio

    try:
        return serve_stdio(server)
    except KeyboardInterrupt:  # pragma: no cover - istemci kapatması
        log("kesinti (Ctrl-C); çıkılıyor")
        return 0
    except BrokenPipeError:  # pragma: no cover - stdout kapandı
        return 0
