"""İlk kurulum (setup) servisi: token yaşam döngüsü, güvenli ayar yazımı ve tamamlama.

Kurulum modu:
- `accounts_file` boş/eksikse **veya** `data_dir/setup_token` varsa aktiftir.
- Mevcut hesaplar varsa ve token dosyası yoksa kapalıdır (mevcut kurulumlar etkilenmez).
- Token `secrets.token_urlsafe(24)` ile üretilir; dosya izni `0600`'dır.
- Setup tamamlanınca token dosyası silinir, `app.state.setup_enabled=False` yapılır.

Sırlar (api_hash, api_key, setup token) loglara/yanıtlara yazılmaz; token yalnız
lifespan başlangıcındaki tek seferlik `http://127.0.0.1:<port>/setup?token=...`
satırında görünür ve tamamlama yanıtındaki `api_key` yalnız setup token sahibine döner.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
import tempfile
import threading
from pathlib import Path
from typing import Any

from ..config import settings as config_settings
from ..config.env import parse_env_file
from ..domain.errors import ApiError
from . import account_service

logger = logging.getLogger("tgapi")

SETUP_TOKEN_FILENAME = "setup_token"
SETUP_TOKEN_BYTES = 24
API_KEY_MIN_LENGTH = 8
_MAX_SECRET_LENGTH = 512

_ENV_LINE_RE = re.compile(r"^(\s*(?:export\s+)?)([A-Za-z_][A-Za-z0-9_]*)\s*=")
# `str.splitlines()` sınırları + NUL: env satırı enjeksiyonunu/bozulmasını engeller.
_CONTROL_RE = re.compile(r"[\x00\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029\r\n]")
_QUOTE_CHARS = ("'", '"')
_API_KEY_SHADOW_MESSAGE = (
    "Mevcut API anahtarı ortam değişkeninden veya .env dosyasından okunuyor ve "
    "APP_ENV_FILE yazılamıyor; yeni anahtar restart sonrası korunamaz. API anahtarı "
    "alanını boş bırakıp diğer ayarları kaydedin veya .env dosyasını yazılabilir yapın."
)


def _usable_key(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value or value == config_settings.API_KEY_PLACEHOLDER:
        return ""
    return value


def _read_app_env_key() -> str:
    try:
        values = parse_env_file(config_settings.APP_ENV_FILE)
    except (OSError, UnicodeDecodeError, ValueError):
        return ""
    return _usable_key(values.get("TGAPI_API_KEY"))


def _effective_env_api_key() -> str:
    """Gerçek ortam değişkeni veya APP_ENV_FILE'daki kullanılabilir API anahtarı."""
    return _usable_key(os.environ.get("TGAPI_API_KEY")) or _read_app_env_key()


def _app_env_persistable() -> bool:
    """APP_ENV_FILE'ın kalıcı yazılabilir görünüp görünmediği (durum/UI yardımı için)."""
    path = Path(config_settings.APP_ENV_FILE).expanduser()
    try:
        if path.exists():
            if not path.is_file():
                return False
            path.read_text(encoding="utf-8")
            return bool(os.access(path, os.W_OK) and path.parent.is_dir() and os.access(path.parent, os.W_OK))
        parent = path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        return bool(parent.is_dir() and os.access(parent, os.W_OK))
    except (OSError, UnicodeDecodeError):
        return False


def _api_key_edit_info(config: Any) -> tuple[bool, str]:
    """`(api_key_editable, api_key_source)` — sır değerleri dönmez."""
    process_key = _usable_key(os.environ.get("TGAPI_API_KEY"))
    if process_key:
        # Gerçek ortam değişkeni APP_ENV_FILE'daki değeri her zaman ezer.
        return False, "env"
    app_env_key = _read_app_env_key()
    if app_env_key:
        persistable = _app_env_persistable()
        return persistable, "file"
    try:
        tg_values = parse_env_file(config.env_file)
    except (OSError, UnicodeDecodeError, ValueError):
        tg_values = {}
    if _usable_key(tg_values.get("TGAPI_API_KEY")):
        return True, "tg_env"
    source = str(getattr(config, "api_key_source", "") or "unknown")
    return True, source


