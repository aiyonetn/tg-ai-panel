"""FastAPI bağımlılıkları ve ortak uygulama durumu erişimi."""
from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from ..config.settings import Config
from ..domain.envelopes import ok_envelope
from ..persistence.repositories import Repositories
from ..telegram.manager import TelegramManager
from ..workers.worker import JobWorker


def request_id(request: Request) -> str:
    """Middleware'in atadığı istek kimliğini döner."""
    return str(getattr(request.state, "request_id", "req_unknown"))


def ok(
    request: Request,
    data: Any,
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Zarf içinde başarı yanıtı döner."""
    payload = jsonable_encoder(ok_envelope(data, request_id(request)))
    return JSONResponse(status_code=status_code, content=payload, headers=headers)


def components(
    request: Request,
) -> tuple[Config | None, Repositories | None, TelegramManager, JobWorker]:
    """Uygulama durumundaki ortak bileşenleri döner."""
    state = request.app.state
    return state.config, state.repos, state.manager, state.worker
