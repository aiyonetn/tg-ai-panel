"""Job uçları: listeleme, detay, bekleme, iptal, retry."""
from __future__ import annotations

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import job_service
from ..schemas.common import JOB_ERROR_RESPONSES
from ..schemas.job import JobEnvelope, JobsEnvelope, RetryRequest, WaitEnvelope

router = APIRouter()


@router.get(
    "/jobs",
    response_model=JobsEnvelope,
    tags=["jobs"],
    summary="Job'ları listele (filtre: account, status, kind, limit, offset)",
    responses=JOB_ERROR_RESPONSES,
)
async def list_jobs(
    request: Request,
    account: str | None = Query(default=None, description="Hesap id'si filtresi."),
    status: str | None = Query(default=None, description="Durum filtresi: queued|running|uploading|sending|done|failed|canceled."),
    kind: str | None = Query(default=None, description="Tür filtresi: upload|send_message|download|forward|album."),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> JSONResponse:
    _config, repos, _manager, _worker = components(request)
    data = job_service.list_jobs(
        repos, account=account, status=status, kind=kind, limit=limit, offset=offset
    )
    return ok(request, data)


@router.get(
    "/jobs/{job_id}",
    response_model=JobEnvelope,
    tags=["jobs"],
    summary="Job durumunu getir",
    responses=JOB_ERROR_RESPONSES,
)
async def get_job(job_id: str, request: Request) -> JSONResponse:
    _config, repos, _manager, _worker = components(request)
    return ok(request, job_service.get_job(repos, job_id))


@router.get(
    "/jobs/{job_id}/wait",
    response_model=WaitEnvelope,
    tags=["jobs"],
    summary="Job terminal olana kadar bekle (timeout işi başarısız yapmaz)",
    responses=JOB_ERROR_RESPONSES,
)
async def wait_job(
    job_id: str,
    request: Request,
    timeout_seconds: float = Query(default=60.0, ge=0, le=600, description="0..600 sn; varsayılan 60."),
) -> JSONResponse:
    _config, repos, _manager, worker = components(request)
    data = await job_service.wait_job(repos, worker, job_id, timeout_seconds)
    return ok(request, data)


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=JobEnvelope,
    tags=["jobs"],
    summary="Job'ı iptal et (queued → anında; aktif → parça bitince; mesaj gönderilmez)",
    responses=JOB_ERROR_RESPONSES,
)
async def cancel_job(job_id: str, request: Request) -> JSONResponse:
    _config, repos, _manager, worker = components(request)
    job = await job_service.cancel_job(repos, worker, job_id)
    return ok(request, job, status_code=200)


@router.post(
    "/jobs/{job_id}/retry",
    status_code=202,
    response_model=JobEnvelope,
    tags=["jobs"],
    summary="failed/canceled job için aynı istekle yeni job oluştur",
    responses={
        200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut retry job'ı"},
        **JOB_ERROR_RESPONSES,
    },
)
async def retry_job(
    job_id: str,
    request: Request,
    body: RetryRequest | None = Body(default=None),
) -> JSONResponse:
    _config, repos, _manager, worker = components(request)
    idempotency_key = body.idempotency_key if body is not None else None
    job, replayed = await job_service.retry_job(repos, worker, job_id, idempotency_key)
    if replayed:
        return ok(request, job, status_code=200, headers={"X-Idempotent-Replay": "true"})
    return ok(request, job, status_code=202)
