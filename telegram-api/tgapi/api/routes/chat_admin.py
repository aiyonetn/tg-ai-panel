"""Sohbet/grup yönetimi uçları (katıl, ayrıl, katılımcılar, davet, forum konusu, sabitle)."""
from __future__ import annotations

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import chat_admin_service
from ..schemas.chat_admin import (
    ChatInviteEnvelope,
    ChatInviteRequest,
    ChatJoinEnvelope,
    ChatJoinRequest,
    ChatLeaveEnvelope,
    ChatLeaveRequest,
    ChatPinEnvelope,
    ChatPinRequest,
    ParticipantsEnvelope,
    TopicCreateEnvelope,
    TopicCreateRequest,
    TopicUpdateEnvelope,
    TopicUpdateRequest,
)
from ..schemas.common import JOB_ERROR_RESPONSES

router = APIRouter()


@router.post(
    "/chats/join",
    response_model=ChatJoinEnvelope,
    tags=["chats"],
    summary="Sohbete/kanala katıl (davet linki, `@kullanıcıadı`, ID)",
    description="Davet linki verilirse `ImportChatInviteRequest`, diğer hedeflerde `JoinChannelRequest` kullanılır.",
    responses=JOB_ERROR_RESPONSES,
)
async def join_chat(body: ChatJoinRequest, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_admin_service.join_chat(manager, account=body.account, chat=body.chat)
    return ok(request, data)


@router.post(
    "/chats/leave",
    response_model=ChatLeaveEnvelope,
    tags=["chats"],
    summary="Sohbetten/kanaldan ayrıl",
    description="`LeaveChannelRequest` ile sohbetten ayrılır; hedef çözümlenemezse 404 `CHAT_NOT_FOUND`.",
    responses=JOB_ERROR_RESPONSES,
)
async def leave_chat(body: ChatLeaveRequest, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_admin_service.leave_chat(manager, account=body.account, chat=body.chat)
    return ok(request, data)


@router.get(
    "/chats/{chat}/participants",
    response_model=ParticipantsEnvelope,
    tags=["chats"],
    summary="Sohbet katılımcılarını listele/ara (limit 1..200, vars. 50)",
    description="`GetParticipantsRequest` + `ChannelParticipantsSearch`; güvenli kullanıcı özetleri döner.",
    responses=JOB_ERROR_RESPONSES,
)
async def get_participants(
    chat: str,
    request: Request,
    account: str | None = Query(default=None, description="Hesap id'si; yoksa varsayılan hesap."),
    limit: int = Query(default=50, ge=1, le=200, description="Katılımcı sayısı (1..200)."),
    search: str | None = Query(default=None, description="Başlık/kullanıcıadı araması; boşsa tümü."),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_admin_service.get_participants(
        manager, account=account, chat=chat, limit=limit, search=search
    )
    return ok(request, data)


@router.post(
    "/chats/{chat}/invite",
    response_model=ChatInviteEnvelope,
    tags=["chats"],
    summary="Sohbet için davet linki oluştur",
    description="`ExportChatInviteRequest`; süre, kullanım limiti ve onay gereksinimi desteklenir.",
    responses=JOB_ERROR_RESPONSES,
)
async def create_invite(chat: str, body: ChatInviteRequest, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_admin_service.create_invite(
        manager,
        account=body.account,
        chat=chat,
        expire_seconds=body.expire_seconds,
        usage_limit=body.usage_limit,
        request_needed=body.request_needed,
    )
    return ok(request, data)


@router.post(
    "/chats/{chat}/topics",
    response_model=TopicCreateEnvelope,
    tags=["chats"],
    summary="Forum grubunda konu oluştur",
    description="`CreateForumTopicRequest`; yalnızca forum gruplarında çalışır (aksi 400 `NOT_A_FORUM`).",
    responses=JOB_ERROR_RESPONSES,
)
async def create_topic(chat: str, body: TopicCreateRequest, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_admin_service.create_topic(
        manager,
        account=body.account,
        chat=chat,
        title=body.title,
        icon_color=body.icon_color,
        icon_emoji_id=body.icon_emoji_id,
    )
    return ok(request, data)


@router.patch(
    "/chats/{chat}/topics/{topic_id}",
    response_model=TopicUpdateEnvelope,
    tags=["chats"],
    summary="Forum konusunu güncelle (başlık ve/veya kapalı durumu)",
    description="`EditForumTopicRequest`; `title` ve `closed` alanlarından en az biri zorunludur (değilse 422).",
    responses=JOB_ERROR_RESPONSES,
)
async def update_topic(
    chat: str,
    body: TopicUpdateRequest,
    request: Request,
    topic_id: int = Path(..., ge=1, description="Forum konusu (topic) ID'si; >= 1."),
) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_admin_service.update_topic(
        manager,
        account=body.account,
        chat=chat,
        topic_id=topic_id,
        title=body.title,
        closed=body.closed,
    )
    return ok(request, data)


@router.post(
    "/chats/{chat}/pin",
    response_model=ChatPinEnvelope,
    tags=["chats"],
    summary="Mesajı sabitle / sabitlemeyi kaldır",
    description=(
        "`UpdatePinnedMessageRequest` (`unpin` bayrağı); `message_id` 1..2_147_483_647 dışındaysa "
        "RPC yapılmadan 404 `MESSAGE_NOT_FOUND` döner."
    ),
    responses=JOB_ERROR_RESPONSES,
)
async def pin_message(chat: str, body: ChatPinRequest, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await chat_admin_service.pin_message(
        manager,
        account=body.account,
        chat=chat,
        message_id=body.message_id,
        unpin=body.unpin,
    )
    return ok(request, data)
