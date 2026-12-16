"""Video meta verisi, kapak üretimi ve medya hazırlığı."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from telethon.tl.types import DocumentAttributeVideo

from ..domain.errors import ApiError
from ..security import paths as path_utils

VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi"})


@dataclass
class MediaPlan:
    """`as` / `thumbnail` kararları: video attribute'ları ve kapak yolu."""

    is_video: bool = False
    attributes: list[Any] = field(default_factory=list)
    thumb: Path | None = None
    generated_thumb: Path | None = None

    def cleanup(self) -> None:
        """Motorun ürettiği geçici kapağı siler (kullanıcı dosyasına dokunmaz)."""
        if self.generated_thumb is not None:
            try:
                self.generated_thumb.unlink(missing_ok=True)
            except OSError:
                pass
            self.generated_thumb = None


def probe_video(path: str | Path) -> dict[str, int] | None:
    """`ffprobe` ile ilk video akışının genişlik/yükseklik/süresini okur; olmazsa `None`."""
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "json", str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        payload = json.loads(proc.stdout or "{}")
    except ValueError:
        return None
    streams = payload.get("streams") or []
    if not streams:
        return None
    stream = streams[0] if isinstance(streams[0], dict) else {}
    try:
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    try:
        duration = int(round(float((payload.get("format") or {}).get("duration") or 0)))
    except (TypeError, ValueError):
        duration = 0
    return {"width": width, "height": height, "duration": max(duration, 0)}


def generate_thumbnail(path: str | Path, out_path: str | Path) -> Path | None:
    """Videodan 1. saniyeden 320px genişlikte JPG kapak üretir; başarısızsa `None`."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    for seek in ("1", "0"):
        try:
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", seek, "-i", str(path), "-vframes", "1",
                    "-vf", "scale=320:-2", "-q:v", "4", str(out),
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        try:
            if out.is_file() and out.stat().st_size > 0:
                return out
        except OSError:
            return None
    return None


def prepare_media(
    path: str | Path,
    *,
    as_mode: str = "auto",
    thumbnail_mode: str = "auto",
    supports_streaming: bool = True,
    allowed_roots: list[Path] | None = None,
    tmp_dir: str | Path | None = None,
    job_id: str = "job",
) -> MediaPlan:
    """`as` ve `thumbnail` kurallarını uygular; video attribute'ları + kapağı hazırlar.

    - `as=auto`: video uzantısı + `ffprobe` başarılıysa video; değilse doküman.
    - `as=video`: `ffprobe` zorunlu; başarısızsa `VIDEO_METADATA_FAILED`.
    - `as=document`: video attribute yok (`force_document=True` çağıran tarafta).
    - `thumbnail=auto`: yalnızca video için ffmpeg kapağı (başarısızsa kapaksız devam).
    - `thumbnail=none`: kapak yok. Yol: izinli kök altında olmalı (`validate_thumbnail_path`).
    """
    file_path = Path(path)
    if as_mode not in ("auto", "video", "document"):
        raise ApiError("VALIDATION_ERROR", f"as değeri geçersiz: {as_mode!r}", 422)
    if thumbnail_mode not in ("auto", "none") and not (
        isinstance(thumbnail_mode, str) and thumbnail_mode.strip()
    ):
        raise ApiError("VALIDATION_ERROR", f"thumbnail değeri geçersiz: {thumbnail_mode!r}", 422)

    explicit_thumb: Path | None = None
    if thumbnail_mode not in ("auto", "none"):
        if not allowed_roots:
            raise ApiError("VALIDATION_ERROR", "thumbnail yolu için izinli kökler tanımlı değil.", 422)
        explicit_thumb = path_utils.validate_thumbnail_path(thumbnail_mode, allowed_roots)

    meta: dict[str, int] | None = None
    if as_mode == "document":
        is_video = False
    elif as_mode == "video":
        meta = probe_video(file_path)
        if meta is None:
            raise ApiError(
                "VIDEO_METADATA_FAILED",
                f"Video meta verisi okunamadı (ffprobe başarısız): {file_path.name}. "
                "'as=video' için geçerli bir video dosyası gerekli; 'as=auto' veya 'as=document' deneyin.",
                400,
                details={"file": file_path.name, "as": "video"},
            )
        is_video = True
    else:
        is_video = False
        if file_path.suffix.lower() in VIDEO_EXTENSIONS:
            meta = probe_video(file_path)
            is_video = meta is not None

    attributes: list[Any] = []
    if is_video and meta is not None:
        attributes = [
            DocumentAttributeVideo(
                duration=int(meta["duration"]),
                w=int(meta["width"]),
                h=int(meta["height"]),
                supports_streaming=bool(supports_streaming),
            )
        ]

    thumb: Path | None = None
    generated: Path | None = None
    if thumbnail_mode == "none":
        thumb = None
    elif thumbnail_mode == "auto":
        if is_video:
            base = Path(tmp_dir) if tmp_dir is not None else Path("/tmp")
            generated = generate_thumbnail(file_path, base / f"thumb_{job_id}.jpg")
            thumb = generated
        else:
            thumb = None
    else:
        thumb = explicit_thumb
    return MediaPlan(is_video=is_video, attributes=attributes, thumb=thumb, generated_thumb=generated)
