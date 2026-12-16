"""Albüm / çoklu dosya job'ı ucu (§19)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import album_service
from ..schemas.album import AlbumRequest
from ..schemas.common import JOB_ERROR_RESPONSES
from ..schemas.job import JobEnvelope

router = APIRouter()


@router.post(
    "/albums",
    status_code=202,
    response_model=JobEnvelope,
    tags=["albums"],
    summary="Albüm / çoklu dosya gönder (1..10 öğe; aynı medya sınıfı tek grupta birleşir, karışık sınıf ayrı ardışık koşulara bölünür (§19.1); 202; idempotent replay 200; `kind=album`)",
    responses={
        200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
        **JOB_ERROR_RESPONSES,
    },
)
async def create_album(body: AlbumRequest, request: Request) -> JSONResponse:
    config, repos, manager, worker = components(request)
    job, replayed = await album_service.create_album(config, repos, manager, worker, body)
    if replayed:
        return ok(request, job, status_code=200, headers={"X-Idempotent-Replay": "true"})
    return ok(request, job, status_code=202)
