"""Sohbet ve forum konusu uçları."""
from __future__ import annotations

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import chat_service
from ..schemas.chat import (
    ChatProfileEnvelope,
    ChatsEnvelope,
    TopicDetailEnvelope,
    TopicsEnvelope,
)
from ..schemas.common import JOB_ERROR_RESPONSES

router = APIRouter()


@router.get(
    "/chats",
    response_model=ChatsEnvelope,
    tags=["chats"],
    summary="Diyalog listesi (limit 1..100, vars. 30; query başlık/kullanıcıadı filtresi)",
    responses=JOB_ERROR_RESPONSES,
)
async def list_chats(
    request: Request,
    account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
    limit: int = Query(default=30, ge=1, le=100),
    query: str | None = Query(default=None, description="Başlık/kullanıcıadı içinde arama."),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_service.list_chats(manager, account=account, limit=limit, query=query)
    return ok(request, data)


@router.get(
    "/chats/{chat}",
    response_model=ChatProfileEnvelope,
    tags=["chats"],
    summary="Sohbeti çözümle (ID, @kullanıcıadı veya 'me')",
    responses=JOB_ERROR_RESPONSES,
)
async def get_chat(
    chat: str,
    request: Request,
    account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_service.get_chat(manager, account=account, chat=chat)
    return ok(request, data)


@router.get(
    "/chats/{chat}/topics",
    response_model=TopicsEnvelope,
    tags=["chats"],
    summary="Forum grubunun konularını listele (salt okunur; limit 1..100, vars. 50)",
    responses=JOB_ERROR_RESPONSES,
)
async def list_topics(
    chat: str,
    request: Request,
    account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
    limit: int = Query(default=50, ge=1, le=100, description="Konu sayısı (1..100)."),
    q: str | None = Query(default=None, description="Konu başlığı araması; boşsa yok."),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_service.list_topics(manager, account=account, chat=chat, limit=limit, q=q)
    return ok(request, data)


@router.get(
    "/chats/{chat}/topics/{topic_id}",
    response_model=TopicDetailEnvelope,
    tags=["chats"],
    summary="Forum grubunda tek konuyu getir (salt okunur; topic_id >= 1)",
    responses=JOB_ERROR_RESPONSES,
)
async def get_topic(
    chat: str,
    request: Request,
    topic_id: int = Path(..., ge=1, description="Forum konusu (topic) ID'si; >= 1."),
    account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_service.get_topic(manager, account=account, chat=chat, topic_id=topic_id)
    return ok(request, data)
