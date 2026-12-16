"""Canlı `/openapi.json` ile `docs/openapi.json` anlık görüntüsünün tam eşitlik testi.

Test, mevcut sunucuya (ör. 8099) veya gerçek `data/`/`.env`/session dosyalarına dokunmaz:
`tmp_path` altında izole bir veri dizini + minimal accounts dosyası üretir, boş bir TCP
portunda kendi `uvicorn tgapi.main:app` alt sürecini başlatır, `/v1/health` hazır olunca
`GET /openapi.json` alır ve canonical JSON (`sort_keys=True, ensure_ascii=False`) olarak
depodaki `docs/openapi.json` ile karşılaştırır. Alt süreç `finally` içinde sonlandırılır.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

API_ROOT = Path(__file__).resolve().parent.parent
DOCS_OPENAPI = API_ROOT / "docs" / "openapi.json"
ACCOUNTS = "snapshot"

READY_TIMEOUT_S = 20.0
STOP_TIMEOUT_S = 10.0
LOG_TAIL_CHARS = 8000

pytestmark = [pytest.mark.integration]


def _python_executable() -> str:
    """Tercihen proje venv Python'u, yoksa çalışan yorumlayıcı."""
    venv_python = API_ROOT / ".venv" / "bin" / "python"
    if venv_python.is_file() and os.access(venv_python, os.X_OK):
        return str(venv_python)
    return sys.executable


def _read_log_tail(log_path: Path) -> str:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"<server log okunamadı: {exc}>"
    text = text.strip()
    if not text:
        return "<server log boş>"
    if len(text) > LOG_TAIL_CHARS:
        return "…(kısaltıldı)…\n" + text[-LOG_TAIL_CHARS:]
    return text


