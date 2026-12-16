"""Mesaj iletme (forward) iş akışı servisi (§18) + toplu forward."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from ..api.schemas.forward import BulkForwardRequest, ForwardRequest
from ..domain.errors import ApiError
from ..domain.targets import normalize_target
from ..persistence.repositories import default_progress
from . import download_service, job_service


def _forward_request_summary(
    *,
    account: str,
    link: str | None,
    chat_target: str,
    source_msg: int,
    source_topic: int | None,
    target: str,
    topic: int | None,
    hide_author: bool,
    drop_media_captions: bool,
) -> dict[str, Any]:
    """Tekil ve toplu forward için normalize edilmiş istek özetini üretir."""
    return {
        "account": account,
        "message_link": link,
        "chat": chat_target,
        "message_id": source_msg,
        "source_topic": source_topic,
        "target": target,
        "topic": int(topic) if topic is not None else None,
        "hide_author": bool(hide_author),
        "drop_media_captions": bool(drop_media_captions),
    }


def _create_forward_job(
    repos: Any,
    worker: Any,
    *,
    account: str,
    req: dict[str, Any],
    req_hash: str,
    key: str | None,
) -> tuple[dict[str, Any], bool]:
    """`kind="forward"` job'ını oluşturur (worker dispatch çağıranın sorumluluğunda)."""
    return job_service.create_job(
        repos,
        kind="forward",
        account=account,
        request=req,
        request_hash=req_hash,
        idempotency_key=key,
        progress=default_progress(),
    )


@contextmanager
def _atomic_jobs_transaction(repos: Any) -> Iterator[None]:
    """Job yazımlarını repository DB kilidi + SQLite transaction'ı içinde atomik çalıştırır.

    `Repositories.database` üzerinden mevcut `Database.lock` (RLock) alınır ve
    `BEGIN IMMEDIATE` ile transaction açılır; blok içinde await edilmez. Hata
    durumunda tüm job satırları geri alınır. Test fake'lerinde `database`
    bulunmazsa (await'siz blok zaten bölünmediğinden) doğrudan çalışır.
    """
    database = getattr(repos, "database", None)
    lock = getattr(database, "lock", None)
    if lock is None:
        yield
        return
    with lock:
        conn = getattr(database, "conn", None)
        if conn is None:
            yield
            return
        if getattr(conn, "in_transaction", False):
            yield
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            if getattr(conn, "in_transaction", False):
                conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


async def create_forward(
    repos: Any,
    manager: Any,
    worker: Any,
    body: ForwardRequest,
) -> tuple[dict[str, Any], bool]:
    """Forward job'ı oluşturur; `(public_job, replayed)` döner."""
    account = job_service.ensure_known_account(manager, body.account)
    link, chat_target, source_msg, source_topic = download_service.resolve_download_source(
        body.message_link, body.chat, body.message_id
    )
    target = normalize_target(body.target)
    req = _forward_request_summary(
        account=account,
        link=link,
        chat_target=chat_target,
        source_msg=source_msg,
        source_topic=source_topic,
        target=target,
        topic=body.topic,
        hide_author=body.hide_author,
        drop_media_captions=body.drop_media_captions,
    )
    req_hash = job_service.request_hash(req)
    key = body.idempotency_key

    replay = job_service.find_replay(repos, account, "forward", key, req_hash)
    if replay is not None:
        return job_service.public_job(repos, replay), True

    # Hedefi şimdi çöz: geçersiz hedef 400 TARGET_INVALID; yetkisiz oturum 409.
    await manager.resolve_entity(account, target)

    job, replayed = _create_forward_job(
        repos, worker, account=account, req=req, req_hash=req_hash, key=key
    )
    job_service.dispatch_job(worker, job, replayed)
    return job_service.public_job(repos, job), replayed


async def create_bulk_forward(
    repos: Any,
    manager: Any,
    worker: Any,
    body: BulkForwardRequest,
) -> tuple[dict[str, Any], bool]:
    """Toplu forward isteğini işler; `({"jobs": [...], "count": N}, all_replayed)` döner.

    Tüm öğeler için hesap/hedef/kaynak/idempotency doğrulaması job oluşturulmadan
    önce (preflight) tamamlanır. Hedef `resolve_entity` yeni job oluşturulacaksa
    bir kez çağrılır. Her öğe tekil `create_forward` ile aynı `kind="forward"`
    job'ını ve aynı request özeti/hash'ini üretir.
    """
    account = job_service.ensure_known_account(manager, body.account)
    target = normalize_target(body.target)

    prepared: list[dict[str, Any]] = []
    seen_keys: dict[str, str] = {}
    any_new = False
    for idx, item in enumerate(body.messages):
        hide_author, drop_media_captions, topic = item.effective_options(
            hide_author=body.hide_author,
            drop_media_captions=body.drop_media_captions,
            topic=body.topic,
        )
        link, chat_target, source_msg, source_topic = download_service.resolve_download_source(
            item.message_link, item.chat, item.message_id
        )
        req = _forward_request_summary(
            account=account,
            link=link,
            chat_target=chat_target,
            source_msg=source_msg,
            source_topic=source_topic,
            target=target,
            topic=topic,
            hide_author=hide_author,
            drop_media_captions=drop_media_captions,
        )
        req_hash = job_service.request_hash(req)
        key = item.idempotency_key

        # Preflight (salt okunur): mevcut çakışmalar ve batch içi key tutarlılığı.
        replay = job_service.find_replay(repos, account, "forward", key, req_hash)
        if key:
            previous_hash = seen_keys.get(key)
            if previous_hash is not None and previous_hash != req_hash:
                raise ApiError(
                    "IDEMPOTENCY_CONFLICT",
                    f"'{key}' idempotency anahtarı aynı toplu istekte farklı bir öğeyle kullanılmış.",
                    409,
                    details={"idempotency_key": key, "item_index": idx},
                )
            seen_keys[key] = req_hash
        if replay is None:
            any_new = True
        prepared.append({"req": req, "req_hash": req_hash, "key": key})

    # Hedefi bir kez çöz: geçersiz hedef 400 TARGET_INVALID; yetkisiz oturum 409.
    # Tüm öğeler zaten replay ise tekil forward davranışı gibi resolve çağrılmaz.
    if any_new:
        await manager.resolve_entity(account, target)

    # Job satırlarını tek kritik bölge + transaction içinde oluştur: araya giren
    # eşzamanlı istek yüzünden kısmi job kalmaz; çakışmada tümü geri alınır.
    created: list[tuple[dict[str, Any], bool]] = []
    with _atomic_jobs_transaction(repos):
        resolved_replays: list[dict[str, Any] | None] = []
        for entry in prepared:
            # Tüm idempotency kontrolleri önce: çakışma varsa hiç insert yapılmaz.
            resolved_replays.append(
                job_service.find_replay(repos, account, "forward", entry["key"], entry["req_hash"])
            )
        for entry, replay in zip(prepared, resolved_replays):
            if replay is not None:
                created.append((replay, True))
                continue
            job, replayed = _create_forward_job(
                repos,
                worker,
                account=account,
                req=entry["req"],
                req_hash=entry["req_hash"],
                key=entry["key"],
            )
            created.append((job, bool(replayed)))

    # Commit sonrası: yalnızca yeni oluşturulan job'ları worker'a teslim et.
    new_jobs = [job for job, replayed in created if not replayed]
    for job in new_jobs:
        job_service.dispatch_job(worker, job, False)

    jobs = [job_service.public_job(repos, job) for job, _replayed in created]
    return {"jobs": jobs, "count": len(jobs)}, all(replayed for _job, replayed in created)
