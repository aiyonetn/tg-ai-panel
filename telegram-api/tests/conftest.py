"""pytest yapılandırması: canlı API adresi, API anahtarı, auth başlıkları, /tmp test dosyaları.

Kullanım:
    cd telegram-api && .venv/bin/python -m pytest tests -q

Env değişkenleri:
    TGAPI_TEST_URL   API adresi (vars. .env'deki TGAPI_HOST/TGAPI_PORT ya da http://127.0.0.1:8099)
    TGAPI_API_KEY    API anahtarı (yoksa .env'den okunur)
    TGAPI_WAIT_S     Sunucu yoksa health için beklenecek süre (vars. 8 sn)
    TGAPI_QA_TOKEN   Test mesajlarında kullanılacak benzersiz token (vars. otomatik)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest

TESTS_DIR = Path(__file__).resolve().parent
HELPERS_DIR = TESTS_DIR / "helpers"
REPO_ROOT = TESTS_DIR.parent
for _p in (str(HELPERS_DIR), str(TESTS_DIR), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from qa_helpers import assert_ok  # noqa: E402  (sys.path ayarından sonra)

DEFAULT_PORT = "8099"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_WAIT_S = "8"


def pytest_configure(config):
    config.addinivalue_line("markers", "unit: Telegram'sız birim testi (canlı server gerekmez)")
    config.addinivalue_line("markers", "integration: canlı API sunucusu gerektirir; server yoksa skip")


# ---------------------------------------------------------------------------
# .env / env okuma
# ---------------------------------------------------------------------------
def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


DOTENV: dict[str, str] = _parse_env_file(REPO_ROOT / ".env")


def env_value(name: str, default: str | None = None) -> str | None:
    """Gerçek ortam değişkeni > .env > varsayılan (CONTRACT §3)."""
    if name in os.environ and os.environ[name] != "":
        return os.environ[name]
    if name in DOTENV and DOTENV[name] != "":
        return DOTENV[name]
    return default


# ---------------------------------------------------------------------------
# Sunucu bekleme
# ---------------------------------------------------------------------------
def _probe_health(url: str) -> tuple[bool, str]:
    try:
        resp = httpx.get(url + "/v1/health", timeout=2.0)
    except Exception as exc:  # bağlantı yok / zaman aşımı
        return False, f"{type(exc).__name__}: {exc}"
    if resp.status_code != 200:
        return False, f"health HTTP {resp.status_code}"
    try:
        body = resp.json()
    except Exception:
        return False, f"health 200 ama JSON değil: {resp.text[:100]!r}"
    if not (isinstance(body, dict) and body.get("ok") is True and isinstance(body.get("data"), dict)):
        return False, f"health 200 ama zarf beklenmedik: {resp.text[:150]!r}"
    return True, "ok"


def _wait_for_server(url: str, timeout_s: float) -> tuple[bool, str]:
    deadline = time.time() + timeout_s
    last = "denenmedi"
    while True:
        ok, last = _probe_health(url)
        if ok:
            return True, last
        if time.time() >= deadline:
            return False, last
        time.sleep(0.5)


@pytest.fixture(scope="session")
def base_url() -> str:
    url = env_value("TGAPI_TEST_URL")
    if not url:
        host = env_value("TGAPI_HOST", DEFAULT_HOST)
        port = env_value("TGAPI_PORT", DEFAULT_PORT)
        url = f"http://{host}:{port}"
    return url.rstrip("/")


@pytest.fixture(scope="session")
def server_ready(base_url: str) -> dict:
    """Canlı server yoksa entegrasyon testlerini skip eder; varsa health zarfını döndürür."""
    wait_s = float(env_value("TGAPI_WAIT_S", DEFAULT_WAIT_S) or DEFAULT_WAIT_S)
    ok, info = _wait_for_server(base_url, wait_s)
    if not ok:
        pytest.skip(
            f"Canlı API sunucusu {base_url} adresinde yanıt vermiyor ({info}); "
            f"{wait_s:.0f} sn beklendi. Entegrasyon testleri atlandı (unit testler çalışır)."
        )
    resp = httpx.get(base_url + "/v1/health", timeout=5.0)
    return assert_ok(resp)


@pytest.fixture(scope="session")
def api_key() -> str:
    key = env_value("TGAPI_API_KEY")
    if not key:
        pytest.skip("TGAPI_API_KEY yok (ne ortamda ne .env'de); auth gerektiren testler atlandı")
    return key


@pytest.fixture(scope="session")
def run_token() -> str:
    """Bu QA koşusuna özel, caption'larda kullanılan güvenli token."""
    token = env_value("TGAPI_QA_TOKEN")
    if not token:
        token = f"qa{int(time.time()) % 100000:05d}{uuid.uuid4().hex[:4]}"
    return token


