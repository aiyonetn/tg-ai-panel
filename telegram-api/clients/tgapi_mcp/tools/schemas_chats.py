"""Sohbet/grup yönetimi araç şemaları (9 araç)."""

from __future__ import annotations

from typing import Any, Dict, List

from .schema_common import ACCOUNT_PROP, ACCOUNT_REQUIRED_PROP, schema

_CHAT_PROP = {
    "type": "string",
    "minLength": 1,
    "description": (
        "Sohbet: sayısal ID, `@kullaniciadi`, `me` veya davet linki "
        "(uygulamaya göre)."
    ),
}
_TOPIC_ID_PROP = {
    "type": "integer",
    "minimum": 1,
    "description": "Forum konu (topic) ID'si (>=1).",
}

CHAT_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "tg_get_chat",
        "description": (
            "Bir sohbeti çözer (GET /v1/chats/{chat}): id, başlık, tür, forum "
            "bilgisi vb. Salt okunur."
        ),
        "inputSchema": schema(
            {
                "chat": {
                    **_CHAT_PROP,
                    "description": (
                        "Çözümlenecek sohbet: sayısal ID, `@kullaniciadi` veya `me`."
                    ),
                },
                "account": ACCOUNT_PROP,
            },
            required=["chat"],
        ),
    },
    {
        "name": "tg_join_chat",
        "description": (
            "Bir sohbet/kanala katılır (POST /v1/chats/join). Davet linki "
            "verilirse `ImportChatInviteRequest`, diğer hedeflerde "
            "`JoinChannelRequest` kullanılır."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_REQUIRED_PROP,
                "chat": {
                    **_CHAT_PROP,
                    "description": (
                        "Katılınacak sohbet: kullanıcıadı, sayısal ID, davet "
                        "linki veya `+hash`."
                    ),
                },
            },
            required=["account", "chat"],
        ),
    },
    {
        "name": "tg_leave_chat",
        "description": (
            "Bir sohbet/kanaldan ayrılır (POST /v1/chats/leave; `me` hedefi "
            "reddedilir). Yıkıcı işlemdir."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_REQUIRED_PROP,
                "chat": {
                    **_CHAT_PROP,
                    "description": (
                        "Ayrılınacak sohbet: sayısal ID veya `@kullaniciadi`."
                    ),
                },
            },
            required=["account", "chat"],
        ),
    },
    {
        "name": "tg_list_participants",
        "description": (
            "Sohbet katılımcılarını listeler/arar (GET "
            "/v1/chats/{chat}/participants; güvenli kullanıcı özetleri döner). "
            "Salt okunur."
        ),
        "inputSchema": schema(
            {
                "chat": _CHAT_PROP,
                "account": ACCOUNT_PROP,
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "description": (
                        "Katılımcı sayısı (1..200; verilmezse API varsayılanı 50)."
                    ),
                },
                "search": {
                    "type": "string",
                    "description": (
                        "Başlık/kullanıcıadı araması (opsiyonel; boşsa tümü)."
                    ),
                },
            },
            required=["chat"],
        ),
    },
    {
        "name": "tg_create_invite",
        "description": (
            "Sohbet için davet linki oluşturur (POST /v1/chats/{chat}/invite; "
            "`ExportChatInviteRequest`). Süre, kullanım limiti ve onay "
            "gereksinimi desteklenir."
        ),
        "inputSchema": schema(
            {
                "chat": _CHAT_PROP,
                "account": ACCOUNT_REQUIRED_PROP,
                "expire_seconds": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 31536000,
                    "description": (
                        "Davet linkinin geçerlilik süresi (saniye; 1..31536000)."
                    ),
                },
                "usage_limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 1000000,
                    "description": "Maksimum kullanım sayısı (1..1000000).",
                },
                "request_needed": {
                    "type": "boolean",
                    "description": (
                        "true ise katılım talebi onay gerektirir. Varsayılan false."
                    ),
                },
            },
            required=["chat", "account"],
        ),
    },
    {
        "name": "tg_create_topic",
        "description": (
            "Forum grubunda yeni konu oluşturur (POST /v1/chats/{chat}/topics; "
            "`CreateForumTopicRequest`). Yalnızca forum gruplarında çalışır; "
            "değilse API 400 NOT_A_FORUM döner."
        ),
        "inputSchema": schema(
            {
                "chat": _CHAT_PROP,
                "account": ACCOUNT_REQUIRED_PROP,
                "title": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 128,
                    "description": "Konu başlığı (boş olamaz, en çok 128 karakter).",
                },
                "icon_color": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 16777215,
                    "description": "Konu simge rengi (RGB; 0..16777215).",
                },
                "icon_emoji_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Konu simgesi emoji/document ID'si (>=1).",
                },
            },
            required=["chat", "account", "title"],
        ),
    },
    {
        "name": "tg_get_topic",
        "description": (
            "Tek bir forum konusunu döndürür (GET "
            "/v1/chats/{chat}/topics/{topic_id}). Salt okunur."
        ),
        "inputSchema": schema(
            {
                "chat": _CHAT_PROP,
                "topic_id": _TOPIC_ID_PROP,
                "account": ACCOUNT_PROP,
            },
            required=["chat", "topic_id"],
        ),
    },
    {
        "name": "tg_update_topic",
        "description": (
            "Forum konusunu günceller (PATCH /v1/chats/{chat}/topics/{topic_id}; "
            "`EditForumTopicRequest`). `title` ve `closed` alanlarından en az "
            "biri zorunludur."
        ),
        "inputSchema": schema(
            {
                "chat": _CHAT_PROP,
                "topic_id": _TOPIC_ID_PROP,
                "account": ACCOUNT_REQUIRED_PROP,
                "title": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 128,
                    "description": "Yeni konu başlığı (1..128 karakter).",
                },
                "closed": {
                    "type": "boolean",
                    "description": "Konu kapalı mı?",
                },
            },
            required=["chat", "topic_id", "account"],
        ),
    },
    {
        "name": "tg_pin_message",
        "description": (
            "Bir mesajı sabitler veya sabitlemesini kaldırır (POST "
            "/v1/chats/{chat}/pin; `UpdatePinnedMessageRequest`)."
        ),
        "inputSchema": schema(
            {
                "chat": _CHAT_PROP,
                "account": ACCOUNT_REQUIRED_PROP,
                "message_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Sabitlenecek/kaldırılacak mesaj ID'si (>=1).",
                },
                "unpin": {
                    "type": "boolean",
                    "description": (
                        "true ise mesajın sabitlemesini kaldırır. Varsayılan false."
                    ),
                },
            },
            required=["chat", "account", "message_id"],
        ),
    },
]
