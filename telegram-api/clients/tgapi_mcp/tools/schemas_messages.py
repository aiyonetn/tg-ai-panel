"""Mesaj eylemleri ve toplu iletme araç şemaları (4 araç)."""

from __future__ import annotations

from typing import Any, Dict, List

from .schema_common import ACCOUNT_PROP, schema

_TARGET_PROP = {
    "type": "string",
    "minLength": 1,
    "description": "Hedef: sayısal ID, `@kullaniciadi` veya `me`.",
}
_MESSAGE_ID_PROP = {
    "type": "integer",
    "minimum": 1,
    "description": "Mesaj ID'si (>=1).",
}

MESSAGE_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "tg_edit_message",
        "description": (
            "Hedef sohbetteki bir mesajın metnini düzenler (POST "
            "/v1/messages/edit; senkron 200). Aynı metinle düzenleme idempotent "
            "başarıdır. Yanıt `{account, chat, message_id, edited:true}` döner."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_PROP,
                "target": _TARGET_PROP,
                "message_id": _MESSAGE_ID_PROP,
                "text": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 4096,
                    "description": "Yeni mesaj metni (1..4096 karakter; boş olamaz).",
                },
                "parse_mode": {
                    "type": "string",
                    "enum": ["html", "md"],
                    "description": "`html` veya `md`; verilmezse düz metin.",
                },
            },
            required=["target", "message_id", "text"],
        ),
    },
    {
        "name": "tg_delete_message",
        "description": (
            "Hedef sohbetteki bir mesajı siler (POST /v1/messages/delete; "
            "senkron 200; HTTP DELETE ucu yok). `revoke=true` (varsayılan) "
            "mesajı tüm katılımcılardan siler. Yıkıcı işlemdir."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_PROP,
                "target": _TARGET_PROP,
                "message_id": _MESSAGE_ID_PROP,
                "revoke": {
                    "type": "boolean",
                    "description": (
                        "true → tüm katılımcılardan sil (varsayılan true)."
                    ),
                },
            },
            required=["target", "message_id"],
        ),
    },
    {
        "name": "tg_react_message",
        "description": (
            "Mesaja reaction ekler veya temizler (POST /v1/messages/react; "
            "senkron 200). `emoji` boş veya null ise reaction temizlenir; "
            "geçersiz emoji API'de 422 VALIDATION_ERROR döner."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_PROP,
                "target": _TARGET_PROP,
                "message_id": _MESSAGE_ID_PROP,
                "emoji": {
                    "type": ["string", "null"],
                    "description": (
                        "Tek emoji (ör. '👍'); boş string veya null reaction'ı "
                        "temizler. Verilmezse API varsayılanı (temizleme) kullanılır."
                    ),
                },
                "big": {
                    "type": "boolean",
                    "description": (
                        "true ise büyük animasyonlu reaction. Varsayılan false."
                    ),
                },
            },
            required=["target", "message_id"],
        ),
    },
    {
        "name": "tg_bulk_forward",
        "description": (
            "1..50 mesajı Telegram forward'ı olarak toplu iletir (POST "
            "/v1/forward/bulk; 202; her öğe ayrı `kind=forward` job'ı, öğe "
            "bazlı idempotency). Her öğede kaynak `message_link` VEYA `chat` + "
            "`message_id` olmalıdır; öğe bazlı `hide_author`, "
            "`drop_media_captions` ve `topic` batch değerlerini ezer. Etkin "
            "`drop_media_captions=true` için etkin `hide_author=true` gerekir."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_PROP,
                "target": {
                    "type": "string",
                    "minLength": 1,
                    "description": (
                        "Hedef: sayısal ID, `@kullaniciadi` veya `me` (zorunlu; "
                        "bir kez çözülür)."
                    ),
                },
                "topic": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Tüm öğeler için varsayılan hedef forum konusu.",
                },
                "hide_author": {
                    "type": "boolean",
                    "description": (
                        "Tüm öğeler için varsayılan `hide_author`. Varsayılan false."
                    ),
                },
                "drop_media_captions": {
                    "type": "boolean",
                    "description": (
                        "Tüm öğeler için varsayılan `drop_media_captions`; etkin "
                        "`hide_author=true` gerektirir. Varsayılan false."
                    ),
                },
                "messages": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "description": (
                        "Forward öğeleri (1..50). Her öğe `message_link` veya "
                        "`chat` + `message_id` içermeli; isteğe bağlı öğe bazlı "
                        "override'lar eklenebilir."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "message_link": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 2048,
                                "description": (
                                    "Mesaj linki (t.me/c/... veya t.me/<kullanici>/...; "
                                    "http/https veya şemasız kabul)."
                                ),
                            },
                            "chat": {
                                "type": "string",
                                "minLength": 1,
                                "description": (
                                    "Kaynak sohbet (sayısal ID, `@kullaniciadi` "
                                    "veya `me`); `message_id` ile birlikte."
                                ),
                            },
                            "message_id": {
                                "type": "integer",
                                "minimum": 1,
                                "description": "Kaynak mesaj ID'si (>=1; `chat` ile).",
                            },
                            "idempotency_key": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 128,
                                "description": (
                                    "1..128 karakter; öğe için idempotent anahtar."
                                ),
                            },
                            "hide_author": {
                                "type": "boolean",
                                "description": (
                                    "Öğe override'ı; yoksa batch `hide_author` kullanılır."
                                ),
                            },
                            "drop_media_captions": {
                                "type": "boolean",
                                "description": (
                                    "Öğe override'ı; yoksa batch değeri kullanılır. "
                                    "Etkin `hide_author=true` gerektirir."
                                ),
                            },
                            "topic": {
                                "type": "integer",
                                "minimum": 1,
                                "description": (
                                    "Öğe override'ı hedef forum konusu; yoksa "
                                    "batch `topic` kullanılır."
                                ),
                            },
                        },
                        "additionalProperties": False,
                    },
                },
            },
            required=["target", "messages"],
        ),
    },
]
