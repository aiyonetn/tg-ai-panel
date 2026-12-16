"""Telegram'sız birim testleri: ilk kurulum web ekranı (setup token, ayar/env yazımı, tamamlama)."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tgapi.api.schemas.setup import SetupSettingsRequest
from tgapi.app.factory import create_app
from tgapi.config import settings as config_settings
from tgapi.config.env import parse_env_file
from tgapi.config.settings import Config
from tgapi.domain.errors import ApiError
from tgapi.services import account_service, setup_service

pytestmark = [pytest.mark.unit]


# --------------------------------------------------------------------------- yardımcılar / fake'ler
class FakeManager:
    """Telegram bağlantısı kurmayan hesap yöneticisi fake'i."""

    def __init__(self, config: Config, accounts: list[str] | None = None) -> None:
        self.config = config
        self._accounts = list(accounts or [])
        self.default_account = self._accounts[0] if self._accounts else None

    def account_ids(self) -> list[str]:
        return list(self._accounts)

    def is_known(self, account: str) -> bool:
        return account in self._accounts

    def accounts_info(self) -> list[dict[str, Any]]:
        return [
            {
                "id": name,
                "label": name,
                "default": name == self.default_account,
                "session": str(Path(self.config.data_dir) / "sessions" / name),
            }
            for name in self._accounts
        ]


def _config(tmp_path: Path) -> Config:
    return Config(
        api_key="existing-api-key-123",
        data_dir=tmp_path / "data",
        accounts_file=tmp_path / "config" / "accounts.json",
        env_file=tmp_path / "config" / "telegram.env",
        project_root=tmp_path,
        tg_api_id="",
        tg_api_hash="",
    )


def _app_with(config: Config, *, manager: Any = None, token: str | None = None) -> Any:
    app = create_app(config=config)
    app.state.manager = manager
    app.state.setup_enabled = token is not None
    app.state.setup_token = token
    return app


