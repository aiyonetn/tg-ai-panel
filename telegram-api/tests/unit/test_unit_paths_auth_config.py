"""Telegram'sız birim testleri: path güvenliği, auth, config (CONTRACT §3, §4, §4.4)."""
from __future__ import annotations

import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from tgapi.config import settings as config_mod
from tgapi.domain.errors import ApiError
from tgapi.security import auth as auth_mod
from tgapi.security import paths as paths_mod
from tgapi.security import request_ids

pytestmark = [pytest.mark.unit]


# ===========================================================================
# paths.py — izinli kök, resolve, symlink kaçışı
# ===========================================================================
def test_validate_file_path_valid_inside_root(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    target = allowed / "dosya.bin"
    target.write_bytes(b"abc")
    resolved = paths_mod.validate_file_path(str(target), [tmp_path])
    assert resolved == target.resolve()
    assert resolved.is_file()


def test_validate_file_path_root_itself_is_directory(tmp_path):
    """Kök dizinin kendisi dosya olarak verilirse dizin -> VALIDATION_ERROR."""
    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_file_path(str(tmp_path), [tmp_path])
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422


def test_validate_file_path_relative_rejected(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "goreli.bin").write_bytes(b"x")
    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_file_path("goreli.bin", [tmp_path])
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_validate_file_path_empty_rejected(raw):
    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_file_path(raw, [Path("/tmp")])
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422


def test_validate_file_path_etc_passwd_not_allowed(tmp_path):
    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_file_path("/etc/passwd", [tmp_path])
    err = excinfo.value
    assert err.code == "PATH_NOT_ALLOWED"
    assert err.status_code == 403
    assert err.retryable is False
    assert err.details and "allowed_roots" in err.details


def test_validate_file_path_traversal_resolved_and_rejected(tmp_path):
    raw = str(tmp_path) + "/" + "../" * 12 + "etc/passwd"
    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_file_path(raw, [tmp_path])
    assert excinfo.value.code == "PATH_NOT_ALLOWED", f"traversal engellenmeli: {excinfo.value.code}"


def test_validate_file_path_symlink_escape_rejected(tmp_path):
    link = tmp_path / "kacis_link.bin"
    os.symlink("/etc/passwd", link)
    try:
        with pytest.raises(ApiError) as excinfo:
            paths_mod.validate_file_path(str(link), [tmp_path])
        assert excinfo.value.code == "PATH_NOT_ALLOWED", "kök dışına işaret eden symlink reddedilmeli"
    finally:
        link.unlink(missing_ok=True)


def test_validate_file_path_symlink_inside_root_allowed(tmp_path):
    real = tmp_path / "gercek.bin"
    real.write_bytes(b"veri")
    link = tmp_path / "ic_link.bin"
    os.symlink(real, link)
    try:
        resolved = paths_mod.validate_file_path(str(link), [tmp_path])
        assert resolved == real.resolve(), "kök içindeki symlink çözümlenip kabul edilmeli"
    finally:
        link.unlink(missing_ok=True)


def test_validate_file_path_nonexistent_file_not_found(tmp_path):
    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_file_path(str(tmp_path / "olmayan.bin"), [tmp_path])
    assert excinfo.value.code == "FILE_NOT_FOUND"
    assert excinfo.value.status_code == 400


def test_validate_file_path_directory_rejected(tmp_path):
    sub = tmp_path / "alt_dizin"
    sub.mkdir()
    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_file_path(str(sub), [tmp_path])
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422


def test_validate_file_path_empty_file_rejected(tmp_path):
    empty = tmp_path / "bos.bin"
    empty.write_bytes(b"")
    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_file_path(str(empty), [tmp_path])
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422


def test_is_within_roots_prefix_trap(tmp_path):
    """`/tmp/qa_root_evil`, `/tmp/qa_root` altında sayılmamalı (path-component duyarlı)."""
    root = tmp_path / "qa_root"
    root.mkdir()
    evil = tmp_path / "qa_root_evil"
    evil.mkdir()
    file = evil / "x.bin"
    file.write_bytes(b"x")
    assert paths_mod.is_within_roots(file.resolve(), [root]) is False
    assert paths_mod.is_within_roots(file.resolve(), [root, evil]) is True
    assert paths_mod.is_within_roots(root.resolve(), [root]) is True, "kökün kendisi izinli sayılmalı"


def test_validate_thumbnail_path_rules(tmp_path):
    cover = tmp_path / "kapak.jpg"
    cover.write_bytes(b"\xff\xd8\xff\xe0x")
    assert paths_mod.validate_thumbnail_path(str(cover), [tmp_path]) == cover.resolve()

    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_thumbnail_path("/etc/hostname", [tmp_path])
    assert excinfo.value.code == "PATH_NOT_ALLOWED"

    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_thumbnail_path(str(tmp_path / "olmayan.jpg"), [tmp_path])
    assert excinfo.value.code == "FILE_NOT_FOUND"

    with pytest.raises(ApiError) as excinfo:
        paths_mod.validate_thumbnail_path("kapak.jpg", [tmp_path])
    assert excinfo.value.code == "VALIDATION_ERROR"


# ===========================================================================
# auth.py — anahtar çıkarma, sabit zamanlı doğrulama, request_id
# ===========================================================================
def test_sanitize_request_id_accepts_safe_values():
    for value in ("qa-req-0001", "req_ab12cd34", "abc.def-123", "A_" * 32):
        assert request_ids.sanitize_request_id(value) == value.strip(), f"güvenli değer reddedildi: {value!r}"
    assert request_ids.sanitize_request_id("  qa-1  ") == "qa-1", "baştaki/sondaki boşluk kırpılmalı"


@pytest.mark.parametrize(
    "raw",
    [
        "qa bad!<script>alert(1)</script>",
        "a" * 65,
        "satır\nsonu",
        "boşluk lu",
        "değer;rm -rf",
        "Türkçe-ğ",
        "",
        None,
    ],
)
def test_sanitize_request_id_rejects_unsafe(raw):
    assert request_ids.sanitize_request_id(raw) is None, f"güvensiz değer kabul edildi: {raw!r}"


def test_generate_request_id_format_and_uniqueness():
    ids = {request_ids.generate_request_id() for _ in range(30)}
    assert len(ids) == 30, "request_id'ler benzersiz olmalı"
    for rid in ids:
        assert re.fullmatch(r"req_[0-9a-f]{8}", rid), f"request_id biçimi: {rid!r}"


def test_extract_api_keys():
    assert auth_mod.extract_api_keys({"X-API-Key": "k1"}) == ["k1"]
    assert auth_mod.extract_api_keys({"Authorization": "Bearer k2"}) == ["k2"]
    assert auth_mod.extract_api_keys({"Authorization": "bearer k3"}) == ["k3"], "bearer küçük harf kabul edilmeli"
    assert auth_mod.extract_api_keys({"x-api-key": "k4"}) == ["k4"], "başlık adı büyük/küçük harf duyarsız olmalı"
    assert auth_mod.extract_api_keys({"X-API-Key": "k1", "Authorization": "Bearer k2"}) == ["k1", "k2"]
    assert auth_mod.extract_api_keys({"Authorization": "Basic abc"}) == [], "Basic şeması API anahtarı sayılmamalı"
    assert auth_mod.extract_api_keys({"Authorization": "Bearer "}) == []
    assert auth_mod.extract_api_keys({"X-API-Key": "  k5  "}) == ["k5"]
    assert auth_mod.extract_api_keys({}) == []
    assert auth_mod.extract_api_keys(None) == []
    assert auth_mod.extract_api_keys({"X-API-Key": "k1", "Authorization": "Bearer k1"}) == ["k1", "k1"]


def test_verify_api_key_constant_time_compare():
    cfg = SimpleNamespace(api_key="gizli-anahtar-123")
    assert auth_mod.verify_api_key(cfg, "gizli-anahtar-123") is True
    assert auth_mod.verify_api_key(cfg, "gizli-anahtar-124") is False
    assert auth_mod.verify_api_key(cfg, "gizli-anahtar-12") is False
    assert auth_mod.verify_api_key(cfg, "GIZLI-ANAHTAR-123") is False
    assert auth_mod.verify_api_key(cfg, None) is False
    assert auth_mod.verify_api_key(cfg, "") is False
    assert auth_mod.verify_api_key(SimpleNamespace(api_key=""), "") is False
    assert auth_mod.verify_api_key("duz-anahtar", "duz-anahtar") is True, "düz string config de kabul edilmeli"


def _fake_request(headers, config):
    return SimpleNamespace(
        headers=headers,
        app=SimpleNamespace(state=SimpleNamespace(config=config)),
    )


def test_require_api_key_accepts_valid_x_api_key():
    cfg = SimpleNamespace(api_key="dogru-anahtar")
    assert auth_mod.require_api_key(_fake_request({"X-API-Key": "dogru-anahtar"}, cfg)) is None


def test_require_api_key_accepts_valid_bearer():
    cfg = SimpleNamespace(api_key="dogru-anahtar")
    assert auth_mod.require_api_key(_fake_request({"Authorization": "Bearer dogru-anahtar"}, cfg)) is None


def test_require_api_key_accepts_when_any_candidate_valid():
    cfg = SimpleNamespace(api_key="dogru-anahtar")
    req = _fake_request({"X-API-Key": "yanlis", "Authorization": "Bearer dogru-anahtar"}, cfg)
    assert auth_mod.require_api_key(req) is None


def test_require_api_key_missing_raises_unauthorized():
    cfg = SimpleNamespace(api_key="dogru-anahtar")
    with pytest.raises(ApiError) as excinfo:
        auth_mod.require_api_key(_fake_request({}, cfg))
    err = excinfo.value
    assert err.code == "UNAUTHORIZED"
    assert err.status_code == 401
    assert err.retryable is False


def test_require_api_key_wrong_raises_unauthorized():
    cfg = SimpleNamespace(api_key="dogru-anahtar")
    for headers in (
        {"X-API-Key": "yanlis"},
        {"Authorization": "Bearer yanlis"},
        {"Authorization": "Basic dogru-anahtar"},
        {"Authorization": "dogru-anahtar"},
        {"X-API-Key": ""},
    ):
        with pytest.raises(ApiError) as excinfo:
            auth_mod.require_api_key(_fake_request(headers, cfg))
        assert excinfo.value.code == "UNAUTHORIZED"
        assert excinfo.value.status_code == 401


# ===========================================================================
# config.py — env > .env > varsayılan, kümeler, anahtar üretimi
# ===========================================================================
def test_parse_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# yorum satırı\n"
        "TGAPI_API_KEY=duz-anahtar\n"
        'TGAPI_HOST="10.0.0.5"\n'
        "TGAPI_PORT='9001'\n"
        "TGAPI_ENV_FILE=/a=b/c\n"
        "\n"
        "BOZUK_SATIR\n"
        "TGAPI_ALLOWED_ROOTS=/tmp:/var/tmp\n",
        encoding="utf-8",
    )
    parsed = config_mod.parse_env_file(env)
    assert parsed["TGAPI_API_KEY"] == "duz-anahtar"
    assert parsed["TGAPI_HOST"] == "10.0.0.5", "çift tırnak soyulmalı"
    assert parsed["TGAPI_PORT"] == "9001", "tek tırnak soyulmalı"
    assert parsed["TGAPI_ENV_FILE"] == "/a=b/c", "değerdeki '=' korunmalı"
    assert parsed["TGAPI_ALLOWED_ROOTS"] == "/tmp:/var/tmp"
    assert "BOZUK_SATIR" not in parsed
    assert config_mod.parse_env_file(tmp_path / "yok.env") == {}


