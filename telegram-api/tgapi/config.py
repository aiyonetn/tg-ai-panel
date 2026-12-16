"""Yapılandırma yükleme.

Öncelik: gerçek ortam değişkenleri > `telegram-api/.env` > varsayılanlar.
`TG_API_ID` / `TG_API_HASH` ayrıca `TGAPI_ENV_FILE` (vars. `~/telegram-user/.env`)
dosyasından okunur; gerçek ortam değişkeni her zaman önceliklidir.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
APP_ENV_FILE = PROJECT_ROOT / ".env"
VERSION = "0.1.0"


def parse_env_file(path: Path) -> dict[str, str]:
    """Basit `KEY=VALUE` .env ayrıştırıcı (tırnakları soyar, yorumları atlar)."""
    values: dict[str, str] = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return values
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _resolve_path(raw: str, base: Path) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = base / path
    return path


@dataclass
class Config:
    """Çalışma zamanı yapılandırması (tüm yollar mutlak)."""

    api_key: str
    host: str = "127.0.0.1"
    port: int = 8099
    data_dir: Path = PROJECT_ROOT / "data"
    accounts_file: Path = PROJECT_ROOT / "config" / "accounts.json"
    env_file: Path = Path.home() / "telegram-user" / ".env"
    allowed_roots: list[Path] = field(default_factory=lambda: [Path.home().resolve()])
    default_concurrency: int = 8
    max_concurrent_jobs_per_account: int = 1
    max_flood_wait_s: int = 120
    tg_api_id: str = ""
    tg_api_hash: str = ""
    project_root: Path = PROJECT_ROOT
    api_key_source: str = "env"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"


def _int_value(raw: str | None, default: int) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


def load_config() -> Config:
    """Ortam + `.env` dosyasından `Config` üretir; `data/` dizinlerini oluşturur."""
    env = os.environ
    file_vals = parse_env_file(APP_ENV_FILE)

    def get(name: str, default: str | None = None) -> str | None:
        if name in env and env[name] != "":
            return env[name]
        if name in file_vals:
            return file_vals[name]
        return default

    data_dir = _resolve_path(get("TGAPI_DATA_DIR", "data") or "data", PROJECT_ROOT)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "tmp").mkdir(parents=True, exist_ok=True)

    # API anahtarı: env/.env > data/api_key > üret (data/api_key'e yaz).
    api_key = (get("TGAPI_API_KEY", "") or "").strip()
    api_key_source = "env"
    if not api_key:
        key_file = data_dir / "api_key"
        if key_file.is_file():
            api_key = key_file.read_text(encoding="utf-8").strip()
            api_key_source = "file"
        if not api_key:
            api_key = "tgapi_" + secrets.token_hex(24)
            key_file.write_text(api_key + "\n", encoding="utf-8")
            try:
                key_file.chmod(0o600)
            except OSError:
                pass
            api_key_source = "generated"

    host = (get("TGAPI_HOST", "127.0.0.1") or "127.0.0.1").strip()
    port = _int_value(get("TGAPI_PORT", "8099"), 8099)

    accounts_file = _resolve_path(
        get("TGAPI_ACCOUNTS_FILE", "config/accounts.json") or "config/accounts.json",
        PROJECT_ROOT,
    )
    env_file = Path(get("TGAPI_ENV_FILE", str(Path.home() / "telegram-user" / ".env")) or "").expanduser()

    raw_roots = get("TGAPI_ALLOWED_ROOTS", "~") or "~"
    roots: list[Path] = []
    for part in raw_roots.split(":"):
        part = part.strip()
        if not part:
            continue
        try:
            resolved = Path(part).expanduser().resolve()
        except OSError:
            continue
        if resolved not in roots:
            roots.append(resolved)
    if not roots:
        roots = [Path.home().resolve()]

    default_concurrency = _int_value(get("TGAPI_DEFAULT_CONCURRENCY", "8"), 8)
    default_concurrency = min(max(default_concurrency, 1), 32)
    max_jobs = _int_value(get("TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT", "1"), 1)
    max_jobs = max(max_jobs, 1)
    max_flood_wait = _int_value(get("TGAPI_MAX_FLOOD_WAIT_S", "120"), 120)
    max_flood_wait = max(max_flood_wait, 0)

    # Telegram API kimlik bilgileri: gerçek env > TGAPI_ENV_FILE.
    tg_env = parse_env_file(env_file)
    tg_api_id = (env.get("TG_API_ID") or tg_env.get("TG_API_ID") or "").strip()
    tg_api_hash = (env.get("TG_API_HASH") or tg_env.get("TG_API_HASH") or "").strip()

    return Config(
        api_key=api_key,
        host=host,
        port=port,
        data_dir=data_dir,
        accounts_file=accounts_file,
        env_file=env_file,
        allowed_roots=roots,
        default_concurrency=default_concurrency,
        max_concurrent_jobs_per_account=max_jobs,
        max_flood_wait_s=max_flood_wait,
        tg_api_id=tg_api_id,
        tg_api_hash=tg_api_hash,
        api_key_source=api_key_source,
    )