# --------------------------------------------------------------------------- token / durum
def setup_token_path(config: Any) -> Path:
    """Kurulum token dosyasının yolu (`data_dir/setup_token`)."""
    return Path(config.data_dir).expanduser() / SETUP_TOKEN_FILENAME


def has_configured_accounts(accounts_file: Any) -> bool:
    """`accounts.json` en az bir hesap içeriyor mu? (eksik/boş → False; bozuk/okunamaz → True)."""
    path = Path(accounts_file).expanduser()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    except OSError:
        # Okunamayan mevcut dosya: setup modu açıp hatayı gizleme.
        return True
    if not raw.strip():
        return False
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        # Bozuk JSON'u "hesap yok" sayma: setup modu açıp mevcut hata davranışını gizleme.
        return True
    if not isinstance(payload, dict):
        return True
    accounts = payload.get("accounts")
    if isinstance(accounts, dict):
        return bool(accounts)
    if accounts is None:
        return False
    return True


def is_setup_enabled(config: Any) -> bool:
    """Hesap yoksa veya token dosyası zaten varsa setup aktiftir."""
    if setup_token_path(config).is_file():
        return True
    return not has_configured_accounts(config.accounts_file)


def _read_token_file(path: Path) -> str:
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if token:
        try:
            os.chmod(path, 0o600)
        except OSError:
            # chmod başarısızsa token'ı aynı değerle atomik 0600 olarak yeniden yaz.
            try:
                atomic_write_text(path, token + "\n", mode=0o600)
                mode = os.stat(path).st_mode & 0o777
            except OSError as exc:
                raise RuntimeError(
                    f"Kurulum token dosyası izinleri düzeltilemedi: {path}: {exc}"
                ) from exc
            if mode != 0o600:
                raise RuntimeError(
                    f"Kurulum token dosyası 0600 yapılamadı: {path} (mevcut: {oct(mode)})"
                )
    return token


def _discard_temp(temp_name: str) -> None:
    try:
        os.unlink(temp_name)
    except OSError:
        pass


