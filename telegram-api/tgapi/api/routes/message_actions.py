"""Mesaj düzenleme, silme ve reaction uçları (senkron; HTTP DELETE yok)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...app.dependencies import components, ok
from ...services import message_service
from ..schemas.common import ErrorEnvelope, JOB_ERROR_RESPONSES
from ..schemas.message_actions import (
    DeleteMessageEnvelope,
    DeleteMessageRequest,
    EditMessageEnvelope,
    EditMessageRequest,
    ReactMessageEnvelope,
    ReactMessageRequest,
)

router = APIRouter()

_MESSAGE_ACTION_RESPONSES = {
    **JOB_ERROR_RESPONSES,
    403: {"model": ErrorEnvelope, "description": "Sohbete yazma/işlem izni yok"},
}


@router.post(
    "/messages/edit",
    response_model=EditMessageEnvelope,
    tags=["messages"],
    summary="Mesaj metnini düzenle (senkron; 200)",
    description=(
        "Hedef sohbetteki mesajı `client.edit_message` ile düzenler. `message_id` 1..2147483647 "
        "dışındaysa RPC'ye gitmeden 404 `MESSAGE_NOT_FOUND`. Aynı metinle düzenleme idempotent başarıdır. "
        "Yanıt `data`: `{account, chat, message_id, edited:true}`."
    ),
    responses=_MESSAGE_ACTION_RESPONSES,
)
async def edit_message(body: EditMessageRequest, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await message_service.edit_message(manager, body)
    return ok(request, data)


@router.post(
    "/messages/delete",
    response_model=DeleteMessageEnvelope,
    tags=["messages"],
    summary="Mesajı sil (senkron; 200; HTTP DELETE ucu yok)",
    description=(
        "Mesajı `client.delete_messages(entity, [message_id], revoke=...)` ile siler. v0.1 sözleşmesi "
        "gereği HTTP DELETE ucu yoktur; silme bu POST ucuyla yapılır. `message_id` 1..2147483647 "
        "dışındaysa RPC'ye gitmeden 404 `MESSAGE_NOT_FOUND`. Yanıt `data`: "
        "`{account, chat, message_id, deleted:true, revoke}`."
    ),
    responses=_MESSAGE_ACTION_RESPONSES,
)
async def delete_message(body: DeleteMessageRequest, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await message_service.delete_message(manager, body)
    return ok(request, data)


@router.post(
    "/messages/react",
    response_model=ReactMessageEnvelope,
    tags=["messages"],
    summary="Mesaja reaction ekle veya temizle (senkron; 200)",
    description=(
        "`SendReactionRequest` ile reaction ekler (`ReactionEmoji`) veya `emoji` `null`/boşsa reaction'ı "
        "temizler. `emoji` boş değilse tek emoji/length temel doğrulamasından geçer; geçersizse RPC'ye "
        "gitmeden 422 `VALIDATION_ERROR`. `message_id` 1..2147483647 dışındaysa 404 `MESSAGE_NOT_FOUND`. "
        "Yanıt `data`: `{account, chat, message_id, reacted, emoji}`."
    ),
    responses=_MESSAGE_ACTION_RESPONSES,
)
async def react_message(body: ReactMessageRequest, request: Request) -> JSONResponse:
    _config, _repos, manager, _worker = components(request)
    data = await message_service.react_message(manager, body)
    return ok(request, data)
