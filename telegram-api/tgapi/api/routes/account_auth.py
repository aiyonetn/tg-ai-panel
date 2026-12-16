"""Hesap kimlik doğrulama uçları: kod/2FA login, QR login, logout."""
from __future__ import annotations

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import account_service
from ..schemas.account import (
    LoginSendCodeEnvelope,
    LoginSendCodeRequest,
    LoginVerifyEnvelope,
    LoginVerifyRequest,
    LogoutEnvelope,
    QrStartEnvelope,
    QrStatusEnvelope,
)
from ..schemas.common import JOB_ERROR_RESPONSES

router = APIRouter()


@router.post(
    "/accounts/{account}/login/send-code",
    response_model=LoginSendCodeEnvelope,
    tags=["accounts"],
    summary="Login doğrulama kodu gönder (hash sunucuda kalır)",
    responses=JOB_ERROR_RESPONSES,
)
async def login_send_code(
    account: str,
    request: Request,
    body: LoginSendCodeRequest | None = Body(default=None),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    phone = body.phone if body is not None else None
    return ok(request, await account_service.send_code(manager, account, phone))


@router.post(
    "/accounts/{account}/login/verify",
    response_model=LoginVerifyEnvelope,
    tags=["accounts"],
    summary="Login kodunu doğrula (gerekirse 2FA şifresiyle)",
    responses=JOB_ERROR_RESPONSES,
)
async def login_verify(
    account: str,
    request: Request,
    body: LoginVerifyRequest = Body(...),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    return ok(
        request,
        await account_service.verify_code(manager, account, body.code, body.password),
    )


@router.post(
    "/accounts/{account}/login/qr/start",
    response_model=QrStartEnvelope,
    tags=["accounts"],
    summary="QR login başlat (arka plan task; login_id döner)",
    responses=JOB_ERROR_RESPONSES,
)
async def login_qr_start(account: str, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    return ok(request, await account_service.start_qr(manager, account))


@router.get(
    "/accounts/{account}/login/qr/{login_id}",
    response_model=QrStatusEnvelope,
    tags=["accounts"],
    summary="QR login durumu (pending|authorized|expired|error)",
    responses=JOB_ERROR_RESPONSES,
)
async def login_qr_status(account: str, login_id: str, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    return ok(request, account_service.qr_status(manager, account, login_id))


@router.post(
    "/accounts/{account}/logout",
    response_model=LogoutEnvelope,
    tags=["accounts"],
    summary="Telegram oturumundan çık (log_out; client ve session kilidi kapatılır)",
    responses=JOB_ERROR_RESPONSES,
)
async def logout(account: str, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    return ok(request, await account_service.logout(manager, account))
