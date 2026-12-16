"""Mükerrer yükleme ön kontrolü iş akışı (§14)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..domain.errors import ApiError
from ..domain.hashing import sha256_file
from ..domain.targets import normalize_text
from ..domain.time import iso_utc
from ..security.paths import resolve_allowed_path


def _precheck_document(doc: Any) -> dict[str, Any]:
    """Precheck eşleşmesindeki `document` özeti (§14.1 örneği + medya meta)."""
    from ..telegram_manager import document_info

    info = document_info(doc)
    return {
        "id": int(info["id"]) if info else None,
        "name": info["name"] if info else "",
        "size": int(info["size"]) if info else 0,
        "mime": info["mime_type"] if info else "application/octet-stream",
        "mime_type": info["mime_type"] if info else None,
        "duration": info["duration"] if info else None,
        "width": info["width"] if info else None,
        "height": info["height"] if info else None,
        "has_video_attribute": bool(info["has_video_attribute"]) if info else False,
        "has_thumbnail": bool(info["has_thumbnail"]) if info else False,
    }


async def run_precheck(
    *,
    config: Any,
    upload_hashes: Any,
    manager: Any,
    account: str,
    target: str,
    topic: int | None,
    caption: str,
    file_path: str | None,
    file_hash: str | None,
    scan_limit: int = 100,
) -> dict[str, Any]:
    """§14.1 ön kontrolünü çalıştırır (salt okunur; job oluşturmaz, mesaj göndermez).

    `target` normalize edilmiş olmalı (`me`, sayısal ID veya `@kullanıcıadı`).
    Dönen `data`: `{exists, matches, scanned, target, topic, file, query}`.
    """
    from ..telegram_manager import chat_profile, document_name, is_forum_entity, media_document_of

    resolved_file: Path | None = None
    file_size: int | None = None
    file_sha: str | None = None
    if file_path is not None:
        resolved_file = resolve_allowed_path(file_path, config.allowed_roots, field="file_path", require_exists=True)
        try:
            file_size = int(resolved_file.stat().st_size)
        except OSError as exc:
            raise ApiError("FILE_NOT_FOUND", f"file_path okunamadı: {exc}", 400) from exc
        if file_size <= 0:
            raise ApiError("VALIDATION_ERROR", f"file_path boş bir dosya: {resolved_file}", 422)
        file_sha = sha256_file(resolved_file)
    effective_hash: str | None = file_sha or (str(file_hash).lower() if file_hash else None)

    entity = await manager.resolve_entity(account, target)
    if topic is not None and not is_forum_entity(entity):
        raise ApiError(
            "NOT_A_FORUM",
            f"Sohbet forum grubu değil: {target!r}. `topic` yalnızca forum gruplarında kullanılabilir.",
            400,
            details={"chat": str(target)},
        )
    profile = chat_profile(entity)
    messages = await manager.get_recent_messages(account, target, entity=entity, topic=topic, limit=int(scan_limit))

    caption_norm = normalize_text(caption)
    file_name = resolved_file.name if resolved_file is not None else None
    matches: list[dict[str, Any]] = []
    for message in messages:
        msg_text = getattr(message, "message", None) or ""
        doc = media_document_of(message)
        doc_name = document_name(doc) if doc is not None else ""
        doc_size = int(getattr(doc, "size", 0) or 0) if doc is not None else 0
        reasons: list[str] = []
        if caption_norm and normalize_text(msg_text) == caption_norm:
            reasons.append("caption")
        if file_size is not None and doc is not None and doc_size == file_size:
            reasons.append("size")
        if file_name and doc is not None and doc_name == file_name:
            reasons.append("name")
        if not reasons:
            continue
        matches.append(
            {
                "source": "telegram",
                "message_id": int(getattr(message, "id", 0) or 0),
                "job_id": None,
                "date": _iso(message),
                "caption": msg_text,
                "reasons": reasons,
                "document": _precheck_document(doc) if doc is not None else None,
            }
        )

    ledger = upload_hashes.list_upload_hashes(account=account, target=target, topic=topic)
    ledger_scanned = len(ledger)
    if effective_hash:
        for record in ledger:
            if str(record.get("sha256") or "").lower() != effective_hash:
                continue
            matches.append(
                {
                    "source": "uploads",
                    "message_id": record.get("message_id"),
                    "job_id": record.get("job_id"),
                    "date": record.get("created_at"),
                    "caption": record.get("caption") or "",
                    "reasons": ["hash"],
                    "document": {
                        "id": None,
                        "name": record.get("file_name") or "",
                        "size": int(record.get("size") or 0),
                        "mime": "application/octet-stream",
                        "mime_type": None,
                        "duration": None,
                        "width": None,
                        "height": None,
                        "has_video_attribute": False,
                        "has_thumbnail": False,
                    },
                }
            )

    # En yeni önce: ISO tarih azalan; tarihi olmayanlar sona.
    matches.sort(key=lambda item: (item.get("date") or "", item.get("message_id") or 0), reverse=True)
    file_info: dict[str, Any] | None = None
    if resolved_file is not None:
        file_info = {
            "path": str(resolved_file),
            "name": resolved_file.name,
            "size": int(file_size or 0),
            "sha256": file_sha,
        }
    return {
        "exists": bool(matches),
        "matches": matches,
        "scanned": {"telegram_messages": len(messages), "local_uploads": ledger_scanned},
        "target": profile,
        "topic": int(topic) if topic is not None else None,
        "file": file_info,
        "query": {"caption": caption, "hash": effective_hash},
    }


def _iso(message: Any) -> str | None:
    """Telethon mesaj tarihini ISO-8601 UTC'ye çevirir."""
    return iso_utc(getattr(message, "date", None))