def _first_json_diff(expected: Any, actual: Any, path: str = "$") -> str | None:
    """İki JSON değeri arasındaki ilk yapısal farkı okunabilir biçimde döndürür."""

    def show(value: Any) -> str:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        return text if len(text) <= 300 else text[:300] + "…"

    if type(expected) is not type(actual):
        return f"{path}: tür farkı (docs={type(expected).__name__}, live={type(actual).__name__})"

    if isinstance(expected, dict):
        expected_keys = set(expected)
        actual_keys = set(actual)
        missing = sorted(expected_keys - actual_keys)
        extra = sorted(actual_keys - expected_keys)
        if missing:
            return f"{path}: canlı şemada eksik anahtar {missing[0]!r} (docs={show(expected[missing[0]])})"
        if extra:
            return f"{path}: canlı şemada fazla anahtar {extra[0]!r} (live={show(actual[extra[0]])})"
        for key in sorted(expected_keys):
            diff = _first_json_diff(expected[key], actual[key], f"{path}[{key!r}]")
            if diff is not None:
                return diff
        return None

    if isinstance(expected, list):
        if len(expected) != len(actual):
            return f"{path}: liste uzunluğu farkı (docs={len(expected)}, live={len(actual)})"
        for index, (left, right) in enumerate(zip(expected, actual)):
            diff = _first_json_diff(left, right, f"{path}[{index}]")
            if diff is not None:
                return diff
        return None

    if expected != actual:
        return f"{path}: değer farkı (docs={show(expected)}, live={show(actual)})"
    return None


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def test_openapi_json_matches_docs_snapshot(tmp_path: Path) -> None:
    """İzole alt süreçteki canlı `/openapi.json`, `docs/openapi.json` ile birebir aynı olmalı."""
    docs_payload = json.loads(DOCS_OPENAPI.read_text(encoding="utf-8"))

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    accounts_file = tmp_path / "accounts.json"
    accounts_file.write_text(
        json.dumps(
            {
                "default_account": ACCOUNTS,
                "accounts": {
                    ACCOUNTS: {
                        "label": "OpenAPI snapshot test hesabı",
                        "session": str(tmp_path / "sessions" / ACCOUNTS),
                    }
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    env_file = tmp_path / "nonexistent.env"

    # Port TOCTOU yarışını önlemek için socket'i bind+listen edip açık tutarız ve
    # uvicorn'a `--fd` + `pass_fds` ile aynı socket'i devrederiz; parent kopyası
    # Popen sonrasında kapanır, çocuk süreç kapanana dek port sabit kalır.
    listen_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listen_sock.bind(("127.0.0.1", 0))
        listen_sock.listen(16)
        port = int(listen_sock.getsockname()[1])
        base_url = f"http://127.0.0.1:{port}"
        socket_fd = listen_sock.fileno()

        env = os.environ.copy()
        existing_pythonpath = env.get("PYTHONPATH", "")
        env.update(
            {
                "TGAPI_DATA_DIR": str(data_dir),
                "TGAPI_API_KEY": "test-openapi-key",
                "TGAPI_ACCOUNTS_FILE": str(accounts_file),
                "TGAPI_ENV_FILE": str(env_file),
                "TGAPI_ALLOWED_ROOTS": str(tmp_path),
                "PYTHONPATH": str(API_ROOT)
                + (os.pathsep + existing_pythonpath if existing_pythonpath else ""),
                # Gerçek Telegram kimlik bilgileri miras alınmasın (bağlantı zaten kurulmaz).
                "TG_API_ID": "",
                "TG_API_HASH": "",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        )

        log_path = tmp_path / "uvicorn.log"
        log_file = log_path.open("wb")
        try:
            proc = subprocess.Popen(
                [
                    _python_executable(),
                    "-m",
                    "uvicorn",
                    "tgapi.main:app",
                    "--fd",
                    str(socket_fd),
                ],
                cwd=str(API_ROOT),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                pass_fds=(socket_fd,),
            )
        except BaseException:
            log_file.close()
            raise
    finally:
        # Popen başarılıysa çocuk kendi kopyasını kullanır; başarısızsa da FD sızmaz.
        listen_sock.close()

    def failure(message: str) -> AssertionError:
        return AssertionError(f"{message}\n\n--- uvicorn log (son bölüm) ---\n{_read_log_tail(log_path)}")

    try:
        # /v1/health hazır olana kadar bekle; süreç erken ölürse hemen raporla.
        deadline = time.monotonic() + READY_TIMEOUT_S
        last_error = "denenmedi"
        ready = False
        with httpx.Client(base_url=base_url, trust_env=False, timeout=2.0) as client:
            while True:
                returncode = proc.poll()
                if returncode is not None:
                    raise failure(
                        f"Uvicorn alt süreci başlamadan sonlandı (exit={returncode}); port={port}"
                    )
                try:
                    health = client.get("/v1/health")
                    if health.status_code == 200:
                        try:
                            body = health.json()
                        except ValueError:
                            last_error = f"health 200 ama JSON değil: {health.text[:120]!r}"
                        else:
                            if isinstance(body, dict) and body.get("ok") is True:
                                ready = True
                                break
                            last_error = f"health 200 ama beklenen zarf değil: {health.text[:160]!r}"
                    else:
                        last_error = f"health HTTP {health.status_code}"
                except httpx.HTTPError as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.2)

            if not ready:
                raise failure(
                    f"İzole sunucu {base_url} üzerinde {READY_TIMEOUT_S:.0f} sn içinde hazır olmadı "
                    f"(son durum: {last_error})"
                )

            response = client.get("/openapi.json")
            if response.status_code != 200:
                raise failure(
                    f"GET /openapi.json beklenen 200 değil: HTTP {response.status_code}; "
                    f"gövde={response.text[:300]!r}"
                )
            try:
                live_payload = response.json()
            except ValueError as exc:
                raise failure(f"GET /openapi.json geçerli JSON değil: {exc}") from exc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=STOP_TIMEOUT_S)
                except subprocess.TimeoutExpired:
                    pass
        else:
            try:
                proc.wait(timeout=STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                pass
        log_file.close()

    docs_canonical = _canonical(docs_payload)
    live_canonical = _canonical(live_payload)
    if docs_canonical != live_canonical:
        first_diff = _first_json_diff(docs_payload, live_payload) or "yapısal fark bulunamadı"
        prefix_len = 0
        for left, right in zip(docs_canonical, live_canonical):
            if left != right:
                break
            prefix_len += 1
        compact_snippet = (
            f"canonical ilk fark karakteri: docs[{prefix_len}], "
            f"docs={docs_canonical[max(0, prefix_len - 60):prefix_len + 140]!r}, "
            f"live={live_canonical[max(0, prefix_len - 60):prefix_len + 140]!r}"
        )
        raise failure(
            "Canlı GET /openapi.json ile docs/openapi.json eşleşmiyor.\n"
            f"İlk yapısal fark: {first_diff}\n{compact_snippet}\n"
            f"(docs uzunluk={len(docs_canonical)}, live uzunluk={len(live_canonical)})"
        )

    assert live_payload == docs_payload