def _write_temp_text(target: Path, content: str, *, mode: int = 0o600) -> str:
    """Hedefle aynı dizinde `0600` geçici dosya yazar ve adını döner."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            try:
                os.fchmod(handle.fileno(), mode)
            except OSError:
                pass
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        _discard_temp(temp_name)
        raise
    return temp_name


def atomic_write_text(path: Path, content: str, *, mode: int = 0o600) -> None:
    """Aynı dizinde geçici dosya + `os.replace` ile atomik yazım; izin `mode`."""
    target = Path(path).expanduser()
    temp_name: str | None = None
    try:
        temp_name = _write_temp_text(target, content, mode=mode)
        os.replace(temp_name, target)
        temp_name = None
        try:
            os.chmod(target, mode)
        except OSError:
            pass
    finally:
        if temp_name is not None:
            _discard_temp(temp_name)


def _write_new_token(config: Any) -> str:
    token = secrets.token_urlsafe(SETUP_TOKEN_BYTES)
    path = setup_token_path(config)
    try:
        atomic_write_text(path, token + "\n", mode=0o600)
    except OSError as exc:
        raise RuntimeError(f"Kurulum token dosyası yazılamadı: {path}: {exc}") from exc
    return token


def ensure_setup_token(config: Any) -> str:
    """Mevcut token dosyasını okur; yoksa/boşsa yeni token üretip `0600` yazar."""
    path = setup_token_path(config)
    if path.is_file():
        token = _read_token_file(path)
        if token:
            return token
    return _write_new_token(config)


def initialize_setup(app: Any, config: Any) -> str | None:
    """Lifespan başında setup durumunu `app.state`'e kurar ve URL'yi bir kez loglar."""
    if not is_setup_enabled(config):
        app.state.setup_enabled = False
        app.state.setup_token = None
        return None
    token = ensure_setup_token(config)
    app.state.setup_enabled = True
    app.state.setup_token = token
    port = int(getattr(config, "port", 8099) or 8099)
    url = f"http://127.0.0.1:{port}/setup?token={token}"
    logger.warning("İlk kurulum gerekli; kurulum ekranını bu linkle açın: %s", url)
    return token


def create_empty_manager(config: Any) -> Any:
    """Kurulum modu için sıfır hesaplı `TelegramManager` örneği oluşturur.

    `TelegramManager.__init__` normalde `load_accounts` üzerinden en az bir hesap
    ister; ilk kurulumda hesap henüz yoktur. Aynı sınıfın gerçek servis
    metotlarını (`add_account`, `auth`, ...) kullanabilmesi için __init__'teki
    durum alanları boş hesaplarla kurulur.
    """
    from ..telegram.account_auth import AccountAuthOperations
    from ..telegram.manager import TelegramManager

    manager = TelegramManager.__new__(TelegramManager)
    manager.config = config
    manager.default_account = ""
    manager._accounts = {}
    manager._states = {}
    manager._config_lock = threading.Lock()
    manager._account_tokens = {}
    manager._cleanup_pending = set()
    manager.auth = AccountAuthOperations(manager)
    return manager


def verify_setup_token(state: Any, provided: str | None) -> None:
    """Setup API kapısı: kapalıysa SETUP_CLOSED, eksik/yanlış token'da SETUP_TOKEN_INVALID."""
    if not bool(getattr(state, "setup_enabled", False)):
        raise ApiError("SETUP_CLOSED", "Kurulum ekranı kapalı.", 404)
    expected = getattr(state, "setup_token", None)
    if not expected:
        raise ApiError("SETUP_CLOSED", "Kurulum ekranı kapalı.", 404)
    candidate = "" if provided is None else str(provided)
    expected_bytes = str(expected).encode("utf-8")
    candidate_bytes = candidate.encode("utf-8")
    if not candidate or not hmac.compare_digest(candidate_bytes, expected_bytes):
        raise ApiError("SETUP_TOKEN_INVALID", "Kurulum anahtarı geçersiz veya eksik.", 403)


# --------------------------------------------------------------------------- durum özeti
def _manager_account_ids(manager: Any) -> list[str]:
    if manager is None:
        return []
    account_ids = getattr(manager, "account_ids", None)
    if callable(account_ids):
        try:
            return [str(item) for item in account_ids()]
        except Exception:  # noqa: BLE001
            return []
    info = getattr(manager, "accounts_info", None)
    if callable(info):
        try:
            return [str(item.get("id")) for item in info() if isinstance(item, dict) and item.get("id")]
        except Exception:  # noqa: BLE001
            return []
    return []


def setup_status(config: Any, manager: Any, state: Any) -> dict[str, Any]:
    """`GET /setup/api/status` için sırsız durum özeti."""
    accounts = _manager_account_ids(manager)
    api_key_editable, api_key_source = _api_key_edit_info(config)
    payload: dict[str, Any] = {
        "setup_enabled": bool(getattr(state, "setup_enabled", False)),
        "accounts": accounts,
        "api_id_configured": bool(str(getattr(config, "tg_api_id", "") or "").strip()),
        "api_hash_configured": bool(str(getattr(config, "tg_api_hash", "") or "").strip()),
        "api_key_configured": bool(str(getattr(config, "api_key", "") or "").strip()),
        "api_key_editable": api_key_editable,
        "api_key_source": api_key_source,
        "env_file": str(getattr(config, "env_file", "") or ""),
    }
    default_account = getattr(manager, "default_account", None) if manager is not None else None
    if default_account:
        payload["default_account"] = str(default_account)
    return payload


