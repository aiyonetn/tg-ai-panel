"""Süreçler arası dosya kilidi (POSIX `fcntl.flock`).

- Non-blocking `acquire()`; istenirse `timeout` kadar bekler, dolunca
  `LockBusyError` fırlatır.
- `release()` idempotenttir; kilit dosyası silinmez (race önlemek için).
- Kilit dosyası `0600`, üst dizin `0700` izinle oluşturulur; içeriğe sır yazılmaz.
- `O_NOFOLLOW` + `fstat` regular-file kimlik doğrulaması: symlink, dizin veya özel
  dosyalar reddedilir.
- Yalnızca POSIX desteklenir (Linux/macOS); Windows fallback yoktur.
- Not (hardlink/saldırı): üst dizin `0700` ve `O_NOFOLLOW` ile symlink saldırıları
  engellenir; aynı kullanıcının kilit dosyasına hardlink oluşturma yetkisi POSIX
  `flock` tarafından tamamen engellenemez (aynı uid güven sınırıdır). Kilit dosyası
  yerine dizin-dışı sembolik bağlantı kullanılmaz; inode doğrulaması `fstat` ile yapılır.
"""
from __future__ import annotations

import errno
import fcntl
import os
import stat
import time
from pathlib import Path


class LockError(RuntimeError):
    """Dosya kilidi hatası taban sınıfı."""


class LockBusyError(LockError):
    """Kilit başka bir süreç/tanıtıcı tarafından tutuluyor."""


class FileLock:
    """Tek bir regular dosya üzerinde POSIX `flock` tabanlı özel kilit."""

    def __init__(self, path: Path | str, *, description: str = "") -> None:
        self.path = Path(path)
        self.description = description
        self._fd: int | None = None

    @property
    def locked(self) -> bool:
        return self._fd is not None

    def _ensure_parent(self) -> None:
        parent = self.path.parent
        try:
            parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise LockError(f"Kilit dizini oluşturulamadı: {type(exc).__name__}") from exc
        try:
            if parent.is_symlink():
                raise LockError("Kilit dizini symlink olamaz.")
            os.chmod(parent, 0o700)
        except LockError:
            raise
        except OSError as exc:
            raise LockError(f"Kilit dizini güvenli hale getirilemedi: {type(exc).__name__}") from exc

    def acquire(self, *, timeout: float = 0.0) -> None:
        """Kilidi non-blocking edinir; doluysa `timeout` kadar bekler.

        Zaten alınmışsa tekrar eden çağrı no-op'tur (aynı tanıtıcı için idempotent).
        Symlink/dizini/özel dosya → `LockError`; kilit başkasındaysa `LockBusyError`.
        """
        if self._fd is not None:
            return
        # Path'in kendisi symlink ise (dangling dahil) O_NOFOLLOW reddeder; önce hızlı kontrol.
        if self.path.is_symlink():
            raise LockError(f"Kilit dosyası symlink olamaz: {self.path.name}")
        self._ensure_parent()
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            fd = os.open(str(self.path), flags, 0o600)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.EMLINK):
                raise LockError(f"Kilit dosyası symlink olamaz: {self.path.name}") from exc
            raise LockError(f"Kilit dosyası açılamadı: {type(exc).__name__}") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise LockError("Kilit yolu regular dosya değil.")
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
            # Açılan fd ile path aynı inode mu? (path arada değiştirilmiş olabilir)
            try:
                path_st = os.lstat(str(self.path))
            except OSError as exc:
                raise LockError("Kilit dosyası doğrulanamadı.") from exc
            if not stat.S_ISREG(path_st.st_mode) or (path_st.st_dev, path_st.st_ino) != (st.st_dev, st.st_ino):
                raise LockError("Kilit dosyası yolu güvenli değil (inode uyuşmuyor).")
            deadline = time.monotonic() + max(float(timeout), 0.0)
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._fd = fd
                    return
                except BlockingIOError as exc:
                    if time.monotonic() >= deadline:
                        label = self.description or self.path.name
                        raise LockBusyError(f"Kilit meşgul: {label} ({self.path})") from exc
                    time.sleep(0.05)
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise

    def release(self) -> None:
        """Kilidi bırakır; idempotenttir."""
        fd = self._fd
        self._fd = None
        if fd is None:
            return
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    def __enter__(self) -> "FileLock":
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()

    def __del__(self) -> None:  # pragma: no cover - güvenlik ağı
        try:
            self.release()
        except Exception:  # noqa: BLE001
            pass
