#!/usr/bin/env python3
"""TG AI Panel — bağımsız (stdlib) MCP stdio sunucusu.

Model Context Protocol (MCP) istemcilerinin (DSH, Claude Desktop, Cursor,
VS Code, kendi ajanınız...) TG AI Panel'sini araç olarak kullanmasını sağlar.
Yalnızca Python standart kütüphanesi + yerel `tgapi_client.py` kullanır; ek
paket gerekmez.

Taşıma: stdio üzerinden JSON-RPC 2.0. Varsayılan çerçeveleme satır başına bir
JSON mesajıdır (MCP stdio standardı, `\n` ile ayrılır). Girdi olarak
`Content-Length` başlıklı LSP tarzı çerçeveleme de desteklenir; yanıt aynı
çerçeveleme ile yazılır. stdout'a YALNIZCA JSON-RPC mesajları yazılır; tüm
loglar stderr'e gider.

Desteklenen metotlar:
    initialize                  (client protocolVersion'ı yankılanır; yoksa "2024-11-05")
    notifications/initialized   (bildirim; yanıt yok)
    ping                        ({} döner)
    tools/list                  (8 araç + JSON Schema girdileri)
    tools/call                  ({content:[{type:"text",text:"<JSON>"}], isError:bool})
    resources/list, prompts/list, resources/templates/list  (boş listeler; uyumluluk)

Araçlar:
    tg_health, tg_list_accounts, tg_upload_file, tg_send_message,
    tg_get_job, tg_wait_job, tg_list_chats, tg_get_messages

Yapılandırma: TGAPI_URL (vars. http://127.0.0.1:8099) ve TGAPI_API_KEY;
ortam değişkeni yoksa telegram-api/.env dosyasından okunur (tgapi_client ile
aynı kurallar). Çalıştırma:

    python3 mcp_server.py                # MCP istemcisi stdio üzerinden konuşur
    TGAPI_URL=http://127.0.0.1:8099 TGAPI_API_KEY=... python3 mcp_server.py

`tools/call` yanıtındaki metin JSON'dur:
    başarılı: {"ok": true, "data": <sonuç>, "request_id": "req_..."}
    hata:     {"ok": false, "error": {"code","message","retryable","details"},
               "request_id": ..., "hint": "..."}  → isError: true

Not: `isError` yalnızca API/istek/doğrulama/aktarım hatasını gösterir.
İşin kendisi (job) başarısız olduysa çağrı yine `isError: false` döner; job'ın
`status` ve `error` alanlarına bakın (örn. `failed` + `FLOOD_WAIT`).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Mapping, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import tgapi_client  # noqa: E402  (yerel modül; stdlib dışı bağımlılık yok)
from tgapi_client import (  # noqa: E402
    DEFAULT_BASE_URL,
    ApiError,
    TGAPIClient,
    UsageError,
    get_setting,
    wait_for_job,
)

SERVER_NAME = "tg-ai-panel"
SERVER_VERSION = "0.1.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

#: `wait_seconds` / `timeout_seconds` için üst sınır (sn).
MAX_WAIT_SECONDS = 3600.0
#: `tg_wait_job` içinde sunucuya yapılan tek `/wait` çağrısının üst sınırı (sn).
WAIT_CHUNK_S = 60.0
#: MCP araç girdilerinde kabul edilen en büyük `limit` (sunucu ayrıca doğrular).
MAX_LIMIT = 100

_INSTRUCTIONS = (
    "TG AI Panel (yerel Telegram kullanıcı hesabı) için MCP araçları. "
    "Önce tg_health ile sunucunun ayakta olduğunu doğrulayın; hesapları "
    "tg_list_accounts ile görün. Yükleme: büyük dosyalarda önce "
    "tg_upload_file(dry_run=true) ile hız ölçün, sonra gerçek gönderim için "
    "target='me' (Kaydedilenler) kullanın; iş async'tir, `wait_seconds` ile "
    "bekleyebilir veya tg_get_job/tg_wait_job kullanabilirsiniz. Testlerde "
    "yalnızca `test` hesabı ve `me` hedefi kullanılır; v0.1'de silme yoktur. "
    "Ayrıntı: docs/AI_KULLANIM.md."
)


# ---------------------------------------------------------------------------
# Hata yardımcıları
# ---------------------------------------------------------------------------

_HINTS: Dict[str, str] = {
    "UNAUTHORIZED": (
        "TGAPI_API_KEY değerini kontrol edin (ortam değişkeni veya "
        "telegram-api/.env). Anahtar `X-API-Key` başlığıyla gönderilir."
    ),
    "CONFIG_ERROR": (
        "TGAPI_API_KEY ayarlayın: ortam değişkeni olarak verin veya "
        "telegram-api/.env dosyasına ekleyin."
    ),
    "CONNECTION_ERROR": (
        "Sunucu ayakta mı? `bash run.sh` ile başlatın ve TGAPI_URL'i kontrol "
        "edin (varsayılan http://127.0.0.1:8099)."
    ),
    "TIMEOUT": (
        "İşlem uzun sürdü. `tg_get_job` ile job durumunu kontrol edin; "
        "`tg_wait_job` ile tekrar bekleyebilirsiniz."
    ),
    "FILE_NOT_FOUND": "`file_path` var olan bir dosyaya işaret etmelidir.",
    "PATH_NOT_ALLOWED": (
        "Dosya, TGAPI_ALLOWED_ROOTS altındaki izinli köklerden birinde olmalı "
        "(bu kurulumda örn. /tmp veya ev dizini altı)."
    ),
    "FILE_TOO_LARGE": (
        "Dosya hesap tipine göre 2 GiB (non-premium) / 4 GiB (premium) "
        "sınırını aşıyor. Dosyayı bölün veya premium hesap kullanın."
    ),
    "ACCOUNT_UNKNOWN": "Geçerli hesap ID'lerini `tg_list_accounts` ile öğrenin.",
    "ACCOUNT_NOT_AUTHORIZED": (
        "Hesabın Telegram oturumu geçersiz/ yetkisiz. Session dosyasını ve "
        "hesap yapılandırmasını kontrol edin."
    ),
    "TARGET_INVALID": (
        "Hedefi kontrol edin: 'me' (Kaydedilenler), sayısal sohbet ID'si veya "
        "@kullanıcıadı. Testlerde yalnızca 'me' kullanın; önce "
        "`tg_list_chats` ile hedefi doğrulayabilirsiniz."
    ),
    "VALIDATION_ERROR": (
        "Parametreleri şemaya göre düzeltin: `topic` sayısal olmalı, geçerli "
        "`as` (auto/video/document), `concurrency` 1..32, `part_size_kb` "
        "128/256/512. Ayrıntı: docs/AI_KULLANIM.md."
    ),
    "IDEMPOTENCY_CONFLICT": (
        "Aynı `idempotency_key` farklı bir istekle kullanılmış. Yeni bir "
        "anahtar üretin veya aynı isteği aynı anahtarla tekrarlayın."
    ),
    "FLOOD_WAIT": (
        "Telegram flood beklemesi. `retryable=true` ise bir süre sonra işi "
        "yeniden deneyin (`retry` ucu / yeni istek); uzun flood'larda bekleyin."
    ),
    "VIDEO_METADATA_FAILED": (
        "`as='video'` için ffprobe başarısız oldu; `as='auto'` veya "
        "`as='document'` deneyin."
    ),
    "UNKNOWN_TOOL": "Geçerli araçları `tools/list` ile listeleyin.",
    "INVALID_ARGUMENTS": "Araç girdisini `tools/list` şemasına uygun gönderin.",
    "INTERNAL": "Sunucu tarafında beklenmeyen hata; `tg_health` ve sunucu loglarına bakın.",
}


class ToolValidationError(Exception):
    """Araç argümanı doğrulama hatası (HTTP'ye gitmeden döner)."""


def _error_envelope(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    details: Optional[Mapping[str, Any]] = None,
    request_id: Optional[str] = None,
) -> Dict[str, Any]:
    envelope: Dict[str, Any] = {
        "ok": False,
        "error": {
            "code": code,
            "message": message,
            "retryable": bool(retryable),
            "details": dict(details or {}),
        },
        "request_id": request_id,
    }
    hint = _HINTS.get(code)
    if hint:
        envelope["hint"] = hint
    return envelope


# ---------------------------------------------------------------------------
# Argüman doğrulama yardımcıları
# ---------------------------------------------------------------------------


def _require_str(args: Mapping[str, Any], key: str, *, allow_empty: bool = False) -> str:
    value = _opt_str(args, key, allow_empty=allow_empty)
    if value is None:
        raise ToolValidationError(f"'{key}' zorunlu ve boş olmayan bir metin olmalı")
    return value


def _opt_str(
    args: Mapping[str, Any], key: str, *, allow_empty: bool = False
) -> Optional[str]:
    if key not in args or args[key] is None:
        return None
    value = args[key]
    if not isinstance(value, str):
        raise ToolValidationError(f"'{key}' bir metin (string) olmalı")
    if not allow_empty and not value.strip():
        raise ToolValidationError(f"'{key}' boş olamaz")
    return value


def _get_int(
    args: Mapping[str, Any],
    key: str,
    *,
    required: bool = False,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
    default: Optional[int] = None,
) -> Optional[int]:
    if key not in args or args[key] is None:
        if required:
            raise ToolValidationError(f"'{key}' zorunlu bir tam sayı olmalı")
        return default
    value = args[key]
    if isinstance(value, bool):
        raise ToolValidationError(f"'{key}' bir tam sayı olmalı (true/false değil)")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            raise ToolValidationError(f"'{key}' bir tam sayı olmalı") from None
    if not isinstance(value, int):
        raise ToolValidationError(f"'{key}' bir tam sayı olmalı")
    if minimum is not None and value < minimum:
        raise ToolValidationError(f"'{key}' en az {minimum} olmalı (verilen: {value})")
    if maximum is not None and value > maximum:
        raise ToolValidationError(f"'{key}' en fazla {maximum} olabilir (verilen: {value})")
    return value


def _get_number(
    args: Mapping[str, Any],
    key: str,
    *,
    minimum: float = 0.0,
    maximum: float = MAX_WAIT_SECONDS,
    default: float = 0.0,
) -> float:
    if key not in args or args[key] is None:
        return float(default)
    value = args[key]
    if isinstance(value, bool):
        raise ToolValidationError(f"'{key}' sayısal bir değer olmalı")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ToolValidationError(f"'{key}' sayısal bir değer olmalı") from None
    if not isinstance(value, (int, float)):
        raise ToolValidationError(f"'{key}' sayısal bir değer olmalı")
    value = float(value)
    if value != value or value in (float("inf"), float("-inf")):  # NaN/inf
        raise ToolValidationError(f"'{key}' sonlu bir sayı olmalı")
    if value < minimum:
        raise ToolValidationError(f"'{key}' en az {minimum:g} olmalı (verilen: {value:g})")
    if value > maximum:
        raise ToolValidationError(f"'{key}' en fazla {maximum:g} olabilir (verilen: {value:g})")
    return value


def _get_bool(args: Mapping[str, Any], key: str, *, default: bool = False) -> bool:
    if key not in args or args[key] is None:
        return default
    value = args[key]
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "evet"):
            return True
        if lowered in ("false", "0", "no", "hayır", "hayir"):
            return False
    raise ToolValidationError(f"'{key}' true/false (boolean) olmalı")


