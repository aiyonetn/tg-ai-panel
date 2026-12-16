"""Telegram hesap yöneticisi: lazy Telethon istemcisi, entity çözümleme, flood/retry.

- Hesap başına tek `TelegramClient` (lazy connect; `asyncio.Lock` ile); tüm yazma
  işlemleri aynı istemciden yapılır (tek TCP bağlantısı).
- `flood_sleep_threshold=0`: flood beklemesini kendimiz yönetiriz; upload motoru
  parça bazında, bu modül mesaj/sohbet çağrılarında `TGAPI_MAX_FLOOD_WAIT_S`'e
  kadar uyur, aşarsa `FLOOD_WAIT` (retryable) üretir.
- Sırlar (API key, session içeriği) loglanmaz; telefon numarası dönmez.
"""
from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import logging
import os
import re
import stat
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from telethon import TelegramClient, errors

from ..config.settings import Config, VERSION  # noqa: F401 (VERSION ileride kullanılabilir)
from ..domain.errors import ApiError, JobCanceled
from ..security.locks import FileLock, LockBusyError
from ..security.paths import is_within_roots
from .account_auth import AccountAuthOperations
from .chat_admin import ChatAdminMixin
from .message_actions import MessageActionsMixin
from .reading import ReadingMixin
from .sending import SendingMixin

logger = logging.getLogger("tgapi.manager")

_NUMERIC_RE = re.compile(r"^-?\d+$")
_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def _telethon_session_file(path: Path) -> Path:
    """Telethon'un gerçek session dosyası: uzantısızsa `<path>.session`, değilse kendisi."""
    return path if str(path).endswith(".session") else Path(str(path) + ".session")


def _path_has_symlink(path: Path) -> bool:
    """Yolun mevcut bileşenlerinden herhangi biri symlink mi (dangling dahil)?"""
    if not path.is_absolute():
        return True
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
        if not current.exists():
            # Henüz olmayan bileşenler symlink olamaz; alt yollar için de devam et.
            continue
    return False


def _unlink_regular_no_follow(target: Path) -> bool:
    """`target` gerçek regular dosyaysa symlink takibine kapalı siler; yoksa `False`.

    `dir_fd` + `O_NOFOLLOW` + `lstat/fstat` inode karşılaştırması ile TOCTOU azaltılır.
    Symlink, dangling symlink, dizin veya özel dosya `PATH_NOT_ALLOWED` fırlatır.
    """
    parent = target.parent
    name = target.name
    if not name or name in (".", ".."):
        raise ApiError("PATH_NOT_ALLOWED", "Session dosya adı geçersiz.", 403)
    dir_flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        dir_flags |= os.O_DIRECTORY
    if hasattr(os, "O_NOFOLLOW"):
        dir_flags |= os.O_NOFOLLOW
    if hasattr(os, "O_CLOEXEC"):
        dir_flags |= os.O_CLOEXEC
    try:
        dir_fd = os.open(str(parent), dir_flags)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise ApiError("PATH_NOT_ALLOWED", "Session dizini güvenli açılamadı.", 403) from exc
    try:
        try:
            before = os.lstat(name, dir_fd=dir_fd)
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası doğrulanamadı.", 403) from exc
        if stat.S_ISLNK(before.st_mode):
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası symlink olamaz.", 403)
        if not stat.S_ISREG(before.st_mode):
            raise ApiError("PATH_NOT_ALLOWED", "Session yolu regular dosya değil.", 403)
        open_flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            open_flags |= os.O_NOFOLLOW
        if hasattr(os, "O_CLOEXEC"):
            open_flags |= os.O_CLOEXEC
        try:
            fd = os.open(name, open_flags, dir_fd=dir_fd)
        except FileNotFoundError:
            return False
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.EMLINK):
                raise ApiError("PATH_NOT_ALLOWED", "Session dosyası symlink olamaz.", 403) from exc
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası güvenli açılamadı.", 403) from exc
        try:
            opened = os.fstat(fd)
        finally:
            os.close(fd)
        if not stat.S_ISREG(opened.st_mode):
            raise ApiError("PATH_NOT_ALLOWED", "Session yolu regular dosya değil.", 403)
        if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası işlem sırasında değişti.", 403)
        try:
            current = os.lstat(name, dir_fd=dir_fd)
        except OSError as exc:
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası doğrulanamadı.", 403) from exc
        if (
            not stat.S_ISREG(current.st_mode)
            or (current.st_dev, current.st_ino) != (before.st_dev, before.st_ino)
        ):
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası işlem sırasında değişti.", 403)
        try:
            os.unlink(name, dir_fd=dir_fd)
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası silinemedi.", 403) from exc
        return True
    finally:
        os.close(dir_fd)


def _chmod_regular_no_follow(target: Path, mode: int) -> bool:
    """`target` regular dosyasının izinlerini symlink takibi olmadan ayarlar."""
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_CLOEXEC"):
        flags |= os.O_CLOEXEC
    try:
        fd = os.open(str(target), flags)
    except FileNotFoundError:
        return False
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, "not a regular file")
        os.fchmod(fd, mode)
    finally:
        os.close(fd)
    return True


