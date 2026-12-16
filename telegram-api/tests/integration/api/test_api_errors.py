"""Canlı API: OpenAPI, dokümanlar, bilinmeyen yol/metot, hata zarfı, path güvenliği.

Kural: path güvenliği testleri `dry_run=true` kullanır; böylece doğrulama kaçsa bile
`me` dışına veya herhangi bir yere mesaj gitmez.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from qa_helpers import assert_error, assert_ok

pytestmark = [pytest.mark.integration]

REQUIRED_GET_PATHS = [
    "/v1/health",
    "/v1/accounts",
    "/v1/accounts/{account}",
    "/v1/accounts/{account}/status",
    "/v1/accounts/{account}/login/qr/{login_id}",
    "/v1/jobs",
    "/v1/jobs/{job_id}",
    "/v1/jobs/{job_id}/wait",
    "/v1/chats",
    "/v1/chats/{chat}",
    "/v1/chats/{chat}/participants",
    "/v1/messages",
]
REQUIRED_POST_PATHS = [
    "/v1/accounts",
    "/v1/accounts/{account}/remove",
    "/v1/accounts/{account}/login/send-code",
    "/v1/accounts/{account}/login/verify",
    "/v1/accounts/{account}/login/qr/start",
    "/v1/accounts/{account}/logout",
    "/v1/uploads",
    "/v1/messages",
    "/v1/messages/edit",
    "/v1/messages/delete",
    "/v1/messages/react",
    "/v1/chats/join",
    "/v1/chats/leave",
    "/v1/chats/{chat}/invite",
    "/v1/chats/{chat}/topics",
    "/v1/chats/{chat}/pin",
    "/v1/forward/bulk",
    "/v1/jobs/{job_id}/cancel",
    "/v1/jobs/{job_id}/retry",
]
REQUIRED_PATCH_PATHS = [
    "/v1/chats/{chat}/topics/{topic_id}",
]
HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")


# ---------------------------------------------------------------------------
# OpenAPI / dokümanlar
# ---------------------------------------------------------------------------
def test_openapi_json_valid_and_anonymous(http):
    resp = http.get("/openapi.json")
    assert resp.status_code == 200, f"/openapi.json HTTP {resp.status_code}"
    assert "json" in resp.headers.get("content-type", ""), f"content-type: {resp.headers.get('content-type')!r}"
    doc = resp.json()
    assert isinstance(doc, dict), "openapi.json dict değil"
    assert str(doc.get("openapi", "")).startswith("3."), f"openapi sürümü: {doc.get('openapi')!r}"
    info = doc.get("info") or {}
    assert info.get("title"), "info.title yok"
    assert info.get("version") == "0.1.0", f"info.version: {info.get('version')!r}"
    assert isinstance(doc.get("paths"), dict) and doc["paths"], "paths yok/boş"


def test_openapi_has_all_contract_paths_and_methods(http):
    doc = http.get("/openapi.json").json()
    paths = doc["paths"]
    for path in REQUIRED_GET_PATHS:
        assert path in paths, f"openapi'de eksik yol: {path} (mevcut: {sorted(paths)[:40]})"
        assert "get" in paths[path], f"{path} için GET yok: {sorted(paths[path])}"
    for path in REQUIRED_POST_PATHS:
        assert path in paths, f"openapi'de eksik yol: {path}"
        assert "post" in paths[path], f"{path} için POST yok: {sorted(paths[path])}"
    for path in REQUIRED_PATCH_PATHS:
        assert path in paths, f"openapi'de eksik yol: {path}"
        assert "patch" in paths[path], f"{path} için PATCH yok: {sorted(paths[path])}"


def test_openapi_has_no_delete_operations(http):
    """HTTP DELETE metodu yoktur; mesaj silme `POST /v1/messages/delete` ile yapılır."""
    doc = http.get("/openapi.json").json()
    deletes = []
    for path, ops in doc["paths"].items():
        if not isinstance(ops, dict):
            continue
        for method in ops:
            if method.lower() in ("delete", "delete_messages"):
                deletes.append(f"{method.upper()} {path}")
    assert not deletes, f"openapi'de HTTP DELETE operasyonu olmamalı: {deletes}"
    assert "post" in doc["paths"]["/v1/messages/delete"]


def test_openapi_security_scheme_and_requirements(http):
    doc = http.get("/openapi.json").json()
    schemes = (doc.get("components") or {}).get("securitySchemes") or {}
    assert isinstance(schemes, dict) and schemes, "components.securitySchemes yok/boş"
    scheme_names = set(schemes)
    # apiKey (X-API-Key) ve/veya HTTP Bearer tanımlı olmalı
    kinds = {s.get("type") for s in schemes.values() if isinstance(s, dict)}
    assert kinds & {"apiKey", "http"}, f"güvenlik şeması türü tanınmadı: {kinds!r} ({schemes})"
    for name, scheme in schemes.items():
        assert isinstance(scheme, dict), f"securityScheme {name} dict değil"
        if scheme.get("type") == "apiKey":
            assert scheme.get("in") == "header" and scheme.get("name"), f"apiKey şeması eksik: {scheme}"
    global_security = doc.get("security")
    paths = doc["paths"]
    for path, ops in paths.items():
        if not isinstance(ops, dict):
            continue
        for method, op in ops.items():
            if method.lower() not in HTTP_METHODS or not isinstance(op, dict):
                continue
            effective = op.get("security", global_security)
            if path == "/v1/health":
                assert not effective, f"/v1/health anahtarsız olmalı, security: {effective!r}"
            elif path.startswith("/v1/"):
                assert effective, f"{method.upper()} {path} için güvenlik şeması yok"
                for req in effective:
                    assert isinstance(req, dict) and req, f"{method.upper()} {path} security geçersiz: {req!r}"
                    for req_name in req:
                        assert req_name in scheme_names, (
                            f"{method.upper()} {path} bilinmeyen şemaya atıf yapıyor: {req_name!r}"
                        )


def test_docs_and_redoc_anonymous(http):
    resp = http.get("/docs")
    assert resp.status_code == 200, f"/docs HTTP {resp.status_code}"
    assert "html" in resp.headers.get("content-type", "").lower(), "/docs HTML değil"
    resp = http.get("/redoc")
    assert resp.status_code == 200, f"/redoc HTTP {resp.status_code}"


# ---------------------------------------------------------------------------
# Bilinmeyen yol / metot
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "path",
    ["/v1/qa-olmayan-yol", "/v1/accounts/test/extra", "/v1/jobs/job_x/unknown", "/qa-olmayan"],
)
def test_unknown_route_404_envelope(api, path):
    resp = api.get(path)
    assert resp.status_code == 404, f"{path} için 404 beklendi, gelen {resp.status_code}: {resp.text[:300]}"
    body = assert_error(resp, status=404, retryable=False)
    assert "NOT_FOUND" in body["error"]["code"], f"bilinmeyen yol error.code: {body['error']['code']!r}"


def test_unknown_route_without_auth_is_401_or_404_envelope(http):
    """Anahtarsız bilinmeyen yol: hangi katman önce çalışırsa çalışsın zarf geçerli olmalı."""
    resp = http.get("/v1/qa-olmayan-yol")
    assert resp.status_code in (401, 404), f"beklenmeyen durum: {resp.status_code}"
    body = assert_error(resp, status=(401, 404))
    assert body["ok"] is False


@pytest.mark.parametrize(
    "method,path",
    [
        ("DELETE", "/v1/uploads"),
        ("GET", "/v1/uploads"),
        ("POST", "/v1/health"),
        ("PUT", "/v1/health"),
        ("DELETE", "/v1/jobs/job_qa_x"),
        ("PATCH", "/v1/accounts/test"),
        ("DELETE", "/v1/messages"),
    ],
)
def test_method_not_allowed_405_envelope(api, method, path):
    resp = api.request(method, path, json={} if method in ("POST", "PUT", "PATCH") else None)
    assert resp.status_code == 405, (
        f"{method} {path} için 405 beklendi, gelen {resp.status_code}: {resp.text[:300]}"
    )
    assert_error(resp, status=405)


def test_error_response_request_id_header_echo(api):
    rid = "qa-err-0001"
    resp = api.get("/v1/accounts/qa-olmayan-hesap", headers={"X-Request-ID": rid})
    assert_error(resp, status=404, code="ACCOUNT_UNKNOWN")
    assert resp.json()["request_id"] == rid, "hata yanıtında X-Request-ID yankılanmadı"
    assert resp.headers.get("x-request-id") == rid


# ---------------------------------------------------------------------------
# Path güvenliği (POST /v1/uploads, dry_run=true)
# ---------------------------------------------------------------------------
def _upload_body(file_path, **extra):
    body = {"file_path": str(file_path), "target": "me", "dry_run": True}
    body.update(extra)
    return body


def test_path_etc_passwd_not_allowed(api):
    resp = api.post("/v1/uploads", json=_upload_body("/etc/passwd"))
    assert_error(resp, status=(400, 403), code="PATH_NOT_ALLOWED", retryable=False)


def test_path_traversal_not_allowed(api, tmp_dir):
    raw = f"{tmp_dir}/../../etc/passwd"
    resp = api.post("/v1/uploads", json=_upload_body(raw))
    assert_error(resp, status=(400, 403), code="PATH_NOT_ALLOWED", retryable=False)


def test_path_symlink_escape_not_allowed(api, tmp_dir):
    link = tmp_dir / "link_to_passwd.bin"
    if link.exists() or link.is_symlink():
        link.unlink()
    os.symlink("/etc/passwd", link)
    try:
        resp = api.post("/v1/uploads", json=_upload_body(link))
        assert_error(resp, status=(400, 403), code="PATH_NOT_ALLOWED", retryable=False)
    finally:
        link.unlink(missing_ok=True)


def test_path_outside_allowed_roots(api):
    """İzinli kökler (~ ve /tmp) dışındaki bir dosya: /etc/hostname -> PATH_NOT_ALLOWED."""
    resp = api.post("/v1/uploads", json=_upload_body("/etc/hostname"))
    assert_error(resp, status=(400, 403), code="PATH_NOT_ALLOWED", retryable=False)


def test_path_nonexistent_file_not_found(api, tmp_dir):
    resp = api.post("/v1/uploads", json=_upload_body(tmp_dir / "olmayan-dosya.bin"))
    assert_error(resp, status=400, code="FILE_NOT_FOUND", retryable=False)


def test_path_directory_rejected(api, tmp_dir):
    resp = api.post("/v1/uploads", json=_upload_body(tmp_dir))
    assert_error(resp, status=(400, 422), code="VALIDATION_ERROR", retryable=False)


def test_path_relative_rejected(api):
    resp = api.post("/v1/uploads", json=_upload_body("etc/passwd"))
    assert_error(resp, status=(400, 422), codes=("VALIDATION_ERROR", "PATH_NOT_ALLOWED"), retryable=False)


def test_path_empty_file_rejected(api, make_empty_file):
    resp = api.post("/v1/uploads", json=_upload_body(make_empty_file("bos.bin")))
    assert_error(resp, status=(400, 422), code="VALIDATION_ERROR", retryable=False)


def test_thumbnail_path_outside_allowed_roots_rejected(api, make_mp4):
    """thumbnail yol olarak verilirse izinli kök altında olmalı."""
    mp4 = make_mp4("thumb-guard.mp4")
    if mp4 is None:
        pytest.skip("ffmpeg yok; video/thumbnail testi atlandı")
    body = _upload_body(mp4, **{"as": "video", "thumbnail": "/etc/hostname"})
    resp = api.post("/v1/uploads", json=body)
    assert_error(resp, status=(400, 403), code="PATH_NOT_ALLOWED", retryable=False)
