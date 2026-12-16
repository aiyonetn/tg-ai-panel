"""Telegram'sız birim testleri: hesap yaşam döngüsü, login/2FA/QR, kilitler, durum."""
from __future__ import annotations

import asyncio
import json
import os
import stat
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tgapi.config.settings import Config
from tgapi.domain.errors import ApiError
from tgapi.security.locks import FileLock, LockBusyError, LockError
from tgapi.telegram import account_auth
from tgapi.telegram import manager as manager_mod
from tgapi.telegram.account_auth import QrLogin
from tgapi.telegram.manager import TelegramManager

pytestmark = [pytest.mark.unit]


# --------------------------------------------------------------------------- fake'ler
class FakeUser:
    def __init__(self, user_id: int = 42) -> None:
        self.id = user_id
        self.username = "fake_user"
        self.first_name = "Fake"
        self.last_name = "User"
        self.phone = "+905550000000"
        self.premium = False


class SessionPasswordNeededError(Exception):
    """Telethon hatasının ada dayalı fake karşılığı."""


class PasswordHashInvalidError(Exception):
    pass


class PhoneCodeInvalidError(Exception):
    pass


class FloodWaitError(Exception):
    def __init__(self, seconds: int = 5) -> None:
        self.seconds = seconds
        super().__init__(f"flood {seconds}")


class RPCError(Exception):
    pass


class FakeAuthClient:
    """Login akışları için fake Telethon istemcisi."""

    def __init__(
        self,
        *,
        need_2fa: bool = False,
        password: str = "secret",
        bad_code: bool = False,
        qr: "FakeQr | None" = None,
        qr_error: BaseException | None = None,
        log_out_result: Any = True,
        send_error: BaseException | None = None,
        send_delay: float = 0.0,
        sign_in_delay: float = 0.0,
        qr_delay: float = 0.0,
    ) -> None:
        self.need_2fa = need_2fa
        self.password = password
        self.bad_code = bad_code
        self.qr = qr
        self.qr_error = qr_error
        self.log_out_result = log_out_result
        self.send_error = send_error
        self.send_delay = send_delay
        self.sign_in_delay = sign_in_delay
        self.qr_delay = qr_delay
        self.events: list[str] = []
        self.calls: list[dict] = []
        self.send_calls = 0
        self.sign_in_calls = 0
        self.logged_out = False
        self.phone: str | None = None
        self.me = FakeUser()

    async def send_code_request(self, phone: str) -> Any:
        self.send_calls += 1
        if self.send_delay:
            await asyncio.sleep(self.send_delay)
        if self.send_error is not None:
            raise self.send_error
        self.phone = phone
        return SimpleNamespace(phone_code_hash="hash_abc123")

    async def sign_in(self, **kwargs: Any) -> FakeUser:
        self.sign_in_calls += 1
        self.calls.append(kwargs)
        if self.sign_in_delay:
            await asyncio.sleep(self.sign_in_delay)
        self.events.append("sign_in")
        if kwargs.get("password") is not None:
            if kwargs["password"] != self.password:
                raise PasswordHashInvalidError("bad password")
            return self.me
        if self.bad_code or kwargs.get("code") != "12345":
            raise PhoneCodeInvalidError("bad code")
        if self.need_2fa:
            raise SessionPasswordNeededError("2fa")
        return self.me

    async def get_me(self) -> FakeUser:
        return self.me

    def qr_login(self) -> Any:
        async def _coro() -> "FakeQr":
            if self.qr_delay:
                await asyncio.sleep(self.qr_delay)
            if self.qr_error is not None:
                raise self.qr_error
            if self.qr is not None:
                return self.qr
            return FakeQr(mode="event")

        return _coro()

    async def log_out(self) -> Any:
        self.events.append("log_out")
        self.logged_out = True
        return self.log_out_result


class FakeQr:
    def __init__(
        self,
        *,
        mode: str = "event",
        url: str = "tg://login?token=abc",
        expires: datetime | None = None,
        slow_cancel: bool = False,
    ) -> None:
        self.mode = mode
        self.url = url
        self.expires = expires if expires is not None else datetime.now(timezone.utc) + timedelta(seconds=60)
        self.slow_cancel = slow_cancel
        self.event = asyncio.Event()
        self.user = FakeUser(user_id=77)

    async def wait(self, timeout: float | None = None) -> FakeUser:
        if self.mode == "event":
            try:
                await self.event.wait()
            except asyncio.CancelledError:
                if self.slow_cancel:
                    await asyncio.sleep(0.05)
                raise
            return self.user
        if self.mode == "timeout":
            raise asyncio.TimeoutError()
        if self.mode == "twofa":
            raise SessionPasswordNeededError("2fa")
        if self.mode == "error":
            raise RuntimeError("secret-token-should-not-leak")
        return self.user


class FakeTelegramClient:
    """Session kilidi testleri için minimal TelegramClient taklidi."""

    def __init__(self, session: str, api_id: int, api_hash: str, **kwargs: Any) -> None:
        self.session = session
        self.api_id = api_id
        self.api_hash = api_hash
        self.kwargs = kwargs
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def is_user_authorized(self) -> bool:
        return True

    async def get_me(self) -> FakeUser:
        return FakeUser()


class FileSessionFakeClient(FakeTelegramClient):
    """Connect sırasında `.session` dosyasını 0644 oluşturan fake (Telethon taklidi)."""

    fail_connect = False

    async def connect(self) -> None:
        actual = Path(str(self.session) + ".session") if not str(self.session).endswith(".session") else Path(self.session)
        actual.write_bytes(b"fake-session")
        os.chmod(actual, 0o644)
        if self.fail_connect:
            raise ConnectionError("connect failed")
        await super().connect()


class SlowDisconnectClient(FakeTelegramClient):
    """Remove cleanup sırasında disconnect'i geciktiren fake."""

    async def disconnect(self) -> None:
        await asyncio.sleep(0.05)
        await super().disconnect()


