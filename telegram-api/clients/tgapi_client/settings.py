"""Yapılandırma: `.env` / ortam değişkenleri ve sabitler."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Optional

__version__ = "0.1.0"
CLIENT_NAME = "tgapi-client"
DEFAULT_BASE_URL = "http://127.0.0.1:8099"

EXIT_OK = 0
EXIT_API_ERROR = 1
EXIT_USAGE = 2

TERMINAL_STATUSES = frozenset({"done", "failed", "canceled"})
#: `/v1/jobs/{id}/wait` için sunucunun izin verdiği en uzun tek bekleme (sn).
MAX_WAIT_CHUNK_S = 600
#: `--wait` döngüsünde tek bir `/wait` çağrısının süresi (sn).
DEFAULT_WAIT_CHUNK_S = 60

#: Proje kökü (`telegram-api/`): `.env` burada aranır.
_PROJECT_DIR = Path(__file__).resolve().parents[2]
_ENV_CACHE: Optional[Dict[str, str]] = None


def _parse_env_file(path: Path) -> Dict[str, str]:
    """Basit `.env` ayrıştırıcı: `KEY=VALUE`, `#` yorumları, tırnaklar."""
    values: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def dotenv_values() -> Dict[str, str]:
    """Proje `.env` (ve varsa çalışma dizini `.env`) değerlerini döndürür."""
    global _ENV_CACHE
    if _ENV_CACHE is not None:
        return _ENV_CACHE
    merged: Dict[str, str] = {}
    seen = set()
    # Önce çalışma dizini, sonra proje dizini: proje `.env`'i önceliklidir.
    for candidate in (Path.cwd() / ".env", _PROJECT_DIR / ".env"):
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        merged.update(_parse_env_file(resolved))
    _ENV_CACHE = merged
    return merged


def get_setting(name: str, default: Optional[str] = None) -> Optional[str]:
    """Ayarları sırayla ortam değişkeni → `.env` → varsayılan olarak okur."""
    env_value = os.environ.get(name)
    if env_value is not None and env_value.strip() != "":
        return env_value.strip()
    file_value = dotenv_values().get(name)
    if file_value is not None and file_value.strip() != "":
        return file_value.strip()
    return default
