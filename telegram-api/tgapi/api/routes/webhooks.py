"""Webhook uçları (§16): oluşturma, listeleme, güncelleme, test ve teslimat geçmişi."""
from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import webhook_service
from ..schemas.common import JOB_ERROR_RESPONSES
from ..schemas.webhook import (
    WebhookCreateEnvelope,
    WebhookCreateRequest,
    WebhookDeliveriesEnvelope,
    WebhookEnvelope,
    WebhookListEnvelope,
    WebhookTestEnvelope,
    WebhookUpdateRequest,
)

router = APIRouter()


@router.post(
    "/webhooks",
    status_code=201,
    response_model=WebhookCreateEnvelope,
    tags=["webhooks"],
    summary="Webhook kaydı oluştur (201; `secret` yalnız bu yanıtta düz döner; DELETE ucu yok)",
    responses=JOB_ERROR_RESPONSES,
)
async def create_webhook(body: WebhookCreateRequest, request: Request) -> JSONResponse:
    _config, repos, manager, _worker = components(request)
    return ok(request, webhook_service.create_webhook(repos, manager, body), status_code=201)


@router.get(
    "/webhooks",
    response_model=WebhookListEnvelope,
    tags=["webhooks"],
    summary="Webhook'ları listele (secret gizli; `secret_set: true`)",
    responses=JOB_ERROR_RESPONSES,
)
async def list_webhooks(request: Request) -> JSONResponse:
    _config, repos, _manager, _worker = components(request)
    return ok(request, webhook_service.list_webhooks(repos))


@router.get(
    "/webhooks/{webhook_id}",
    response_model=WebhookEnvelope,
    tags=["webhooks"],
    summary="Tek webhook getir (secret gizli)",
    responses=JOB_ERROR_RESPONSES,
)
async def get_webhook(webhook_id: str, request: Request) -> JSONResponse:
    _config, repos, _manager, _worker = components(request)
    return ok(request, webhook_service.get_webhook(repos, webhook_id))


@router.patch(
    "/webhooks/{webhook_id}",
    response_model=WebhookEnvelope,
    tags=["webhooks"],
    summary="Webhook güncelle (url/events/secret/account/enabled; `enabled:false` = devre dışı; DELETE yok)",
    responses=JOB_ERROR_RESPONSES,
)
async def update_webhook(webhook_id: str, body: WebhookUpdateRequest, request: Request) -> JSONResponse:
    _config, repos, manager, _worker = components(request)
    return ok(request, webhook_service.update_webhook(repos, manager, webhook_id, body))


@router.post(
    "/webhooks/{webhook_id}/test",
    response_model=WebhookTestEnvelope,
    tags=["webhooks"],
    summary="Kayıtlı URL'ye `webhook.test` POST'u at (tek deneme, 5 sn timeout; başarısız olsa da 200 + `delivered:false`)",
    responses=JOB_ERROR_RESPONSES,
)
async def test_webhook(webhook_id: str, request: Request) -> JSONResponse:
    _config, repos, _manager, _worker = components(request)
    data = await webhook_service.test_webhook(
        repos, webhook_id, getattr(request.app.state, "dispatcher", None)
    )
    return ok(request, data)


@router.get(
    "/webhooks/{webhook_id}/deliveries",
    response_model=WebhookDeliveriesEnvelope,
    tags=["webhooks"],
    summary="Webhook teslimat geçmişi (yeni → eski; limit 1..100, vars. 20)",
    responses=JOB_ERROR_RESPONSES,
)
async def list_webhook_deliveries(
    webhook_id: str,
    request: Request,
    limit: int = Query(default=20, ge=1, le=100, description="Teslimat sayısı (1..100)."),
) -> JSONResponse:
    _config, repos, _manager, _worker = components(request)
    return ok(request, webhook_service.list_deliveries(repos, webhook_id, limit=limit))
