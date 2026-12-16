"""Job olayları SSE akışı ucu (§16.3)."""
from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from ...app.dependencies import components
from ...events import sse
from ...services import job_service
from ..schemas.common import JOB_ERROR_RESPONSES

router = APIRouter()


@router.get(
    "/jobs/{job_id}/events",
    tags=["events"],
    summary="Job olaylarını SSE (`text/event-stream`) olarak izle: `event: job`, terminalde `event: end`, süre dolunca `event: timeout`, `: ping`",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": (
                "SSE akışı. İlk olay hemen `event: job`; her değişimde `event: job`; terminal durumda son "
                "`event: job` + `event: end` (`{\"job_id\",\"status\"}`) ve akış kapanır; `timeout_seconds` "
                "dolunca `event: timeout`; ~10 sn'de bir `: ping` yorumu. Auth: `X-API-Key` veya Bearer başlığı."
            ),
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "example": "event: job\ndata: {\"id\":\"job_...\",\"status\":\"done\",...}\n\nevent: end\ndata: {\"job_id\":\"job_...\",\"status\":\"done\"}\n\n",
                }
            },
        },
        **{code: spec for code, spec in JOB_ERROR_RESPONSES.items()},
    },
)
async def job_events(
    job_id: str,
    request: Request,
    timeout_seconds: int = Query(default=120, ge=1, le=300, description="Akış süresi (1..300 sn; vars. 120)."),
) -> StreamingResponse:
    _config, repos, _manager, _worker = components(request)
    job_service.require_job(repos, job_id)
    return StreamingResponse(
        sse.job_event_stream(repos, job_id, timeout_seconds),
        media_type="text/event-stream",
        headers=dict(sse.SSE_HEADERS),
    )
