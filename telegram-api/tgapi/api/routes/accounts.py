"""Hesap uçları: liste, profil, ekleme/kaldırma ve canlı durum."""
from __future__ import annotations

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import account_service
from ..schemas.account import (
    AccountCreateEnvelope,
    AccountCreateRequest,
    AccountRemoveEnvelope,
    AccountRemoveRequest,
    AccountStatusEnvelope,
)
from ..schemas.common import AccountProfileEnvelope, AccountsEnvelope, JOB_ERROR_RESPONSES

router = APIRouter()


@router.get(
    "/accounts",
    response_model=AccountsEnvelope,
    tags=["accounts"],
    summary="Tanımlı hesapları listele",
    responses=JOB_ERROR_RESPONSES,
)
async def list_accounts(request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    return ok(request, account_service.list_accounts(manager))


@router.post(
    "/accounts",
    status_code=201,
    response_model=AccountCreateEnvelope,
    tags=["accounts"],
    summary="Yeni hesap ekle (config'e atomik yazar; api_hash yanıtta dönmez)",
    responses=JOB_ERROR_RESPONSES,
)
async def create_account(request: Request, body: AccountCreateRequest = Body(...)) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = account_service.add_account(
        manager,
        account_id=body.id,
        label=body.label,
        session=body.session,
        api_id=body.api_id,
        api_hash=body.api_hash,
    )
    return ok(request, data, status_code=201)


@router.get(
    "/accounts/{account}",
    response_model=AccountProfileEnvelope,
    tags=["accounts"],
    summary="Hesap profili (bağlanır, get_me)",
    responses=JOB_ERROR_RESPONSES,
)
async def get_account(account: str, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    return ok(request, await account_service.get_profile(manager, account))


@router.post(
    "/accounts/{account}/remove",
    response_model=AccountRemoveEnvelope,
    tags=["accounts"],
    summary="Hesabı config'den kaldır (DELETE yok; aktif client kapatılır)",
    responses=JOB_ERROR_RESPONSES,
)
async def remove_account(
    account: str,
    request: Request,
    body: AccountRemoveRequest | None = Body(default=None),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    delete_session = bool(body.delete_session) if body is not None else False
    data = await account_service.remove_account(manager, account, delete_session=delete_session)
    return ok(request, data)


@router.get(
    "/accounts/{account}/status",
    response_model=AccountStatusEnvelope,
    tags=["accounts"],
    summary="Canlı hesap durumu (session, yetki, bağlantı; 500 üretmez)",
    responses=JOB_ERROR_RESPONSES,
)
async def account_status(account: str, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    return ok(request, await account_service.status(manager, account))
