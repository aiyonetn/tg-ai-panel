"""İlk kurulum web ekranı uçları (`/setup`, `/setup/api/*`).

Bu router API anahtarı istemez; `/setup/api/*` uçları `X-Setup-Token` başlığı ile
korumalıdır. Tüm route'lar `include_in_schema=False` olduğundan OpenAPI şemasına
(40 path / 46 işlem) dahil olmaz. Gerçek `/v1` auth davranışı değişmez.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from ...app.dependencies import ok
from ...domain.errors import ApiError
from ...services import account_service, setup_service
from ..schemas.setup import (
    SetupAccountRequest,
    SetupCompleteRequest,
    SetupQrStartRequest,
    SetupSendCodeRequest,
    SetupSettingsRequest,
    SetupVerifyRequest,
)

router = APIRouter(include_in_schema=False)

_STATIC_SETUP_HTML = Path(__file__).resolve().parents[2] / "static" / "setup.html"


def _require_setup_token(request: Request) -> None:
    """Setup API kapısı: kapalıysa 404, token yok/yanlışsa 403."""
    setup_service.verify_setup_token(request.app.state, request.headers.get("X-Setup-Token"))


api_router = APIRouter(
    prefix="/setup/api",
    include_in_schema=False,
    dependencies=[Depends(_require_setup_token)],
)


def _config_manager(request: Request) -> tuple[Any, Any]:
    config = getattr(request.app.state, "config", None)
    manager = getattr(request.app.state, "manager", None)
    if config is None:
        raise ApiError("INTERNAL", "Sunucu yapılandırması hazır değil.", 503)
    if manager is None:
        raise ApiError("INTERNAL", "Hesap yöneticisi hazır değil.", 503)
    return config, manager


@router.get("/setup", include_in_schema=False)
def setup_page(request: Request) -> Response:
    """Kurulum HTML sayfası; setup kapalıysa `/docs`'a yönlendirir."""
    if not bool(getattr(request.app.state, "setup_enabled", False)):
        return RedirectResponse(url="/docs", status_code=307)
    try:
        html = _STATIC_SETUP_HTML.read_text(encoding="utf-8")
    except OSError as exc:
        raise ApiError("INTERNAL", "Kurulum sayfası yüklenemedi.", 503) from exc
    return Response(content=html, media_type="text/html; charset=utf-8")


@api_router.get("/status", include_in_schema=False)
def setup_status(request: Request) -> JSONResponse:
    """Sırsız kurulum durumu (api_hash/api_key/token değerleri dönmez)."""
    config = getattr(request.app.state, "config", None)
    manager = getattr(request.app.state, "manager", None)
    if config is None:
        raise ApiError("INTERNAL", "Sunucu yapılandırması hazır değil.", 503)
    return ok(request, setup_service.setup_status(config, manager, request.app.state))


@api_router.post("/settings", include_in_schema=False)
def setup_settings(request: Request, body: SetupSettingsRequest = Body(...)) -> JSONResponse:
    """API ID/Hash (ve isteğe bağlı API anahtarı) ayarlarını atomik kaydeder."""
    config, manager = _config_manager(request)
    data = setup_service.apply_settings(
        config,
        manager,
        api_id=body.api_id,
        api_hash=body.api_hash,
        api_key=body.api_key,
    )
    return ok(request, data)


@api_router.post("/account", include_in_schema=False)
def setup_account(request: Request, body: SetupAccountRequest = Body(...)) -> JSONResponse:
    """Hesabı config'e ekler (session varsayılanı `data_dir/sessions/<id>`)."""
    _config, manager = _config_manager(request)
    data = account_service.add_account(
        manager,
        account_id=body.id,
        label=body.label,
    )
    return ok(request, data)


@api_router.post("/login/send-code", include_in_schema=False)
async def setup_login_send_code(
    request: Request,
    body: SetupSendCodeRequest = Body(...),
) -> JSONResponse:
    """Login doğrulama kodu gönderir; `phone_code_hash` yanıtta dönmez."""
    _config, manager = _config_manager(request)
    data = await account_service.send_code(manager, body.account, body.phone)
    safe = {"account": data.get("account", body.account) if isinstance(data, dict) else body.account}
    return ok(request, safe)


@api_router.post("/login/verify", include_in_schema=False)
async def setup_login_verify(
    request: Request,
    body: SetupVerifyRequest = Body(...),
) -> JSONResponse:
    """Kodu (ve gerekirse 2FA şifresini) doğrular; kullanıcı özetini döner."""
    _config, manager = _config_manager(request)
    data = await account_service.verify_code(manager, body.account, body.code, body.password)
    return ok(request, data)


@api_router.post("/login/qr/start", include_in_schema=False)
async def setup_login_qr_start(
    request: Request,
    body: SetupQrStartRequest = Body(...),
) -> JSONResponse:
    """QR login başlatır; `login_id`, `url`, `expires_at` döner."""
    _config, manager = _config_manager(request)
    data = await account_service.start_qr(manager, body.account)
    return ok(request, data)


@api_router.get("/login/qr/{account}/{login_id}", include_in_schema=False)
async def setup_login_qr_status(account: str, login_id: str, request: Request) -> JSONResponse:
    """QR login durumu (pending|authorized|expired|error); event loop içinde çalışır."""
    _config, manager = _config_manager(request)
    data = account_service.qr_status(manager, account, login_id)
    return ok(request, data)


@api_router.post("/complete", include_in_schema=False)
async def setup_complete(
    request: Request,
    body: SetupCompleteRequest | None = Body(default=None),
) -> JSONResponse:
    """Yetkili hesabı doğrular, kurulumu kapatır ve API anahtarını döner."""
    config, manager = _config_manager(request)
    account = body.account if body is not None else None
    data = await setup_service.complete_setup(
        request.app.state,
        config,
        manager,
        account=account,
    )
    return ok(request, data)


router.include_router(api_router)
