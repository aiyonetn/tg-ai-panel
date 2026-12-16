"""Arama ucu (§13): global, sohbet içi veya forum konusu içi salt okunur arama."""
from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import search_service
from ..schemas.common import JOB_ERROR_RESPONSES
from ..schemas.search import SearchEnvelope

router = APIRouter()


@router.get(
    "/search",
    response_model=SearchEnvelope,
    tags=["search"],
    summary="Mesaj ara: global (tüm sohbetler), sohbet içi veya forum konusu içi (salt okunur)",
    responses=JOB_ERROR_RESPONSES,
)
async def search_messages(
    request: Request,
    q: str = Query(..., min_length=1, max_length=200, description="Arama metni (1..200 karakter; boş olamaz)."),
    account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
    chat: str | None = Query(default=None, description="Sohbet: sayısal ID, @kullanıcıadı veya 'me'; yoksa tüm sohbetlerde (global) arama."),
    topic: int | None = Query(default=None, ge=1, description="Forum konusu ID'si; yalnızca `chat` ile birlikte kullanılabilir."),
    limit: int = Query(default=20, ge=1, le=100, description="Sonuç sayısı (1..100)."),
    offset_id: int = Query(default=0, ge=0, description="Chat aramasında bu mesaj ID'sinden daha eski sonuçlar."),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await search_service.search_messages(
        manager, q=q, account=account, chat=chat, topic=topic, limit=limit, offset_id=offset_id
    )
    return ok(request, data)