# --------------------------------------------------------------------------- env yazımı
def _apply_env_updates(text: str, updates: dict[str, str]) -> str:
    """Diğer satır/yorumları koruyarak KEY=value satırlarını günceller/ekler."""
    lines = text.splitlines(keepends=True)
    output: list[str] = []
    seen: set[str] = set()
    for line in lines:
        raw = line.rstrip("\r\n")
        ending = line[len(raw) :]
        match = _ENV_LINE_RE.match(raw)
        if match is None:
            output.append(line)
            continue
        key = match.group(2)
        if key not in updates:
            output.append(line)
            continue
        if key in seen:
            # Aynı anahtarın yinelenen tanımını kaldır (son değer belirsizliği olmasın).
            continue
        prefix = match.group(1)
        output.append(f"{prefix}{key}={updates[key]}{ending}")
        seen.add(key)
    for key, value in updates.items():
        if key in seen:
            continue
        if output and not output[-1].endswith(("\n", "\r")):
            output[-1] = output[-1] + "\n"
        output.append(f"{key}={value}\n")
        seen.add(key)
    return "".join(output)


def _stage_env_file(path: Any, updates: dict[str, str]) -> tuple[Path, str, str | None]:
    """Hedef env dosyasının yeni içeriğini geçici dosyaya hazırlar (hedefe dokunmaz)."""
    target = Path(path).expanduser()
    try:
        existing: str | None = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        existing = None
    new_text = _apply_env_updates(existing or "", updates)
    temp_name = _write_temp_text(target, new_text, mode=0o600)
    return target, temp_name, existing


def _restore_file(target: Path, original: str | None) -> None:
    """Commit sırasında geri alınacak dosyayı en iyi çabayla eski içeriğine döndürür."""
    try:
        if original is None:
            target.unlink(missing_ok=True)
            return
        temp_name = _write_temp_text(target, original, mode=0o600)
        try:
            os.replace(temp_name, target)
            temp_name = ""
        finally:
            if temp_name:
                _discard_temp(temp_name)
    except OSError:
        pass


def update_env_file(path: Any, updates: dict[str, str]) -> None:
    """Tek env dosyasını atomik günceller; hata `OSError` olarak yükselir."""
    target, temp_name, _existing = _stage_env_file(path, updates)
    try:
        os.replace(temp_name, target)
        temp_name = ""
    finally:
        if temp_name:
            _discard_temp(temp_name)


def _check_env_value(name: str, clean: str) -> None:
    if len(clean) > _MAX_SECRET_LENGTH or _CONTROL_RE.search(clean):
        raise ApiError("VALIDATION_ERROR", f"'{name}' geçersiz karakter içeriyor.", 422)
    if clean[0] in _QUOTE_CHARS or clean[-1] in _QUOTE_CHARS:
        raise ApiError(
            "VALIDATION_ERROR",
            f"'{name}' başında veya sonunda tırnak içeremez.",
            422,
        )


def _validate_env_value(name: str, value: str) -> str:
    if not isinstance(value, str):
        raise ApiError("VALIDATION_ERROR", f"'{name}' metin olmalıdır.", 422)
    if _CONTROL_RE.search(value):
        raise ApiError("VALIDATION_ERROR", f"'{name}' geçersiz karakter içeriyor.", 422)
    clean = value.strip()
    if not clean:
        raise ApiError("VALIDATION_ERROR", f"'{name}' boş olamaz.", 422)
    _check_env_value(name, clean)
    return clean


def _normalize_api_id(value: Any) -> int:
    if isinstance(value, bool):
        raise ApiError("VALIDATION_ERROR", "'api_id' pozitif bir tam sayı olmalıdır.", 422)
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        raw = value.strip()
        if not re.fullmatch(r"\+?\d+", raw):
            raise ApiError("VALIDATION_ERROR", "'api_id' pozitif bir tam sayı olmalıdır.", 422)
        parsed = int(raw)
    else:
        raise ApiError("VALIDATION_ERROR", "'api_id' pozitif bir tam sayı olmalıdır.", 422)
    if parsed <= 0:
        raise ApiError("VALIDATION_ERROR", "'api_id' pozitif bir tam sayı olmalıdır.", 422)
    return parsed


