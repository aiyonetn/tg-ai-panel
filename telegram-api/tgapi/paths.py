"""Yerel dosya yolu güvenliği: izinli kökler, resolve + symlink kaçışı engeli."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .errors import ApiError


def is_within_roots(resolved: Path, allowed_roots: Iterable[Path]) -> bool:
    """`resolved` yolu izinli köklerden birinin altında (veya kendisi) mi?"""
    for root in allowed_roots:
        try:
            if resolved == root or resolved.is_relative_to(root):
                return True
        except (ValueError, OSError):
            continue
    return False


def resolve_allowed_path(
    raw: str,
    allowed_roots: Iterable[Path],
    *,
    field: str = "file_path",
    require_exists: bool = True,
) -> Path:
    """Yolu doğrular: mutlak + `resolve()` sonrası izinli kök altında + mevcut dosya.

    Hata kodları: mutlak değilse/boşsa `VALIDATION_ERROR`; kök dışındaysa
    `PATH_NOT_ALLOWED`; yoksa `FILE_NOT_FOUND`; dizin/boşsa `VALIDATION_ERROR`.
    Symlink'ler `resolve()` ile çözülür; kök dışına işaret eden symlink reddedilir.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ApiError("VALIDATION_ERROR", f"{field} boş olamaz; mutlak bir yol olmalı.", 422)
    candidate = Path(raw.strip())
    if not candidate.is_absolute():
        raise ApiError(
            "VALIDATION_ERROR",
            f"{field} mutlak bir yol olmalı (göreli yollar kabul edilmez): {raw!r}",
            422,
        )
    try:
        resolved = candidate.resolve()
    except (OSError, RuntimeError) as exc:
        raise ApiError("VALIDATION_ERROR", f"{field} çözümlenemedi: {exc}", 422) from exc
    roots = [Path(r) for r in allowed_roots]
    if not is_within_roots(resolved, roots):
        raise ApiError(
            "PATH_NOT_ALLOWED",
            f"{field} izinli kök dizinlerin dışında: {resolved}",
            403,
            details={"allowed_roots": [str(r) for r in roots]},
        )
    if require_exists:
        if not resolved.exists():
            raise ApiError("FILE_NOT_FOUND", f"{field} bulunamadı: {resolved}", 400)
        if not resolved.is_file():
            raise ApiError("VALIDATION_ERROR", f"{field} bir dosya olmalı (dizin kabul edilmez): {resolved}", 422)
        try:
            size = resolved.stat().st_size
        except OSError as exc:
            raise ApiError("FILE_NOT_FOUND", f"{field} okunamadı: {exc}", 400) from exc
        if size <= 0:
            raise ApiError("VALIDATION_ERROR", f"{field} boş bir dosya: {resolved}", 422)
    return resolved


def validate_file_path(raw: str, allowed_roots: Iterable[Path]) -> Path:
    """Yüklenecek dosyanın yolunu doğrular ve çözümlenmiş `Path` döner."""
    return resolve_allowed_path(raw, allowed_roots, field="file_path", require_exists=True)


def validate_thumbnail_path(raw: str, allowed_roots: Iterable[Path]) -> Path:
    """Açıkça verilen kapak (thumbnail) dosyasının yolunu doğrular."""
    return resolve_allowed_path(raw, allowed_roots, field="thumbnail", require_exists=True)
