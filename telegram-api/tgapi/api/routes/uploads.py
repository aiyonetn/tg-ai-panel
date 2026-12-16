"""Upload uçları: job oluşturma ve mükerrer ön kontrol."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import upload_service
from ..schemas.job import JobEnvelope
from ..schemas.precheck import PrecheckEnvelope, PrecheckRequest
from ..schemas.upload import UploadRequest
from ..schemas.common import JOB_ERROR_RESPONSES

router = APIRouter()


@router.post(
    "/uploads",
    status_code=202,
    response_model=JobEnvelope,
    tags=["uploads"],
    summary="Upload job'ı oluştur (202; idempotent replay 200)",
    responses={
        200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
        **JOB_ERROR_RESPONSES,
    },
)
async def create_upload(body: UploadRequest, request: Request) -> JSONResponse:
    config, repos, manager, worker = components(request)
    job, replayed = await upload_service.create_upload(config, repos, manager, worker, body)
    if replayed:
        return ok(request, job, status_code=200, headers={"X-Idempotent-Replay": "true"})
    return ok(request, job, status_code=202)


@router.post(
    "/uploads/precheck",
    response_model=PrecheckEnvelope,
    tags=["uploads"],
    summary="Mükerrer yükleme ön kontrolü (senkron, salt okunur; job oluşturmaz, mesaj göndermez)",
    responses=JOB_ERROR_RESPONSES,
)
async def precheck_upload(body: PrecheckRequest, request: Request) -> JSONResponse:
    config, repos, manager, _worker = components(request)
    data = await upload_service.precheck_upload(config, repos, manager, body)
    return ok(request, data)