# ---------------------------------------------------------------------------
# Araç girdi şemaları (JSON Schema)
# ---------------------------------------------------------------------------


def _schema(properties: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    schema: Dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = list(required)
    return schema


_ACCOUNT_PROP = {
    "type": "string",
    "description": "Hesap ID'si (örn. 'test'). Verilmezse sunucunun varsayılan hesabı kullanılır.",
}
_WAIT_SECONDS_PROP = {
    "type": "number",
    "minimum": 0,
    "maximum": MAX_WAIT_SECONDS,
    "description": (
        "0'dan büyükse iş terminal (done/failed/canceled) olana kadar en fazla "
        "bu kadar saniye beklenir ve sonuç {'job': ..., 'timed_out': bool} olur; "
        "0 veya yoksa yalnızca job oluşturulur ve hemen döner."
    ),
}

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "tg_health",
        "description": (
            "TG AI Panel sağlık durumunu döndürür (anahtarsız): durum, sürüm, "
            "AES arka ucu (cryptg), varsayılan hesap, hesaplar, job sayaçları. "
            "İlk çağrı olarak sunucunun ayakta olduğunu doğrulamak için kullanın."
        ),
        "inputSchema": _schema({}),
    },
    {
        "name": "tg_list_accounts",
        "description": (
            "Tanımlı Telegram hesaplarını listeler (id, etiket, varsayılan, session "
            "yolu). İsteğe bağlı `account` verilirse o hesabın profilini (user_id, "
            "premium, DC, max_parts, max_file_bytes) döndürür; bu çağrı Telegram'a "
            "bağlanır. Testlerde yalnızca 'test' hesabını kullanın."
        ),
        "inputSchema": _schema(
            {
                "account": {
                    "type": "string",
                    "description": "Hesap ID'si (örn. 'test'); verilirse profil döner, verilmezse liste.",
                }
            }
        ),
    },
    {
        "name": "tg_upload_file",
        "description": (
            "Yerel bir dosyayı Telegram'a yükler (POST /v1/uploads) ve async job "
            "oluşturur. `dry_run=true` mesaj GÖNDERMEZ, yalnızca yükleme hızını "
            "ölçer (target gerekmez). Gerçek gönderimde `target` zorunludur; "
            "testlerde yalnızca 'me' (Kaydedilenler) hedefini kullanın. "
            "`wait_seconds` verilirse iş terminal olana kadar beklenir ve "
            "{job, timed_out} döner; verilmezse oluşturulan job döner (sonra "
            "tg_get_job/tg_wait_job kullanın). Boyut sınırı: non-premium 2 GiB, "
            "premium 4 GiB. v0.1'de silme yoktur. 'as' varsayılanı auto: video "
            "uzantısı + ffprobe başarılıysa video, değilse doküman."
        ),
        "inputSchema": _schema(
            {
                "file_path": {
                    "type": "string",
                    "description": (
                        "Yüklenecek yerel dosyanın yolu. MUTLAK yol önerilir "
                        "(örn. /tmp/test.bin veya /home/kullanici/dosya.mkv); "
                        "göreli yollar MCP sürecinin çalışma dizinine göre "
                        "mutlaklaştırılır. Dosya izinli kökler altında olmalıdır."
                    ),
                },
                "target": {
                    "type": "string",
                    "description": (
                        "Hedef sohbet: 'me' (Kaydedilenler), sayısal sohbet ID'si "
                        "veya @kullanıcıadı. dry_run=false ise zorunludur."
                    ),
                },
                "topic": {
                    "type": "integer",
                    "description": "Forum konu ID'si (opsiyonel; target ile birlikte kullanılır).",
                },
                "caption": {
                    "type": "string",
                    "description": "Mesaj başlığı (opsiyonel; varsayılan boş).",
                },
                "account": _ACCOUNT_PROP,
                "as": {
                    "type": "string",
                    "enum": ["auto", "video", "document"],
                    "description": "Gönderim türü: auto (varsayılan), video veya document.",
                },
                "concurrency": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 32,
                    "description": "Paralel parça sayısı (1..32; varsayılan 8, en iyi 8–16).",
                },
                "part_size_kb": {
                    "type": "integer",
                    "enum": [128, 256, 512],
                    "description": "Parça boyutu KiB (128, 256 veya 512; varsayılan 512).",
                },
                "thumbnail": {
                    "type": "string",
                    "description": "Kapak: 'auto' (varsayılan), 'none' veya izinli kök altında JPG yolu.",
                },
                "parse_mode": {
                    "type": "string",
                    "enum": ["html", "md"],
                    "description": "Caption ayrıştırma modu (html, md veya verilmez).",
                },
                "supports_streaming": {
                    "type": "boolean",
                    "description": "Video streaming desteği (varsayılan true).",
                },
                "dry_run": {
                    "type": "boolean",
                    "description": "true ise yükleme yapılır ama mesaj gönderilmez; hız ölçmek için kullanın.",
                },
                "idempotency_key": {
                    "type": "string",
                    "description": (
                        "1..128 karakterlik anahtar. Aynı anahtar + aynı istek aynı "
                        "job'ı döndürür; farklı gövde 409 IDEMPOTENCY_CONFLICT verir."
                    ),
                },
                "wait_seconds": _WAIT_SECONDS_PROP,
            },
            required=["file_path"],
        ),
    },
    {
        "name": "tg_send_message",
        "description": (
            "Belirtilen sohbete metin mesajı gönderir (POST /v1/messages) ve async "
            "job oluşturur. Testlerde yalnızca target='me' kullanın; başka "
            "sohbete/kanala izinsiz mesaj göndermeyin. `wait_seconds` verilirse "
            "iş terminal olana kadar beklenir ve {job, timed_out} döner; yoksa "
            "oluşturulan job döner."
        ),
        "inputSchema": _schema(
            {
                "target": {
                    "type": "string",
                    "description": "Hedef: 'me' (Kaydedilenler), sayısal sohbet ID'si veya @kullanıcıadı.",
                },
                "text": {"type": "string", "description": "Mesaj metni (boş olamaz)."},
                "topic": {
                    "type": "integer",
                    "description": "Forum konu ID'si (opsiyonel; target ile birlikte).",
                },
                "account": _ACCOUNT_PROP,
                "parse_mode": {
                    "type": "string",
                    "enum": ["html", "md"],
                    "description": "Metin ayrıştırma modu (html, md veya verilmez).",
                },
                "silent": {
                    "type": "boolean",
                    "description": "true ise sessiz gönderim (bildirim üretmez).",
                },
                "idempotency_key": {
                    "type": "string",
                    "description": "1..128 karakterlik idempotency anahtarı.",
                },
                "wait_seconds": _WAIT_SECONDS_PROP,
            },
            required=["target", "text"],
        ),
    },
    {
        "name": "tg_get_job",
        "description": (
            "Bir job'ın güncel durumunu döndürür (GET /v1/jobs/{job_id}): status "
            "(queued/running/uploading/sending/done/failed/canceled), progress, "
            "result, error. İşin kendi hatası burada `error` alanındadır; çağrı "
            "başarılıysa isError=false döner."
        ),
        "inputSchema": _schema(
            {
                "job_id": {
                    "type": "string",
                    "description": "Job ID'si (örn. job_1a2b3c4d5e6f).",
                }
            },
            required=["job_id"],
        ),
    },
    {
        "name": "tg_wait_job",
        "description": (
            "Bir job terminal (done/failed/canceled) olana kadar bekler; sonuç "
            "{job, timed_out} olur (GET /v1/jobs/{job_id}/wait). `timeout_seconds` "
            "toplam bekleme bütçesidir (varsayılan 60; 0 = anında durum döner; en "
            "fazla 3600). Süre dolarsa timed_out=true ve job'ın son durumu döner; "
            "bu bir API hatası değildir (isError=false)."
        ),
        "inputSchema": _schema(
            {
                "job_id": {"type": "string", "description": "Job ID'si."},
                "timeout_seconds": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": MAX_WAIT_SECONDS,
                    "description": "Toplam bekleme süresi (sn); varsayılan 60, 0 = beklemeden durum.",
                },
            },
            required=["job_id"],
        ),
    },
    {
        "name": "tg_list_chats",
        "description": (
            "Hesabın sohbet/diyalog listesini döndürür (GET /v1/chats): id, title, "
            "type, username, unread, last_message_date. `query` ile başlık/kullanıcı "
            "adı aranabilir. Bir hedefi göndermeden önce doğrulamak için kullanın; "
            "testlerde hedef 'me' olmalıdır."
        ),
        "inputSchema": _schema(
            {
                "account": _ACCOUNT_PROP,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LIMIT,
                    "description": "Liste boyutu (1..100; varsayılan 30).",
                },
                "query": {
                    "type": "string",
                    "description": "Başlık/kullanıcı adı araması (opsiyonel).",
                },
            }
        ),
    },
    {
        "name": "tg_get_messages",
        "description": (
            "Bir sohbetin son mesajlarını salt okunur listeler (GET /v1/messages): "
            "id, date, sender_id, text, reply_to, media. Gönderim sonrası doğrulama "
            "veya sohbet içeriğini okumak için kullanın. v0.1'de silme/değiştirme yoktur."
        ),
        "inputSchema": _schema(
            {
                "chat": {
                    "type": "string",
                    "description": "Sohbet: 'me' (Kaydedilenler), sayısal ID veya @kullanıcıadı.",
                },
                "account": _ACCOUNT_PROP,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LIMIT,
                    "description": "Mesaj sayısı (1..100; varsayılan 20).",
                },
                "offset_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Bu mesaj ID'sinden daha eski mesajları getir (sayfalama).",
                },
            },
            required=["chat"],
        ),
    },
]


