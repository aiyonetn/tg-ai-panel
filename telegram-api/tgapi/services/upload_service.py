"""Upload iş akışı servisi: normalizasyon, idempotency, dosya/limit doğrulama, precheck."""
from __future__ import annotations

from typing import Any

from ..api.schemas.precheck import PrecheckRequest
from ..api.schemas.upload import UploadRequest
from ..config.settings import Config
from ..domain.errors import ApiError
from ..domain.targets import normalize_target
from ..persistence.repositories import default_progress
from ..security.paths import resolve_allowed_path, validate_file_path, validate_thumbnail_path
from ..uploads.engine import probe_video
from . import job_service, precheck_service


def normalize_upload(
    config: Config, account: str, body: UploadRequest
) -> tuple[dict[str, Any], str | None]:
    """Upload gövdesini normalize eder; `(request_summary, explicit_thumbnail_path)` döner.

    Varsayılanlar doldurulur; `dry_run=true` ise `target` ve `topic` yok sayılır (null).
    Yol izinli kök dışındaysa `PATH_NOT_ALLOWED`; varlık/dizin/boş kontrolü idempotency
    sorgusundan sonra yapılır (replay dosya silinmiş olsa bile çalışsın).
    """
    dry_run = bool(body.dry_run)
    resolved = resolve_allowed_path(
        str(body.file_path), config.allowed_roots, field="file_path", require_exists=False
    )
    target: str | None
    topic: int | None
    reply_to_message_id: int | None
    if dry_run:
        target = None
        topic = None
        reply_to_message_id = None
    else:
        target_raw = (body.target or "").strip()
        if not target_raw:
            raise ApiError(
                "VALIDATION_ERROR",
                "target zorunlu (dry_run=false iken): sayısal ID, @kullanıcıadı veya 'me'.",
                422,
                details={"field": "target"},
            )
        target = normalize_target(target_raw)
        topic = int(body.topic) if body.topic is not None else None
        reply_to_message_id = int(body.reply_to_message_id) if body.reply_to_message_id is not None else None

    thumb_raw = str(body.thumbnail if body.thumbnail is not None else "auto").strip()
    explicit_thumb: str | None = None
    if thumb_raw in ("auto", "none"):
        thumb_norm = thumb_raw
    else:
        thumb_resolved = resolve_allowed_path(
            thumb_raw, config.allowed_roots, field="thumbnail", require_exists=False
        )
        thumb_norm = str(thumb_resolved)
        explicit_thumb = thumb_norm

    concurrency = int(body.concurrency) if body.concurrency is not None else int(config.default_concurrency)
    request_summary: dict[str, Any] = {
        "account": account,
        "file_path": str(resolved),
        "target": target,
        "topic": topic,
        "reply_to_message_id": reply_to_message_id,
        "precheck": bool(body.precheck),
        "caption": body.caption or "",
        "parse_mode": body.parse_mode,
        "as": body.as_mode,
        "supports_streaming": bool(body.supports_streaming),
        "thumbnail": thumb_norm,
        "concurrency": concurrency,
        "part_size_kb": int(body.part_size_kb),
        "dry_run": dry_run,
    }
    return request_summary, explicit_thumb