def load_accounts(path: Path) -> tuple[str, dict[str, dict[str, Any]]]:
    """`config/accounts.json` dosyasını okur: `(default_account, accounts)`."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError(f"Hesap dosyası okunamadı: {path}: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError(f"Hesap dosyası geçersiz JSON: {path}: {exc}") from exc
    accounts = payload.get("accounts")
    if not isinstance(accounts, dict) or not accounts:
        raise RuntimeError(f"Hesap dosyasında 'accounts' nesnesi yok/boş: {path}")
    cleaned: dict[str, dict[str, Any]] = {}
    for name, spec in accounts.items():
        if not isinstance(spec, dict) or not spec.get("session"):
            raise RuntimeError(f"Hesap '{name}' için 'session' alanı zorunlu: {path}")
        cleaned[str(name)] = spec
    default = str(payload.get("default_account") or next(iter(cleaned)))
    if default not in cleaned:
        default = next(iter(cleaned))
    return default, cleaned


@dataclass
class _AccountState:
    """Hesap başına çalışma zamanı durumu."""

    client: TelegramClient | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    me: Any | None = None
    session_lock: FileLock | None = None


class TelegramManager(SendingMixin, ReadingMixin, ChatAdminMixin, MessageActionsMixin):
    """Hesap tanımları + lazy Telethon bağlantıları + güvenli Telegram işlemleri."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.default_account, self._accounts = load_accounts(config.accounts_file)
        self._states: dict[str, _AccountState] = {name: _AccountState() for name in self._accounts}
        self._config_lock = threading.Lock()
        self._account_tokens: dict[str, object] = {name: object() for name in self._accounts}
        self._cleanup_pending: set[str] = set()
        self.auth = AccountAuthOperations(self)

    # ------------------------------------------------------------------ hesap bilgisi
    def account_ids(self) -> list[str]:
        """Tanımlı hesap id'leri (config sırasıyla)."""
        return list(self._accounts)

    def is_known(self, account: str) -> bool:
        """Hesap config'de tanımlı mı?"""
        return account in self._accounts

    def account_token(self, account: str) -> object | None:
        """Hesap kimliğinin yaşam döngüsü jetonu (silme/yeniden ekleme yarışı için)."""
        return self._account_tokens.get(account)

    def account_spec(self, account: str) -> dict[str, Any] | None:
        """Hesabın config kaydını (kopyasız) döner; yoksa `None`."""
        return self._accounts.get(account)

    def accounts_info(self) -> list[dict[str, Any]]:
        """`GET /v1/accounts` için hesap listesi (session yolu dahil, sır değil)."""
        items: list[dict[str, Any]] = []
        for name, spec in self._accounts.items():
            items.append(
                {
                    "id": name,
                    "label": str(spec.get("label", name)),
                    "default": name == self.default_account,
                    "session": str(spec.get("session", "")),
                }
            )
        return items

    def session_path(self, account: str) -> Path | None:
        """Hesabın Telethon session taban yolu; hesap tanımlı değilse `None`."""
        spec = self._accounts.get(account)
        if spec is None or not spec.get("session"):
            return None
        return Path(str(spec["session"])).expanduser()

    def session_exists(self, account: str) -> bool:
        """Telethon'un gerçek session dosyası (`<base>.session` veya `.session` ile biten yol) var mı?"""
        path = self.session_path(account)
        if path is None:
            return False
        actual = _telethon_session_file(path)
        try:
            return actual.exists()
        except OSError:
            return False

    def set_me(self, account: str, me: Any) -> None:
        """Login sonrası önbelleğe kullanıcı bilgisini yazar (state varsa)."""
        state = self._states.get(account)
        if state is not None:
            state.me = me

    def _unknown_account_error(self, account: str) -> ApiError:
        return ApiError(
            "ACCOUNT_UNKNOWN",
            f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(self.account_ids())}",
            404,
            details={"accounts": self.account_ids()},
        )

    def _state(self, account: str) -> _AccountState:
        if not self.is_known(account) or account not in self._states:
            raise self._unknown_account_error(account)
        return self._states[account]

    def _credentials(self, account: str) -> tuple[int, str]:
        spec = self._accounts.get(account)
        if spec is None:
            raise self._unknown_account_error(account)
        raw_id = spec.get("api_id") or self.config.tg_api_id
        raw_hash = spec.get("api_hash") or self.config.tg_api_hash
        if not raw_id or not raw_hash:
            raise ApiError(
                "ACCOUNT_NOT_AUTHORIZED",
                f"'{account}' hesabı için TG_API_ID/TG_API_HASH bulunamadı "
                f"(TGAPI_ENV_FILE={self.config.env_file} veya ortam değişkenleri).",
                409,
            )
        try:
            api_id = int(str(raw_id).strip())
        except (TypeError, ValueError) as exc:
            raise ApiError("ACCOUNT_NOT_AUTHORIZED", f"'{account}' hesabı için TG_API_ID sayısal değil.", 409) from exc
        return api_id, str(raw_hash).strip()

    # ------------------------------------------------------------------ güvenli session yolu yardımcıları
    def _sessions_root(self) -> Path:
        """Sunucunun yönettiği canonical session kökü: `<data_dir>/sessions`."""
        data_dir = Path(self.config.data_dir).expanduser()
        try:
            resolved = data_dir.resolve(strict=False)
        except (OSError, RuntimeError):
            resolved = data_dir.absolute()
        return resolved / "sessions"

    def _protected_paths(self) -> list[Path]:
        """Silinmemesi gereken config/DB/kilit/gizli dosya yolları (mutlak)."""
        data_dir = Path(self.config.data_dir).expanduser()
        try:
            dd = data_dir.resolve(strict=False)
        except (OSError, RuntimeError):
            dd = data_dir.absolute()
        raw_paths = [
            Path(self.config.accounts_file).expanduser(),
            dd / "tgapi.sqlite3",
            dd / "tgapi.sqlite3-wal",
            dd / "tgapi.sqlite3-shm",
            dd / "server.lock",
            dd / "api_key",
            dd / "locks",
            dd / "tmp",
            Path(self.config.env_file).expanduser(),
        ]
        protected: list[Path] = []
        for item in raw_paths:
            try:
                protected.append(item.resolve(strict=False))
            except (OSError, RuntimeError):
                protected.append(item.absolute())
        return protected

    def _hits_protected(self, target: Path) -> bool:
        for protected in self._protected_paths():
            if target == protected or target.is_relative_to(protected):
                return True
        return False

    def _resolve_managed_session(self, raw: str) -> Path:
        """Yeni/yönetilen session taban yolunu canonical doğrular; kök dışı/symlink reddedilir."""
        text = str(raw or "").strip()
        if not text:
            raise ApiError("VALIDATION_ERROR", "session yolu boş olamaz.", 422)
        candidate = Path(text).expanduser()
        if not candidate.is_absolute():
            raise ApiError("VALIDATION_ERROR", "session yolu mutlak olmalıdır.", 422)
        if _path_has_symlink(candidate):
            raise ApiError(
                "PATH_NOT_ALLOWED",
                "session yolu symlink bileşeni içeremez.",
                403,
            )
        try:
            resolved = candidate.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise ApiError("VALIDATION_ERROR", "session yolu çözümlenemedi.", 422) from exc
        root = self._sessions_root()
        if _path_has_symlink(root):
            raise ApiError("PATH_NOT_ALLOWED", "session kökü symlink olamaz.", 403)
        if resolved == root or not resolved.is_relative_to(root):
            raise ApiError(
                "PATH_NOT_ALLOWED",
                "session yolu yalnızca sunucunun yönettiği data_dir/sessions kökü altında olabilir.",
                403,
            )
        # Ara dizinler mevcutsa symlink/dosya olamaz.
        current = resolved.parent
        while current != root and current.is_relative_to(root):
            try:
                if current.is_symlink():
                    raise ApiError("PATH_NOT_ALLOWED", "session yolu symlink bileşeni içeremez.", 403)
                if current.exists() and not current.is_dir():
                    raise ApiError("VALIDATION_ERROR", "session dizin yolu bir dosyayla çakışıyor.", 422)
            except OSError as exc:
                raise ApiError("VALIDATION_ERROR", "session dizin yolu doğrulanamadı.", 422) from exc
            current = current.parent
        return resolved

    def _session_conflict_paths(self, accounts: dict[str, Any], *, exclude: str | None = None) -> set[Path]:
        paths: set[Path] = set()
        for name, spec in accounts.items():
            if name == exclude or not isinstance(spec, dict):
                continue
            raw = spec.get("session")
            if not raw:
                continue
            base = Path(str(raw)).expanduser()
            try:
                resolved = base.resolve(strict=False)
            except (OSError, RuntimeError):
                resolved = base.absolute()
            paths.add(resolved)
            # Gerçek session dosyası yolu lexical olarak eklenir; symlink hedefi takip edilmez.
            paths.add(_telethon_session_file(resolved))
        return paths

    def _check_session_available(
        self,
        resolved: Path,
        accounts: dict[str, Any],
        *,
        exclude: str | None = None,
        for_delete: bool = False,
    ) -> Path:
        """Session tabanının korunmuş/başka hesaba ait olmadığını doğrular; hedef dosyayı döner."""
        actual = _telethon_session_file(resolved)
        targets = {resolved, actual}
        if any(self._hits_protected(t) for t in targets):
            raise ApiError(
                "PATH_NOT_ALLOWED",
                "Session yolu korunmuş bir dosya/dizinle çakışıyor (accounts/DB/kilit/.env).",
                403,
            )
        others = self._session_conflict_paths(accounts, exclude=exclude)
        if targets & others:
            if for_delete:
                raise ApiError(
                    "PATH_NOT_ALLOWED",
                    "Session yolu başka bir hesapla paylaşılıyor; silme reddedildi.",
                    403,
                )
            raise ApiError(
                "VALIDATION_ERROR",
                "Session yolu başka bir hesap tarafından kullanılıyor.",
                422,
            )
        return actual

    def _ensure_private_dir(self, directory: Path) -> None:
        try:
            if directory.is_symlink():
                raise ApiError("PATH_NOT_ALLOWED", "Session dizini symlink olamaz.", 403)
            directory.mkdir(mode=0o700, exist_ok=True)
            if not directory.is_dir():
                raise ApiError("VALIDATION_ERROR", "Session dizini oluşturulamadı.", 422)
            os.chmod(directory, 0o700)
        except ApiError:
            raise
        except OSError as exc:
            raise ApiError(
                "VALIDATION_ERROR",
                f"Session dizini güvenli oluşturulamadı: {type(exc).__name__}.",
                422,
            ) from exc

    def _ensure_session_dirs(self, resolved: Path) -> None:
        """`<data_dir>/sessions` ve alt dizinleri `0700` oluşturur (çağrı: doğrulama sonrası)."""
        root = self._sessions_root()
        data_dir = root.parent
        try:
            if data_dir.is_symlink():
                raise ApiError("PATH_NOT_ALLOWED", "Veri dizini symlink olamaz.", 403)
            data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                os.chmod(data_dir, 0o700)
            except OSError:
                pass
            self._ensure_private_dir(root)
            current = root
            for part in resolved.parent.relative_to(root).parts:
                current = current / part
                self._ensure_private_dir(current)
        except ApiError:
            raise
        except (OSError, ValueError) as exc:
            raise ApiError(
                "VALIDATION_ERROR",
                f"Session dizini güvenli oluşturulamadı: {type(exc).__name__}.",
                422,
            ) from exc

    def _is_managed_session_path(self, path: Path) -> bool:
        try:
            resolved = path.expanduser().resolve(strict=False)
        except (OSError, RuntimeError):
            return False
        root = self._sessions_root()
        return resolved != root and resolved.is_relative_to(root)

    def _secure_session_file(self, account: str, session: str) -> None:
        """Oluşan `.session` dosyasını symlink takibi olmadan `0600` yapar."""
        base = Path(session).expanduser()
        actual = _telethon_session_file(base)
        managed = self._is_managed_session_path(base)
        if not os.path.lexists(actual):
            return
        if actual.is_symlink():
            raise ApiError(
                "PATH_NOT_ALLOWED",
                f"Session dosyası symlink olamaz ({account}).",
                403,
            )
        try:
            changed = _chmod_regular_no_follow(actual, 0o600)
        except FileNotFoundError:
            return
        except OSError as exc:
            if managed:
                raise ApiError(
                    "PATH_NOT_ALLOWED",
                    f"Session dosyası güvenli hale getirilemedi ({account}): symlink veya regular olmayan dosya.",
                    403,
                ) from exc
            logger.warning(
                "Session dosyası izinleri ayarlanamadı [account=%s]: %s",
                account,
                type(exc).__name__,
            )
            return
        if not changed:
            return

    def _cleanup_new_session_file(self, session: str) -> None:
        """Başarısız ilk bağlantıda yeni oluşan `.session` dosyasını güvenli temizler."""
        base = Path(session).expanduser()
        if not self._is_managed_session_path(base):
            return
        actual = _telethon_session_file(base)
        try:
            _unlink_regular_no_follow(actual)
        except ApiError as exc:
            logger.warning("Yeni session dosyası temizlenemedi: %s", exc.code)

    # ------------------------------------------------------------------ config CRUD (atomik)
    def _locks_dir(self) -> Path:
        return Path(self.config.data_dir) / "locks"

    def _accounts_lock_path(self) -> Path:
        return self._locks_dir() / "accounts.lock"

    def _session_lock_path(self, session: str) -> Path:
        """Kilit yolu her zaman gerçek `.session` dosyası üzerinden türetilir (`foo` == `foo.session`)."""
        actual = _telethon_session_file(Path(session).expanduser())
        try:
            resolved = str(actual.resolve(strict=False))
        except (OSError, RuntimeError):
            resolved = str(actual.absolute())
        digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:24]
        return self._locks_dir() / f"session-{digest}.lock"

    @staticmethod
    def _read_accounts_raw(path: Path) -> dict[str, Any]:
        """Ham config JSON'u okur; dosya yoksa boş şema döner (mevcut alanlar korunur)."""
        if not path.exists():
            return {"default_account": None, "accounts": {}}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise RuntimeError(f"Hesap dosyası okunamadı: {path}: {exc}") from exc
        except ValueError as exc:
            raise RuntimeError(f"Hesap dosyası geçersiz JSON: {path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise RuntimeError(f"Hesap dosyası kökü nesne değil: {path}")
        if payload.get("accounts") is None:
            payload["accounts"] = {}
        if not isinstance(payload["accounts"], dict):
            raise RuntimeError(f"Hesap dosyasında 'accounts' nesnesi değil: {path}")
        return payload

    @staticmethod
    def _write_accounts_atomic(path: Path, payload: dict[str, Any]) -> None:
        """Temp dosyaya yazıp fsync + `os.replace` ile atomik günceller; izin `0600`."""
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(tmp_name, 0o600)
            except OSError:
                pass
            os.replace(tmp_name, path)
            try:
                dir_fd = os.open(str(path.parent), os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def _with_config_lock(self, fn: Any) -> Any:
        """Süreç içi + süreçler arası kilitle config mutasyonu (kısa kritik bölge)."""
        with self._config_lock:
            locks_dir = self._locks_dir()
            try:
                locks_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                if locks_dir.is_symlink():
                    raise ApiError("PATH_NOT_ALLOWED", "Kilit dizini symlink olamaz.", 403)
                os.chmod(locks_dir, 0o700)
            except ApiError:
                raise
            except OSError as exc:
                raise ApiError("INTERNAL", "Kilit dizini hazırlanamadı.", 503) from exc
            lock = FileLock(self._accounts_lock_path(), description="accounts.json")
            try:
                lock.acquire(timeout=5.0)
            except LockBusyError as exc:
                raise ApiError(
                    "INTERNAL",
                    "Hesap yapılandırması şu anda başka bir işlem tarafından güncelleniyor; tekrar deneyin.",
                    503,
                    retryable=True,
                ) from exc
            try:
                return fn()
            finally:
                lock.release()

    def add_account(
        self,
        account_id: str,
        *,
        label: str | None = None,
        session: str | None = None,
        api_id: Any | None = None,
        api_hash: str | None = None,
    ) -> dict[str, Any]:
        """Yeni hesabı config dosyasına atomik ekler; session yalnız data_dir/sessions altında."""
        clean_id = str(account_id or "").strip()
        if not _ACCOUNT_ID_RE.match(clean_id):
            raise ApiError(
                "VALIDATION_ERROR",
                "Hesap 'id' değeri 1-64 karakter olmalı; harf/rakam ile başlamalı, "
                "yalnızca harf, rakam, '_', '-', '.' içermelidir.",
                422,
            )

        clean_label = str(label).strip() if label is not None and str(label).strip() else clean_id

        if session is not None and str(session).strip():
            resolved_session = self._resolve_managed_session(str(session))
        else:
            resolved_session = self._resolve_managed_session(str(self._sessions_root() / clean_id))
        clean_session = str(resolved_session)

        spec: dict[str, Any] = {"label": clean_label, "session": clean_session}
        if api_id is not None and str(api_id).strip() != "":
            try:
                spec["api_id"] = int(str(api_id).strip())
            except (TypeError, ValueError) as exc:
                raise ApiError("VALIDATION_ERROR", "'api_id' sayısal olmalıdır.", 422) from exc
        if api_hash is not None and str(api_hash).strip() != "":
            spec["api_hash"] = str(api_hash).strip()

        path = Path(self.config.accounts_file)

        def _mutate() -> dict[str, Any]:
            if clean_id in self._cleanup_pending:
                raise ApiError(
                    "ACCOUNT_BUSY",
                    f"Hesap kaldırma temizliği sürüyor: {clean_id!r}; kısa süre sonra tekrar deneyin.",
                    409,
                    retryable=True,
                    details={"account": clean_id},
                )
            payload = self._read_accounts_raw(path)
            accounts = payload["accounts"]
            if clean_id in self._accounts or clean_id in accounts:
                raise ApiError(
                    "ACCOUNT_EXISTS",
                    f"Hesap zaten tanımlı: {clean_id!r}.",
                    409,
                    details={"account": clean_id},
                )
            # Canonical yolların benzersizliği ve korunmuş yollarla çakışmaması config lock içinde.
            actual = self._check_session_available(
                resolved_session,
                accounts,
                exclude=clean_id,
                for_delete=False,
            )
            for target in (resolved_session, actual):
                try:
                    if target.exists() or target.is_symlink():
                        raise ApiError(
                            "VALIDATION_ERROR",
                            "session yolu mevcut bir dosya/dizin ile çakışıyor.",
                            422,
                        )
                except OSError as exc:
                    raise ApiError("VALIDATION_ERROR", "session yolu doğrulanamadı.", 422) from exc
            # Tüm doğrulama/çakışma kontrollerinden SONRA dizinleri 0700 oluştur.
            self._ensure_session_dirs(resolved_session)
            was_empty = not accounts
            accounts[clean_id] = spec
            if was_empty or not payload.get("default_account"):
                payload["default_account"] = clean_id
            if payload["default_account"] not in accounts:
                payload["default_account"] = clean_id
            self._write_accounts_atomic(path, payload)
            self._accounts[clean_id] = dict(spec)
            self._states.setdefault(clean_id, _AccountState())
            self._account_tokens[clean_id] = object()
            if was_empty:
                self.default_account = clean_id
            elif self.default_account not in self._accounts:
                self.default_account = str(payload["default_account"])
            return {
                "id": clean_id,
                "label": clean_label,
                "default": clean_id == self.default_account,
                "session": clean_session,
            }

        info = self._with_config_lock(_mutate)
        logger.info("Hesap eklendi [account=%s]", clean_id)
        return info

    def _validate_remove_payload(
        self,
        payload: dict[str, Any],
        account: str,
        delete_session: bool,
    ) -> Path | None:
        """Config payload'ı üzerinde hesap/session silme ön doğrulaması; hedef `.session` dosyasını döner."""
        accounts = payload["accounts"]
        spec = accounts.get(account)
        if spec is None:
            raise self._unknown_account_error(account)
        if str(payload.get("default_account") or "") == account:
            raise ApiError(
                "ACCOUNT_DEFAULT",
                f"Varsayılan hesap kaldırılamaz: {account!r}.",
                409,
                details={"account": account},
            )
        if not delete_session:
            return None
        raw_session = str(spec.get("session") or "").strip()
        if not raw_session:
            raise ApiError("VALIDATION_ERROR", "Hesabın session yolu tanımsız.", 422)
        resolved = self._resolve_managed_session(raw_session)
        actual = self._check_session_available(
            resolved,
            accounts,
            exclude=account,
            for_delete=True,
        )
        # Gerçek hedef yalnız Telethon session dosyasıdır (base path asla silinmez).
        if _path_has_symlink(actual):
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası symlink olamaz.", 403)
        if not os.path.lexists(actual):
            return None
        try:
            st = os.lstat(actual)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası doğrulanamadı.", 403) from exc
        if stat.S_ISLNK(st.st_mode):
            raise ApiError("PATH_NOT_ALLOWED", "Session dosyası symlink olamaz.", 403)
        if not stat.S_ISREG(st.st_mode):
            raise ApiError("PATH_NOT_ALLOWED", "Session yolu regular dosya değil.", 403)
        return actual

    async def remove_account(self, account: str, *, delete_session: bool = False) -> dict[str, Any]:
        """Hesabı config'den atomik kaldırır; config commit sonrası client/session temizliği yapar.

        Doğrulama + config mutasyonu TEK config lock bölgesinde tamamlanır; doğrulama
        veya config commit başarısız olursa hiçbir auth/client/session yan etkisi oluşmaz.
        Commit ile eski state/token yakalanır, id `_cleanup_pending` tombstone'una alınır;
        temizlik beklerken aynı id ile yeni hesap eklenemez (ACCOUNT_BUSY), böylece eski
        remove yeni hesabın state/QR/kod kayıtlarını bozamaz. Temizlik yakalanan eski
        state üzerinden yürütülür.
        """
        if not self.is_known(account):
            raise self._unknown_account_error(account)
        token = self.account_token(account)
        if token is None:
            raise self._unknown_account_error(account)
        path = Path(self.config.accounts_file)

        async with self.auth.account_lock(account):
            if self.account_token(account) is not token:
                raise self._unknown_account_error(account)
            if not self.is_known(account):
                raise self._unknown_account_error(account)
            if account == self.default_account:
                raise ApiError(
                    "ACCOUNT_DEFAULT",
                    f"Varsayılan hesap kaldırılamaz: {account!r}. Önce 'default_account' değerini değiştirin.",
                    409,
                    details={"account": account},
                )

            # Doğrulama + config mutasyonu + tombstone tek atomik config-lock bölgesinde.
            def _commit() -> tuple[Path | None, _AccountState | None]:
                payload = self._read_accounts_raw(path)
                target = self._validate_remove_payload(payload, account, delete_session)
                accounts = payload["accounts"]
                accounts.pop(account, None)
                self._write_accounts_atomic(path, payload)
                self._accounts.pop(account, None)
                self._account_tokens.pop(account, None)
                state = self._states.pop(account, None)
                self._cleanup_pending.add(account)
                return target, state

            target, state_ref = self._with_config_lock(_commit)

            # Config commit başarılı; artık yakalanan eski state üzerinden temizlik yapılır.
            state_result = {"deleted": False}
            try:
                try:
                    await self.auth.cancel_account_locked(account)
                finally:
                    if state_ref is not None:
                        async with state_ref.lock:
                            await self._close_state_client(account, state_ref)
            finally:
                try:
                    if state_ref is not None and state_ref.session_lock is not None:
                        state_ref.session_lock.release()
                        state_ref.session_lock = None
                    if target is not None:
                        try:
                            state_result["deleted"] = bool(_unlink_regular_no_follow(target))
                        except (ApiError, OSError) as exc:
                            logger.warning(
                                "Session dosyası silinemedi [account=%s]: %s",
                                account,
                                type(exc).__name__,
                            )
                            state_result["deleted"] = False
                    if self._account_tokens.get(account) is None:
                        self.auth.forget_account(account)
                finally:
                    self._cleanup_pending.discard(account)

        logger.info("Hesap kaldırıldı [account=%s delete_session=%s]", account, bool(delete_session))
        return {
            "account": account,
            "removed": True,
            "session_deleted": bool(delete_session and state_result["deleted"]),
        }

    # ------------------------------------------------------------------ istemci yaşam döngüsü
    async def _close_state_client(self, account: str, state: _AccountState) -> None:
        """State'teki client'ı kapatır ve session kilidini idempotent bırakır."""
        client = state.client
        lock = state.session_lock
        state.client = None
        state.session_lock = None
        state.me = None
        try:
            if client is not None:
                try:
                    if client.is_connected():
                        await client.disconnect()
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "İstemci kapatılamadı [account=%s]: %s: %s",
                        account,
                        type(exc).__name__,
                        exc,
                    )
        finally:
            if lock is not None:
                lock.release()

    async def _ensure_client(
        self,
        account: str,
        state: _AccountState,
        *,
        check_authorized: bool,
    ) -> TelegramClient:
        """State kilidi alınmışken client'ı oluşturur/bağlar; session dosya kilidini yönetir."""
        if not self.is_known(account) or account not in self._accounts:
            raise self._unknown_account_error(account)
        client_created = False
        session = ""
        session_file_existed = True
        if state.client is None:
            api_id, api_hash = self._credentials(account)
            if not self.is_known(account):
                raise self._unknown_account_error(account)
            session = str(Path(self._accounts[account]["session"]).expanduser())
            session_path = Path(session)
            actual_session_file = _telethon_session_file(session_path)
            session_file_existed = os.path.lexists(actual_session_file)
            if session_file_existed:
                try:
                    existing_stat = os.lstat(actual_session_file)
                except OSError as exc:
                    raise ApiError(
                        "PATH_NOT_ALLOWED",
                        f"Session dosyası doğrulanamadı ({account}).",
                        403,
                    ) from exc
                if stat.S_ISLNK(existing_stat.st_mode):
                    raise ApiError(
                        "PATH_NOT_ALLOWED",
                        f"Session dosyası symlink olamaz ({account}).",
                        403,
                    )
                if not stat.S_ISREG(existing_stat.st_mode):
                    raise ApiError(
                        "PATH_NOT_ALLOWED",
                        f"Session yolu regular dosya değil ({account}).",
                        403,
                    )
            try:
                parent = session_path.parent
                if self._is_managed_session_path(session_path):
                    self._ensure_session_dirs(session_path)
                else:
                    parent.mkdir(parents=True, exist_ok=True)
            except ApiError:
                raise
            except OSError as exc:
                raise ApiError(
                    "VALIDATION_ERROR",
                    f"Session dizini oluşturulamadı: {type(exc).__name__}.",
                    422,
                ) from exc
            lock = FileLock(self._session_lock_path(session), description=f"session:{account}")
            try:
                lock.acquire()
            except LockBusyError as exc:
                raise ApiError(
                    "SESSION_LOCKED",
                    f"'{account}' oturumu başka bir süreç tarafından kullanılıyor.",
                    409,
                    details={"account": account},
                ) from exc
            try:
                client = TelegramClient(
                    session,
                    api_id,
                    api_hash,
                    flood_sleep_threshold=0,
                    connection_retries=3,
                    request_retries=2,
                    retry_delay=1,
                    timeout=15,
                    auto_reconnect=True,
                )
            except BaseException:
                lock.release()
                if not session_file_existed:
                    self._cleanup_new_session_file(session)
                raise
            state.client = client
            state.session_lock = lock
            client_created = True
        client = state.client
        if client is None:
            raise self._unknown_account_error(account)
        try:
            if not client.is_connected():
                try:
                    await client.connect()
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Telegram bağlantısı kurulamadı [account=%s]: %s: %s",
                        account,
                        type(exc).__name__,
                        exc,
                    )
                    raise ApiError(
                        "UPLOAD_FAILED",
                        f"Telegram'a bağlanılamadı ({account}): {type(exc).__name__}. Ağ bağlantısını kontrol edip tekrar deneyin.",
                        502,
                        retryable=True,
                    ) from exc
            if session:
                self._secure_session_file(account, session)
            if check_authorized:
                try:
                    authorized = await client.is_user_authorized()
                except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                    seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Telegram flood beklemesi {seconds} sn; oturum doğrulanamadı.",
                        429,
                        retryable=True,
                        details={"seconds": seconds},
                    ) from exc
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Oturum doğrulanamadı [account=%s]: %s: %s",
                        account,
                        type(exc).__name__,
                        exc,
                    )
                    raise ApiError(
                        "ACCOUNT_NOT_AUTHORIZED",
                        f"'{account}' hesabının oturumu doğrulanamadı: {type(exc).__name__}.",
                        409,
                    ) from exc
                if not authorized:
                    state.me = None
                    raise ApiError(
                        "ACCOUNT_NOT_AUTHORIZED",
                        f"'{account}' hesabı yetkili değil (session geçersiz veya çıkış yapılmış).",
                        409,
                    )
        except BaseException:
            # Bağlantı/izin hatasında state'i ve kilidi temizle; ilk kez oluşan session dosyasını sil.
            await self._close_state_client(account, state)
            if client_created and not session_file_existed and session:
                self._cleanup_new_session_file(session)
            raise
        return client

    async def get_client(self, account: str) -> TelegramClient:
        """Hesabın tek `TelegramClient`'ını döner; gerekirse bağlanır ve yetkiyi doğrular."""
        state = self._state(account)
        async with state.lock:
            return await self._ensure_client(account, state, check_authorized=True)

    async def login_client(self, account: str) -> TelegramClient:
        """Login/QR/logout için yetki kontrolü yapmadan bağlı client döner."""
        state = self._state(account)
        async with state.lock:
            return await self._ensure_client(account, state, check_authorized=False)

    async def close_account(self, account: str) -> None:
        """Tek hesabın client'ını kapatır ve session kilidini bırakır (idempotent)."""
        state = self._states.get(account)
        if state is None:
            return
        async with state.lock:
            await self._close_state_client(account, state)

    async def get_me(self, account: str, *, refresh: bool = False) -> Any:
        """Hesabın `get_me()` sonucunu döner (önbellekli; `refresh=True` ile yeniler)."""
        state = self._state(account)
        client = await self.get_client(account)
        if state.me is not None and not refresh:
            return state.me
        async with state.lock:
            if state.me is not None and not refresh:
                return state.me
            me = await self._run_telegram(lambda: client.get_me(), operation="get_me")
            if me is None:
                raise ApiError("ACCOUNT_NOT_AUTHORIZED", f"'{account}' hesabı için kullanıcı bilgisi alınamadı.", 409)
            state.me = me
            return me

    async def profile(self, account: str) -> dict[str, Any]:
        """`GET /v1/accounts/{account}` yanıtı: profil + limitler (telefon dönmez)."""
        state = self._state(account)
        me = await self.get_me(account)
        spec = self._accounts.get(account)
        if spec is None:
            raise self._unknown_account_error(account)
        client = state.client
        session = getattr(client, "session", None) if client is not None else None
        dc_id = getattr(session, "dc_id", None) if session is not None else None
        server = getattr(session, "server_address", None) if session is not None else None
        premium = bool(getattr(me, "premium", False))
        max_parts = 8000 if premium else 4000
        return {
            "id": account,
            "label": str(spec.get("label", account)),
            "user_id": int(getattr(me, "id", 0) or 0),
            "first_name": str(getattr(me, "first_name", None) or ""),
            "username": getattr(me, "username", None),
            "premium": premium,
            "dc_id": int(dc_id) if dc_id is not None else None,
            "server": str(server) if server else None,
            "max_parts": max_parts,
            "max_file_bytes": max_parts * 512 * 1024,
        }

    async def close_all(self) -> None:
        """Bekleyen QR task'larını iptal eder, tüm istemcileri ve kilitleri serbest bırakır."""
        try:
            await self.auth.shutdown()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Auth görevleri temizlenemedi: %s: %s", type(exc).__name__, exc)
        for account, state in list(self._states.items()):
            try:
                async with state.lock:
                    await self._close_state_client(account, state)
            except Exception as exc:  # noqa: BLE001
                logger.warning("İstemci kapatılamadı [account=%s]: %s: %s", account, type(exc).__name__, exc)
                if state.session_lock is not None:
                    state.session_lock.release()
                    state.session_lock = None

    # ------------------------------------------------------------------ Telegram çağrı sarmalayıcı
    async def _run_telegram(
        self,
        fn: Any,
        *,
        operation: str = "Telegram isteği",
        attempts: int = 6,
        cancel_event: asyncio.Event | None = None,
        error_code: str = "UPLOAD_FAILED",
    ) -> Any:
        """Flood/bağlantı hatalarını yöneten çağrı sarmalayıcısı.

        Kısa flood'da (`<= TGAPI_MAX_FLOOD_WAIT_S`) uyur ve tekrar dener; uzun
        flood'da `FLOOD_WAIT` (429, retryable). Diğer RPC hataları varsayılan olarak
        `UPLOAD_FAILED`, `error_code` verilirse o kod (ör. forward için `FORWARD_FAILED`).
        Forward'da `ChatForwardsRestrictedError` → `FORWARD_NOT_ALLOWED` (403, false).
        `cancel_event` set edilirse uyku sırasında `JobCanceled` fırlatır.
        """
        last_exc: Exception | None = None
        max_wait = int(self.config.max_flood_wait_s)
        for attempt in range(1, attempts + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise JobCanceled()
            try:
                return await fn()
            except JobCanceled:
                raise
            except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                premium = isinstance(exc, errors.FloodPremiumWaitError)
                last_exc = exc
                details = {"seconds": seconds, "premium": premium}
                if seconds > max_wait:
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Telegram flood beklemesi {seconds} sn; TGAPI_MAX_FLOOD_WAIT_S={max_wait} sn sınırını aştı. Daha sonra tekrar deneyin.",
                        429,
                        retryable=True,
                        details=details,
                    ) from exc
                if attempt >= attempts:
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Telegram flood beklemesi {seconds} sn; {attempts} denemede tamamlanamadı.",
                        429,
                        retryable=True,
                        details=details,
                    ) from exc
                logger.info("Flood beklemesi: %ss (%s, deneme %s/%s)", seconds, operation, attempt, attempts)
                wait_s = seconds + 1
                if cancel_event is not None:
                    try:
                        await asyncio.wait_for(cancel_event.wait(), timeout=wait_s)
                        raise JobCanceled()
                    except asyncio.TimeoutError:
                        pass
                else:
                    await asyncio.sleep(wait_s)
            except errors.SlowModeWaitError as exc:
                seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                last_exc = exc
                if seconds > max_wait or attempt >= attempts:
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Yavaş mod (slow mode) beklemesi {seconds} sn; işlem tamamlanamadı.",
                        429,
                        retryable=True,
                        details={"seconds": seconds},
                    ) from exc
                await asyncio.sleep(seconds + 1)
            except errors.RPCError as exc:
                if isinstance(exc, errors.ChatForwardsRestrictedError) and error_code == "FORWARD_FAILED":
                    raise ApiError(
                        "FORWARD_NOT_ALLOWED",
                        f"İletme izin verilmiyor: kaynak sohbet içeriğinin iletilmesine izin vermiyor ({type(exc).__name__}).",
                        403,
                        retryable=False,
                        details={"operation": operation},
                    ) from exc
                raise ApiError(
                    error_code,
                    f"Telegram {operation} başarısız: {type(exc).__name__}: {exc}",
                    502,
                    retryable=True,
                    details={"operation": operation},
                ) from exc
            except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt >= attempts:
                    break
                await asyncio.sleep(min(2 ** attempt, 8))
        raise ApiError(
            error_code,
            f"Telegram {operation} {attempts} denemede başarısız: {type(last_exc).__name__ if last_exc else 'bilinmeyen hata'}",
            502,
            retryable=True,
            details={"operation": operation},
        ) from last_exc

    # ------------------------------------------------------------------ entity çözümleme
    async def resolve_entity(self, account: str, target: Any) -> Any:
        """Hedefi (`me`, sayısal ID, `@kullanıcıadı`) Telegram entity'sine çevirir.

        Çözümlenemeyen hedef → `TARGET_INVALID` (400).
        """
        client = await self.get_client(account)
        raw = str(target).strip()
        if raw.lower() in ("me", "self"):
            return await self.get_me(account)
        if _NUMERIC_RE.match(raw):
            peer: Any = int(raw)
        elif raw.startswith("@"):
            peer = raw[1:]
        else:
            peer = raw
        max_wait = int(self.config.max_flood_wait_s)
        last_exc: Exception | None = None
        for attempt in range(1, 7):
            try:
                entity = await client.get_entity(peer)
                if entity is None:
                    raise ValueError("entity bulunamadı")
                return entity
            except ApiError:
                raise
            except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                last_exc = exc
                if seconds > max_wait or attempt >= 6:
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Telegram flood beklemesi {seconds} sn; hedef çözümlenemedi.",
                        429,
                        retryable=True,
                        details={"seconds": seconds},
                    ) from exc
                await asyncio.sleep(seconds + 1)
            except (ValueError, TypeError, errors.RPCError) as exc:
                raise ApiError(
                    "TARGET_INVALID",
                    f"Hedef çözümlenemedi: {raw!r} ({type(exc).__name__}). Sayısal ID, @kullanıcıadı veya 'me' kullanın.",
                    400,
                    details={"target": raw},
                ) from exc
            except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt >= 6:
                    break
                await asyncio.sleep(min(2 ** attempt, 8))
        raise ApiError(
            "TARGET_INVALID",
            f"Hedef çözümlenemedi: {raw!r}.",
            400,
            details={"target": raw},
        ) from last_exc
