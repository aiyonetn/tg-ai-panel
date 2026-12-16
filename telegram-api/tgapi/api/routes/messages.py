"""Mesaj uçları: metin mesajı job'ı oluşturma ve mesaj listeleme."""
from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import message_service
from ..schemas.chat import MessagesEnvelope
from ..schemas.common import JOB_ERROR_RESPONSES
from ..schemas.job import JobEnvelope
from ..schemas.message import MessageRequest

router = APIRouter()


@router.post(
    "/messages",
    status_code=202,
    response_model=JobEnvelope,
    tags=["messages"],
    summary="Metin mesajı job'ı oluştur (202; idempotent replay 200)",
    responses={
        200: {"model": JobEnvelope, "description": "Idempotent replay: mevcut job (X-Idempotent-Replay: true)"},
        **JOB_ERROR_RESPONSES,
    },
)
async def create_message(body: MessageRequest, request: Request) -> JSONResponse:
    _config, repos, manager, worker = components(request)
    job, replayed = await message_service.create_message(repos, manager, worker, body)
    if replayed:
        return ok(request, job, status_code=200, headers={"X-Idempotent-Replay": "true"})
    return ok(request, job, status_code=202)


@router.get(
    "/messages",
    response_model=MessagesEnvelope,
    tags=["messages"],
    summary="Sohbet mesajlarını listele (salt okunur; limit 1..100, vars. 20)",
    responses=JOB_ERROR_RESPONSES,
)
async def list_messages(
    request: Request,
    chat: str = Query(..., min_length=1, description="Sohbet: sayısal ID, @kullanıcıadı veya 'me'."),
    account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
    limit: int = Query(default=20, ge=1, le=100),
    offset_id: int = Query(default=0, ge=0, description="Bu mesaj ID'sinden daha eski mesajlar."),
    topic: int | None = Query(
        default=None,
        ge=1,
        description="Forum konusu (topic) ID'si; verilirse yalnız o konunun mesajları döner (sohbet forum grubu olmalı).",
    ),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await message_service.list_messages(
        manager, account=account, chat=chat, limit=limit, offset_id=offset_id, topic=topic
    )
    return ok(request, data)