# ---------------------------------------------------------------------------
# Araç uygulamaları
# ---------------------------------------------------------------------------


def _abs_path(raw: str) -> str:
    """Kullanıcı yolunu mutlaklaştırır (`~` genişletilir, göreli yol MCP cwd'sine göre)."""
    return os.path.abspath(os.path.expanduser(raw))


def _wait_result(
    client: TGAPIClient, job: Mapping[str, Any], wait_seconds: float
) -> Dict[str, Any]:
    """Job oluşturulduktan sonra `wait_seconds` kadar bekler; `{job, timed_out}` döner."""
    job_id = job.get("id")
    if not job_id:
        return {"job": dict(job), "timed_out": False}
    if job.get("status") in tgapi_client.TERMINAL_STATUSES:
        return {"job": dict(job), "timed_out": False}
    final_job, timed_out, _ = wait_for_job(
        client,
        str(job_id),
        total_timeout=float(wait_seconds),
        chunk=WAIT_CHUNK_S,
    )
    return {"job": final_job, "timed_out": bool(timed_out)}


def tool_health(client: TGAPIClient, args: Mapping[str, Any]) -> Dict[str, Any]:
    return client.health()


def tool_list_accounts(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = _opt_str(args, "account")
    if account:
        return client.account(account)
    return client.accounts()


def tool_upload_file(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    raw_path = _require_str(args, "file_path")
    target = _opt_str(args, "target")
    topic = _get_int(args, "topic", minimum=1)
    caption = _opt_str(args, "caption", allow_empty=True)
    account = _opt_str(args, "account")
    upload_as = _opt_str(args, "as")
    if upload_as is not None and upload_as not in ("auto", "video", "document"):
        raise ToolValidationError("'as' değeri auto, video veya document olmalı")
    concurrency = _get_int(args, "concurrency", minimum=1, maximum=32)
    part_size_kb = _get_int(args, "part_size_kb")
    if part_size_kb is not None and part_size_kb not in (128, 256, 512):
        raise ToolValidationError("'part_size_kb' 128, 256 veya 512 olmalı")
    thumbnail = _opt_str(args, "thumbnail")
    parse_mode = _opt_str(args, "parse_mode")
    if parse_mode is not None and parse_mode not in ("html", "md"):
        raise ToolValidationError("'parse_mode' html, md veya verilmez olmalı")
    supports_streaming = (
        _get_bool(args, "supports_streaming", default=True)
        if "supports_streaming" in args
        else None
    )
    dry_run = _get_bool(args, "dry_run", default=False)
    idempotency_key = _opt_str(args, "idempotency_key")
    wait_seconds = _get_number(args, "wait_seconds", default=0.0)

    if not dry_run and not target:
        raise ToolValidationError(
            "target zorunlu (dry_run=false iken). Test için target='me' kullanın "
            "veya hız ölçmek için dry_run=true verin."
        )
    if topic is not None and not target:
        raise ToolValidationError("topic verildiğinde target da zorunludur")

    body: Dict[str, Any] = {"file_path": _abs_path(raw_path)}
    if account:
        body["account"] = account
    if target:
        body["target"] = target
    if topic is not None:
        body["topic"] = int(topic)
    if caption is not None:
        body["caption"] = caption
    if parse_mode is not None:
        body["parse_mode"] = parse_mode
    if upload_as is not None:
        body["as"] = upload_as
    if supports_streaming is not None:
        body["supports_streaming"] = supports_streaming
    if thumbnail is not None:
        body["thumbnail"] = thumbnail
    if concurrency is not None:
        body["concurrency"] = int(concurrency)
    if part_size_kb is not None:
        body["part_size_kb"] = int(part_size_kb)
    if dry_run:
        body["dry_run"] = True
    if idempotency_key is not None:
        body["idempotency_key"] = idempotency_key

    job = client.create_upload(body)
    if wait_seconds > 0 and isinstance(job, Mapping):
        return _wait_result(client, job, wait_seconds)
    return job


def tool_send_message(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    target = _require_str(args, "target")
    text = _require_str(args, "text")
    topic = _get_int(args, "topic", minimum=1)
    account = _opt_str(args, "account")
    parse_mode = _opt_str(args, "parse_mode")
    if parse_mode is not None and parse_mode not in ("html", "md"):
        raise ToolValidationError("'parse_mode' html, md veya verilmez olmalı")
    silent = _get_bool(args, "silent", default=False)
    idempotency_key = _opt_str(args, "idempotency_key")
    wait_seconds = _get_number(args, "wait_seconds", default=0.0)

    body: Dict[str, Any] = {"target": target, "text": text}
    if account:
        body["account"] = account
    if topic is not None:
        body["topic"] = int(topic)
    if parse_mode is not None:
        body["parse_mode"] = parse_mode
    if silent:
        body["silent"] = True
    if idempotency_key is not None:
        body["idempotency_key"] = idempotency_key

    job = client.create_message(body)
    if wait_seconds > 0 and isinstance(job, Mapping):
        return _wait_result(client, job, wait_seconds)
    return job


def tool_get_job(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    job_id = _require_str(args, "job_id")
    return client.job(job_id)


def tool_wait_job(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    job_id = _require_str(args, "job_id")
    timeout_seconds = _get_number(args, "timeout_seconds", default=60.0)
    if timeout_seconds <= 0:
        data = client.wait_job(job_id, timeout_seconds=0)
        if isinstance(data, Mapping):
            return data
        return {"job": data, "timed_out": False}
    final_job, timed_out, _ = wait_for_job(
        client,
        job_id,
        total_timeout=timeout_seconds,
        chunk=WAIT_CHUNK_S,
    )
    return {"job": final_job, "timed_out": bool(timed_out)}


def tool_list_chats(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    account = _opt_str(args, "account")
    limit = _get_int(args, "limit", minimum=1, maximum=MAX_LIMIT)
    query = _opt_str(args, "query", allow_empty=True)
    return client.chats(account=account, limit=limit, query=query)


def tool_get_messages(client: TGAPIClient, args: Mapping[str, Any]) -> Any:
    chat = _require_str(args, "chat")
    account = _opt_str(args, "account")
    limit = _get_int(args, "limit", minimum=1, maximum=MAX_LIMIT)
    offset_id = _get_int(args, "offset_id", minimum=1)
    return client.messages(
        account=account, chat=chat, limit=limit, offset_id=offset_id
    )


TOOL_HANDLERS = {
    "tg_health": tool_health,
    "tg_list_accounts": tool_list_accounts,
    "tg_upload_file": tool_upload_file,
    "tg_send_message": tool_send_message,
    "tg_get_job": tool_get_job,
    "tg_wait_job": tool_wait_job,
    "tg_list_chats": tool_list_chats,
    "tg_get_messages": tool_get_messages,
}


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


def _jsonrpc_error(msg_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": int(code), "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": error}


def _tool_result(envelope: Mapping[str, Any], *, is_error: bool) -> Dict[str, Any]:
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
                return _jsonrpc_error(None, -32600, "Invalid Request: boş batch")
            responses: List[Dict[str, Any]] = []
            for item in message:
                response = self._handle_single(item)
                if response is not None:
                    responses.append(response)
            return responses if responses else None
        return self._handle_single(message)

    def _handle_single(self, message: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(message, Mapping):
            return _jsonrpc_error(
                None, -32600, "Invalid Request: mesaj bir JSON nesnesi olmalı"
            )
        has_id = "id" in message and message.get("id") is not None
        msg_id = message.get("id")
        method = message.get("method")
        if not isinstance(method, str) or not method:
            if has_id:
                return _jsonrpc_error(
                    msg_id, -32600, "Invalid Request: 'method' eksik veya metin değil"
                )
            return None

        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, Mapping):
            if has_id:
                return _jsonrpc_error(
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
            return _jsonrpc_error(msg_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # pragma: no cover - savunma amaçlı
            _log(f"iç hata ({method}): {type(exc).__name__}: {exc}")
            return _jsonrpc_error(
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
            return _tool_result(
                _error_envelope(
                    "INVALID_ARGUMENTS", "tools/call için 'name' (araç adı) zorunludur"
                ),
                is_error=True,
            )
        if not isinstance(arguments, Mapping):
            return _tool_result(
                _error_envelope(
                    "INVALID_ARGUMENTS", "'arguments' bir JSON nesnesi olmalı"
                ),
                is_error=True,
            )
        handler = TOOL_HANDLERS.get(name)
        if handler is None:
            valid = ", ".join(TOOL_HANDLERS)
            return _tool_result(
                _error_envelope(
                    "UNKNOWN_TOOL", f"Bilinmeyen araç: {name}. Geçerli araçlar: {valid}"
                ),
                is_error=True,
            )

        try:
            data = handler(self.client, arguments)
        except ToolValidationError as exc:
            return _tool_result(
                _error_envelope(
                    "VALIDATION_ERROR",
                    str(exc),
                    details={"argument_error": True, "argument": str(exc)},
                ),
                is_error=True,
            )
        except UsageError as exc:
            return _tool_result(
                _error_envelope("CONFIG_ERROR", str(exc)), is_error=True
            )
        except ApiError as exc:
            envelope = exc.envelope()
            hint = _HINTS.get(exc.code)
            if hint:
                envelope["hint"] = hint
            if exc.kind != "api":
                _log(f"araç '{name}' ağ hatası: {exc.code}: {exc.message}")
            return _tool_result(envelope, is_error=True)
        except Exception as exc:  # pragma: no cover - savunma amaçlı
            _log(f"araç '{name}' beklenmeyen hata: {type(exc).__name__}: {exc}")
            return _tool_result(
                _error_envelope(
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
        return _tool_result(envelope, is_error=False)


# ---------------------------------------------------------------------------
# stdio taşıması (satır başına JSON + isteğe bağlı Content-Length)
# ---------------------------------------------------------------------------


def _log(message: str) -> None:
    """Logları yalnızca stderr'e yazar (stdout JSON-RPC'ye ayrılmıştır)."""
    try:
        sys.stderr.write(f"[tgapi-mcp] {message}\n")
        sys.stderr.flush()
    except Exception:  # pragma: no cover - stderr kapalıysa sessizce geç
        pass


class _MessageParseError(Exception):
    """Girdi çerçevesi/JSON ayrıştırma hatası."""


class _MessageReader:
    """stdio akışından JSON-RPC mesajı okur: satır başına JSON veya Content-Length."""

    def __init__(self, stream: BinaryIO) -> None:
        self.stream = stream

    def _readline(self) -> bytes:
        try:
            return self.stream.readline()
        except (OSError, ValueError) as exc:
            raise _MessageParseError(f"stdin okunamadı: {exc}") from None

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
                    raise _MessageParseError(
                        f"geçersiz Content-Length başlığı: {stripped!r}"
                    ) from None
                if length < 0 or length > 32 * 1024 * 1024:
                    raise _MessageParseError(f"geçersiz Content-Length değeri: {length}")
                # Kalan başlıkları boş satıra kadar tüket.
                while True:
                    header = self._readline()
                    if not header or not header.strip():
                        break
                payload = self._read_exact(length)
                if len(payload) != length:
                    raise _MessageParseError(
                        f"eksik gövde: {length} bayt bekleniyordu, {len(payload)} geldi"
                    )
                try:
                    return json.loads(payload.decode("utf-8")), "content-length"
                except (ValueError, UnicodeDecodeError) as exc:
                    raise _MessageParseError(f"geçersiz JSON: {exc}") from None
            try:
                return json.loads(stripped.decode("utf-8")), "newline"
            except (ValueError, UnicodeDecodeError) as exc:
                raise _MessageParseError(f"geçersiz JSON: {exc}") from None


def _write_message(stream: BinaryIO, payload: Any, framing: str = "newline") -> None:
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
    reader = _MessageReader(input_stream)

    key_state = "var" if server.client.api_key else "YOK (yalnızca tg_health çalışır)"
    _log(
        f"{server.server_name} {server.server_version} stdio MCP sunucusu hazır — "
        f"API: {server.client.base_url} — TGAPI_API_KEY: {key_state}"
    )

    while True:
        try:
            message, framing = reader.read()
        except _MessageParseError as exc:
            _log(f"girdi hatası: {exc}")
            try:
                _write_message(
                    output_stream,
                    _jsonrpc_error(None, -32700, f"Parse error: {exc}"),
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
            _log(f"mesaj işlenirken beklenmeyen hata: {type(exc).__name__}: {exc}")
            response = _jsonrpc_error(
                None, -32603, f"Internal error: {type(exc).__name__}: {exc}"
            )
        if response is not None:
            try:
                _write_message(output_stream, response, framing)
            except (BrokenPipeError, OSError):
                return 0
    _log("stdin kapandı; çıkılıyor")
    return 0


# ---------------------------------------------------------------------------
# Giriş noktası
# ---------------------------------------------------------------------------


def main(argv: Optional[List[str]] = None) -> int:
    """MCP stdio sunucusu giriş noktası."""
    parser = argparse.ArgumentParser(
        prog="mcp_server.py",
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
    try:
        return serve_stdio(server)
    except KeyboardInterrupt:  # pragma: no cover - istemci kapatması
        _log("kesinti (Ctrl-C); çıkılıyor")
        return 0
    except BrokenPipeError:  # pragma: no cover - stdout kapandı
        return 0


if __name__ == "__main__":
    sys.exit(main())