def test_int_value():
    assert config_mod._int_value("7", 1) == 7
    assert config_mod._int_value(" 12 ", 1) == 12
    assert config_mod._int_value("-3", 1) == -3
    assert config_mod._int_value("abc", 5) == 5
    assert config_mod._int_value(None, 5) == 5
    assert config_mod._int_value("", 5) == 5


_ENV_NAMES = (
    "TGAPI_API_KEY", "TGAPI_HOST", "TGAPI_PORT", "TGAPI_DATA_DIR", "TGAPI_ACCOUNTS_FILE",
    "TGAPI_ENV_FILE", "TGAPI_ALLOWED_ROOTS", "TGAPI_DEFAULT_CONCURRENCY",
    "TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT", "TGAPI_MAX_FLOOD_WAIT_S", "TG_API_ID", "TG_API_HASH",
)


def _clear_env(monkeypatch):
    for name in _ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def test_load_config_from_env_file_and_priority(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    tg_env = tmp_path / "tg.env"
    tg_env.write_text("TG_API_ID=12345\nTG_API_HASH=abcdef\n", encoding="utf-8")
    env_file = tmp_path / ".env"
    data_dir = tmp_path / "data"
    extra_root = tmp_path / "extra_root"
    env_file.write_text(
        "\n".join(
            [
                "# test .env",
                'TGAPI_API_KEY="file-key-123"',
                "TGAPI_HOST=10.0.0.1",
                "TGAPI_PORT=9000",
                f"TGAPI_DATA_DIR={data_dir}",
                f"TGAPI_ACCOUNTS_FILE={tmp_path / 'accounts.json'}",
                f"TGAPI_ENV_FILE={tg_env}",
                f"TGAPI_ALLOWED_ROOTS=/tmp:{extra_root}",
                "TGAPI_DEFAULT_CONCURRENCY=99",
                "TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT=0",
                "TGAPI_MAX_FLOOD_WAIT_S=30",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_mod, "APP_ENV_FILE", env_file)

    cfg = config_mod.load_config()
    assert cfg.api_key == "file-key-123"
    assert cfg.api_key_source == "env"
    assert cfg.host == "10.0.0.1"
    assert cfg.port == 9000
    assert cfg.data_dir == data_dir.resolve(), f"data_dir: {cfg.data_dir}"
    assert cfg.data_dir.is_dir(), "data_dir oluşturulmalı"
    assert cfg.tmp_dir == cfg.data_dir / "tmp" and cfg.tmp_dir.is_dir(), "data/tmp oluşturulmalı"
    assert cfg.accounts_file == (tmp_path / "accounts.json").resolve()
    assert cfg.env_file == tg_env
    assert cfg.allowed_roots == [Path("/tmp").resolve(), extra_root.resolve()], f"roots: {cfg.allowed_roots}"
    assert cfg.default_concurrency == 32, "99 -> 32'ye kırpılmalı"
    assert cfg.max_concurrent_jobs_per_account == 1, "0 -> 1'e çekilmeli"
    assert cfg.max_flood_wait_s == 30
    assert cfg.tg_api_id == "12345" and cfg.tg_api_hash == "abcdef", "TG_API_* TGAPI_ENV_FILE'den okunmalı"

    # Gerçek ortam değişkenleri .env'i ezer
    monkeypatch.setenv("TGAPI_API_KEY", "env-key-999")
    monkeypatch.setenv("TGAPI_PORT", "9999")
    monkeypatch.setenv("TG_API_ID", "env-id-777")
    monkeypatch.setenv("TGAPI_DEFAULT_CONCURRENCY", "4")
    monkeypatch.setenv("TGAPI_MAX_FLOOD_WAIT_S", "15")
    cfg2 = config_mod.load_config()
    assert cfg2.api_key == "env-key-999", "gerçek env > .env"
    assert cfg2.port == 9999
    assert cfg2.tg_api_id == "env-id-777", "gerçek env TG_API_ID > env dosyası"
    assert cfg2.tg_api_hash == "abcdef", "env'de olmayan TG_API_HASH env dosyasından gelmeli"
    assert cfg2.default_concurrency == 4
    assert cfg2.max_flood_wait_s == 15
    assert cfg2.host == "10.0.0.1", "env'de olmayan değer .env'den gelmeli"


def test_load_config_api_key_generation_and_file_fallback(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    empty_env = tmp_path / "bos.env"
    empty_env.write_text("", encoding="utf-8")
    monkeypatch.setattr(config_mod, "APP_ENV_FILE", empty_env)
    data_dir = tmp_path / "data_gen"
    monkeypatch.setenv("TGAPI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("TGAPI_ENV_FILE", str(tmp_path / "yok.env"))

    cfg = config_mod.load_config()
    assert cfg.api_key_source == "generated", f"anahtar kaynağı: {cfg.api_key_source}"
    assert re.fullmatch(r"tgapi_[0-9a-f]{48}", cfg.api_key), f"üretilen anahtar biçimi: {cfg.api_key!r}"
    key_file = data_dir / "api_key"
    assert key_file.is_file(), "üretilen anahtar data/api_key dosyasına yazılmalı"
    assert key_file.read_text(encoding="utf-8").strip() == cfg.api_key
    mode = key_file.stat().st_mode & 0o777
    assert mode == 0o600, f"api_key dosya izni 0600 olmalı: {oct(mode)}"
    # Varsayılanlar: host/port/roots/concurrency
    assert cfg.host == "127.0.0.1" and cfg.port == 8099
    assert cfg.default_concurrency == 8
    assert cfg.max_concurrent_jobs_per_account == 1
    assert cfg.max_flood_wait_s == 120
    assert cfg.allowed_roots == [Path.home().resolve()], "varsayılan izinli kök ~ olmalı"

    # İkinci çağrı: dosyadaki anahtar kullanılır, yeniden üretilmez
    cfg2 = config_mod.load_config()
    assert cfg2.api_key == cfg.api_key
    assert cfg2.api_key_source == "file", f"ikinci yükleme kaynağı: {cfg2.api_key_source}"


def test_config_version_and_project_root():
    assert config_mod.VERSION == "0.1.0"
    assert config_mod.PROJECT_ROOT.name == "telegram-api"
    assert (config_mod.PROJECT_ROOT / "CONTRACT.md").is_file()
