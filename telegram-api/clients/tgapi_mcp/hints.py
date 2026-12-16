"""Hata/argüman ipuçları, hata zarfı ve araç argüman doğrulama yardımcıları."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

#: `wait_seconds` / `timeout_seconds` için üst sınır (sn).
MAX_WAIT_SECONDS = 3600.0
#: MCP araç girdilerinde kabul edilen en büyük `limit` (sunucu ayrıca doğrular).
MAX_LIMIT = 100
#: `tg_send_album` içindeki en fazla öğe sayısı (Telegram medya grubu sınırı).
MAX_ALBUM_ITEMS = 10
#: `tg_bulk_forward` içindeki en fazla forward öğesi.
MAX_BULK_FORWARD_ITEMS = 50

HINTS: Dict[str, str] = {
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
    "NOT_A_FORUM": (
        "Sohbet bir forum grubu değil; `tg_list_topics` ve `topic` yalnızca "
        "forum gruplarında çalışır. 'me' forum değildir. Forum gruplarını "
        "ör. `tg_get_messages`/`tg_list_chats` ile doğrulayın; konu listesi "
        "üyeliğe/izne bağlıdır."
    ),
    "TOPIC_NOT_FOUND": (
        "Forum konusu bulunamadı; konu ID'sini `tg_list_topics` çıktısındaki "
        "`id` alanıyla karşılaştırın."
    ),
    "VALIDATION_ERROR": (
        "Parametreleri şemaya göre düzeltin: `topic` sayısal olmalı, geçerli "
        "`as` (auto/video/document), `concurrency` 1..32, `part_size_kb` "
        "128/256/512; albümde `items` 1..10 öğe olmalı ve her öğede `file_path` "
        "bulunmalı. Ayrıntı: docs/AI_KULLANIM.md."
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
    "DUPLICATE_UPLOAD": (
        "Aynı hedefte eşleşen yükleme var (details.matches; caption/size/name/"
        "hash). Yeni mesaj göndermek istemiyorsanız işlemi iptal edin; gerçekten "
        "yeni bir kopya istiyorsanız precheck=false ile (veya farklı "
        "idempotency_key ile) yeniden deneyin. Önce tg_precheck_upload ile "
        "salt okunur kontrol edebilirsiniz."
    ),
    "NO_MEDIA": (
        "Seçilen mesajda indirilebilir medya/belge yok (metin/servis mesajı). "
        "tg_get_messages ile `media` alanı dolu bir mesaj seçin."
    ),
    "LINK_INVALID": (
        "`message_link` biçimi desteklenmiyor. Kabul edilenler: "
        "https://t.me/c/<internal_id>/<msg_id>, "
        "https://t.me/c/<internal_id>/<topic_id>/<msg_id>, "
        "https://t.me/<kullaniciadi>/<msg_id>, "
        "https://t.me/<kullaniciadi>/<topic_id>/<msg_id> (http/https veya şemasız)."
    ),
    "DEST_INVALID": (
        "`dest_dir` mutlak bir dizin olmalı (dosya değil) ve izinli kök altında "
        "bulunmalı; `filename` yalnızca güvenli tek dosya adı olmalı (yol "
        "ayırıcı/`..` yok)."
    ),
    "DOWNLOAD_FAILED": (
        "İndirme sırasında ağ/medya hatası (502, retryable=true). Job durumunu "
        "`tg_get_job` ile kontrol edin; geçici bir hata ise yeni bir "
        "tg_download çağrısıyla yeniden deneyin."
    ),
    "FORWARD_FAILED": (
        "İletme (Telegram forward) sırasında RPC hatası (502, retryable=true). "
        "Job durumunu `tg_get_job` ile kontrol edin; kaynak/hedef erişimini "
        "doğrulayın ve geçici bir hata ise yeni bir tg_forward çağrısıyla "
        "yeniden deneyin."
    ),
    "FORWARD_NOT_ALLOWED": (
        "Kaynak sohbet/mesaj iletmeyi yasaklıyor (ChatForwardsRestrictedError; "
        "403, retryable=false; korunan içerik `noforwards`). Yeniden denemek "
        "işe yaramaz; içeriği tg_download ile indirip tg_upload_file ile ayrı "
        "göndermeyi tercih edin veya bu içerikten vazgeçin."
    ),
    "MESSAGE_NOT_FOUND": (
        "Kaynak mesaj (veya yanıt hedefi) bulunamadı; chat/message_id veya "
        "message_link'i tg_get_messages / tg_search ile doğrulayın."
    ),
    "UPLOAD_FAILED": (
        "Yükleme/gönderim sırasında RPC hatası (502, retryable=true). Job "
        "durumunu `tg_get_job` ile kontrol edin; hedefi/dosyaları doğrulayıp "
        "geçici bir hata ise aynı istekle (albümde `items` sırası korunarak) "
        "yeniden deneyin."
    ),
    "UNKNOWN_TOOL": "Geçerli araçları `tools/list` ile listeleyin.",
    "INVALID_ARGUMENTS": "Araç girdisini `tools/list` şemasına uygun gönderin.",
    "INTERNAL": "Sunucu tarafında beklenmeyen hata; `tg_health` ve sunucu loglarına bakın.",
    "NOT_FOUND": (
        "İstenen kayıt bulunamadı (job_id, webhook_id veya benzeri kimliği "
        "liste araçlarıyla doğrulayın)."
    ),
    "ACCOUNT_EXISTS": "Bu hesap ID'si zaten tanımlı; farklı bir `id` seçin veya mevcut hesabı kullanın.",
    "ACCOUNT_DEFAULT": "Varsayılan hesap kaldırılamaz; önce başka bir hesabı varsayılan yapın.",
    "CHAT_NOT_FOUND": "Sohbet bulunamadı; ID/kullanıcıadını tg_get_chat veya tg_list_chats ile doğrulayın.",
    "CHAT_WRITE_FORBIDDEN": "Hesabın bu sohbette yazma/işlem izni yok.",
    "JOB_NOT_CANCELABLE": "İş bu durumda iptal edilemez (terminal olmuş olabilir); tg_get_job ile durumu kontrol edin.",
    "JOB_NOT_RETRYABLE": "Yalnızca failed/canceled işler yeniden denenebilir; tg_get_job ile durumu kontrol edin.",
    "LOGIN_FAILED": "Login doğrulaması başarısız; kodu/telefonu ve tg_account_status çıktısını kontrol edin.",
    "PASSWORD_REQUIRED": "Hesapta 2FA etkin; tg_login_verify çağrısına `password` ekleyin.",
    "SESSION_LOCKED": "Hesap oturumu başka bir işlemde kilitli; bir süre sonra tg_account_status ile tekrar kontrol edin.",
    "MESSAGE_ACTION_FAILED": "Mesaj eylem RPC'si başarısız; hedef/mesaj ID'sini ve yazma iznini kontrol edin.",
    "MESSAGE_ID_INVALID": "`message_id` 1..2147483647 aralığında olmalıdır.",
    "ACCOUNT_BUSY": "Hesap şu anda başka bir işlemde meşgul; kısa bir süre sonra yeniden deneyin.",
    "RATE_LIMITED": "İstek hızı sınırı aşıldı; bir süre bekleyip daha sonra yeniden deneyin.",
    "FORBIDDEN": "Bu işlem için yetkiniz yok; hesabın sohbet/servis üzerindeki izinlerini kontrol edin.",
}


class ToolValidationError(Exception):
    """Araç argümanı doğrulama hatası (HTTP'ye gitmeden döner)."""


def error_envelope(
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
    hint = HINTS.get(code)
    if hint:
        envelope["hint"] = hint
    return envelope



# ---------------------------------------------------------------------------
# Argüman doğrulama yardımcıları
# ---------------------------------------------------------------------------


def require_str(args: Mapping[str, Any], key: str, *, allow_empty: bool = False) -> str:
    value = opt_str(args, key, allow_empty=allow_empty)
    if value is None:
        raise ToolValidationError(f"'{key}' zorunlu ve boş olmayan bir metin olmalı")
    return value



def opt_str(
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



def get_int(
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



def get_number(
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



def get_bool(args: Mapping[str, Any], key: str, *, default: bool = False) -> bool:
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