async def create_upload(
    config: Config,
    repos: Any,
    manager: Any,
    worker: Any,
    body: UploadRequest,
) -> tuple[dict[str, Any], bool]:
    """Upload job'ı oluşturur; `(public_job, replayed)` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    req, explicit_thumb = normalize_upload(config, account, body)
    req_hash = job_service.request_hash(req)
    key = body.idempotency_key

    # 1) Idempotency: aynı anahtar + aynı normalize gövde → mevcut job (200 replay).
    replay = job_service.find_replay(repos, account, "upload", key, req_hash)
    if replay is not None:
        return job_service.public_job(repos, replay), True

    # 2) Dosya doğrulama (varlık, dizin, boş) + opsiyonel kapak dosyası.
    path = validate_file_path(req["file_path"], config.allowed_roots)
    if explicit_thumb is not None:
        validate_thumbnail_path(explicit_thumb, config.allowed_roots)
    size = path.stat().st_size
    part_size = int(req["part_size_kb"]) * 1024
    part_count = (size + part_size - 1) // part_size
    # `as=video` için ffprobe zorunlu: geçersizse job oluşturmadan 400 dön.
    if req["as"] == "video" and probe_video(path) is None:
        raise ApiError(
            "VIDEO_METADATA_FAILED",
            f"Video meta verisi okunamadı (ffprobe başarısız): {path.name}. "
            "'as=video' için geçerli bir video dosyası gerekli; 'as=auto' veya 'as=document' deneyin.",
            400,
            details={"file": path.name, "as": "video"},
        )

    # 3) Hesap profili (bağlan + get_me) → max_parts; yetkisizse ACCOUNT_NOT_AUTHORIZED.
    profile = await manager.profile(account)
    max_parts = int(profile["max_parts"])
    if part_count > max_parts:
        max_bytes = max_parts * part_size
        raise ApiError(
            "FILE_TOO_LARGE",
            f"Dosya çok büyük: {part_count} parça > {max_parts} parça sınırı "
            f"({account} hesabı: {'premium' if profile['premium'] else 'non-premium (4000 parça)'}; "
            f"{req['part_size_kb']} KB parça ile en fazla {max_bytes} bayt / {max_bytes // 1048576} MiB).",
            400,
            details={
                "part_count": part_count,
                "max_parts": max_parts,
                "part_size_kb": int(req["part_size_kb"]),
                "max_file_bytes": max_bytes,
                "premium": bool(profile["premium"]),
                "account": account,
            },
        )

    # 4) Gerçek gönderimde hedefi şimdi çöz (geçersizse 400 TARGET_INVALID; job oluşmaz).
    if not req["dry_run"]:
        await manager.resolve_entity(account, req["target"])

    # 4b) `precheck:true` (§14.2): job oluşturmadan önce mükerrer kontrol; eşleşme → 409.
    if req["precheck"] and not req["dry_run"]:
        pre = await precheck_service.run_precheck(
            config=config,
            upload_hashes=repos.upload_hashes,
            manager=manager,
            account=account,
            target=str(req["target"]),
            topic=req["topic"],
            caption=str(req["caption"]),
            file_path=str(req["file_path"]),
            file_hash=None,
            scan_limit=100,
        )
        if pre["matches"]:
            raise ApiError(
                "DUPLICATE_UPLOAD",
                f"Mükerrer yükleme: {len(pre['matches'])} eşleşme bulundu (caption/size/name/hash); job oluşturulmadı.",
                409,
                retryable=False,
                details={
                    "matches": pre["matches"],
                    "scanned": pre["scanned"],
                    "target": pre["target"],
                    "topic": pre["topic"],
                    "query": pre["query"],
                },
            )

    # 5) Job'ı atomik oluştur (yarış durumunda idempotency tekrar uygulanır).
    progress = default_progress(size, part_count)
    job, replayed = job_service.create_job(
        repos,
        kind="upload",
        account=account,
        request=req,
        request_hash=req_hash,
        idempotency_key=key,
        progress=progress,
    )
    job_service.dispatch_job(worker, job, replayed)
    return job_service.public_job(repos, job), replayed


async def precheck_upload(
    config: Config,
    repos: Any,
    manager: Any,
    body: PrecheckRequest,
) -> dict[str, Any]:
    """Senkron, salt okunur mükerrer yükleme ön kontrolü (§14)."""
    account = job_service.ensure_known_account(manager, body.account)
    target = normalize_target(body.target)
    return await precheck_service.run_precheck(
        config=config,
        upload_hashes=repos.upload_hashes,
        manager=manager,
        account=account,
        target=target,
        topic=int(body.topic) if body.topic is not None else None,
        caption=str(body.caption or ""),
        file_path=body.file_path,
        file_hash=body.hash,
        scan_limit=int(body.scan_limit),
    )
