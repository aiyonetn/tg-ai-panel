"""Job akışı ortak servisi: hesap/hedef doğrulama, idempotency ve job işlemleri."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from ..domain.constants import ALL_STATUSES
from ..domain.errors import ApiError

VALID_KINDS = ("upload", "send_message", "download", "forward", "album")


def ensure_known_account(manager: Any, raw_account: str | None) -> str:
    """İstek gövdesindeki hesabı çözer; bilinmeyen hesapta 404 `ACCOUNT_UNKNOWN`."""
    account = manager.default_account if raw_account is None else raw_account.strip()
    if not manager.is_known(account):
        raise ApiError(
            "ACCOUNT_UNKNOWN",
            f"Bilinmeyen hesap: {account!r}. Tanımlı hesaplar: {', '.join(manager.account_ids())}",
            404,
            details={"accounts": manager.account_ids()},
        )
    return account


def read_account(manager: Any, raw_account: str | None) -> str:
    """Salt okunur uçlarda hesap parametresini çözer (yoksa varsayılan hesap)."""
    return (raw_account.strip() if raw_account else "") or manager.default_account


def request_hash(request_summary: dict[str, Any]) -> str:
    """Normalize edilmiş istek özetinin sha256'sı (idempotency karşılaştırması)."""
    canonical = json.dumps(request_summary, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def find_replay(
    repos: Any,
    account: str,
    kind: str,
    idempotency_key: str | None,
    req_hash: str,
) -> dict[str, Any] | None:
    """Idempotent replay varsa mevcut job satırını döner; farklı gövde 409 `IDEMPOTENCY_CONFLICT`."""
    if not idempotency_key:
        return None
    existing = repos.jobs.find_idempotent(account, kind, idempotency_key)
    if existing is None:
        return None
    if existing["request_hash"] == req_hash:
        return existing
    raise ApiError(
        "IDEMPOTENCY_CONFLICT",
        f"'{idempotency_key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
        409,
        details={"idempotency_key": idempotency_key, "existing_job_id": existing["id"]},
    )


def create_job(
    repos: Any,
    *,
    kind: str,
    account: str,
    request: dict[str, Any],
    request_hash: str,
    idempotency_key: str | None,
    progress: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Job'ı atomik oluşturur; yarış durumunda idempotency çakışması kontrol edilir."""
    job, replayed = repos.jobs.create_or_get_job(
        kind=kind,
        account=account,
        request=request,
        request_hash=request_hash,
        idempotency_key=idempotency_key,
        progress=progress,
    )
    if job is None:
        existing = repos.jobs.find_idempotent(account, kind, idempotency_key or "")
        raise ApiError(
            "IDEMPOTENCY_CONFLICT",
            f"'{idempotency_key}' idempotency anahtarı farklı bir istekle daha önce kullanılmış.",
            409,
            details={"idempotency_key": idempotency_key, "existing_job_id": existing["id"] if existing else None},
        )
    return job, bool(replayed)


def dispatch_job(worker: Any, job: dict[str, Any], replayed: bool) -> None:
    """Yeni oluşturulan job'ı worker'a teslim eder (replay'de tekrar submit edilmez)."""
    if not replayed:
        worker.submit(job)


def public_job(repos: Any, job: dict[str, Any]) -> dict[str, Any]:
    """Job satırını API gösterimine çevirir."""
    return repos.jobs.public_job(job)


def list_jobs(
    repos: Any,
    *,
    account: str | None,
    status: str | None,
    kind: str | None,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    """Job listesini filtreleyip API veri zarfını döner."""
    if status is not None and status not in ALL_STATUSES:
        raise ApiError(
            "VALIDATION_ERROR",
            f"Geçersiz status: {status!r}. Geçerli değerler: {', '.join(ALL_STATUSES)}",
            422,
            details={"field": "status", "allowed": list(ALL_STATUSES)},
        )
    if kind is not None and kind not in VALID_KINDS:
        raise ApiError(
            "VALIDATION_ERROR",
            f"Geçersiz kind: {kind!r}. Geçerli değerler: {', '.join(VALID_KINDS)}",
            422,
            details={"field": "kind", "allowed": list(VALID_KINDS)},
        )
    account_filter = account.strip() if account and account.strip() else None
    items, total = repos.jobs.list_jobs(
        account=account_filter, status=status, kind=kind, limit=limit, offset=offset
    )
    return {
        "items": [repos.jobs.public_job(job) for job in items],
        "count": len(items),
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def require_job(repos: Any, job_id: str) -> dict[str, Any]:
    """Job satırını getirir; yoksa 404 `NOT_FOUND`."""
    job = repos.jobs.get_job(job_id)
    if job is None:
        raise ApiError("NOT_FOUND", f"Job bulunamadı: {job_id}", 404, details={"job_id": job_id})
    return job


def get_job(repos: Any, job_id: str) -> dict[str, Any]:
    """Job'ı API gösterimiyle döner; yoksa 404 `NOT_FOUND`."""
    return repos.jobs.public_job(require_job(repos, job_id))


async def wait_job(repos: Any, worker: Any, job_id: str, timeout_seconds: float) -> dict[str, Any]:
    """Job terminal olana kadar bekler; `{job, timed_out}` döner."""
    result = await worker.wait(job_id, timeout_seconds=timeout_seconds)
    return {
        "job": repos.jobs.public_job(result["job"]),
        "timed_out": bool(result["timed_out"]),
    }


async def cancel_job(repos: Any, worker: Any, job_id: str) -> dict[str, Any]:
    """Job'ı iptal eder ve güncel gösterimini döner."""
    job = await worker.cancel(job_id)
    return repos.jobs.public_job(job)


async def retry_job(
    repos: Any,
    worker: Any,
    job_id: str,
    idempotency_key: str | None,
) -> tuple[dict[str, Any], bool]:
    """Failed/canceled job için retry oluşturur; `(public_job, replayed)` döner."""
    job, replayed = await worker.retry(job_id, idempotency_key=idempotency_key)
    return repos.jobs.public_job(job), bool(replayed)
