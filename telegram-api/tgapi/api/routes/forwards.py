"""Mesaj iletme (forward) ucu (§18)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import forward_service
from ..schemas.common import JOB_ERROR_RESPONSES
from ..schemas.forward import BulkForwardEnvelope, BulkForwardRequest, ForwardRequest
from ..schemas.job import JobEnvelope

router = APIRouter()


@router.post(
    "/forward",
    status_code=202,
    response_model=JobEnvelope,
    tags=["forward"],
    summary="Mesajı Telegram forward'ı olarak ilet (202; idempotent replay 200; `kind=forward`)",
    responses={
        200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
        **JOB_ERROR_RESPONSES,
    },
)
async def create_forward(body: ForwardRequest, request: Request) -> JSONResponse:
    _config, repos, manager, worker = components(request)
    job, replayed = await forward_service.create_forward(repos, manager, worker, body)
    if replayed:
        return ok(request, job, status_code=200, headers={"X-Idempotent-Replay": "true"})
    return ok(request, job, status_code=202)


@router.post(
    "/forward/bulk",
    status_code=202,
    response_model=BulkForwardEnvelope,
    tags=["forward"],
    summary="Toplu forward (1..50 öğe; her öğe `kind=forward` job'ı; 202; tümü replay ise 200; öğe bazlı idempotency)",
    responses={
        200: {
            "model": BulkForwardEnvelope,
            "description": "Tüm öğeler idempotent replay: mevcut job'lar (X-Idempotent-Replay: true)",
        },
        **JOB_ERROR_RESPONSES,
    },
)
async def create_bulk_forward(body: BulkForwardRequest, request: Request) -> JSONResponse:
    _config, repos, manager, worker = components(request)
    data, all_replayed = await forward_service.create_bulk_forward(repos, manager, worker, body)
    if all_replayed:
        return ok(request, data, status_code=200, headers={"X-Idempotent-Replay": "true"})
    return ok(request, data, status_code=202)
