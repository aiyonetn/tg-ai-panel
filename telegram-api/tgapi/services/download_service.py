"""Medya indirme iş akışı servisi (§15): kaynak doğrulama, hedef dizin, idempotency, job."""
from __future__ import annotations

from typing import Any

from ..api.schemas.download import DownloadRequest
from ..config.settings import Config
from ..domain.errors import ApiError
from ..domain.filenames import validate_download_filename
from ..domain.links import parse_message_link
from ..domain.targets import normalize_target
from ..persistence.repositories import default_progress
from ..security.paths import validate_dest_dir
from . import job_service


def resolve_download_source(
    message_link: str | None, chat: str | None, message_id: int | None
) -> tuple[str | None, str, int, int | None]:
    """İndirme/forward kaynağını çözer: `(link, chat_target, msg_id, source_topic)`."""
    link = (message_link or "").strip() or None
    chat_raw = (chat or "").strip() or None
    msg_id = message_id
    if link is not None and (chat_raw is not None or msg_id is not None):
        raise ApiError(
            "VALIDATION_ERROR",
            "Kaynak için ya `message_link` ya da `chat`+`message_id` verin; ikisi birlikte kullanılamaz.",
            422,
            details={"fields": ["message_link", "chat", "message_id"]},
        )
    source_topic: int | None = None
    if link is None:
        if chat_raw is None and msg_id is None:
            raise ApiError(
                "VALIDATION_ERROR",
                "Kaynak gerekli: `message_link` veya `chat`+`message_id`.",
                422,
                details={"fields": ["message_link", "chat", "message_id"]},
            )
        if chat_raw is None:
            raise ApiError(
                "VALIDATION_ERROR", "`chat` zorunlu (`message_id` ile birlikte).", 422, details={"field": "chat"}
            )
        if msg_id is None:
            raise ApiError(
                "VALIDATION_ERROR", "`message_id` zorunlu (`chat` ile birlikte).", 422, details={"field": "message_id"}
            )
        chat_target = normalize_target(chat_raw)
        source_msg = int(msg_id)
    else:
        parsed = parse_message_link(link)
        chat_target = parsed["chat"]
        source_msg = int(parsed["message_id"])
        source_topic = parsed["topic"]
    return link, chat_target, source_msg, source_topic


async def create_download(
    config: Config,
    repos: Any,
    manager: Any,
    worker: Any,
    body: DownloadRequest,
) -> tuple[dict[str, Any], bool]:
    """İndirme job'ı oluşturur; `(public_job, replayed)` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    link, chat_target, source_msg, source_topic = resolve_download_source(
        body.message_link, body.chat, body.message_id
    )
    dest_dir = validate_dest_dir(body.dest_dir, config.allowed_roots, create=True)
    filename = validate_download_filename(body.filename)
    req: dict[str, Any] = {
        "account": account,
        "message_link": link,
        "chat": chat_target,
        "message_id": source_msg,
        "topic": source_topic,
        "dest_dir": str(dest_dir),
        "filename": filename,
    }
    req_hash = job_service.request_hash(req)
    key = body.idempotency_key

    replay = job_service.find_replay(repos, account, "download", key, req_hash)
    if replay is not None:
        return job_service.public_job(repos, replay), True

    job, replayed = job_service.create_job(
        repos,
        kind="download",
        account=account,
        request=req,
        request_hash=req_hash,
        idempotency_key=key,
        progress=default_progress(),
    )
    job_service.dispatch_job(worker, job, replayed)
    return job_service.public_job(repos, job), replayed
