"""Hesap kimlik doğrulama akışları: login (kod/2FA), QR login, logout ve canlı durum.

Telethon bağımlılığı `manager.login_client()` / `manager.get_client()` üzerinden
soyutlanır; birim testlerde fake client enjekte edilebilir. Sırlar (telefon,
phone_code_hash, şifre, session içeriği) yanıtlara/loglara yazılmaz; `phone_code_hash`
yalnızca bellek içi pending state'te tutulur, istemciye dönmez.
- Login/2FA: pending TTL, maksimum deneme, hesap bazlı send/verify cooldown ve
  hatalı denemelerde kısa backoff; Telegram FloodWait'te uzun uyku yok, doğrudan
  `FLOOD_WAIT` (429) döner.
- QR: hesap bazlı `asyncio.Lock` ile serileştirilmiş start/logout/remove geçişleri,
  tüm pending kayıtların iptali, pending TTL ve global üst sınır.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from telethon import errors

from ..domain.errors import ApiError
from ..domain.time import iso_utc

logger = logging.getLogger("tgapi.account_auth")

_QR_HISTORY_LIMIT = 64

# Yerel login güvenlik sınırları
PENDING_CODE_TTL_S = 600.0  # 10 dakika
MAX_VERIFY_ATTEMPTS = 5
SEND_CODE_COOLDOWN_S = 30.0
VERIFY_BACKOFF_BASE_S = 1.0
VERIFY_BACKOFF_MAX_S = 8.0

# QR bekleme kayıtları
QR_PENDING_TTL_S = 300.0
MAX_PENDING_QR_GLOBAL = 16


def _is_error_named(exc: BaseException, *names: str) -> bool:
    """Telethon hata sınıfı ya da aynı adlı fake hata için eşleşme."""
    return type(exc).__name__ in names


def _is_password_needed(exc: BaseException) -> bool:
    cls = getattr(errors, "SessionPasswordNeededError", None)
    if cls is not None and isinstance(exc, cls):
        return True
    return _is_error_named(exc, "SessionPasswordNeededError")


def _is_auth_key_unregistered(exc: BaseException) -> bool:
    cls = getattr(errors, "AuthKeyUnregisteredError", None)
    if cls is not None and isinstance(exc, cls):
        return True
    return _is_error_named(exc, "AuthKeyUnregisteredError")


def _retry_after_seconds(delta: float) -> int:
    return max(int(delta + 0.999), 1)


def user_summary(user: Any) -> dict[str, Any]:
    """Kullanıcı nesnesinden güvenli özet (`phone` ve sırlar dahil edilmez)."""
    return {
        "id": int(getattr(user, "id", 0) or 0),
        "username": getattr(user, "username", None),
        "first_name": str(getattr(user, "first_name", None) or ""),
        "last_name": getattr(user, "last_name", None),
    }


@dataclass
class PendingCode:
    """`send_code_request` sonrası bellek içi bekleyen giriş bilgisi."""

    phone: str
    phone_code_hash: str
    created_at: float = field(default_factory=time.monotonic)
    attempts: int = 0


@dataclass
class QrLogin:
    """Bir QR login oturumunun durumu."""

    login_id: str
    account: str
    url: str
    expires_at: str | None = None
    status: str = "pending"
    error: str | None = None
    user: dict[str, Any] | None = None
    created_at: float = field(default_factory=time.monotonic)
    task: asyncio.Task[Any] | None = field(default=None, repr=False)

    def public(self) -> dict[str, Any]:
        """Yanıtlanabilir (sırsız) durum özeti."""
        payload: dict[str, Any] = {
            "login_id": self.login_id,
            "account": self.account,
            "status": self.status,
        }
        if self.expires_at is not None:
            payload["expires_at"] = self.expires_at
        if self.status == "pending":
            payload["url"] = self.url
        if self.status == "authorized" and self.user is not None:
            payload["user"] = self.user
        if self.error:
            payload["error"] = self.error
        return payload


class AccountAuthOperations:
    """`TelegramManager` üzerinde login/QR/logout/durum işlemlerini yürütür."""

    def __init__(self, manager: Any) -> None:
        self._manager = manager
        self._pending: dict[str, PendingCode] = {}
        self._send_cooldown_until: dict[str, float] = {}
        self._verify_not_before: dict[str, float] = {}
        self._qr: dict[str, QrLogin] = {}
        self._qr_by_account: dict[str, str] = {}
        # Tek ortak hesap yaşam döngüsü kilidi: send_code/verify/start_qr/logout/remove.
        self._account_locks: dict[str, asyncio.Lock] = {}

    def _account_lock(self, account: str) -> asyncio.Lock:
        lock = self._account_locks.get(account)
        if lock is None:
            lock = asyncio.Lock()
            self._account_locks[account] = lock
        return lock

    def account_lock(self, account: str) -> asyncio.Lock:
        """`manager.remove_account` dahil tüm yaşam döngüsü işlemleri için ortak kilit."""
        return self._account_lock(account)

    # ------------------------------------------------------------------ flood/retry sarmalayıcı
    async def _rpc(
        self,
        fn: Any,
        *,
        operation: str,
        attempts: int = 2,
    ) -> Any:
        """Login RPC'leri için sınırlı deneme; FloodWait'te beklemeden 429 `FLOOD_WAIT`."""
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                return await fn()
            except BaseException as exc:  # noqa: BLE001 - seçili hatalar yeniden fırlatılır
                if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                    raise
                if isinstance(exc, ApiError):
                    raise
                if _is_password_needed(exc):
                    raise
                if _is_error_named(exc, "FloodWaitError", "FloodPremiumWaitError"):
                    seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                    premium = _is_error_named(exc, "FloodPremiumWaitError") or isinstance(
                        exc, getattr(errors, "FloodPremiumWaitError", ())
                    )
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Telegram flood beklemesi {seconds} sn; {operation} tamamlanamadı.",
                        429,
                        retryable=True,
                        details={"seconds": seconds, "premium": premium},
                    ) from exc
                if _is_error_named(exc, "SlowModeWaitError"):
                    seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                    raise ApiError(
                        "FLOOD_WAIT",
                        f"Yavaş mod beklemesi {seconds} sn; {operation} tamamlanamadı.",
                        429,
                        retryable=True,
                        details={"seconds": seconds},
                    ) from exc
                if isinstance(exc, (ConnectionError, OSError, asyncio.TimeoutError)):
                    last_exc = exc
                    if attempt >= attempts:
                        break
                    await asyncio.sleep(min(0.5 * attempt, 2.0))
                    continue
                if _is_error_named(exc, "TimeoutError"):
                    last_exc = exc
                    if attempt >= attempts:
                        break
                    await asyncio.sleep(min(0.5 * attempt, 2.0))
                    continue
                if isinstance(exc, errors.RPCError) or _is_error_named(
                    exc,
                    "RPCError",
                    "PhoneCodeInvalidError",
                    "PhoneCodeExpiredError",
                    "PhoneCodeEmptyError",
                    "PasswordHashInvalidError",
                    "PhoneNumberInvalidError",
                    "PhoneNumberUnoccupiedError",
                    "AuthKeyUnregisteredError",
                    "UserDeactivatedError",
                ):
                    raise ApiError(
                        "LOGIN_FAILED",
                        f"Telegram {operation} başarısız: {type(exc).__name__}.",
                        400,
                        retryable=False,
                        details={"operation": operation},
                    ) from exc
                raise ApiError(
                    "LOGIN_FAILED",
                    f"Telegram {operation} başarısız: {type(exc).__name__}.",
                    400,
                    retryable=False,
                    details={"operation": operation},
                ) from exc
        raise ApiError(
            "LOGIN_FAILED",
            f"Telegram {operation} başarısız: {type(last_exc).__name__ if last_exc else 'bilinmeyen hata'}.",
            400,
            retryable=False,
            details={"operation": operation},
        ) from last_exc

    # ------------------------------------------------------------------ kod ile login
    async def send_code(self, account: str, phone: str | None) -> dict[str, Any]:
        """`send_code_request` çağırır; yanıt yalnız hesap id'si (hash istemciye dönmez).

        Hesap bazlı `asyncio.Lock` ile serileştirilir; cooldown RPC'den ÖNCE rezerve
        edilir (başarısız denemeler de cooldown'u başlatır).
        """
        manager = self._manager
        token = manager.account_token(account)
        if token is None or not manager.is_known(account):
            raise manager._unknown_account_error(account)
        async with self._account_lock(account):
            if manager.account_token(account) is not token:
                raise manager._unknown_account_error(account)
            now = time.monotonic()
            cooldown_until = self._send_cooldown_until.get(account, 0.0)
            if now < cooldown_until:
                raise ApiError(
                    "RATE_LIMITED",
                    "Kod isteği çok sık yapıldı; kısa bir süre sonra tekrar deneyin.",
                    429,
                    retryable=True,
                    details={"retry_after_s": _retry_after_seconds(cooldown_until - now)},
                )
            chosen = (phone or "").strip()
            if not chosen:
                spec = manager.account_spec(account) or {}
                chosen = str(spec.get("phone") or "").strip()
            if not chosen:
                pending = self._pending.get(account)
                if pending is not None:
                    chosen = pending.phone
            if not chosen:
                raise ApiError(
                    "VALIDATION_ERROR",
                    "Telefon numarası gerekli: 'phone' alanını gönderin veya hesap kaydında 'phone' tanımlayın.",
                    422,
                )

            # Rezervasyon: eşzamanlı/başarısız denemelerde de cooldown uygulanır.
            self._send_cooldown_until[account] = now + SEND_CODE_COOLDOWN_S
            client = await manager.login_client(account)
            sent = await self._rpc(
                lambda: client.send_code_request(chosen),
                operation="send_code",
                attempts=2,
            )
            code_hash = getattr(sent, "phone_code_hash", None)
            if not code_hash:
                raise ApiError("LOGIN_FAILED", "Telegram kod isteği yanıtı geçersiz (phone_code_hash yok).", 400)
            self._pending[account] = PendingCode(phone=chosen, phone_code_hash=str(code_hash))
            self._verify_not_before.pop(account, None)
            logger.info("Login kodu gönderildi [account=%s]", account)
            return {"account": account}

    def _record_verify_failure(self, account: str, pending: PendingCode) -> None:
        pending.attempts += 1
        now = time.monotonic()
        backoff = min(
            VERIFY_BACKOFF_BASE_S * (2 ** max(pending.attempts - 1, 0)),
            VERIFY_BACKOFF_MAX_S,
        )
        self._verify_not_before[account] = now + backoff
        if pending.attempts >= MAX_VERIFY_ATTEMPTS:
            self._pending.pop(account, None)

    async def verify_code(self, account: str, code: str, password: str | None = None) -> dict[str, Any]:
        """Kodu doğrular; 2FA gerekiyorsa `password` ile ikinci adımı yapar.

        Hesap bazlı `asyncio.Lock` ile serileştirilir; böylece eşzamanlı istekler
        cooldown/max-attempt sınırlarını aşamaz.
        """
        manager = self._manager
        token = manager.account_token(account)
        if token is None or not manager.is_known(account):
            raise manager._unknown_account_error(account)
        async with self._account_lock(account):
            if manager.account_token(account) is not token:
                raise manager._unknown_account_error(account)
            pending = self._pending.get(account)
            if pending is None:
                raise ApiError(
                    "LOGIN_FAILED",
                    "Bekleyen kod isteği yok; önce /login/send-code çağırın.",
                    400,
                    details={"operation": "verify"},
                )
            now = time.monotonic()
            if now - pending.created_at > PENDING_CODE_TTL_S:
                self._pending.pop(account, None)
                raise ApiError(
                    "LOGIN_FAILED",
                    "Doğrulama kodu süresi doldu; yeniden kod isteyin.",
                    400,
                    details={"reason": "code_expired"},
                )
            not_before = self._verify_not_before.get(account, 0.0)
            if now < not_before:
                raise ApiError(
                    "RATE_LIMITED",
                    "Doğrulama denemeleri çok sık; kısa bir süre sonra tekrar deneyin.",
                    429,
                    retryable=True,
                    details={"retry_after_s": _retry_after_seconds(not_before - now)},
                )
            if pending.attempts >= MAX_VERIFY_ATTEMPTS:
                self._pending.pop(account, None)
                raise ApiError(
                    "LOGIN_FAILED",
                    "Çok fazla hatalı doğrulama denemesi; yeniden kod isteyin.",
                    400,
                    details={"reason": "too_many_attempts", "max_attempts": MAX_VERIFY_ATTEMPTS},
                )
            client = await manager.login_client(account)
            try:
                user = await self._rpc(
                    lambda: client.sign_in(phone=pending.phone, code=code, phone_code_hash=pending.phone_code_hash),
                    operation="sign_in",
                    attempts=2,
                )
            except BaseException as exc:  # noqa: BLE001
                if not _is_password_needed(exc):
                    if isinstance(exc, ApiError) and exc.code == "LOGIN_FAILED":
                        self._record_verify_failure(account, pending)
                        if pending.attempts >= MAX_VERIFY_ATTEMPTS:
                            raise ApiError(
                                "LOGIN_FAILED",
                                "Çok fazla hatalı doğrulama denemesi; yeniden kod isteyin.",
                                400,
                                retryable=False,
                                details={
                                    "reason": "too_many_attempts",
                                    "max_attempts": MAX_VERIFY_ATTEMPTS,
                                },
                            ) from exc
                    raise
                if not password:
                    raise ApiError(
                        "PASSWORD_REQUIRED",
                        "Bu hesap iki adımlı doğrulama (2FA) kullanıyor; 'password' alanını gönderin.",
                        400,
                        details={"password_required": True},
                    ) from exc
                try:
                    user = await self._rpc(
                        lambda: client.sign_in(password=password),
                        operation="sign_in_2fa",
                        attempts=2,
                    )
                except ApiError as err:
                    if err.code == "LOGIN_FAILED":
                        self._record_verify_failure(account, pending)
                        if pending.attempts >= MAX_VERIFY_ATTEMPTS:
                            message = "Çok fazla hatalı doğrulama denemesi; yeniden kod isteyin."
                        else:
                            message = "2FA şifresi geçersiz."
                        raise ApiError(
                            "LOGIN_FAILED",
                            message,
                            400,
                            retryable=False,
                            details={"operation": "sign_in_2fa", "attempts": pending.attempts},
                        ) from err
                    raise
            if user is None:
                user = await self._rpc(lambda: client.get_me(), operation="get_me", attempts=2)
            if user is None:
                raise ApiError("LOGIN_FAILED", "Giriş sonrası kullanıcı bilgisi alınamadı.", 400)
            self._pending.pop(account, None)
            self._verify_not_before.pop(account, None)
            manager.set_me(account, user)
            logger.info("Login doğrulandı [account=%s]", account)
            return {"account": account, "authorized": True, "user": user_summary(user)}

    # ------------------------------------------------------------------ QR login
    def _expire_old_pending_qr(self, *, account: str | None = None) -> None:
        """TTL'i geçen pending QR kayıtlarını iptal edip expired yapar."""
        now = time.monotonic()
        for record in list(self._qr.values()):
            if record.status != "pending":
                continue
            if account is not None and record.account != account:
                continue
            if now - record.created_at > QR_PENDING_TTL_S:
                if record.task is not None and not record.task.done():
                    record.task.cancel()
                record.status = "expired"
                record.error = "QR süresi doldu."
                if self._qr_by_account.get(record.account) == record.login_id:
                    self._qr_by_account.pop(record.account, None)

    def _enforce_pending_qr_limit(self, *, keep_login_id: str | None = None) -> None:
        """Global pending QR sayısını üst sınırda tutar (en eskileri expired)."""
        pending = [
            rec
            for rec in self._qr.values()
            if rec.status == "pending" and rec.login_id != keep_login_id
        ]
        if len(pending) < MAX_PENDING_QR_GLOBAL:
            return
        pending.sort(key=lambda rec: rec.created_at)
        excess = len(pending) - MAX_PENDING_QR_GLOBAL + 1
        for record in pending[: max(excess, 0)]:
            if record.task is not None and not record.task.done():
                record.task.cancel()
            record.status = "expired"
            record.error = "QR kayıt sınırı aşıldı; eski oturum kapatıldı."
            if self._qr_by_account.get(record.account) == record.login_id:
                self._qr_by_account.pop(record.account, None)

    async def start_qr(self, account: str) -> dict[str, Any]:
        """QR login başlatır; `{login_id, url, expires_at}` döner. Hesap bazlı serileştirilir."""
        manager = self._manager
        token = manager.account_token(account)
        if token is None or not manager.is_known(account):
            raise manager._unknown_account_error(account)
        async with self._account_lock(account):
            if manager.account_token(account) is not token:
                raise manager._unknown_account_error(account)
            self._expire_old_pending_qr(account=account)
            await self._cancel_active_qr_locked(account, forget=False)
            self._expire_old_pending_qr()
            self._enforce_pending_qr_limit()
            self._prune_qr()

            client = await manager.login_client(account)

            async def _obtain_qr() -> Any:
                qr_obj = client.qr_login()
                if asyncio.iscoroutine(qr_obj):
                    qr_obj = await qr_obj
                return qr_obj

            qr = await self._rpc(_obtain_qr, operation="qr_login", attempts=2)
            url = str(getattr(qr, "url", "") or "")
            if not url:
                raise ApiError("LOGIN_FAILED", "QR login URL'si oluşturulamadı.", 400)

            expires_raw = getattr(qr, "expires", None)
            expires_dt: datetime | None = None
            if isinstance(expires_raw, datetime):
                if expires_raw.tzinfo is None:
                    expires_raw = expires_raw.replace(tzinfo=timezone.utc)
                expires_dt = expires_raw
            expires_at = iso_utc(expires_dt) if expires_dt is not None else (
                str(expires_raw) if expires_raw is not None else None
            )

            login_id = "qr_" + secrets.token_hex(8)
            record = QrLogin(
                login_id=login_id,
                account=account,
                url=url,
                expires_at=expires_at,
            )
            timeout: float = QR_PENDING_TTL_S
            if expires_dt is not None:
                timeout = max((expires_dt - datetime.now(timezone.utc)).total_seconds(), 0.0)
                timeout = min(timeout, QR_PENDING_TTL_S)

            # Await sonrası global limit/slot kontrolü kayıt eklenmeden hemen önce,
            # await'siz yapılır; eşzamanlı farklı hesap start_qr'ları sınırı aşamaz.
            self._expire_old_pending_qr()
            self._enforce_pending_qr_limit()
            self._prune_qr()

            record.task = asyncio.create_task(
                self._await_qr(record, qr, timeout),
                name=f"tgapi-qr-{account}-{login_id}",
            )
            self._qr[login_id] = record
            self._qr_by_account[account] = login_id
            self._prune_qr()
            logger.info("QR login başlatıldı [account=%s login_id=%s]", account, login_id)
            return {"login_id": login_id, "url": url, "expires_at": expires_at}

    async def _await_qr(self, record: QrLogin, qr: Any, timeout: float | None) -> None:
        try:
            if timeout is not None:
                user = await qr.wait(timeout=timeout)
            else:
                user = await qr.wait()
            record.user = user_summary(user)
            record.status = "authorized"
            record.error = None
            self._manager.set_me(record.account, user)
            self._pending.pop(record.account, None)
            logger.info("QR login tamamlandı [account=%s login_id=%s]", record.account, record.login_id)
        except asyncio.CancelledError:
            if record.status == "pending":
                record.status = "expired"
                record.error = "QR oturumu iptal edildi."
            raise
        except BaseException as exc:  # noqa: BLE001
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            if record.status != "pending":
                return
            if isinstance(exc, asyncio.TimeoutError) or _is_error_named(exc, "TimeoutError"):
                record.status = "expired"
                record.error = "QR süresi doldu."
            elif _is_password_needed(exc):
                record.status = "error"
                record.error = "2FA şifresi gerekli; QR akışı 2FA şifresini desteklemiyor."
            elif _is_error_named(exc, "FloodWaitError", "FloodPremiumWaitError"):
                seconds = max(int(getattr(exc, "seconds", 1) or 1), 1)
                record.status = "error"
                record.error = f"Telegram flood beklemesi: {seconds} sn."
            else:
                record.status = "error"
                record.error = f"QR login başarısız: {type(exc).__name__}."
            logger.warning(
                "QR login tamamlanamadı [account=%s login_id=%s status=%s]",
                record.account,
                record.login_id,
                record.status,
            )

    def qr_status(self, account: str, login_id: str) -> dict[str, Any]:
        """QR login durumunu döner; bulunamazsa 404 `NOT_FOUND`."""
        record = self._qr.get(login_id)
        if record is None or record.account != account:
            raise ApiError("NOT_FOUND", f"QR login oturumu bulunamadı: {login_id!r}.", 404)
        if record.status == "pending" and time.monotonic() - record.created_at > QR_PENDING_TTL_S:
            if record.task is not None and not record.task.done():
                record.task.cancel()
            record.status = "expired"
            record.error = "QR süresi doldu."
            if self._qr_by_account.get(record.account) == record.login_id:
                self._qr_by_account.pop(record.account, None)
        return record.public()

    async def _cancel_active_qr_locked(self, account: str, *, forget: bool) -> None:
        """Hesaba ait TÜM pending QR kayıtlarını iptal eder (çağrı: hesap QR kilidi altında)."""
        tasks: list[asyncio.Task[Any]] = []
        targets = [
            rec
            for rec in self._qr.values()
            if rec.account == account and (rec.status == "pending" or self._qr_by_account.get(account) == rec.login_id)
        ]
        if not targets:
            active_id = self._qr_by_account.get(account)
            if active_id is not None:
                rec = self._qr.get(active_id)
                if rec is not None:
                    targets.append(rec)
        for record in targets:
            task = record.task
            if task is not None and not task.done():
                task.cancel()
                tasks.append(task)
            if record.status == "pending":
                record.status = "expired"
                record.error = "QR oturumu iptal edildi."
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._qr_by_account.pop(account, None)
        if forget:
            for lid in [lid for lid, rec in self._qr.items() if rec.account == account]:
                self._qr.pop(lid, None)

    async def _cancel_active_qr(self, account: str, *, forget: bool) -> None:
        manager = self._manager
        token = manager.account_token(account)
        if token is None:
            await self._cancel_active_qr_locked(account, forget=forget)
            return
        async with self._account_lock(account):
            if manager.account_token(account) is token:
                await self._cancel_active_qr_locked(account, forget=forget)

    def _prune_qr(self) -> None:
        if len(self._qr) <= _QR_HISTORY_LIMIT:
            return
        done = [lid for lid, rec in self._qr.items() if rec.status != "pending"]
        for lid in done[: max(len(self._qr) - _QR_HISTORY_LIMIT, 0)]:
            self._qr.pop(lid, None)

    # ------------------------------------------------------------------ logout
    async def logout(self, account: str) -> dict[str, Any]:
        """Telegram oturumunu kapatır, istemciyi/session kilidini serbest bırakır."""
        manager = self._manager
        token = manager.account_token(account)
        if token is None or not manager.is_known(account):
            raise manager._unknown_account_error(account)
        async with self._account_lock(account):
            if manager.account_token(account) is not token:
                raise manager._unknown_account_error(account)
            await self._cancel_active_qr_locked(account, forget=True)
            self._pending.pop(account, None)
            self._send_cooldown_until.pop(account, None)
            self._verify_not_before.pop(account, None)

            async def _do_logout() -> Any:
                client = await manager.login_client(account)
                try:
                    result = await client.log_out()
                except BaseException as exc:  # noqa: BLE001
                    if _is_auth_key_unregistered(exc):
                        return True
                    raise
                if result is False:
                    raise ApiError(
                        "LOGIN_FAILED",
                        "Telegram oturumu kapatılamadı (log_out başarısız döndü).",
                        400,
                        retryable=False,
                        details={"operation": "log_out"},
                    )
                return result

            try:
                await self._rpc(_do_logout, operation="log_out", attempts=2)
            except BaseException:
                await manager.close_account(account)
                raise
            await manager.close_account(account)
            logger.info("Hesap çıkışı yapıldı [account=%s]", account)
            return {"account": account, "logged_out": True}

    # ------------------------------------------------------------------ canlı durum
    async def status(self, account: str) -> dict[str, Any]:
        """Canlı hesap durumu; bağlantı/yetki hatalarında 500 yerine `authorized:false`."""
        manager = self._manager
        configured = manager.is_known(account)
        payload: dict[str, Any] = {
            "account": account,
            "configured": bool(configured),
            "default": bool(configured and account == manager.default_account),
            "session_exists": False,
            "authorized": False,
        }
        if not configured:
            payload["reason"] = "ACCOUNT_UNKNOWN"
            return payload
        session_exists = manager.session_exists(account)
        payload["session_exists"] = bool(session_exists)
        if not session_exists:
            payload["reason"] = "SESSION_MISSING"
            return payload
        try:
            client = await manager.get_client(account)
            payload["connected"] = bool(client.is_connected())
            payload["authorized"] = True
            try:
                me = await manager.get_me(account)
                payload["user_id"] = int(getattr(me, "id", 0) or 0)
                payload["username"] = getattr(me, "username", None)
                payload["first_name"] = str(getattr(me, "first_name", None) or "")
            except ApiError as exc:
                payload["reason"] = exc.code
            except Exception:  # noqa: BLE001
                payload["reason"] = "PROFILE_UNAVAILABLE"
        except ApiError as exc:
            payload["authorized"] = False
            payload["reason"] = exc.code
            if exc.code == "FLOOD_WAIT" and isinstance(exc.details, dict):
                payload["retry_after_s"] = exc.details.get("seconds")
            if exc.code == "SESSION_LOCKED":
                payload["locked"] = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Durum kontrolü başarısız [account=%s]: %s", account, type(exc).__name__)
            payload["authorized"] = False
            payload["reason"] = "CONNECT_FAILED"
        return payload

    # ------------------------------------------------------------------ yaşam döngüsü
    async def cancel_account_locked(self, account: str) -> None:
        """Hesap yaşam döngüsü kilidi ALINMIŞKEN pending login/QR state'i temizler."""
        await self._cancel_active_qr_locked(account, forget=True)
        self._pending.pop(account, None)
        self._send_cooldown_until.pop(account, None)
        self._verify_not_before.pop(account, None)

    async def cancel_account(self, account: str) -> None:
        """Hesap kaldırılırken bekleyen login/QR durumunu temizler (tek ortak lock)."""
        manager = self._manager
        token = manager.account_token(account)
        if token is None:
            lock = self._account_locks.get(account)
            if lock is not None:
                async with lock:
                    await self.cancel_account_locked(account)
                    self.forget_account(account)
            else:
                await self.cancel_account_locked(account)
                self.forget_account(account)
            return
        async with self._account_lock(account):
            if manager.account_token(account) is not token:
                return
            await self.cancel_account_locked(account)

    def forget_account(self, account: str) -> None:
        """Hesap config'den kaldırıldıktan sonra bellek içi lock/state kalıntılarını siler."""
        self._pending.pop(account, None)
        self._send_cooldown_until.pop(account, None)
        self._verify_not_before.pop(account, None)
        self._qr_by_account.pop(account, None)
        self._account_locks.pop(account, None)
        for login_id in [lid for lid, rec in self._qr.items() if rec.account == account]:
            record = self._qr[login_id]
            if record.task is not None and not record.task.done():
                record.task.cancel()
            self._qr.pop(login_id, None)

    async def shutdown(self) -> None:
        """Kapanış: bekleyen tüm QR task'larını iptal eder ve state'i temizler."""
        tasks: list[asyncio.Task[Any]] = []
        for record in self._qr.values():
            task = record.task
            if task is not None and not task.done():
                task.cancel()
                tasks.append(task)
            if record.status == "pending":
                record.status = "expired"
                record.error = "Sunucu kapanıyor; QR oturumu iptal edildi."
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._qr.clear()
        self._qr_by_account.clear()
        self._pending.clear()
        self._send_cooldown_until.clear()
        self._verify_not_before.clear()
        self._account_locks.clear()
