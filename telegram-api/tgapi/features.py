"""Yeni feature yardımcıları (CONTRACT §11–§16): hedef/link/dosya adı doğrulama,
SHA-256, mükerrer yükleme ön kontrolü (§14) ve webhook URL doğrulaması.

`tgapi/main.py` ve `tgapi/models.py` tarafından kullanılır; Telegram I/O
`TelegramManager` üzerinden yapılır (bu modül yalnız yardımcı mantık taşır).
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import ApiError
from .paths import resolve_allowed_path

_TARGET_NUMERIC = re.compile(r"^-?\d+$")
_TARGET_USERNAME = re.compile(r"^@?[A-Za-z][A-Za-z0-9_]{2,31}$")
_LINK_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?t\.me/"
    r"(?:c/(?P<internal>\d+)/(?:(?P<topic1>\d+)/)?(?P<msg1>\d+)"
    r"|(?P<username>[A-Za-z][A-Za-z0-9_]{3,31})/(?:(?P<topic2>\d+)/)?(?P<msg2>\d+))/?$"
)
_WHITESPACE_RE = re.compile(r"\s+")
_UNSAFE_NAME_CHARS = set('/\\\x00\r\n\t')


# --------------------------------------------------------------------------- genel
def normalize_text(value: str | None) -> str:
    """Caption/metin karşılaştırması için trim + çoklu boşluk/satır sonu normalizasyonu."""
    return _WHITESPACE_RE.sub(" ", str(value or "")).strip()


def normalize_target(raw: str) -> str:
    """Hedefi normalize eder: `me`, sayısal ID veya `@kullanıcıadı`; geçersizse `TARGET_INVALID`."""
    value = str(raw).strip()
    if value.lower() in ("me", "self"):
        return "me"
    if _TARGET_NUMERIC.match(value):
        return str(int(value))
    if _TARGET_USERNAME.match(value):
        return value if value.startswith("@") else "@" + value
    raise ApiError(
        "TARGET_INVALID",
        f"target biçimi geçersiz: {raw!r}. Sayısal ID (ör. -100...), @kullanıcıadı veya 'me' kullanın.",
        400,
        details={"field": "target"},
    )


def sha256_file(path: str | Path) -> str:
    """Dosyanın SHA-256 hex özeti (1 MiB bloklarla)."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# --------------------------------------------------------------------------- webhook URL (§16.1)
def validate_webhook_url(raw: str) -> str:
    """Webhook URL'sini doğrular: `http`/`https`, host zorunlu, <=2048; geçersizse `ValueError` (→422)."""
    value = str(raw or "").strip()
    if not value or len(value) > 2048:
        raise ValueError("url 1..2048 karakter olmalı")
    if any(ch.isspace() or ord(ch) < 0x20 for ch in value):
        raise ValueError("url boşluk/kontrol karakteri içeremez")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("url http:// veya https:// ile başlamalı")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("url host içermeli")
    return value


# --------------------------------------------------------------------------- dosya adı (§15)
def validate_download_filename(raw: str | None) -> str | None:
    """`filename` güvenli tek dosya adı mı? Değilse 422 `VALIDATION_ERROR`."""
    if raw is None:
        return None
    value = str(raw).strip()
    if not value or len(value) > 255:
        raise ApiError("VALIDATION_ERROR", "filename 1..255 karakter olmalı.", 422, details={"field": "filename"})
    if value in (".", "..") or ".." in value or any(ch in _UNSAFE_NAME_CHARS for ch in value):
        raise ApiError(
            "VALIDATION_ERROR",
            "filename güvenli tek dosya adı olmalı (yol ayırıcı, '..' veya kontrol karakteri içeremez).",
            422,
            details={"field": "filename", "filename": raw},
        )
    return value


def sanitize_filename(name: str | None) -> str | None:
    """Belge adını güvenli tek dosya adına indirger; uygun değilse `None`."""
    if not name:
        return None
    value = str(name).replace("\\", "/").split("/")[-1].strip()
    value = "".join(ch for ch in value if ch not in _UNSAFE_NAME_CHARS and ord(ch) >= 0x20)
    value = value.strip(". ")
    if not value or value in (".", "..") or ".." in value or len(value) > 255:
        return None
    return value


_MIME_EXTENSIONS = {
    "video/mp4": ".mp4",
    "video/x-matroska": ".mkv",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/ogg": ".ogg",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "application/x-rar-compressed": ".rar",
    "application/x-7z-compressed": ".7z",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "text/plain": ".txt",
}


def fallback_download_filename(chat_id: int | None, message_id: int, mime: str | None = None, media_type: str | None = None) -> str:
    """Belge adı yoksa `telegram_<chat>_<msg>.<uzantı>` üretir."""
    ext = _MIME_EXTENSIONS.get(str(mime or "").lower(), "")
    if not ext and media_type == "photo":
        ext = ".jpg"
    if not ext and media_type == "video":
        ext = ".mp4"
    if not ext:
        ext = ".bin"
    return f"telegram_{chat_id if chat_id is not None else 'chat'}_{message_id}{ext}"


# --------------------------------------------------------------------------- mesaj linki (§15)
def parse_message_link(raw: str) -> dict[str, Any]:
    """`message_link` biçimlerini çözer; geçersizse 400 `LINK_INVALID`.

    Desteklenenler:
    - `https://t.me/c/<internal_id>/<msg_id>` → `chat=-100<internal_id>`
    - `https://t.me/c/<internal_id>/<topic_id>/<msg_id>` → aynı chat, `msg_id` son sayı
    - `https://t.me/<username>/<msg_id>` → `@username`
    - `https://t.me/<username>/<topic_id>/<msg_id>` → `msg_id` son sayı
    - `http://` ve şemasız `t.me/` kabul; `www.` kabul.
    """
    value = str(raw or "").strip()
    match = _LINK_RE.match(value)
    if match is None:
        raise ApiError(
            "LINK_INVALID",
            f"message_link biçimi geçersiz: {raw!r}. Örnek: https://t.me/c/<internal_id>/<msg_id> veya https://t.me/<username>/<msg_id>.",
            400,
            details={"message_link": raw},
        )
    if match.group("internal") is not None:
        internal = int(match.group("internal"))
        msg_id = int(match.group("msg1"))
        topic_raw = match.group("topic1")
        topic = int(topic_raw) if topic_raw is not None else None
        if internal <= 0:
            raise ApiError("LINK_INVALID", f"message_link içindeki internal_id geçersiz: {raw!r}.", 400, details={"message_link": raw})
        chat = f"-100{internal}"
    else:
        username = match.group("username")
        msg_id = int(match.group("msg2"))
        topic_raw = match.group("topic2")
        topic = int(topic_raw) if topic_raw is not None else None
        chat = "@" + username
    if msg_id <= 0 or (topic is not None and topic <= 0):
        raise ApiError("LINK_INVALID", f"message_link içindeki mesaj/konu ID'si geçersiz: {raw!r}.", 400, details={"message_link": raw})
    return {"chat": chat, "message_id": msg_id, "topic": topic}


# --------------------------------------------------------------------------- mükerrer ön kontrol (§14)
def _precheck_document(doc: Any) -> dict[str, Any]:
    """Precheck eşleşmesindeki `document` özeti (§14.1 örneği + medya meta)."""
    from .telegram_manager import document_info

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
    db: Any,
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
    from .telegram_manager import chat_profile, document_name, is_forum_entity, media_document_of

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

    ledger = db.list_upload_hashes(account=account, target=target, topic=topic)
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
    from .db import iso_utc

    return iso_utc(getattr(message, "date", None))
