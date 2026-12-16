"""Hesap yaşam döngüsü araç şemaları (9 araç)."""

from __future__ import annotations

from typing import Any, Dict, List

from .schema_common import ACCOUNT_REQUIRED_PROP, schema

ACCOUNT_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "tg_get_account",
        "description": (
            "Tek bir hesabın profilini döndürür (GET /v1/accounts/{account}; "
            "Telegram'a bağlanır: user_id, premium, DC, max_parts, "
            "max_file_bytes). Salt okunur. Testlerde yalnızca 'test' hesabı "
            "kullanılır."
        ),
        "inputSchema": schema(
            {"account": ACCOUNT_REQUIRED_PROP},
            required=["account"],
        ),
    },
    {
        "name": "tg_add_account",
        "description": (
            "Yeni bir Telegram hesabını config'e ekler (POST /v1/accounts; "
            "201). `api_hash` yalnızca istekte gönderilir, yanıtta dönmez; "
            "log/çıktılara yazmayın. Hesap eklemek oturum açmaz; sonrasında "
            "tg_login_send_code/tg_login_verify veya QR akışını kullanın."
        ),
        "inputSchema": schema(
            {
                "id": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 64,
                    "description": (
                        "Yeni hesap ID'si (harf/rakam ile başlar; harf, rakam, "
                        "'_', '-', '.'; en fazla 64 karakter)."
                    ),
                },
                "label": {
                    "type": "string",
                    "maxLength": 200,
                    "description": "Görünen etiket (opsiyonel; yoksa id kullanılır).",
                },
                "session": {
                    "type": "string",
                    "minLength": 1,
                    "description": (
                        "Telethon session taban yolu (opsiyonel; yoksa "
                        "`data_dir/sessions/<id>` kullanılır)."
                    ),
                },
                "api_id": {
                    "type": ["integer", "string"],
                    "description": "Hesaba özel Telegram API ID (opsiyonel).",
                },
                "api_hash": {
                    "type": "string",
                    "minLength": 1,
                    "description": (
                        "Hesaba özel API hash (opsiyonel; gizli değer, yanıtta "
                        "dönmez)."
                    ),
                },
            },
            required=["id"],
        ),
    },
    {
        "name": "tg_remove_account",
        "description": (
            "Hesabı config'den kaldırır (POST /v1/accounts/{account}/remove; "
            "DELETE ucu yok; aktif client kapatılır). `delete_session=true` "
            "session dosyasını da siler (izinli kök içindeyse). Yıkıcı işlemdir; "
            "onaysız çalıştırmayın."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_REQUIRED_PROP,
                "delete_session": {
                    "type": "boolean",
                    "description": (
                        "true ise session dosyası da silinir. Varsayılan false."
                    ),
                },
            },
            required=["account"],
        ),
    },
    {
        "name": "tg_account_status",
        "description": (
            "Hesabın canlı durumunu döndürür (GET /v1/accounts/{account}/status): "
            "session varlığı, yetki, bağlantı, kilit ve retry_after bilgisi; 500 "
            "üretmez. Salt okunur."
        ),
        "inputSchema": schema(
            {"account": ACCOUNT_REQUIRED_PROP},
            required=["account"],
        ),
    },
    {
        "name": "tg_login_send_code",
        "description": (
            "Telegram giriş doğrulama kodu gönderir (POST "
            "/v1/accounts/{account}/login/send-code). Yanıt yalnızca hesap "
            "ID'sini içerir; telefon/hash istemciye dönmez."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_REQUIRED_PROP,
                "phone": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 32,
                    "description": (
                        "Telefon numarası (E.164, opsiyonel); yoksa hesap "
                        "kaydındaki/önceki telefon kullanılır."
                    ),
                },
            },
            required=["account"],
        ),
    },
    {
        "name": "tg_login_verify",
        "description": (
            "Telegram giriş kodunu doğrular (POST "
            "/v1/accounts/{account}/login/verify); gerekirse 2FA şifresiyle. "
            "`password` gizlidir; çıktılara/loglara yazmayın."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_REQUIRED_PROP,
                "code": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 32,
                    "description": "Telegram'dan gelen doğrulama kodu.",
                },
                "password": {
                    "type": "string",
                    "minLength": 1,
                    "description": (
                        "2FA şifresi (opsiyonel; yalnızca gerekiyorsa; gizli)."
                    ),
                },
            },
            required=["account", "code"],
        ),
    },
    {
        "name": "tg_login_qr_start",
        "description": (
            "QR login başlatır (POST /v1/accounts/{account}/login/qr/start); "
            "arka plan görevi başlar ve `login_id`, `url`, `expires_at` döner. "
            "Durumu tg_login_qr_status ile yoklayın."
        ),
        "inputSchema": schema(
            {"account": ACCOUNT_REQUIRED_PROP},
            required=["account"],
        ),
    },
    {
        "name": "tg_login_qr_status",
        "description": (
            "QR login durumunu döndürür (GET "
            "/v1/accounts/{account}/login/qr/{login_id}): pending, authorized, "
            "expired veya error. Salt okunur."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_REQUIRED_PROP,
                "login_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "tg_login_qr_start yanıtındaki login_id.",
                },
            },
            required=["account", "login_id"],
        ),
    },
    {
        "name": "tg_logout",
        "description": (
            "Telegram oturumundan çıkar (POST /v1/accounts/{account}/logout; "
            "log_out; client ve session kilidi kapatılır). Yıkıcı işlemdir."
        ),
        "inputSchema": schema(
            {"account": ACCOUNT_REQUIRED_PROP},
            required=["account"],
        ),
    },
]