def _write_accounts(path: Path, account_id: str = "default") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "default_account": account_id,
        "accounts": {
            account_id: {
                "label": account_id,
                "session": str(path.parent.parent / "data" / "sessions" / account_id),
            }
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def _clear_env(monkeypatch: Any) -> None:
    for name in (
        "TGAPI_API_KEY",
        "TGAPI_HOST",
        "TGAPI_PORT",
        "TGAPI_DATA_DIR",
        "TGAPI_ACCOUNTS_FILE",
        "TGAPI_ENV_FILE",
        "TGAPI_ALLOWED_ROOTS",
        "TGAPI_DEFAULT_CONCURRENCY",
        "TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT",
        "TGAPI_MAX_FLOOD_WAIT_S",
        "TG_API_ID",
        "TG_API_HASH",
    ):
        monkeypatch.delenv(name, raising=False)


# --------------------------------------------------------------------------- token yaşam döngüsü
def test_initialize_setup_generates_token_0600_and_logs_url_once(tmp_path, caplog):
    config = _config(tmp_path)
    app = SimpleNamespace(state=SimpleNamespace())

    with caplog.at_level(logging.WARNING, logger="tgapi"):
        token = setup_service.initialize_setup(app, config)

    assert token and len(token) >= 24
    token_path = config.data_dir / "setup_token"
    assert token_path.is_file()
    assert _mode(token_path) == 0o600
    assert token_path.read_text(encoding="utf-8").strip() == token
    assert app.state.setup_enabled is True
    assert app.state.setup_token == token

    matching = [record.getMessage() for record in caplog.records if "/setup?token=" in record.getMessage()]
    assert len(matching) == 1, "kurulum URL'si lifespan başında tam olarak bir kez loglanmalı"
    assert f"http://127.0.0.1:8099/setup?token={token}" in matching[0]


def test_initialize_setup_reads_existing_token_and_enforces_0600(tmp_path):
    config = _config(tmp_path)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    token_path = config.data_dir / "setup_token"
    token_path.write_text("preset-token-abc\n", encoding="utf-8")
    os.chmod(token_path, 0o644)

    app = SimpleNamespace(state=SimpleNamespace())
    token = setup_service.initialize_setup(app, config)

    assert token == "preset-token-abc"
    assert _mode(token_path) == 0o600
    assert app.state.setup_enabled is True
    assert app.state.setup_token == "preset-token-abc"


def test_initialize_setup_rewrites_token_0600_when_chmod_fails(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    token_path = config.data_dir / "setup_token"
    token_path.write_text("preset-token-abc\n", encoding="utf-8")
    os.chmod(token_path, 0o644)

    real_chmod = os.chmod

    def failing_chmod(path: Any, mode: int, *args: Any, **kwargs: Any) -> None:
        if Path(path) == token_path:
            raise PermissionError("chmod reddedildi")
        real_chmod(path, mode, *args, **kwargs)

    monkeypatch.setattr(setup_service.os, "chmod", failing_chmod)
    app = SimpleNamespace(state=SimpleNamespace())

    token = setup_service.initialize_setup(app, config)

    assert token == "preset-token-abc"
    assert token_path.read_text(encoding="utf-8").strip() == "preset-token-abc"
    assert _mode(token_path) == 0o600, "chmod hatasında token atomik 0600 yeniden yazılmalı"


def test_initialize_setup_fails_when_token_permissions_cannot_be_fixed(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    token_path = config.data_dir / "setup_token"
    token_path.write_text("preset-token-abc\n", encoding="utf-8")
    os.chmod(token_path, 0o644)

    real_chmod = os.chmod

    def failing_chmod(path: Any, mode: int, *args: Any, **kwargs: Any) -> None:
        if Path(path) == token_path:
            raise PermissionError("chmod reddedildi")
        real_chmod(path, mode, *args, **kwargs)

    def failing_atomic_write(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("disk dolu")

    monkeypatch.setattr(setup_service.os, "chmod", failing_chmod)
    monkeypatch.setattr(setup_service, "atomic_write_text", failing_atomic_write)
    app = SimpleNamespace(state=SimpleNamespace())

    with pytest.raises(RuntimeError, match="izinleri düzeltilemedi"):
        setup_service.initialize_setup(app, config)
    assert token_path.is_file()


def test_setup_enable_disable_rules(tmp_path):
    config = _config(tmp_path)

    # accounts.json yok → setup aktif
    assert setup_service.has_configured_accounts(config.accounts_file) is False
    assert setup_service.is_setup_enabled(config) is True

    # boş accounts.json → aktif
    config.accounts_file.parent.mkdir(parents=True, exist_ok=True)
    config.accounts_file.write_text('{"accounts": {}}', encoding="utf-8")
    assert setup_service.is_setup_enabled(config) is True

    # mevcut hesap + token yok → kapalı
    _write_accounts(config.accounts_file, "default")
    assert setup_service.has_configured_accounts(config.accounts_file) is True
    assert setup_service.is_setup_enabled(config) is False

    # token dosyası varsa hesaplar olsa da aktif
    config.data_dir.mkdir(parents=True, exist_ok=True)
    (config.data_dir / "setup_token").write_text("tok\n", encoding="utf-8")
    assert setup_service.is_setup_enabled(config) is True


def test_initialize_setup_disabled_sets_state_without_token(tmp_path):
    config = _config(tmp_path)
    _write_accounts(config.accounts_file, "default")
    app = SimpleNamespace(state=SimpleNamespace(setup_enabled=True, setup_token="old"))

    token = setup_service.initialize_setup(app, config)

    assert token is None
    assert app.state.setup_enabled is False
    assert app.state.setup_token is None
    assert not (config.data_dir / "setup_token").exists()


def test_empty_setup_manager_can_add_first_account(tmp_path):
    config = _config(tmp_path)
    app = SimpleNamespace(state=SimpleNamespace())
    setup_service.initialize_setup(app, config)
    assert setup_service.is_setup_enabled(config) is True

    manager = setup_service.create_empty_manager(config)
    assert manager.account_ids() == []
    assert manager.default_account == ""

    data = account_service.add_account(manager, account_id="default", label="İlk hesap")

    assert data["id"] == "default"
    assert data["default"] is True
    assert manager.account_ids() == ["default"]
    assert manager.default_account == "default"
    assert manager.is_known("default") is True
    assert setup_service.has_configured_accounts(config.accounts_file) is True
    # Token dosyası hâlâ var → kurulum tamamlanana kadar setup aktif.
    assert setup_service.is_setup_enabled(config) is True


# --------------------------------------------------------------------------- token guard
def test_verify_setup_token_guard_constant_time_behavior():
    state = SimpleNamespace(setup_enabled=True, setup_token="dogru-token-123")

    assert setup_service.verify_setup_token(state, "dogru-token-123") is None

    for bad in (None, "", "yanlis", "dogru-token-12", "DOGRU-TOKEN-123", "türkçe-ğüş-ı", "doğru-token-ç"):
        with pytest.raises(ApiError) as excinfo:
            setup_service.verify_setup_token(state, bad)
        err = excinfo.value
        assert err.code == "SETUP_TOKEN_INVALID"
        assert err.status_code == 403

    unicode_state = SimpleNamespace(setup_enabled=True, setup_token="doğru-token-ç")
    assert setup_service.verify_setup_token(unicode_state, "doğru-token-ç") is None
    with pytest.raises(ApiError) as excinfo:
        setup_service.verify_setup_token(unicode_state, "türkçe-yanlış-ğ")
    assert excinfo.value.code == "SETUP_TOKEN_INVALID"
    assert excinfo.value.status_code == 403

    disabled = SimpleNamespace(setup_enabled=False, setup_token=None)
    with pytest.raises(ApiError) as excinfo:
        setup_service.verify_setup_token(disabled, "dogru-token-123")
    assert excinfo.value.code == "SETUP_CLOSED"
    assert excinfo.value.status_code == 404


def test_access_log_filter_redacts_setup_token():
    from tgapi.app.factory import _SetupTokenRedactFilter

    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1234", "GET", "/setup?token=cok-gizli-token-123", "1.1", 200),
        None,
    )
    assert _SetupTokenRedactFilter().filter(record) is True
    rendered = record.getMessage()
    assert "cok-gizli-token-123" not in rendered
    assert "/setup?token=***" in rendered


def test_setup_api_requires_header_via_http(tmp_path):
    config = _config(tmp_path)
    manager = FakeManager(config, ["default"])
    app = _app_with(config, manager=manager, token="setup-token-xyz")
    client = TestClient(app)

    missing = client.get("/setup/api/status")
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "SETUP_TOKEN_INVALID"

    wrong = client.get("/setup/api/status", headers={"X-Setup-Token": "yanlis-token"})
    assert wrong.status_code == 403
    assert wrong.json()["error"]["code"] == "SETUP_TOKEN_INVALID"

    ok = client.get("/setup/api/status", headers={"X-Setup-Token": "setup-token-xyz"})
    assert ok.status_code == 200

    closed_app = _app_with(config, manager=manager, token=None)
    closed = TestClient(closed_app).get(
        "/setup/api/status",
        headers={"X-Setup-Token": "setup-token-xyz"},
    )
    assert closed.status_code == 404
    assert closed.json()["error"]["code"] == "SETUP_CLOSED"


def test_setup_api_business_404_and_403_are_not_setup_closed(tmp_path, monkeypatch):
    config = _config(tmp_path)
    manager = FakeManager(config, ["default"])
    token = "setup-token-xyz"
    app = _app_with(config, manager=manager, token=token)
    client = TestClient(app)

    async def fake_send_code(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ApiError("ACCOUNT_UNKNOWN", "Hesap tanımlı değil.", 404)

    monkeypatch.setattr(account_service, "send_code", fake_send_code)
    resp = client.post(
        "/setup/api/login/send-code",
        headers={"X-Setup-Token": token},
        json={"account": "yok", "phone": "+905551112233"},
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "ACCOUNT_UNKNOWN"

    def fake_add_account(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ApiError("PATH_NOT_ALLOWED", "Session yolu symlink içeremez.", 403)

    monkeypatch.setattr(account_service, "add_account", fake_add_account)
    resp2 = client.post(
        "/setup/api/account",
        headers={"X-Setup-Token": token},
        json={"id": "default"},
    )
    assert resp2.status_code == 403
    assert resp2.json()["error"]["code"] == "PATH_NOT_ALLOWED"


# --------------------------------------------------------------------------- durum + secret sızdırmama
def test_setup_status_does_not_leak_secrets(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", tmp_path / "empty.env")
    config = _config(tmp_path)
    config.api_key = "API-SECRET-abc123"
    config.tg_api_id = "1234567"
    config.tg_api_hash = "HASH-SECRET-xyz987"
    manager = FakeManager(config, ["default"])
    token = "SETUP-TOKEN-SECRET-xyz"
    app = _app_with(config, manager=manager, token=token)
    client = TestClient(app)

    resp = client.get("/setup/api/status", headers={"X-Setup-Token": token})
    assert resp.status_code == 200
    body = resp.json()
    data = body["data"]

    assert data["setup_enabled"] is True
    assert data["accounts"] == ["default"]
    assert data["default_account"] == "default"
    assert data["api_id_configured"] is True
    assert data["api_hash_configured"] is True
    assert data["api_key_configured"] is True
    assert data["api_key_editable"] is True
    assert "api_key_source" in data
    assert data["env_file"] == str(config.env_file)
    assert "api_key" not in data
    assert "api_hash" not in data
    assert "setup_token" not in data

    raw = resp.text
    for secret in (config.api_key, config.tg_api_hash, token):
        assert secret not in raw, f"status yanıtı sır sızdırmamalı: {secret!r}"


# --------------------------------------------------------------------------- ayar/env atomik yazımı
def test_apply_settings_writes_env_files_atomically_and_preserves_lines(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    config = _config(tmp_path)
    config.env_file.parent.mkdir(parents=True, exist_ok=True)
    config.env_file.write_text(
        "# kullanıcı yorumu\n"
        "TG_API_ID=111\n"
        "DIGER_AYAR=korunacak\n"
        "TG_API_HASH=eski-hash\n",
        encoding="utf-8",
    )
    os.chmod(config.env_file, 0o644)

    app_env = tmp_path / ".env"
    app_env.write_text(
        "# uygulama yorumu\n"
        "TGAPI_API_KEY=eski-api-key-123\n"
        "TGAPI_HOST=127.0.0.1\n",
        encoding="utf-8",
    )
    os.chmod(app_env, 0o644)
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)

    manager = FakeManager(config, ["default"])
    result = setup_service.apply_settings(
        config,
        manager,
        api_id=7654321,
        api_hash="  yeni-hash-degeri  ",
        api_key="  yeni-api-key-456  ",
    )

    assert result == {
        "saved": True,
        "api_id_configured": True,
        "api_hash_configured": True,
        "api_key_configured": True,
    }
    assert "yeni-hash-degeri" not in repr(result)
    assert "yeni-api-key-456" not in repr(result)

    env_text = config.env_file.read_text(encoding="utf-8")
    assert "# kullanıcı yorumu" in env_text
    assert "DIGER_AYAR=korunacak" in env_text
    assert "TG_API_ID=7654321" in env_text
    assert "TG_API_HASH=yeni-hash-degeri" in env_text
    assert "TGAPI_API_KEY=yeni-api-key-456" in env_text
    assert env_text.count("TG_API_ID=") == 1
    assert env_text.count("TGAPI_API_KEY=") == 1
    assert _mode(config.env_file) == 0o600
    parsed_env = parse_env_file(config.env_file)
    assert parsed_env["TG_API_ID"] == "7654321"
    assert parsed_env["TG_API_HASH"] == "yeni-hash-degeri"
    assert parsed_env["TGAPI_API_KEY"] == "yeni-api-key-456"

    app_text = app_env.read_text(encoding="utf-8")
    assert "# uygulama yorumu" in app_text
    assert "TGAPI_HOST=127.0.0.1" in app_text
    assert "TGAPI_API_KEY=yeni-api-key-456" in app_text
    assert "eski-api-key-123" not in app_text
    assert app_text.count("TGAPI_API_KEY=") == 1
    assert _mode(app_env) == 0o600

    assert config.tg_api_id == "7654321"
    assert config.tg_api_hash == "yeni-hash-degeri"
    assert config.api_key == "yeni-api-key-456"
    assert manager.config is config
    assert manager.config.tg_api_hash == "yeni-hash-degeri"
    assert manager.config.api_key == "yeni-api-key-456"
    assert list(tmp_path.rglob("*.tmp")) == [], "geçici dosya kalmamalı"


def test_apply_settings_blank_api_key_keeps_existing(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.api_key = "mevcut-anahtar-123"
    app_env = tmp_path / ".env"
    app_env.write_text("TGAPI_API_KEY=mevcut-anahtar-123\n", encoding="utf-8")
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    manager = FakeManager(config, [])

    result = setup_service.apply_settings(
        config, manager, api_id="123456", api_hash="hash-degeri", api_key="   "
    )

    assert result["api_key_configured"] is True
    assert config.api_key == "mevcut-anahtar-123"
    assert app_env.read_text(encoding="utf-8").strip() == "TGAPI_API_KEY=mevcut-anahtar-123"
    env_text = config.env_file.read_text(encoding="utf-8")
    assert "TG_API_ID=123456" in env_text
    assert "TG_API_HASH=hash-degeri" in env_text
    assert "TGAPI_API_KEY" not in env_text
    assert _mode(config.env_file) == 0o600


def test_apply_settings_env_file_missing_is_created(tmp_path, monkeypatch):
    config = _config(tmp_path)
    app_env = tmp_path / ".env"
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    manager = FakeManager(config, [])

    setup_service.apply_settings(config, manager, api_id=42, api_hash="abc-hash")

    assert config.env_file.is_file()
    text = config.env_file.read_text(encoding="utf-8")
    assert "TG_API_ID=42" in text
    assert "TG_API_HASH=abc-hash" in text
    assert _mode(config.env_file) == 0o600


def test_apply_settings_write_failure_raises_clear_error_without_secrets(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.tg_api_id = "eski-id"
    config.tg_api_hash = "eski-hash"
    config.api_key = "eski-api-key-123"
    app_env = tmp_path / ".env"
    app_env.write_text("TGAPI_API_KEY=eski-api-key-123\n", encoding="utf-8")
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    blocker = tmp_path / "blocker"
    blocker.write_text("dosya", encoding="utf-8")
    config.env_file = blocker / "telegram.env"
    manager = FakeManager(config, [])

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(
            config, manager, api_id=123, api_hash="gizli-yeni-hash", api_key="gizli-yeni-api-key"
        )

    err = excinfo.value
    assert err.code == "SETUP_WRITE_FAILED"
    assert err.status_code == 503
    assert "gizli-yeni-hash" not in str(err)
    assert "gizli-yeni-api-key" not in str(err)
    assert config.tg_api_id == "eski-id"
    assert config.tg_api_hash == "eski-hash"
    assert config.api_key == "eski-api-key-123"
    assert app_env.read_text(encoding="utf-8") == "TGAPI_API_KEY=eski-api-key-123\n"


def test_apply_settings_docker_unwritable_app_env_keeps_key_in_config_env_file(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    config = _config(tmp_path)
    config.api_key = "eski-api-key-123"
    blocker = tmp_path / "blocker-env"
    blocker.write_text("dosya", encoding="utf-8")
    # Docker: APP_ENV_FILE (/app/telegram-api/.env) yazılamaz; TGAPI_ENV_FILE (/config/telegram.env) yazılabilir.
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", blocker / ".env")
    manager = FakeManager(config, ["default"])

    result = setup_service.apply_settings(
        config, manager, api_id=123, api_hash="hash-degeri", api_key="docker-api-key-999"
    )

    assert result["saved"] is True
    assert result["api_key_configured"] is True
    assert config.api_key == "docker-api-key-999"
    env_text = config.env_file.read_text(encoding="utf-8")
    assert "TG_API_ID=123" in env_text
    assert "TG_API_HASH=hash-degeri" in env_text
    assert "TGAPI_API_KEY=docker-api-key-999" in env_text
    assert _mode(config.env_file) == 0o600
    assert not blocker.is_file() or blocker.read_text(encoding="utf-8") == "dosya"

    # Compose placeholder'ı env'e enjekte etse bile load_config kalıcı TGAPI_ENV_FILE anahtarını kullanmalı.
    _clear_env(monkeypatch)
    placeholder_dotenv = tmp_path / "host.env"
    placeholder_dotenv.write_text(
        "TGAPI_API_KEY=tgapi_CHANGE_ME_ORNEK_ANAHTAR\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", placeholder_dotenv)
    monkeypatch.setenv("TGAPI_API_KEY", config_settings.API_KEY_PLACEHOLDER)
    monkeypatch.setenv("TGAPI_DATA_DIR", str(tmp_path / "data_load"))
    monkeypatch.setenv("TGAPI_ACCOUNTS_FILE", str(tmp_path / "accounts.json"))
    monkeypatch.setenv("TGAPI_ENV_FILE", str(config.env_file))
    monkeypatch.setenv("TGAPI_ALLOWED_ROOTS", str(tmp_path))

    loaded = config_settings.load_config()
    assert loaded.api_key == "docker-api-key-999"
    assert loaded.api_key_source == "env_file"


def test_apply_settings_rejects_new_key_when_real_env_shadows_unwritable_app_env(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.api_key = "eski-env-anahtar-123"
    blocker = tmp_path / "blocker-real-env"
    blocker.write_text("dosya", encoding="utf-8")
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", blocker / ".env")
    _clear_env(monkeypatch)
    monkeypatch.setenv("TGAPI_API_KEY", "gercek-env-anahtar-123")
    manager = FakeManager(config, ["default"])

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(
            config, manager, api_id=123, api_hash="hash-degeri", api_key="yeni-api-key-999"
        )

    err = excinfo.value
    assert err.code == "SETUP_WRITE_FAILED"
    assert err.status_code == 503
    assert "restart" in err.message
    assert "yeni-api-key-999" not in str(err)
    assert "gercek-env-anahtar-123" not in str(err)
    assert config.tg_api_id == ""
    assert config.tg_api_hash == ""
    assert config.api_key == "eski-env-anahtar-123"
    assert not config.env_file.exists(), "reddedilen istek hiçbir dosyayı kalıcı değiştirmemeli"
    assert list(tmp_path.rglob("*.tmp")) == []

    status = setup_service.setup_status(config, manager, SimpleNamespace(setup_enabled=True))
    assert status["api_key_editable"] is False
    assert status["api_key_source"] == "env"
    assert "gercek-env-anahtar-123" not in str(status)

    # API anahtarı boş bırakılırsa diğer ayarlar kaydedilebilir.
    result = setup_service.apply_settings(config, manager, api_id=456, api_hash="hash-2")
    assert result["saved"] is True
    assert result["api_key_configured"] is True
    env_text = config.env_file.read_text(encoding="utf-8")
    assert "TG_API_ID=456" in env_text
    assert "TG_API_HASH=hash-2" in env_text
    assert "TGAPI_API_KEY" not in env_text
    assert config.api_key == "eski-env-anahtar-123"


def test_apply_settings_rejects_real_env_key_even_when_app_env_writable_and_rolls_back(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    config = _config(tmp_path)
    config.tg_api_id = "eski-id"
    config.tg_api_hash = "eski-hash"
    config.api_key = "eski-runtime-anahtar-123"
    config.env_file.parent.mkdir(parents=True, exist_ok=True)
    env_original = "# env yorumu\nTG_API_ID=eski-id\nTG_API_HASH=eski-hash\n"
    config.env_file.write_text(env_original, encoding="utf-8")
    app_env = tmp_path / ".env"
    app_original = (
        "# app yorumu\n"
        "TGAPI_API_KEY=eski-dotenv-anahtar-123\n"
        "TGAPI_HOST=127.0.0.1\n"
    )
    app_env.write_text(app_original, encoding="utf-8")
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    monkeypatch.setenv("TGAPI_API_KEY", "gercek-process-env-anahtar-123")
    manager = FakeManager(config, ["default"])

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(
            config, manager, api_id=123, api_hash="yeni-hash", api_key="yeni-api-key-999"
        )

    err = excinfo.value
    assert err.code == "SETUP_WRITE_FAILED"
    assert err.status_code == 503
    assert "restart" in err.message
    assert "yeni-api-key-999" not in str(err)
    assert "gercek-process-env-anahtar-123" not in str(err)
    assert app_env.read_text(encoding="utf-8") == app_original, (
        "process env shadow reddinde commit edilen APP_ENV_FILE eski içeriğe dönmeli"
    )
    assert config.env_file.read_text(encoding="utf-8") == env_original
    assert config.tg_api_id == "eski-id"
    assert config.tg_api_hash == "eski-hash"
    assert config.api_key == "eski-runtime-anahtar-123"
    assert manager.config.tg_api_id == "eski-id"
    assert manager.config.tg_api_hash == "eski-hash"
    assert manager.config.api_key == "eski-runtime-anahtar-123"
    assert list(tmp_path.rglob("*.tmp")) == []


def test_setup_status_env_file_key_is_file_editable_and_key_change_succeeds(tmp_path, monkeypatch):
    config = _config(tmp_path)
    app_env = tmp_path / ".env"
    app_env.write_text(
        "TGAPI_API_KEY=dotenv-anahtar-123\nTGAPI_HOST=127.0.0.1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    _clear_env(monkeypatch)
    manager = FakeManager(config, ["default"])

    status = setup_service.setup_status(config, manager, SimpleNamespace(setup_enabled=True))
    assert status["api_key_editable"] is True, "process env'de olmayan .env anahtarı düzenlenebilir olmalı"
    assert status["api_key_source"] == "file"
    assert "dotenv-anahtar-123" not in str(status)

    result = setup_service.apply_settings(
        config, manager, api_id=123, api_hash="hash-degeri", api_key="yeni-dotenv-anahtar-555"
    )

    assert result["saved"] is True
    assert result["api_key_configured"] is True
    assert config.api_key == "yeni-dotenv-anahtar-555"
    app_text = app_env.read_text(encoding="utf-8")
    assert "TGAPI_API_KEY=yeni-dotenv-anahtar-555" in app_text
    assert "dotenv-anahtar-123" not in app_text
    assert "TGAPI_HOST=127.0.0.1" in app_text
    assert _mode(app_env) == 0o600
    env_text = config.env_file.read_text(encoding="utf-8")
    assert "TGAPI_API_KEY=yeni-dotenv-anahtar-555" in env_text
    assert "TG_API_ID=123" in env_text
    assert list(tmp_path.rglob("*.tmp")) == []


def test_run_sh_does_not_export_tgapi_api_key_from_dotenv(tmp_path):
    run_sh = Path(__file__).resolve().parents[2] / "run.sh"
    script = tmp_path / "run.sh"
    script.write_text(run_sh.read_text(encoding="utf-8"), encoding="utf-8")
    os.chmod(script, 0o755)
    data_dir = tmp_path / "data"
    (tmp_path / ".env").write_text(
        "TGAPI_API_KEY=file-key-from-dotenv-123\n"
        "TGAPI_HOST=127.0.0.2\n"
        "TGAPI_PORT=18099\n"
        f"TGAPI_DATA_DIR={data_dir}\n",
        encoding="utf-8",
    )
    fake_bin = tmp_path / ".venv" / "bin"
    fake_bin.mkdir(parents=True)
    fake_python = fake_bin / "python"
    fake_python.write_text(
        "#!/usr/bin/env bash\n"
        "printf 'KEY=%s\\n' \"${TGAPI_API_KEY-__UNSET__}\"\n"
        "printf 'HOST=%s\\n' \"${TGAPI_HOST-__UNSET__}\"\n",
        encoding="utf-8",
    )
    os.chmod(fake_python, 0o755)

    base_env = os.environ.copy()
    for name in ("TGAPI_API_KEY", "TGAPI_HOST", "TGAPI_PORT", "TGAPI_DATA_DIR"):
        base_env.pop(name, None)

    result = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env=base_env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "KEY=__UNSET__" in result.stdout, "run.sh .env'deki TGAPI_API_KEY'i export etmemeli"
    assert "KEY=file-key-from-dotenv-123" not in result.stdout
    assert "HOST=127.0.0.2" in result.stdout, "diğer .env değişkenleri export edilmeye devam etmeli"

    # Kullanıcının gerçek shell ortam değişkeni korunur ve önceliklidir.
    env_with_key = dict(base_env)
    env_with_key["TGAPI_API_KEY"] = "shell-export-key-999"
    result2 = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env=env_with_key,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result2.returncode == 0, result2.stderr
    assert "KEY=shell-export-key-999" in result2.stdout
    assert "HOST=127.0.0.2" in result2.stdout


def test_apply_settings_rejects_new_key_when_readable_app_env_cannot_be_persisted(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.api_key = "eski-dosya-anahtari-123"
    app_env = tmp_path / ".env"
    app_env.write_text(
        "TGAPI_API_KEY=eski-dosya-anahtari-123\nTGAPI_HOST=127.0.0.1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    _clear_env(monkeypatch)
    manager = FakeManager(config, ["default"])
    real_replace = os.replace

    def fail_app_replace(src: Any, dst: Any, *args: Any, **kwargs: Any) -> None:
        if Path(dst) == app_env:
            raise PermissionError("salt okunur .env")
        real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(setup_service.os, "replace", fail_app_replace)

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(
            config, manager, api_id=123, api_hash="hash-degeri", api_key="yeni-api-key-999"
        )

    err = excinfo.value
    assert err.code == "SETUP_WRITE_FAILED"
    assert err.status_code == 503
    assert "yeni-api-key-999" not in str(err)
    assert app_env.read_text(encoding="utf-8") == (
        "TGAPI_API_KEY=eski-dosya-anahtari-123\nTGAPI_HOST=127.0.0.1\n"
    )
    assert not config.env_file.exists()
    assert config.tg_api_id == ""
    assert config.api_key == "eski-dosya-anahtari-123"
    assert list(tmp_path.rglob("*.tmp")) == []

    # API anahtarı boş bırakılırsa APP_ENV_FILE yazılamasa da diğer ayarlar kaydedilir.
    result = setup_service.apply_settings(config, manager, api_id=456, api_hash="hash-2")
    assert result["saved"] is True
    assert config.tg_api_id == "456"
    env_text = config.env_file.read_text(encoding="utf-8")
    assert "TG_API_ID=456" in env_text
    assert "TGAPI_API_KEY" not in env_text


def test_apply_settings_non_utf8_app_env_clean_error_and_no_temp_leak(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.api_key = "eski-anahtar-123"
    app_env = tmp_path / ".env"
    original_bytes = b"TGAPI_API_KEY=\xff\xfebozuk\n"
    app_env.write_bytes(original_bytes)
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    _clear_env(monkeypatch)
    manager = FakeManager(config, [])

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(
            config, manager, api_id=123, api_hash="hash-degeri", api_key="yeni-api-key-999"
        )

    err = excinfo.value
    assert err.code == "SETUP_WRITE_FAILED"
    assert err.status_code == 503
    assert "yeni-api-key-999" not in str(err)
    assert not config.env_file.exists()
    assert app_env.read_bytes() == original_bytes
    assert config.tg_api_id == ""
    assert config.api_key == "eski-anahtar-123"
    assert list(tmp_path.rglob("*.tmp")) == [], "sır içeren geçici dosya kalmamalı"


def test_apply_settings_rollback_restores_app_env_when_env_commit_fails(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    config = _config(tmp_path)
    config.tg_api_id = "eski-id"
    config.tg_api_hash = "eski-hash"
    config.api_key = "eski-api-key-123"
    config.env_file.parent.mkdir(parents=True, exist_ok=True)
    config.env_file.write_text(
        "# korunacak\nTG_API_ID=eski-id\nTG_API_HASH=eski-hash\n",
        encoding="utf-8",
    )
    app_env = tmp_path / ".env"
    app_env.write_text(
        "# app yorumu\nTGAPI_API_KEY=eski-api-key-123\nTGAPI_HOST=127.0.0.1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    manager = FakeManager(config, [])
    real_replace = os.replace

    def failing_env_replace(src: Any, dst: Any, *args: Any, **kwargs: Any) -> None:
        if Path(dst) == config.env_file:
            raise OSError("ikinci dosya yazılamadı")
        real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(setup_service.os, "replace", failing_env_replace)

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(
            config, manager, api_id=123, api_hash="yeni-hash", api_key="yeni-api-key-999"
        )

    assert excinfo.value.code == "SETUP_WRITE_FAILED"
    assert excinfo.value.status_code == 503
    assert "# app yorumu\nTGAPI_API_KEY=eski-api-key-123\nTGAPI_HOST=127.0.0.1\n" == app_env.read_text(
        encoding="utf-8"
    ), "ikinci yazım hatasında ilk dosya eski içeriğine dönmeli"
    assert "# korunacak\nTG_API_ID=eski-id\nTG_API_HASH=eski-hash\n" == config.env_file.read_text(
        encoding="utf-8"
    )
    assert config.tg_api_id == "eski-id"
    assert config.tg_api_hash == "eski-hash"
    assert config.api_key == "eski-api-key-123"
    assert list(tmp_path.rglob("*.tmp")) == []


@pytest.mark.parametrize(
    "separator",
    ["\n", "\r", "\x00", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"],
)
def test_apply_settings_rejects_unicode_line_boundaries(tmp_path, monkeypatch, separator):
    config = _config(tmp_path)
    app_env = tmp_path / ".env"
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    manager = FakeManager(config, [])

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(config, manager, api_id=123, api_hash=f"hash{separator}deger")
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422
    assert not config.env_file.exists()

    with pytest.raises(ApiError):
        setup_service.apply_settings(config, manager, api_id=123, api_hash=f"hash{separator}")
    assert not config.env_file.exists()

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(
            config, manager, api_id=123, api_hash="hash-degeri", api_key=f"guclu-anahtar{separator}x"
        )
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert not config.env_file.exists()
    assert not app_env.exists()

    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash=f"hash{separator}deger")
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash=f"hash{separator}")
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash="hash-degeri", api_key=f"guclu-anahtar{separator}x")


@pytest.mark.parametrize(
    "value",
    ['"hash-degeri"', "'hash-degeri'", '"hash-degeri', "hash-degeri'", "'hash-degeri\""],
)
def test_apply_settings_rejects_boundary_quotes(tmp_path, monkeypatch, value):
    config = _config(tmp_path)
    app_env = tmp_path / ".env"
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    manager = FakeManager(config, [])

    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(config, manager, api_id=123, api_hash=value)
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422
    assert not config.env_file.exists()

    quoted_key = '"guclu-anahtar-123"'
    with pytest.raises(ApiError) as excinfo:
        setup_service.apply_settings(config, manager, api_id=123, api_hash="hash-degeri", api_key=quoted_key)
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert not config.env_file.exists()

    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash=value)
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash="hash-degeri", api_key=quoted_key)


def test_env_settings_roundtrip_with_parser(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    config = _config(tmp_path)
    app_env = tmp_path / ".env"
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    manager = FakeManager(config, [])

    setup_service.apply_settings(
        config,
        manager,
        api_id=987654,
        api_hash='abc"def=ghi',
        api_key="anahtar-deger-123",
    )

    parsed = parse_env_file(config.env_file)
    assert parsed["TG_API_ID"] == "987654"
    assert parsed["TG_API_HASH"] == 'abc"def=ghi'
    assert parsed["TGAPI_API_KEY"] == "anahtar-deger-123"


def test_load_config_native_env_vs_tg_env_priority(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    tg_env = tmp_path / "telegram.env"
    tg_env.write_text("TGAPI_API_KEY=tg-env-key-123\n", encoding="utf-8")
    app_env = tmp_path / ".env"
    app_env.write_text("TGAPI_API_KEY=file-key-123\n", encoding="utf-8")
    monkeypatch.setattr(config_settings, "APP_ENV_FILE", app_env)
    monkeypatch.setenv("TGAPI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TGAPI_ACCOUNTS_FILE", str(tmp_path / "accounts.json"))
    monkeypatch.setenv("TGAPI_ENV_FILE", str(tg_env))
    monkeypatch.setenv("TGAPI_ALLOWED_ROOTS", str(tmp_path))

    cfg = config_settings.load_config()
    assert cfg.api_key == "file-key-123"
    assert cfg.api_key_source == "env"

    app_env.write_text("TGAPI_API_KEY=tgapi_CHANGE_ME_ORNEK_ANAHTAR\n", encoding="utf-8")
    cfg2 = config_settings.load_config()
    assert cfg2.api_key == "tg-env-key-123"
    assert cfg2.api_key_source == "env_file"


def test_setup_settings_schema_rejects_bad_inputs():
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash="abc", extra_field=True)
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=0, api_hash="abc")
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=-5, api_hash="abc")
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id="abc", api_hash="abc")
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash="   ")
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash="abc", api_key="kisa")
    with pytest.raises(ValidationError):
        SetupSettingsRequest(api_id=123, api_hash="abc", api_key="uzun-api-key\nenjeksiyon")

    blank_key = SetupSettingsRequest(api_id="123", api_hash="hash", api_key="  ")
    assert blank_key.api_id == 123
    assert blank_key.api_key is None


# --------------------------------------------------------------------------- complete akışı
def test_complete_setup_authorized_deletes_token_and_returns_api_key(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.api_key = "final-api-key-789"
    app = SimpleNamespace(state=SimpleNamespace())
    token = setup_service.initialize_setup(app, config)
    assert token
    _write_accounts(config.accounts_file, "default")
    manager = FakeManager(config, ["default"])

    async def fake_status(_manager: Any, account: str) -> dict[str, Any]:
        return {"account": account, "authorized": True, "configured": True}

    monkeypatch.setattr(account_service, "status", fake_status)

    result = asyncio.run(setup_service.complete_setup(app.state, config, manager))

    assert result == {
        "api_key": "final-api-key-789",
        "account": "default",
        "docs_url": "/docs",
        "openapi_url": "/openapi.json",
    }
    assert not (config.data_dir / "setup_token").exists()
    assert app.state.setup_enabled is False
    assert app.state.setup_token is None
    assert setup_service.is_setup_enabled(config) is False, "restart sonrası da kapalı kalmalı"


def test_complete_setup_unauthorized_keeps_token(tmp_path, monkeypatch):
    config = _config(tmp_path)
    app = SimpleNamespace(state=SimpleNamespace())
    setup_service.initialize_setup(app, config)
    _write_accounts(config.accounts_file, "default")
    manager = FakeManager(config, ["default"])

    async def fake_status(_manager: Any, account: str) -> dict[str, Any]:
        return {"account": account, "authorized": False, "reason": "SESSION_MISSING"}

    monkeypatch.setattr(account_service, "status", fake_status)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(setup_service.complete_setup(app.state, config, manager))

    assert excinfo.value.code == "ACCOUNT_NOT_AUTHORIZED"
    assert excinfo.value.status_code == 409
    assert (config.data_dir / "setup_token").is_file()
    assert app.state.setup_enabled is True


def test_complete_setup_unknown_account_rejected(tmp_path, monkeypatch):
    config = _config(tmp_path)
    app = SimpleNamespace(state=SimpleNamespace())
    setup_service.initialize_setup(app, config)
    _write_accounts(config.accounts_file, "default")
    manager = FakeManager(config, ["default"])

    async def fake_status(_manager: Any, account: str) -> dict[str, Any]:  # pragma: no cover - çağrılmamalı
        raise AssertionError("bilinmeyen hesap için status çağrılmamalı")

    monkeypatch.setattr(account_service, "status", fake_status)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(setup_service.complete_setup(app.state, config, manager, account="yok"))
    assert excinfo.value.code == "ACCOUNT_NOT_AUTHORIZED"
    assert excinfo.value.status_code == 409


def test_complete_route_end_to_end_with_fake_manager(tmp_path, monkeypatch):
    config = _config(tmp_path)
    config.api_key = "route-api-key-321"
    app = create_app(config=config)
    manager = FakeManager(config, ["default"])
    app.state.manager = manager
    app.state.setup_enabled = True
    app.state.setup_token = "route-setup-token"
    config.data_dir.mkdir(parents=True, exist_ok=True)
    token_path = config.data_dir / "setup_token"
    token_path.write_text("route-setup-token\n", encoding="utf-8")
    _write_accounts(config.accounts_file, "default")

    async def fake_status(_manager: Any, account: str) -> dict[str, Any]:
        return {"account": account, "authorized": True}

    monkeypatch.setattr(account_service, "status", fake_status)
    client = TestClient(app)

    resp = client.post(
        "/setup/api/complete",
        headers={"X-Setup-Token": "route-setup-token"},
        json={},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["api_key"] == "route-api-key-321"
    assert data["account"] == "default"
    assert data["docs_url"] == "/docs"
    assert data["openapi_url"] == "/openapi.json"
    assert not token_path.exists()
    assert app.state.setup_enabled is False

    after = client.get("/setup/api/status", headers={"X-Setup-Token": "route-setup-token"})
    assert after.status_code == 404
    assert after.json()["error"]["code"] == "SETUP_CLOSED"
    page = client.get("/setup", follow_redirects=False)
    assert page.status_code in (302, 303, 307)
    assert page.headers["location"] == "/docs"


# --------------------------------------------------------------------------- sayfa + OpenAPI
def test_setup_html_contains_required_flow_and_no_external_assets():
    html_path = Path(setup_service.__file__).resolve().parents[1] / "static" / "setup.html"
    html = html_path.read_text(encoding="utf-8")

    assert "TG AI Panel — Kurulum" in html
    for required in (
        'id="api_id"',
        'id="api_hash"',
        'id="api_key"',
        'id="account"',
        'id="phone"',
        'id="code"',
        'id="password"',
        "X-Setup-Token",
        "tg://login",
        "Kurulum linkini konsoldan kullanın",
        "Kurulum tamamlanmış",
        "Kod gönder",
        "Doğrula",
        "QR ile giriş",
        "Kopyala",
        "/docs",
        "apiKeyHelp",
        "api_key_editable",
        "api_key_source",
        "input.disabled = true",
    ):
        assert required in html, f"setup.html eksik: {required}"
    assert "localStorage" not in html
    assert "sessionStorage" not in html
    assert "http://" not in html and "https://" not in html
    assert "<script src=" not in html.lower()
    assert "<link" not in html.lower()
    assert 'rel="stylesheet"' not in html.lower()
    assert "cdn" not in html.lower()
    # Setup-kapalı görünümü yalnız backend'in ayırt edici hata kodlarında tetiklenir.
    assert "SETUP_CLOSED" in html
    assert "SETUP_TOKEN_INVALID" in html
    assert "resp.status === 404 || resp.status === 403" not in html
    assert "function isSetupClosedError" in html


def _effective_routes(routes):
    for route in routes:
        if hasattr(route, "effective_candidates"):
            yield from _effective_routes(route.effective_candidates())
        else:
            yield route


def test_setup_qr_status_route_is_async(tmp_path):
    app = create_app(config=_config(tmp_path))
    matches = [
        route
        for route in _effective_routes(app.routes)
        if getattr(route, "path", None) == "/setup/api/login/qr/{account}/{login_id}"
    ]
    assert len(matches) == 1
    route = matches[0]
    assert "GET" in (getattr(route, "methods", None) or set())
    assert inspect.iscoroutinefunction(route.endpoint), "qr_status route event loop içinde async çalışmalı"


def test_setup_page_route_html_and_disabled_redirect(tmp_path):
    config = _config(tmp_path)
    enabled_app = create_app(config=config)
    enabled_app.state.setup_enabled = True
    enabled_app.state.setup_token = "tok"
    client = TestClient(enabled_app)

    resp = client.get("/setup")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert "TG AI Panel — Kurulum" in resp.text

    closed_app = create_app(config=config)
    closed_app.state.setup_enabled = False
    closed_response = TestClient(closed_app).get("/setup", follow_redirects=False)
    assert closed_response.status_code in (302, 303, 307)
    assert closed_response.headers["location"] == "/docs"


def test_setup_routes_not_in_openapi_and_counts_unchanged(tmp_path):
    config = _config(tmp_path)
    app = create_app(config=config)
    schema = app.openapi()
    paths = schema["paths"]

    assert not any(path.startswith("/setup") for path in paths)
    assert "/v1/health" in paths

    http_methods = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
    operation_count = sum(
        1
        for item in paths.values()
        if isinstance(item, dict)
        for method in item
        if method.lower() in http_methods
    )
    assert len(paths) == 40
    assert operation_count == 46
