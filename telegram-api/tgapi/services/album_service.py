"""Albüm / çoklu dosya iş akışı servisi (§19)."""
from __future__ import annotations

from typing import Any

from ..api.schemas.album import AlbumRequest
from ..config.settings import Config
from ..domain.errors import ApiError
from ..domain.targets import normalize_target
from ..persistence.repositories import default_progress
from ..security.paths import resolve_allowed_path, validate_file_path, validate_thumbnail_path
from ..uploads.engine import probe_video
from . import job_service


def normalize_album(
    config: Config, account: str, body: AlbumRequest
) -> tuple[dict[str, Any], list[tuple[int, str]]]:
    """Albüm gövdesini normalize eder; `(request_summary, explicit_thumbnails)` döner.

    Her öğe için `file_path`/`thumbnail` izinli kök kontrolünden (varlık kontrolü
    olmadan; idempotency replay dosya silinmiş olsa bile çalışsın) geçirilir ve
    varsayılanlar doldurulur. Varlık/dizin/boş dosya kontrolleri `create_album`
    içinde idempotency sorgusundan sonra yapılır (upload ile aynı kalıp).
    """
    target = normalize_target(body.target)
    topic = int(body.topic) if body.topic is not None else None
    reply_to_message_id = int(body.reply_to_message_id) if body.reply_to_message_id is not None else None
    concurrency = int(body.concurrency) if body.concurrency is not None else int(config.default_concurrency)
    items: list[dict[str, Any]] = []
    explicit_thumbs: list[tuple[int, str]] = []
    for idx, item in enumerate(body.items):
        resolved = resolve_allowed_path(
            str(item.file_path),
            config.allowed_roots,
            field=f"items[{idx}].file_path",
            require_exists=False,
        )
        thumb_raw = str(item.thumbnail if item.thumbnail is not None else "auto").strip()
        if thumb_raw in ("auto", "none"):
            thumb_norm = thumb_raw
        else:
            thumb_resolved = resolve_allowed_path(
                thumb_raw,
                config.allowed_roots,
                field=f"items[{idx}].thumbnail",
                require_exists=False,
            )
            thumb_norm = str(thumb_resolved)
            explicit_thumbs.append((idx, thumb_norm))
        items.append(
            {
                "file_path": str(resolved),
                "caption": item.caption or "",
                "parse_mode": item.parse_mode,
                "as": item.as_mode,
                "supports_streaming": bool(item.supports_streaming),
                "thumbnail": thumb_norm,
            }
        )
    request_summary: dict[str, Any] = {
        "account": account,
        "target": target,
        "topic": topic,
        "reply_to_message_id": reply_to_message_id,
        "silent": bool(body.silent),
        "part_size_kb": int(body.part_size_kb),
        "concurrency": concurrency,
        "items": items,
    }
    return request_summary, explicit_thumbs


async def create_album(
    config: Config,
    repos: Any,
    manager: Any,
    worker: Any,
    body: AlbumRequest,
) -> tuple[dict[str, Any], bool]:
    """Albüm job'ı oluşturur; `(public_job, replayed)` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    req, explicit_thumbs = normalize_album(config, account, body)
    req_hash = job_service.request_hash(req)
    key = body.idempotency_key

    # 1) Idempotency: aynı anahtar + aynı normalize gövde → mevcut job (200 replay).
    replay = job_service.find_replay(repos, account, "album", key, req_hash)
    if replay is not None:
        return job_service.public_job(repos, replay), True

    # 2) Dosya doğrulama (varlık, dizin, boş) + açık kapak dosyaları.
    paths = [validate_file_path(str(item["file_path"]), config.allowed_roots) for item in req["items"]]
    for _idx, thumb_path in explicit_thumbs:
        validate_thumbnail_path(thumb_path, config.allowed_roots)
    part_size_kb = int(req["part_size_kb"])
    part_size = part_size_kb * 1024
    sizes = [path.stat().st_size for path in paths]
    part_counts = [(size + part_size - 1) // part_size for size in sizes]
    # `as=video` için ffprobe zorunlu: geçersizse job oluşturmadan 400 dön (upload kalıbı).
    for idx, (item, path) in enumerate(zip(req["items"], paths)):
        if item["as"] == "video" and probe_video(path) is None:
            raise ApiError(
                "VIDEO_METADATA_FAILED",
                f"Video meta verisi okunamadı (ffprobe başarısız): {path.name} (items[{idx}]). "
                "'as=video' için geçerli bir video dosyası gerekli; 'as=auto' veya 'as=document' deneyin.",
                400,
                details={"file": path.name, "as": "video", "index": idx},
            )

    # 3) Hesap profili (bağlan + get_me) → max_parts; yetkisizse ACCOUNT_NOT_AUTHORIZED.
    profile = await manager.profile(account)
    max_parts = int(profile["max_parts"])
    for idx, (size, part_count) in enumerate(zip(sizes, part_counts)):
        if part_count > max_parts:
            max_bytes = max_parts * part_size
            raise ApiError(
                "FILE_TOO_LARGE",
                f"Dosya çok büyük: items[{idx}] {part_count} parça > {max_parts} parça sınırı "
                f"({account} hesabı: {'premium' if profile['premium'] else 'non-premium (4000 parça)'}; "
                f"{part_size_kb} KB parça ile en fazla {max_bytes} bayt / {max_bytes // 1048576} MiB).",
                400,
                details={
                    "index": idx,
                    "file": paths[idx].name,
                    "size": int(size),
                    "part_count": int(part_count),
                    "max_parts": max_parts,
                    "part_size_kb": part_size_kb,
                    "max_file_bytes": max_bytes,
                    "premium": bool(profile["premium"]),
                    "account": account,
                },
            )

    # 4) Hedefi şimdi çöz (geçersizse 400 TARGET_INVALID; yetkisiz oturum 409; job oluşmaz).
    await manager.resolve_entity(account, req["target"])

    # 5) Job'ı atomik oluştur (yarış durumunda idempotency tekrar uygulanır).
    progress = default_progress(sum(sizes), sum(part_counts))
    job, replayed = job_service.create_job(
        repos,
        kind="album",
        account=account,
        request=req,
        request_hash=req_hash,
        idempotency_key=key,
        progress=progress,
    )
    job_service.dispatch_job(worker, job, replayed)
    return job_service.public_job(repos, job), replayed