# --------------------------------------------------------------------------- yardımcılar
def write_accounts(path: Path, *, default: str = "main", accounts: dict | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "default_account": default,
        "accounts": accounts
        or {
            "main": {"label": "Main", "session": str(path.parent.parent / "sessions" / "main")},
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def make_config(tmp_path: Path, *, allowed_roots: list[Path] | None = None) -> Config:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    accounts_file = tmp_path / "config" / "accounts.json"
    write_accounts(accounts_file)
    return Config(
        api_key="test-key",
        data_dir=data_dir,
        accounts_file=accounts_file,
        allowed_roots=allowed_roots if allowed_roots is not None else [tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )


def make_manager(tmp_path: Path, **kwargs: Any) -> TelegramManager:
    return TelegramManager(make_config(tmp_path, **kwargs))


def patch_login_client(monkeypatch: pytest.MonkeyPatch, manager: TelegramManager, client: Any) -> None:
    async def _fake(account: str) -> Any:
        return client

    monkeypatch.setattr(manager, "login_client", _fake)


# ===========================================================================
# FileLock
# ===========================================================================
def test_file_lock_acquire_release_and_conflict(tmp_path):
    lock_path = tmp_path / "locks" / "x.lock"
    first = FileLock(lock_path, description="test")
    second = FileLock(lock_path, description="test")
    first.acquire()
    try:
        assert first.locked is True
        assert lock_path.exists()
        assert stat.S_IMODE(lock_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(lock_path.parent.stat().st_mode) == 0o700
        with pytest.raises(LockBusyError):
            second.acquire()
        with pytest.raises(LockBusyError):
            second.acquire(timeout=0.05)
    finally:
        first.release()
    first.release()
    first.release()
    assert first.locked is False
    second.acquire()
    second.release()


def test_file_lock_context_manager(tmp_path):
    lock_path = tmp_path / "ctx.lock"
    with FileLock(lock_path) as lock:
        assert lock.locked is True
        with pytest.raises(LockBusyError):
            FileLock(lock_path).acquire()
    lock.acquire()
    lock.release()


def test_file_lock_rejects_symlink_and_non_regular(tmp_path):
    target = tmp_path / "target.lock"
    target.write_text("x", encoding="utf-8")
    link = tmp_path / "link.lock"
    link.symlink_to(target)
    with pytest.raises(LockError):
        FileLock(link).acquire()
    assert target.read_text(encoding="utf-8") == "x"

    dangling = tmp_path / "dangling.lock"
    dangling.symlink_to(tmp_path / "missing.lock")
    with pytest.raises(LockError):
        FileLock(dangling).acquire()

    directory = tmp_path / "dir.lock"
    directory.mkdir()
    with pytest.raises(LockError):
        FileLock(directory).acquire()


# ===========================================================================
# Config CRUD (add / remove)
# ===========================================================================
def test_add_account_atomic_preserves_existing_and_hides_api_hash(tmp_path):
    manager = make_manager(tmp_path)
    info = manager.add_account(
        "work",
        label="Work",
        api_id="777",
        api_hash="super-secret-hash",
    )
    assert info == {
        "id": "work",
        "label": "Work",
        "default": False,
        "session": str(tmp_path / "data" / "sessions" / "work"),
    }
    assert "api_hash" not in info and "super-secret-hash" not in json.dumps(info)
    payload = json.loads(manager.config.accounts_file.read_text(encoding="utf-8"))
    assert payload["default_account"] == "main"
    assert set(payload["accounts"]) == {"main", "work"}
    assert payload["accounts"]["main"]["label"] == "Main"
    assert payload["accounts"]["work"]["api_id"] == 777
    assert payload["accounts"]["work"]["api_hash"] == "super-secret-hash"
    assert stat.S_IMODE(manager.config.accounts_file.stat().st_mode) == 0o600
    assert "work" in manager.account_ids() and manager.is_known("work")
    session_root = tmp_path / "data" / "sessions"
    assert session_root.is_dir()
    assert stat.S_IMODE(session_root.stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "data" / "locks").stat().st_mode) == 0o700


def test_add_account_conflict_and_validation(tmp_path):
    manager = make_manager(tmp_path)
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("main")
    assert excinfo.value.code == "ACCOUNT_EXISTS"
    assert excinfo.value.status_code == 409
    # Çakışma/doğrulama hatalarında session kökü oluşturulmamalı.
    assert not (tmp_path / "data" / "sessions").exists()
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("../bad")
    assert excinfo.value.code == "VALIDATION_ERROR"
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("badid", api_id="not-a-number")
    assert excinfo.value.code == "VALIDATION_ERROR"


def test_add_account_rejects_arbitrary_and_symlink_and_existing_session_paths(tmp_path):
    manager = make_manager(tmp_path)
    outside = tmp_path / "outside"
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("evil", session=str(outside / "session"))
    assert excinfo.value.code == "PATH_NOT_ALLOWED"
    assert excinfo.value.status_code == 403
    assert not outside.exists()
    assert not (tmp_path / "data" / "sessions").exists()

    with pytest.raises(ApiError) as excinfo:
        manager.add_account("relative", session="sessions/rel")
    assert excinfo.value.code == "VALIDATION_ERROR"

    root = tmp_path / "data" / "sessions"
    root.mkdir(parents=True, exist_ok=True)
    link = root / "link"
    link.symlink_to(tmp_path / "outside")
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("linked", session=str(link))
    assert excinfo.value.code == "PATH_NOT_ALLOWED"

    existing = root / "existing"
    existing.write_text("not a session", encoding="utf-8")
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("exists", session=str(existing))
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert existing.read_text(encoding="utf-8") == "not a session"

    existing_dot = root / "withdot.session"
    existing_dot.write_text("not a session", encoding="utf-8")
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("withdot", session=str(root / "withdot"))
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert existing_dot.exists()


def test_add_account_rejects_duplicate_and_protected_session_paths(tmp_path):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("work2", session=str(tmp_path / "data" / "sessions" / "work"))
    assert excinfo.value.code == "VALIDATION_ERROR"
    with pytest.raises(ApiError) as excinfo:
        manager.add_account("work3", session=str(tmp_path / "data" / "sessions" / "work.session"))
    assert excinfo.value.code == "VALIDATION_ERROR"

    config = manager.config
    accounts_file = tmp_path / "data" / "sessions" / "accounts.json"
    # Korunmuş dosya yolu (accounts_file) session olarak reddedilir.
    original_accounts_file = config.accounts_file
    try:
        config.accounts_file = accounts_file
        with pytest.raises(ApiError) as excinfo:
            manager.add_account("protected", session=str(accounts_file))
        assert excinfo.value.code == "PATH_NOT_ALLOWED"
    finally:
        config.accounts_file = original_accounts_file


def test_remove_account_and_default_protection(tmp_path):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.remove_account("main"))
    assert excinfo.value.code == "ACCOUNT_DEFAULT"
    assert manager.is_known("main")

    result = asyncio.run(manager.remove_account("work"))
    assert result == {"account": "work", "removed": True, "session_deleted": False}
    assert not manager.is_known("work")
    payload = json.loads(manager.config.accounts_file.read_text(encoding="utf-8"))
    assert "work" not in payload["accounts"] and "main" in payload["accounts"]

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.remove_account("yok"))
    assert excinfo.value.code == "ACCOUNT_UNKNOWN"


def test_remove_account_delete_session_only_actual_dot_session(tmp_path):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    base = manager.session_path("work")
    assert base is not None
    # Base yol dosya olarak mevcutsa bile dokunulmamalı; yalnız `.session` silinir.
    base.write_bytes(b"base-should-stay")
    actual = Path(str(base) + ".session")
    actual.write_bytes(b"sqlite")
    result = asyncio.run(manager.remove_account("work", delete_session=True))
    assert result["session_deleted"] is True
    assert not actual.exists()
    assert base.exists() and base.read_bytes() == b"base-should-stay"


def test_remove_account_with_only_base_file_does_not_delete_it(tmp_path):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    base = manager.session_path("work")
    assert base is not None
    base.write_bytes(b"base-should-stay")
    assert manager.session_exists("work") is False
    result = asyncio.run(manager.remove_account("work", delete_session=True))
    assert result["session_deleted"] is False
    assert base.exists() and base.read_bytes() == b"base-should-stay"


def test_remove_account_delete_session_inside_allowed_root(tmp_path):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    session_file = Path(str(manager.session_path("work")) + ".session")
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_bytes(b"sqlite")
    result = asyncio.run(manager.remove_account("work", delete_session=True))
    assert result["session_deleted"] is True
    assert not session_file.exists()


def test_remove_account_delete_legacy_outside_root_rejected(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    accounts_file = tmp_path / "config" / "accounts.json"
    outside_session = tmp_path / "outside" / "work"
    write_accounts(
        accounts_file,
        accounts={
            "main": {"label": "Main", "session": str(allowed / "main")},
            "work": {"label": "Work", "session": str(outside_session)},
        },
    )
    session_file = Path(str(outside_session) + ".session")
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_bytes(b"sqlite")
    config = Config(
        api_key="test-key",
        data_dir=tmp_path / "data",
        accounts_file=accounts_file,
        allowed_roots=[allowed.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.remove_account("work", delete_session=True))
    assert excinfo.value.code == "PATH_NOT_ALLOWED"
    assert manager.is_known("work") and session_file.exists()


def test_remove_account_rejects_symlink_session_target(tmp_path):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    session_file = Path(str(manager.session_path("work")) + ".session")
    target = tmp_path / "victim.txt"
    target.write_text("victim", encoding="utf-8")
    session_file.symlink_to(target)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.remove_account("work", delete_session=True))
    assert excinfo.value.code == "PATH_NOT_ALLOWED"
    assert target.read_text(encoding="utf-8") == "victim"
    assert manager.is_known("work")


def test_remove_account_rejects_shared_session_path(tmp_path):
    accounts_file = tmp_path / "config" / "accounts.json"
    root = tmp_path / "data" / "sessions"
    root.mkdir(parents=True)
    shared = root / "shared"
    actual = Path(str(shared) + ".session")
    actual.write_bytes(b"sqlite")
    write_accounts(
        accounts_file,
        accounts={
            "main": {"label": "Main", "session": str(root / "main")},
            "work": {"label": "Work", "session": str(shared)},
            "other": {"label": "Other", "session": str(shared)},
        },
    )
    config = Config(
        api_key="test-key",
        data_dir=tmp_path / "data",
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.remove_account("work", delete_session=True))
    assert excinfo.value.code == "PATH_NOT_ALLOWED"
    assert actual.exists() and manager.is_known("work")


def test_remove_account_delete_protected_path_rejected(tmp_path):
    data_dir = tmp_path / "data"
    root = data_dir / "sessions"
    root.mkdir(parents=True)
    accounts_file = root / "accounts.json"
    accounts_file.write_text(
        json.dumps(
            {
                "default_account": "main",
                "accounts": {
                    "main": {"label": "Main", "session": str(root / "main")},
                    "work": {"label": "Work", "session": str(accounts_file)},
                },
            }
        ),
        encoding="utf-8",
    )
    config = Config(
        api_key="test-key",
        data_dir=data_dir,
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    original = accounts_file.read_text(encoding="utf-8")
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.remove_account("work", delete_session=True))
    assert excinfo.value.code == "PATH_NOT_ALLOWED"
    assert accounts_file.exists() and accounts_file.read_text(encoding="utf-8") == original
    assert manager.is_known("work")


# ===========================================================================
# Session durumu / kilidi / izinler
# ===========================================================================
def test_session_exists_only_checks_actual_dot_session(tmp_path):
    manager = make_manager(tmp_path)
    base = manager.session_path("main")
    assert base is not None
    base.parent.mkdir(parents=True, exist_ok=True)
    base.write_bytes(b"plain-base")
    assert manager.session_exists("main") is False
    actual = Path(str(base) + ".session")
    actual.write_bytes(b"sqlite")
    assert manager.session_exists("main") is True


def test_get_client_rejects_symlink_session_file(tmp_path, monkeypatch):
    monkeypatch.setattr(manager_mod, "TelegramClient", FakeTelegramClient)
    accounts_file = tmp_path / "config" / "accounts.json"
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    root = data_dir / "sessions"
    root.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "victim.txt"
    target.write_text("victim", encoding="utf-8")
    (root / "main.session").symlink_to(target)
    write_accounts(
        accounts_file,
        accounts={"main": {"label": "Main", "session": str(root / "main")}},
    )
    config = Config(
        api_key="test-key",
        data_dir=data_dir,
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.get_client("main"))
    assert excinfo.value.code == "PATH_NOT_ALLOWED"
    assert target.read_text(encoding="utf-8") == "victim"
    state = manager._states["main"]  # type: ignore[attr-defined]
    assert state.session_lock is None


def test_manager_session_lock_conflict_and_release_on_close(tmp_path, monkeypatch):
    monkeypatch.setattr(manager_mod, "TelegramClient", FakeTelegramClient)
    config = make_config(tmp_path)
    first = TelegramManager(config)
    second = TelegramManager(config)

    async def scenario() -> None:
        client = await first.get_client("main")
        assert client.is_connected() is True
        with pytest.raises(ApiError) as excinfo:
            await second.get_client("main")
        assert excinfo.value.code == "SESSION_LOCKED"
        assert excinfo.value.status_code == 409
        await first.close_all()
        client2 = await second.get_client("main")
        assert client2.is_connected() is True
        await second.close_all()
        client3 = await first.get_client("main")
        assert client3.is_connected() is True
        await first.close_all()

    asyncio.run(scenario())


def test_managed_session_dirs_0700_and_file_0600(tmp_path, monkeypatch):
    monkeypatch.setattr(manager_mod, "TelegramClient", FileSessionFakeClient)
    accounts_file = tmp_path / "config" / "accounts.json"
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    root = data_dir / "sessions"
    write_accounts(
        accounts_file,
        accounts={"main": {"label": "Main", "session": str(root / "main")}},
    )
    config = Config(
        api_key="test-key",
        data_dir=data_dir,
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)

    async def scenario() -> None:
        await manager.get_client("main")
        assert stat.S_IMODE(root.stat().st_mode) == 0o700
        session_file = root / "main.session"
        assert session_file.exists()
        assert stat.S_IMODE(session_file.stat().st_mode) == 0o600
        await manager.close_all()

    asyncio.run(scenario())


def test_failed_connect_cleans_new_session_file_and_lock(tmp_path, monkeypatch):
    class FailingClient(FileSessionFakeClient):
        fail_connect = True

    monkeypatch.setattr(manager_mod, "TelegramClient", FailingClient)
    accounts_file = tmp_path / "config" / "accounts.json"
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    root = data_dir / "sessions"
    write_accounts(
        accounts_file,
        accounts={"main": {"label": "Main", "session": str(root / "main")}},
    )
    config = Config(
        api_key="test-key",
        data_dir=data_dir,
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    session_file = root / "main.session"

    async def scenario() -> None:
        with pytest.raises(ApiError) as excinfo:
            await manager.get_client("main")
        assert excinfo.value.code == "UPLOAD_FAILED"
        assert not session_file.exists()
        state = manager._states["main"]  # type: ignore[attr-defined]
        assert state.session_lock is None
        # Kilit serbest kaldı: başka bir FileLock aynı yolu alabilir.
        probe = FileLock(manager._session_lock_path(str(root / "main")))
        probe.acquire()
        probe.release()
        await manager.close_all()

    asyncio.run(scenario())


# ===========================================================================
# Login / 2FA / güvenlik sınırları
# ===========================================================================
def test_send_code_returns_only_account_and_requires_phone(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient()
    patch_login_client(monkeypatch, manager, client)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.send_code("main", None))
    assert excinfo.value.code == "VALIDATION_ERROR"

    data = asyncio.run(manager.auth.send_code("main", "+905551112233"))
    assert data == {"account": "main"}
    assert "phone_code_hash" not in data and "hash_abc123" not in json.dumps(data)
    assert "+905551112233" not in json.dumps(data)
    assert client.phone == "+905551112233"
    assert manager.auth._pending["main"].phone_code_hash == "hash_abc123"

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.send_code("unknown", "+905551112233"))
    assert excinfo.value.code == "ACCOUNT_UNKNOWN"


def test_send_code_cooldown_and_pending_phone_reuse(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient()
    patch_login_client(monkeypatch, manager, client)
    asyncio.run(manager.auth.send_code("main", "+905551112233"))
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.send_code("main", "+905551112233"))
    assert excinfo.value.code == "RATE_LIMITED"
    assert excinfo.value.status_code == 429
    assert excinfo.value.details and excinfo.value.details["retry_after_s"] >= 1

    # Cooldown geçtikten sonra phone verilmeden onceki pending telefon kullanılabilir.
    manager.auth._send_cooldown_until["main"] = 0.0
    data = asyncio.run(manager.auth.send_code("main", None))
    assert data == {"account": "main"}


def test_send_code_failed_attempt_also_sets_cooldown(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(send_error=RPCError("boom"))
    patch_login_client(monkeypatch, manager, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.send_code("main", "+905551112233"))
    assert excinfo.value.code == "LOGIN_FAILED"
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.send_code("main", "+905551112233"))
    assert excinfo.value.code == "RATE_LIMITED"
    assert excinfo.value.status_code == 429
    assert client.send_calls == 1


def test_concurrent_send_code_is_serialized(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(send_delay=0.05)
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        results = await asyncio.gather(
            manager.auth.send_code("main", "+905551112233"),
            manager.auth.send_code("main", "+905551112233"),
            return_exceptions=True,
        )
        successes = [item for item in results if isinstance(item, dict)]
        errors = [item for item in results if isinstance(item, ApiError)]
        assert len(successes) == 1
        assert len(errors) == 1
        assert errors[0].code == "RATE_LIMITED"
        assert client.send_calls == 1

    asyncio.run(scenario())


def test_concurrent_verify_is_serialized_and_rate_limited(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(bad_code=True, sign_in_delay=0.05)
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        await manager.auth.send_code("main", "+905551112233")
        results = await asyncio.gather(
            manager.auth.verify_code("main", "00000"),
            manager.auth.verify_code("main", "00000"),
            return_exceptions=True,
        )
        errors = [item for item in results if isinstance(item, ApiError)]
        assert len(errors) == 2
        codes = sorted(err.code for err in errors)
        assert codes == ["LOGIN_FAILED", "RATE_LIMITED"]
        assert client.sign_in_calls == 1
        assert manager.auth._pending["main"].attempts == 1

    asyncio.run(scenario())


def test_unknown_account_does_not_create_qr_or_login_locks(tmp_path):
    manager = make_manager(tmp_path)
    with pytest.raises(ApiError):
        asyncio.run(manager.auth.start_qr("ghost"))
    with pytest.raises(ApiError):
        asyncio.run(manager.auth.logout("ghost"))
    with pytest.raises(ApiError):
        asyncio.run(manager.auth.send_code("ghost", "+905551112233"))
    with pytest.raises(ApiError):
        asyncio.run(manager.auth.verify_code("ghost", "123"))
    assert "ghost" not in manager.auth._account_locks


def test_remove_account_cleans_up_locks_and_auth_state(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    client = FakeAuthClient(qr=FakeQr(mode="event"))
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        await manager.auth.send_code("work", "+905551112233")
        started = await manager.auth.start_qr("work")
        assert "work" in manager.auth._account_locks
        await asyncio.sleep(0)
        result = await manager.remove_account("work")
        assert result["removed"] is True
        assert "work" not in manager.auth._account_locks
        assert "work" not in manager.auth._pending
        assert "work" not in manager.auth._send_cooldown_until
        assert started["login_id"] not in manager.auth._qr
        await manager.close_all()

    asyncio.run(scenario())


def test_verify_pending_ttl_expired(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient()
    patch_login_client(monkeypatch, manager, client)
    asyncio.run(manager.auth.send_code("main", "+905551112233"))
    manager.auth._pending["main"].created_at -= account_auth.PENDING_CODE_TTL_S + 1
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.verify_code("main", "12345"))
    assert excinfo.value.code == "LOGIN_FAILED"
    assert excinfo.value.details and excinfo.value.details.get("reason") == "code_expired"
    assert "main" not in manager.auth._pending


def test_verify_wrong_code_backoff_and_max_attempts(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(bad_code=True)
    patch_login_client(monkeypatch, manager, client)
    asyncio.run(manager.auth.send_code("main", "+905551112233"))

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.verify_code("main", "00000"))
    assert excinfo.value.code == "LOGIN_FAILED"
    assert excinfo.value.status_code == 400
    assert "PhoneCodeInvalidError" in excinfo.value.message
    assert manager.auth._pending["main"].attempts == 1

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.verify_code("main", "00000"))
    assert excinfo.value.code == "RATE_LIMITED"
    assert excinfo.value.status_code == 429

    for _ in range(account_auth.MAX_VERIFY_ATTEMPTS - 1):
        manager.auth._verify_not_before["main"] = 0.0
        with pytest.raises(ApiError) as excinfo:
            asyncio.run(manager.auth.verify_code("main", "00000"))
        assert excinfo.value.code == "LOGIN_FAILED"
    assert "main" not in manager.auth._pending
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.verify_code("main", "00000"))
    assert excinfo.value.code == "LOGIN_FAILED"
    assert "Bekleyen kod isteği yok" in excinfo.value.message


def test_flood_wait_direct_429_no_sleep(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(send_error=FloodWaitError(seconds=7))
    patch_login_client(monkeypatch, manager, client)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.send_code("main", "+905551112233"))
    assert excinfo.value.code == "FLOOD_WAIT"
    assert excinfo.value.status_code == 429
    assert excinfo.value.details and excinfo.value.details["seconds"] == 7


def test_verify_code_success_and_user_summary_no_secrets(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient()
    patch_login_client(monkeypatch, manager, client)
    asyncio.run(manager.auth.send_code("main", "+905551112233"))
    result = asyncio.run(manager.auth.verify_code("main", "12345"))
    assert result["account"] == "main"
    assert result["authorized"] is True
    assert result["user"]["id"] == 42
    assert result["user"]["username"] == "fake_user"
    assert result["user"]["first_name"] == "Fake"
    rendered = json.dumps(result)
    assert "+905551112233" not in rendered
    assert "hash_abc123" not in rendered
    assert manager._states["main"].me is client.me  # type: ignore[attr-defined]
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.verify_code("main", "12345"))
    assert excinfo.value.code == "LOGIN_FAILED"


def test_verify_code_2fa_flow_and_wrong_password(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(need_2fa=True, password="secret")
    patch_login_client(monkeypatch, manager, client)
    asyncio.run(manager.auth.send_code("main", "+905551112233"))

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.verify_code("main", "12345"))
    assert excinfo.value.code == "PASSWORD_REQUIRED"
    assert excinfo.value.status_code == 400

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.verify_code("main", "12345", "wrong"))
    assert excinfo.value.code == "LOGIN_FAILED"
    assert excinfo.value.status_code == 400
    manager.auth._verify_not_before["main"] = 0.0
    result = asyncio.run(manager.auth.verify_code("main", "12345", "secret"))
    assert result["authorized"] is True
    assert result["user"]["id"] == 42
    assert "secret" not in json.dumps(result)


def test_verify_wrong_code_is_4xx(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(bad_code=True)
    patch_login_client(monkeypatch, manager, client)
    asyncio.run(manager.auth.send_code("main", "+905551112233"))
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.verify_code("main", "00000"))
    assert excinfo.value.code == "LOGIN_FAILED"
    assert excinfo.value.status_code == 400
    assert "PhoneCodeInvalidError" in excinfo.value.message


# ===========================================================================
# QR login
# ===========================================================================
def test_qr_login_state_transitions_and_shutdown(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)

    async def scenario() -> None:
        qr_ok = FakeQr(mode="event")
        patch_login_client(monkeypatch, manager, FakeAuthClient(qr=qr_ok))
        started = await manager.auth.start_qr("main")
        login_id = started["login_id"]
        assert started["url"] == "tg://login?token=abc"
        assert login_id.startswith("qr_")
        assert manager.auth.qr_status("main", login_id)["status"] == "pending"
        await asyncio.sleep(0)
        assert manager.auth.qr_status("main", login_id)["status"] == "pending"
        qr_ok.event.set()
        await manager.auth._qr[login_id].task  # type: ignore[union-attr]
        status = manager.auth.qr_status("main", login_id)
        assert status["status"] == "authorized"
        assert status["user"]["id"] == 77
        assert "url" not in status
        with pytest.raises(ApiError) as excinfo:
            manager.auth.qr_status("main", "qr_missing")
        assert excinfo.value.code == "NOT_FOUND"
        with pytest.raises(ApiError) as excinfo:
            manager.auth.qr_status("other", login_id)
        assert excinfo.value.code == "NOT_FOUND"

        qr_timeout = FakeQr(mode="timeout")
        patch_login_client(monkeypatch, manager, FakeAuthClient(qr=qr_timeout))
        started = await manager.auth.start_qr("main")
        await manager.auth._qr[started["login_id"]].task  # type: ignore[union-attr]
        status = manager.auth.qr_status("main", started["login_id"])
        assert status["status"] == "expired"

        qr_error = FakeQr(mode="error")
        patch_login_client(monkeypatch, manager, FakeAuthClient(qr=qr_error))
        started = await manager.auth.start_qr("main")
        await manager.auth._qr[started["login_id"]].task  # type: ignore[union-attr]
        status = manager.auth.qr_status("main", started["login_id"])
        assert status["status"] == "error"
        assert "secret-token-should-not-leak" not in json.dumps(status)

        qr_2fa = FakeQr(mode="twofa")
        patch_login_client(monkeypatch, manager, FakeAuthClient(qr=qr_2fa))
        started = await manager.auth.start_qr("main")
        await manager.auth._qr[started["login_id"]].task  # type: ignore[union-attr]
        status = manager.auth.qr_status("main", started["login_id"])
        assert status["status"] == "error"
        assert "2FA" in status["error"]

        qr_pending = FakeQr(mode="event")
        patch_login_client(monkeypatch, manager, FakeAuthClient(qr=qr_pending))
        started = await manager.auth.start_qr("main")
        record = manager.auth._qr[started["login_id"]]
        await asyncio.sleep(0)
        task = record.task
        assert task is not None and not task.done()
        await manager.auth.shutdown()
        assert task.done()
        assert record.status == "expired"
        with pytest.raises(ApiError):
            manager.auth.qr_status("main", started["login_id"])

    asyncio.run(scenario())


def test_concurrent_qr_start_serially_keeps_single_pending(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient()
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        first, second = await asyncio.gather(
            manager.auth.start_qr("main"),
            manager.auth.start_qr("main"),
        )
        assert first["login_id"] != second["login_id"]
        pending = [rec for rec in manager.auth._qr.values() if rec.account == "main" and rec.status == "pending"]
        assert len(pending) == 1
        assert pending[0].login_id == manager.auth._qr_by_account["main"]
        expired = [rec for rec in manager.auth._qr.values() if rec.status == "expired"]
        assert len(expired) == 1
        await manager.auth.shutdown()

    asyncio.run(scenario())


def test_qr_pending_ttl_and_global_limit(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    patch_login_client(monkeypatch, manager, FakeAuthClient())

    async def scenario() -> None:
        started = await manager.auth.start_qr("main")
        record = manager.auth._qr[started["login_id"]]
        record.created_at -= account_auth.QR_PENDING_TTL_S + 1
        status = manager.auth.qr_status("main", started["login_id"])
        assert status["status"] == "expired"
        if record.task is not None:
            await asyncio.gather(record.task, return_exceptions=True)

        # Global pending limit: en eski kayıtlar expired yapılır.
        for index in range(account_auth.MAX_PENDING_QR_GLOBAL):
            old = QrLogin(
                login_id=f"qr_old{index}",
                account=f"other{index}",
                url="tg://login?old",
                created_at=time.monotonic() + index,
            )
            manager.auth._qr[old.login_id] = old
        await manager.auth.start_qr("main")
        assert manager.auth._qr["qr_old0"].status == "expired"
        await manager.auth.shutdown()

    asyncio.run(scenario())


def test_qr_login_errors_mapped_to_api_error(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)

    async def scenario() -> None:
        patch_login_client(monkeypatch, manager, FakeAuthClient(qr_error=FloodWaitError(seconds=4)))
        with pytest.raises(ApiError) as excinfo:
            await manager.auth.start_qr("main")
        assert excinfo.value.code == "FLOOD_WAIT"
        assert excinfo.value.status_code == 429

        patch_login_client(monkeypatch, manager, FakeAuthClient(qr_error=RPCError("boom")))
        with pytest.raises(ApiError) as excinfo:
            await manager.auth.start_qr("main")
        assert excinfo.value.code == "LOGIN_FAILED"
        assert excinfo.value.status_code == 400

        patch_login_client(monkeypatch, manager, FakeAuthClient(qr_error=ConnectionError("down")))
        with pytest.raises(ApiError) as excinfo:
            await manager.auth.start_qr("main")
        assert excinfo.value.code == "LOGIN_FAILED"
        assert excinfo.value.status_code == 400
        await manager.auth.shutdown()

    asyncio.run(scenario())


# ===========================================================================
# Logout
# ===========================================================================
def test_logout_calls_log_out_and_releases_session_lock(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(log_out_result=True)
    patch_login_client(monkeypatch, manager, client)
    state = manager._states["main"]  # type: ignore[attr-defined]
    lock_path = manager._session_lock_path(str(manager.session_path("main")))
    lock = FileLock(lock_path)
    lock.acquire()
    state.session_lock = lock

    result = asyncio.run(manager.auth.logout("main"))
    assert result == {"account": "main", "logged_out": True}
    assert client.logged_out is True
    assert state.session_lock is None
    probe = FileLock(lock_path)
    probe.acquire()
    probe.release()


def test_logout_false_result_is_error_but_closes_client(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(log_out_result=False)
    patch_login_client(monkeypatch, manager, client)
    state = manager._states["main"]  # type: ignore[attr-defined]
    lock_path = manager._session_lock_path(str(manager.session_path("main")))
    lock = FileLock(lock_path)
    lock.acquire()
    state.session_lock = lock

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.logout("main"))
    assert excinfo.value.code == "LOGIN_FAILED"
    assert excinfo.value.status_code == 400
    assert client.logged_out is True
    assert state.session_lock is None
    probe = FileLock(lock_path)
    probe.acquire()
    probe.release()


def test_logout_unknown_account(tmp_path):
    manager = make_manager(tmp_path)
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(manager.auth.logout("yok"))
    assert excinfo.value.code == "ACCOUNT_UNKNOWN"


# ===========================================================================
# Eşzamanlılık: remove vs get_client
# ===========================================================================
def test_remove_account_waits_and_waiting_get_client_gets_account_unknown(tmp_path, monkeypatch):
    accounts_file = tmp_path / "config" / "accounts.json"
    root = tmp_path / "data" / "sessions"
    write_accounts(
        accounts_file,
        accounts={
            "main": {"label": "Main", "session": str(root / "main")},
            "work": {"label": "Work", "session": str(root / "work")},
        },
    )
    config = Config(
        api_key="test-key",
        data_dir=tmp_path / "data",
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    monkeypatch.setattr(manager_mod, "TelegramClient", FakeTelegramClient)

    async def scenario() -> None:
        state = manager._states["work"]  # type: ignore[attr-defined]
        await state.lock.acquire()
        remove_task = asyncio.create_task(manager.remove_account("work"))
        for _ in range(6):
            await asyncio.sleep(0)
        get_task = asyncio.create_task(manager.get_client("work"))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        state.lock.release()
        await remove_task
        with pytest.raises(ApiError) as excinfo:
            await get_task
        assert excinfo.value.code == "ACCOUNT_UNKNOWN"
        assert excinfo.value.status_code == 404
        assert not manager.is_known("work")
        await manager.close_all()

    asyncio.run(scenario())


# ===========================================================================
# Lifecycle lock / remove / QR global limit / session lock key
# ===========================================================================
def test_verify_and_logout_are_serialized_on_same_account_lock(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    client = FakeAuthClient(sign_in_delay=0.05)
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        await manager.auth.send_code("main", "+905551112233")
        verify_task = asyncio.create_task(manager.auth.verify_code("main", "12345"))
        await asyncio.sleep(0.01)
        logout_task = asyncio.create_task(manager.auth.logout("main"))
        verify_result, logout_result = await asyncio.gather(verify_task, logout_task)
        assert verify_result["authorized"] is True
        assert logout_result == {"account": "main", "logged_out": True}
        assert client.events == ["sign_in", "log_out"]
        assert "main" not in manager.auth._pending
        assert "main" not in manager.auth._send_cooldown_until
        assert "main" not in manager.auth._verify_not_before
        await manager.close_all()

    asyncio.run(scenario())


def test_send_code_and_verify_serialize_with_remove_account(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    client = FakeAuthClient(send_delay=0.03, sign_in_delay=0.03)
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        send_task = asyncio.create_task(manager.auth.send_code("work", "+905551112233"))
        await asyncio.sleep(0.01)
        remove_task = asyncio.create_task(manager.remove_account("work"))
        send_result, remove_result = await asyncio.gather(send_task, remove_task)
        assert send_result == {"account": "work"}
        assert remove_result["removed"] is True
        assert not manager.is_known("work")
        assert "work" not in manager.auth._pending
        assert "work" not in manager.auth._send_cooldown_until
        assert "work" not in manager.auth._account_locks

        # verify vs remove (yeni hesap ile)
        manager.add_account("work")
        await manager.auth.send_code("work", "+905551112233")
        verify_task = asyncio.create_task(manager.auth.verify_code("work", "12345"))
        await asyncio.sleep(0.01)
        remove_task = asyncio.create_task(manager.remove_account("work"))
        verify_result, remove_result = await asyncio.gather(verify_task, remove_task)
        assert verify_result["authorized"] is True
        assert remove_result["removed"] is True
        assert not manager.is_known("work")
        assert "work" not in manager.auth._pending
        assert "work" not in manager.auth._send_cooldown_until
        assert "work" not in manager.auth._account_locks
        await manager.close_all()

    asyncio.run(scenario())


def test_stale_waiter_after_remove_and_readd_does_not_touch_new_account(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    client = FakeAuthClient()
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        lock = manager.auth.account_lock("work")
        await lock.acquire()
        remove_task = asyncio.create_task(manager.remove_account("work"))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        stale_task = asyncio.create_task(manager.auth.send_code("work", "+905551112233"))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        lock.release()
        await remove_task
        manager.add_account("work")
        with pytest.raises(ApiError) as excinfo:
            await stale_task
        assert excinfo.value.code == "ACCOUNT_UNKNOWN"
        assert manager.is_known("work")
        assert "work" not in manager.auth._pending
        assert "work" not in manager.auth._send_cooldown_until
        await manager.close_all()

    asyncio.run(scenario())


def test_rejected_remove_has_no_side_effects(tmp_path, monkeypatch):
    accounts_file = tmp_path / "config" / "accounts.json"
    data_dir = tmp_path / "data"
    outside_session = tmp_path / "outside" / "work"
    write_accounts(
        accounts_file,
        accounts={
            "main": {"label": "Main", "session": str(data_dir / "sessions" / "main")},
            "work": {"label": "Work", "session": str(outside_session)},
        },
    )
    config = Config(
        api_key="test-key",
        data_dir=data_dir,
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    client = FakeAuthClient(qr=FakeQr(mode="event"))
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        await manager.auth.send_code("work", "+905551112233")
        started = await manager.auth.start_qr("work")
        state = manager._states["work"]  # type: ignore[attr-defined]
        lock_path = manager._session_lock_path(str(outside_session))
        state_lock = FileLock(lock_path)
        state_lock.acquire()
        state.session_lock = state_lock
        await asyncio.sleep(0)
        with pytest.raises(ApiError) as excinfo:
            await manager.remove_account("work", delete_session=True)
        assert excinfo.value.code == "PATH_NOT_ALLOWED"
        assert manager.is_known("work")
        assert "work" in manager.auth._pending
        assert "work" in manager.auth._send_cooldown_until
        assert manager.auth._qr_by_account.get("work") == started["login_id"]
        assert manager.auth._qr[started["login_id"]].status == "pending"
        assert state.session_lock is state_lock
        assert state_lock.locked is True
        await manager.auth.shutdown()
        state.session_lock.release()
        state.session_lock = None
        await manager.close_all()

    asyncio.run(scenario())


def test_remove_config_lock_failure_has_no_side_effects(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    client = FakeAuthClient(qr=FakeQr(mode="event"))
    patch_login_client(monkeypatch, manager, client)
    session_file = Path(str(manager.session_path("work")) + ".session")
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_bytes(b"sqlite")

    async def scenario() -> None:
        await manager.auth.send_code("work", "+905551112233")
        started = await manager.auth.start_qr("work")
        state = manager._states["work"]  # type: ignore[attr-defined]
        state_lock = FileLock(manager._session_lock_path(str(manager.session_path("work"))))
        state_lock.acquire()
        state.session_lock = state_lock
        await asyncio.sleep(0)

        def _assert_preserved() -> None:
            assert manager.is_known("work")
            assert "work" in manager.auth._pending
            assert "work" in manager.auth._send_cooldown_until
            assert manager.auth._qr_by_account.get("work") == started["login_id"]
            assert manager.auth._qr[started["login_id"]].status == "pending"
            assert state.session_lock is state_lock and state_lock.locked is True
            assert session_file.exists()
            payload = json.loads(manager.config.accounts_file.read_text(encoding="utf-8"))
            assert "work" in payload["accounts"]

        # Aşama 1: config kilidi alınamadı (503) — hiçbir yan etki olmamalı.
        original_with_config = manager._with_config_lock

        def _busy(fn: Any) -> Any:
            raise ApiError("INTERNAL", "hesap dosyası kilidi meşgul", 503, retryable=True)

        monkeypatch.setattr(manager, "_with_config_lock", _busy)
        with pytest.raises(ApiError) as excinfo:
            await manager.remove_account("work", delete_session=True)
        assert excinfo.value.status_code == 503
        _assert_preserved()
        monkeypatch.setattr(manager, "_with_config_lock", original_with_config)

        # Aşama 2: tek config commit bölgesinde yazma başarısız — yine yan etki olmamalı.
        def _fail_write(*args: Any, **kwargs: Any) -> Any:
            raise OSError("disk dolu")

        monkeypatch.setattr(manager, "_write_accounts_atomic", _fail_write)
        with pytest.raises(OSError):
            await manager.remove_account("work", delete_session=True)
        _assert_preserved()

        await manager.auth.shutdown()
        state.session_lock.release()
        state.session_lock = None
        await manager.close_all()

    asyncio.run(scenario())


def test_concurrent_qr_start_across_accounts_respects_global_limit(tmp_path, monkeypatch):
    account_count = account_auth.MAX_PENDING_QR_GLOBAL + 1
    accounts_file = tmp_path / "config" / "accounts.json"
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    accounts = {
        f"acct{index}": {"label": f"Acct {index}", "session": str(tmp_path / f"legacy{index}")}
        for index in range(account_count)
    }
    write_accounts(accounts_file, default="acct0", accounts=accounts)
    config = Config(
        api_key="test-key",
        data_dir=data_dir,
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    client = FakeAuthClient(qr_delay=0.02)
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        results = await asyncio.gather(
            *[manager.auth.start_qr(name) for name in manager.account_ids()]
        )
        assert len(results) == account_count
        pending = [rec for rec in manager.auth._qr.values() if rec.status == "pending"]
        expired = [rec for rec in manager.auth._qr.values() if rec.status == "expired"]
        assert len(pending) == account_auth.MAX_PENDING_QR_GLOBAL
        assert len(expired) >= 1
        await manager.auth.shutdown()

    asyncio.run(scenario())


def test_session_lock_key_uses_actual_dot_session_path(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    root = tmp_path / "data" / "sessions"
    assert manager._session_lock_path(str(root / "foo")) == manager._session_lock_path(
        str(root / "foo.session")
    )

    accounts_file = tmp_path / "config" / "accounts.json"
    write_accounts(
        accounts_file,
        accounts={
            "main": {"label": "Main", "session": str(root / "foo")},
            "other": {"label": "Other", "session": str(root / "foo.session")},
        },
    )
    config = Config(
        api_key="test-key",
        data_dir=tmp_path / "data",
        accounts_file=accounts_file,
        allowed_roots=[tmp_path.resolve()],
        tg_api_id="12345",
        tg_api_hash="hash-secret",
        project_root=tmp_path,
    )
    manager = TelegramManager(config)
    monkeypatch.setattr(manager_mod, "TelegramClient", FakeTelegramClient)

    async def scenario() -> None:
        await manager.get_client("main")
        with pytest.raises(ApiError) as excinfo:
            await manager.get_client("other")
        assert excinfo.value.code == "SESSION_LOCKED"
        await manager.close_all()

    asyncio.run(scenario())


def test_slow_disconnect_blocks_readd_until_cleanup_done(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    monkeypatch.setattr(manager_mod, "TelegramClient", SlowDisconnectClient)

    async def scenario() -> None:
        old_client = await manager.get_client("work")
        assert old_client.is_connected() is True
        old_state = manager._states["work"]  # type: ignore[attr-defined]
        old_lock = old_state.session_lock
        assert old_lock is not None and old_lock.locked is True

        remove_task = asyncio.create_task(manager.remove_account("work"))
        await asyncio.sleep(0.02)
        # Remove config commit tamamlandı, disconnect henüz sürüyor; aynı id reddedilmeli.
        assert not manager.is_known("work")
        with pytest.raises(ApiError) as excinfo:
            manager.add_account("work")
        assert excinfo.value.code == "ACCOUNT_BUSY"
        assert excinfo.value.status_code == 409

        result = await remove_task
        assert result["removed"] is True
        assert "work" not in manager._states  # type: ignore[attr-defined]
        assert "work" not in manager._account_tokens  # type: ignore[attr-defined]
        assert "work" not in manager.auth._account_locks

        # Temizlik bitince aynı id yeniden eklenebilir ve get_client çalışır.
        manager.add_account("work")
        new_client = await manager.get_client("work")
        assert new_client.is_connected() is True
        await asyncio.sleep(0.06)
        assert manager._states["work"].client is new_client  # type: ignore[attr-defined]
        assert manager._states["work"].session_lock is not None  # type: ignore[attr-defined]
        assert manager._states["work"].session_lock.locked is True  # type: ignore[attr-defined]
        await manager.close_all()

    asyncio.run(scenario())


def test_slow_qr_cancel_blocks_readd_until_cleanup_done(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    manager.add_account("work")
    client = FakeAuthClient(qr=FakeQr(mode="event", slow_cancel=True))
    patch_login_client(monkeypatch, manager, client)

    async def scenario() -> None:
        started = await manager.auth.start_qr("work")
        await asyncio.sleep(0)
        remove_task = asyncio.create_task(manager.remove_account("work"))
        await asyncio.sleep(0.02)
        assert not manager.is_known("work")
        with pytest.raises(ApiError) as excinfo:
            manager.add_account("work")
        assert excinfo.value.code == "ACCOUNT_BUSY"
        assert excinfo.value.status_code == 409

        result = await remove_task
        assert result["removed"] is True
        assert started["login_id"] not in manager.auth._qr
        assert "work" not in manager.auth._qr_by_account
        assert "work" not in manager.auth._account_locks

        # Temizlik sonrası aynı id yeniden eklenebilir; eski QR kaydı yeni hesaba taşınmaz.
        manager.add_account("work")
        assert "work" not in manager.auth._qr_by_account
        assert started["login_id"] not in manager.auth._qr
        await manager.close_all()

    asyncio.run(scenario())


# ===========================================================================
# Canlı durum
# ===========================================================================
def test_status_unknown_and_missing_session(tmp_path):
    manager = make_manager(tmp_path)
    unknown = asyncio.run(manager.auth.status("yok"))
    assert unknown["configured"] is False and unknown["authorized"] is False
    assert unknown["reason"] == "ACCOUNT_UNKNOWN"

    missing = asyncio.run(manager.auth.status("main"))
    assert missing["configured"] is True
    assert missing["session_exists"] is False
    assert missing["authorized"] is False
    assert missing["reason"] == "SESSION_MISSING"


def test_status_authorized_and_failure_reasons(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    session_file = manager.session_path("main")
    assert session_file is not None
    session_file.parent.mkdir(parents=True, exist_ok=True)
    actual = Path(str(session_file) + ".session")
    actual.write_bytes(b"sqlite")

    fake_client = SimpleNamespace(is_connected=lambda: True)

    async def _get_client(account: str) -> Any:
        return fake_client

    async def _get_me(account: str) -> FakeUser:
        return FakeUser()

    monkeypatch.setattr(manager, "get_client", _get_client)
    monkeypatch.setattr(manager, "get_me", _get_me)
    authorized = asyncio.run(manager.auth.status("main"))
    assert authorized["authorized"] is True
    assert authorized["session_exists"] is True
    assert authorized["user_id"] == 42
    assert authorized["username"] == "fake_user"

    async def _fail(account: str) -> Any:
        raise ApiError("SESSION_LOCKED", "locked", 409)

    monkeypatch.setattr(manager, "get_client", _fail)
    locked = asyncio.run(manager.auth.status("main"))
    assert locked["authorized"] is False
    assert locked["reason"] == "SESSION_LOCKED"
    assert locked["locked"] is True

    async def _unauthorized(account: str) -> Any:
        raise ApiError("ACCOUNT_NOT_AUTHORIZED", "not authorized", 409)

    monkeypatch.setattr(manager, "get_client", _unauthorized)
    unauth = asyncio.run(manager.auth.status("main"))
    assert unauth["authorized"] is False
    assert unauth["reason"] == "ACCOUNT_NOT_AUTHORIZED"