# ---------------------------------------------------------------------------
# HTTP istemcileri
# ---------------------------------------------------------------------------
def _make_client(base_url: str, headers: dict[str, str]) -> httpx.Client:
    return httpx.Client(
        base_url=base_url,
        headers={"Accept": "application/json", **headers},
        timeout=httpx.Timeout(90.0, connect=5.0),
    )


@pytest.fixture(scope="session")
def http(base_url: str, server_ready) -> httpx.Client:
    """Anahtarsız istemci (health, auth reddi, /openapi.json, /docs testleri)."""
    client = _make_client(base_url, {})
    yield client
    client.close()


@pytest.fixture(scope="session")
def api(base_url: str, server_ready, api_key: str) -> httpx.Client:
    """X-API-Key başlıklı yetkili istemci (varsayılan)."""
    client = _make_client(base_url, {"X-API-Key": api_key})
    yield client
    client.close()


@pytest.fixture(scope="session")
def bearer(base_url: str, server_ready, api_key: str) -> httpx.Client:
    """Authorization: Bearer başlıklı yetkili istemci."""
    client = _make_client(base_url, {"Authorization": f"Bearer {api_key}"})
    yield client
    client.close()


# ---------------------------------------------------------------------------
# /tmp test dosyaları
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def tmp_dir(run_token: str) -> Path:
    """İzinli kök /tmp altında koşuya özel dizin; test sonunda rm -rf."""
    path = Path("/tmp") / f"tgapi_qa_{run_token}"
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(scope="session")
def make_file(tmp_dir: Path, run_token: str):
    """Küçük gerçek dosya üretici: make_file("ad.bin", 2048) -> Path."""

    def _make(name: str, size: int = 2048, content: bytes | None = None) -> Path:
        assert 0 < size <= 1024 * 1024, "make_file yalnızca küçük dosyalar için (<=1 MiB)"
        path = tmp_dir / name
        if content is None:
            pattern = f"TGAPI QA {run_token} — Ğüşiöç 日本語 🚀\n".encode("utf-8")
            content = (pattern * (size // len(pattern) + 1))[:size]
        path.write_bytes(content[:size])
        return path

    return _make


@pytest.fixture(scope="session")
def make_empty_file(tmp_dir: Path):
    def _make(name: str = "empty.bin") -> Path:
        path = tmp_dir / name
        path.write_bytes(b"")
        return path

    return _make


@pytest.fixture(scope="session")
def make_sparse_file(tmp_dir: Path):
    """Sparse (delikli) büyük dosya: anında oluşur, diskte yer kaplamaz; içerik sıfır bayt."""

    def _make(name: str, size: int) -> Path:
        path = tmp_dir / name
        with open(path, "wb") as fh:
            fh.truncate(size)
        return path

    return _make


@pytest.fixture(scope="session")
def make_mp4(tmp_dir: Path):
    """ffmpeg ile küçük geçerli mp4 üretir; ffmpeg yoksa None döner (testler skip eder)."""
    cache: dict[str, Path] = {}

    def _make(name: str = "clip.mp4") -> Path | None:
        if name in cache:
            return cache[name]
        if shutil.which("ffmpeg") is None:
            return None
        path = tmp_dir / name
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0 or not path.is_file() or path.stat().st_size == 0:
            return None
        cache[name] = path
        return path

    return _make


@pytest.fixture(scope="session")
def make_garbage_mp4(tmp_dir: Path):
    """ffprobe'un reddedeceği, .mp4 uzantılı bozuk dosya."""

    def _make(name: str = "bozuk.mp4") -> Path:
        path = tmp_dir / name
        path.write_bytes(b"TGAPI QA bozuk video verisi; ffprobe bunu cozemez.\n" * 20)
        return path

    return _make