def _normalize_api_key(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ApiError("VALIDATION_ERROR", "'api_key' metin olmalıdır.", 422)
    if _CONTROL_RE.search(value):
        raise ApiError("VALIDATION_ERROR", "'api_key' satır sonu veya kontrol karakteri içeremez.", 422)
    clean = value.strip()
    if not clean:
        return None
    if clean[0] in _QUOTE_CHARS or clean[-1] in _QUOTE_CHARS:
        raise ApiError(
            "VALIDATION_ERROR",
            "'api_key' satır sonu/kontrol karakteri veya başında/sonunda tırnak içeremez.",
            422,
        )
    if len(clean) < API_KEY_MIN_LENGTH:
        raise ApiError(
            "VALIDATION_ERROR",
            f"'api_key' en az {API_KEY_MIN_LENGTH} karakter olmalıdır.",
            422,
        )
    if len(clean) > _MAX_SECRET_LENGTH:
        raise ApiError("VALIDATION_ERROR", "'api_key' çok uzun.", 422)
    return clean


def apply_settings(
    config: Any,
    manager: Any,
    *,
    api_id: Any,
    api_hash: Any,
    api_key: str | None = None,
) -> dict[str, Any]:
    """API ID/Hash'i ve API anahtarını `config.env_file`'a, anahtarı ayrıca
    `APP_ENV_FILE`'a (yazılabilirse) atomik/rollback korumalı yazar."""
    clean_id = _normalize_api_id(api_id)
    clean_hash = _validate_env_value("api_hash", api_hash)
    clean_key = _normalize_api_key(api_key)

    env_updates = {"TG_API_ID": str(clean_id), "TG_API_HASH": clean_hash}
    if clean_key is not None:
        env_updates["TGAPI_API_KEY"] = clean_key

    write_error = "Ayarlar dosyası yazılamadı. Dosya izinlerini ve dizin yolunu kontrol edin."
    env_stage: tuple[Path, str, str | None] | None = None
    app_stage: tuple[Path, str, str | None] | None = None
    app_committed = False
    app_target: Path | None = None
    app_original: str | None = None

    try:
        # Önce zorunlu hedefi hazırla (hedefe dokunma). Hata olursa hiçbir dosya değişmez.
        try:
            env_stage = _stage_env_file(config.env_file, env_updates)
        except Exception as exc:
            raise ApiError("SETUP_WRITE_FAILED", write_error, 503) from exc

        # APP_ENV_FILE opsiyoneldir (Docker'da /app/telegram-api/.env root sahipliği yazılamaz).
        if clean_key is not None:
            try:
                app_stage = _stage_env_file(config_settings.APP_ENV_FILE, {"TGAPI_API_KEY": clean_key})
            except OSError:
                app_stage = None

        if app_stage is not None:
            app_target, app_temp, app_original = app_stage
            try:
                os.replace(app_temp, app_target)
                app_stage = None
                app_committed = True
            except OSError:
                _discard_temp(app_temp)
                app_stage = None
                app_committed = False
                app_target = None
                app_original = None

        if clean_key is not None:
            # Gerçek process env'deki usable anahtar, APP_ENV_FILE yazılabilir olsa bile
            # restart'ta yeni anahtarı ezer. Her durumda reddet (commit varsa geri alınır).
            process_key = _usable_key(os.environ.get("TGAPI_API_KEY"))
            if process_key and process_key != clean_key:
                raise ApiError("SETUP_WRITE_FAILED", _API_KEY_SHADOW_MESSAGE, 503)
            if not app_committed:
                # APP_ENV_FILE kalıcı yazılamadı; mevcut usable env/.env anahtarı yeni anahtarı
                # restart'ta gölgeler. Sessiz başarı dönmek yerine net 503 + hiçbir dosya değişmeden çık.
                effective_key = _effective_env_api_key()
                if effective_key and effective_key != clean_key:
                    raise ApiError("SETUP_WRITE_FAILED", _API_KEY_SHADOW_MESSAGE, 503)

        env_target, env_temp, _env_original = env_stage
        os.replace(env_temp, env_target)
        env_stage = None
    except ApiError:
        if app_committed and app_target is not None:
            _restore_file(app_target, app_original)
        raise
    except Exception as exc:
        # Beklenmeyen hatalar (ör. non-UTF8 APP_ENV_FILE) 500 yerine temiz 503'e döner.
        if app_committed and app_target is not None:
            _restore_file(app_target, app_original)
        raise ApiError("SETUP_WRITE_FAILED", write_error, 503) from exc
    finally:
        # Geçici dosyalar sır (yeni api_key) içerebilir; her durumda temizle.
        if env_stage is not None:
            _discard_temp(env_stage[1])
        if app_stage is not None:
            _discard_temp(app_stage[1])

    config.tg_api_id = str(clean_id)
    config.tg_api_hash = clean_hash
    manager_config = getattr(manager, "config", None) if manager is not None else None
    if manager_config is not None and manager_config is not config:
        manager_config.tg_api_id = str(clean_id)
        manager_config.tg_api_hash = clean_hash
    if clean_key is not None:
        config.api_key = clean_key
        if manager_config is not None:
            manager_config.api_key = clean_key
        if hasattr(config, "api_key_source"):
            config.api_key_source = "setup"

    return {
        "saved": True,
        "api_id_configured": bool(str(getattr(config, "tg_api_id", "") or "").strip()),
        "api_hash_configured": bool(str(getattr(config, "tg_api_hash", "") or "").strip()),
        "api_key_configured": bool(str(getattr(config, "api_key", "") or "").strip()),
    }


# --------------------------------------------------------------------------- tamamlama
def _resolve_account(manager: Any, requested: str | None) -> str | None:
    if requested is not None and str(requested).strip():
        return str(requested).strip()
    if manager is None:
        return None
    default_account = getattr(manager, "default_account", None)
    if default_account:
        return str(default_account)
    ids = _manager_account_ids(manager)
    return ids[0] if ids else None


def _is_known_account(manager: Any, account: str) -> bool:
    if manager is None:
        return False
    is_known = getattr(manager, "is_known", None)
    if callable(is_known):
        try:
            return bool(is_known(account))
        except Exception:  # noqa: BLE001
            return False
    return account in _manager_account_ids(manager)


async def complete_setup(
    state: Any,
    config: Any,
    manager: Any,
    *,
    account: str | None = None,
) -> dict[str, Any]:
    """Yetkili hesabı doğrular, token dosyasını siler ve kurulumu kapatır."""
    chosen = _resolve_account(manager, account)
    if not chosen:
        raise ApiError(
            "ACCOUNT_NOT_AUTHORIZED",
            "Kurulumu tamamlamak için yetkili bir hesap gerekli.",
            409,
        )
    if not _is_known_account(manager, chosen):
        raise ApiError(
            "ACCOUNT_NOT_AUTHORIZED",
            f"Hesap tanımlı değil veya yetkili değil: {chosen!r}.",
            409,
            details={"account": chosen},
        )
    status = await account_service.status(manager, chosen)
    if not isinstance(status, dict) or not status.get("authorized"):
        details: dict[str, Any] = {"account": chosen}
        if isinstance(status, dict) and status.get("reason"):
            details["reason"] = status.get("reason")
        raise ApiError(
            "ACCOUNT_NOT_AUTHORIZED",
            "Hesap henüz Telegram oturumunda yetkili değil; girişi tamamlayın.",
            409,
            details=details,
        )

    token_path = setup_token_path(config)
    try:
        token_path.unlink(missing_ok=True)
    except OSError as exc:
        raise ApiError(
            "SETUP_WRITE_FAILED",
            "Kurulum token dosyası silinemedi; dosya izinlerini kontrol edin.",
            503,
        ) from exc

    state.setup_enabled = False
    state.setup_token = None
    logger.info("Kurulum tamamlandı [account=%s]", chosen)
    return {
        "api_key": config.api_key,
        "account": chosen,
        "docs_url": "/docs",
        "openapi_url": "/openapi.json",
    }
