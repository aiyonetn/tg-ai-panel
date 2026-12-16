"""`/v1` router'ı: auth/security bağımlılıkları ve kaynak bazlı route modülleri."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Security

from ..security import auth
from .routes import (
    account_auth,
    accounts,
    albums,
    chat_admin,
    chats,
    downloads,
    events,
    forwards,
    health,
    jobs,
    message_actions,
    messages,
    search,
    uploads,
    webhooks,
)

_PROTECTED_MODULES = (
    accounts,
    account_auth,
    uploads,
    messages,
    message_actions,
    jobs,
    chats,
    chat_admin,
    downloads,
    forwards,
    albums,
    webhooks,
    events,
    search,
)


def build_public_router() -> APIRouter:
    """Anahtarsız `/v1/health` router'ı."""
    router = APIRouter(prefix="/v1")
    router.include_router(health.router)
    return router


def build_router() -> APIRouter:
    """Korumalı `/v1` router'ı; `require_api_key` + OpenAPI security scheme bağımlılıklarıyla."""
    router = APIRouter(
        prefix="/v1",
        dependencies=[
            Depends(auth.require_api_key),
            Security(auth.api_key_scheme),
            Security(auth.bearer_scheme),
        ],
    )
    for module in _PROTECTED_MODULES:
        router.include_router(module.router)
    return router
