"""İndirilen dosya adı doğrulama/sanitizasyon ve MIME→uzantı eşlemeleri."""
from __future__ import annotations

from .errors import ApiError

_UNSAFE_NAME_CHARS = set('/\\\x00\r\n\t')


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
