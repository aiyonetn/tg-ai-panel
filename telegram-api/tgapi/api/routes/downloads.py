"""Medya indirme job'ı ucu (§15)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import download_service
from ..schemas.common import ErrorEnvelope, JOB_ERROR_RESPONSES
from ..schemas.download import DownloadRequest
from ..schemas.job import JobEnvelope

router = APIRouter()


@router.post(
    "/downloads",
    status_code=202,
    response_model=JobEnvelope,
    tags=["downloads"],
    summary="Medya indirme job'ı oluştur (202; idempotent replay 200; `kind=download`, durum `downloading`)",
    responses={
        200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
        403: {"model": ErrorEnvelope, "description": "İzin verilmeyen yol (PATH_NOT_ALLOWED)"},
        **JOB_ERROR_RESPONSES,
    },
)
async def create_download(body: DownloadRequest, request: Request) -> JSONResponse:
    config, repos, manager, worker = components(request)
    job, replayed = await download_service.create_download(config, repos, manager, worker, body)
    if replayed:
        return ok(request, job, status_code=200, headers={"X-Idempotent-Replay": "true"})
    return ok(request, job, status_code=202)
