"""Sağlık ucu (API anahtarı gerekmez)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import health_service
from ..schemas.common import HealthEnvelope

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthEnvelope,
    tags=["health"],
    summary="Sağlık durumu (API anahtarı gerekmez)",
)
async def health(request: Request) -> JSONResponse:
    config, repos, manager, _worker = components(request)
    data = health_service.build_health(
        config, repos, manager, started_at=float(request.app.state.started_at)
    )
    return ok(request, data)
