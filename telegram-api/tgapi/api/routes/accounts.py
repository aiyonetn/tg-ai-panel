"""Hesap uçları: liste ve profil."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import account_service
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
