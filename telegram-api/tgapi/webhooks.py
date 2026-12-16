"""Webhook teslimat motoru (CONTRACT §16).

- Job terminal (`done`/`failed`/`canceled`) → eşleşen webhook'lara `job.done|job.failed|job.canceled`.
- İmza: `X-TGAI-Signature: sha256=<HMAC-SHA256(secret, raw_body)>`; `X-TGAI-Event`, `X-TGAI-Delivery`.
- Teslimat arka planda: en fazla 3 deneme (ilk + 2 tekrar; tekrarlar 1 sn ve 5 sn sonra), her deneme 5 sn timeout.
- `pending` kayıtlar `next_attempt_at` ile DB'de tutulur; restart'ta kaldığı yerden devam eder.
- `webhook.test`: senkron tek deneme; başarısız olsa da API 200 + `delivered:false` döner.
- Worker'ı bloklamaz; tüm I/O `httpx.AsyncClient` iledir.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from .domain.ids import new_delivery_id
from .domain.time import iso_utc, parse_iso_utc, utc_now
from .persistence.repositories import DeliveriesRepository, JobsRepository, WebhooksRepository

logger = logging.getLogger("tgapi.webhooks")

WEBHOOK_USER_AGENT = "TG-AI-Panel-Webhook/0.1"
MAX_ATTEMPTS = 3
RETRY_DELAYS = (1.0, 5.0)  # 1. tekrar (1 sn), 2. tekrar (5 sn)
REQUEST_TIMEOUT = 5.0
EVENT_BY_STATUS = {"done": "job.done", "failed": "job.failed", "canceled": "job.canceled"}
ALL_WEBHOOK_EVENTS = ("job.done", "job.failed", "job.canceled")


def sign_payload(secret: str, raw_body: bytes) -> str:
    """`sha256=<hex>` biçiminde HMAC-SHA256 imzası."""
    digest = hmac.new(str(secret).encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return "sha256=" + digest


def build_payload(event: str, delivery_id: str, job: dict[str, Any] | None, *, created_at: str | None = None) -> str:
    """Teslimat gövdesini (raw JSON string) üretir; imza bu baytlar üzerinden hesaplanır."""
    payload = {
        "event": event,
        "delivery_id": delivery_id,
        "created_at": created_at or utc_now(),
        "job": job,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def public_webhook(row: dict[str, Any], *, include_secret: bool = False) -> dict[str, Any]:
    """API için webhook nesnesi: `secret` yalnız `include_secret=True` (oluşturma) döner."""
    data: dict[str, Any] = {
        "id": row["id"],
        "url": row["url"],
        "events": list(row.get("events") or []),
        "account": row.get("account"),
        "enabled": bool(row.get("enabled", True)),
        "secret_set": True,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_secret:
        data["secret"] = row["secret"]
    return data


class WebhookDispatcher:
    """Arka plan webhook teslimatçısı (tek event loop; uygulama lifespan'ında başlar/durur)."""

    def __init__(
        self,
        webhooks: WebhooksRepository,
        deliveries: DeliveriesRepository,
        jobs: JobsRepository,
        *,
        max_attempts: int = MAX_ATTEMPTS,
        retry_delays: tuple[float, ...] = RETRY_DELAYS,
        request_timeout: float = REQUEST_TIMEOUT,
    ) -> None:
        self.webhooks = webhooks
        self.deliveries = deliveries
        self.jobs = jobs
        self.max_attempts = int(max_attempts)
        self.retry_delays = tuple(float(x) for x in retry_delays)
        self.request_timeout = float(request_timeout)
        self._client: httpx.AsyncClient | None = None
        self._tasks: set[asyncio.Task[Any]] = set()
        self._started = False
        self._closing = False

    # ------------------------------------------------------------------ yaşam döngüsü
    async def start(self) -> None:
        """HTTP istemcisini açar ve restart'tan kalan `pending` teslimatları planlar."""
        if self._started:
            return
        self._started = True
        self._closing = False
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(self.request_timeout),
            follow_redirects=False,
            headers={"User-Agent": WEBHOOK_USER_AGENT},
        )
        try:
            pending = self.deliveries.list_pending_deliveries()
        except Exception:  # noqa: BLE001
            logger.exception("Bekleyen webhook teslimatları okunamadı")
            pending = []
        if pending:
            logger.info("Webhook restart kurtarma: %d bekleyen teslimat planlanıyor.", len(pending))
        for row in pending:
            self._resume_pending(row)

    async def stop(self) -> None:
        """Arka plan görevlerini iptal eder; pending kayıtlar DB'de kalır (restart'ta devam)."""
        self._closing = True
        tasks, self._tasks = list(self._tasks), set()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001
                pass
        self._started = False

    def _spawn(self, coro: Any) -> asyncio.Task[Any] | None:
        """Arka plan görevi başlatır (event loop yoksa/hata varsa None)."""
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            logger.warning("Webhook arka plan görevi için çalışan event loop yok; atlandı.")
            return None
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _resume_pending(self, row: dict[str, Any]) -> None:
        """Restart'tan kalan pending teslimatı `next_attempt_at`e göre planlar."""
        if self._closing:
            return
        delivery_id = str(row["id"])
        attempts = int(row.get("attempts") or 0)
        if attempts >= self.max_attempts:
            self.deliveries.update_delivery(
                delivery_id,
                status="failed",
                last_error=row.get("last_error") or "maksimum deneme sayısına ulaşıldı",
                next_attempt_at=None,
            )
            return
        due = parse_iso_utc(row.get("next_attempt_at"))
        delay = 0.0
        if due is not None:
            delay = max(0.0, (due - datetime.now(timezone.utc)).total_seconds())
        self._spawn(self._resume_delivery(delivery_id, delay))

    async def _resume_delivery(self, delivery_id: str, delay: float) -> None:
        try:
            if delay > 0:
                await asyncio.sleep(delay)
            await self._run_delivery(delivery_id)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Webhook resume hatası [delivery_id=%s]", delivery_id)

    # ------------------------------------------------------------------ olay üretimi
    def notify_job_terminal(self, job: dict[str, Any]) -> None:
        """Job terminal duruma geçtiğinde eşleşen webhook'lar için teslimat oluşturur.

        Worker tarafından çağrılır; yalnız DB yazımı + `create_task` yapar, ağ I/O'su
        arka plan görevindedir (worker'ı bloklamaz).
        """
        event = EVENT_BY_STATUS.get(str(job.get("status")))
        if event is None:
            return
        try:
            webhooks = self.webhooks.list_webhooks()
        except Exception:  # noqa: BLE001
            logger.exception("Webhook listesi okunamadı [job_id=%s]", job.get("id"))
            return
        public_job = self.jobs.public_job(job)
        for webhook in webhooks:
            if not webhook.get("enabled"):
                continue
            account = webhook.get("account")
            if account is not None and account != job.get("account"):
                continue
            if event not in (webhook.get("events") or []):
                continue
            delivery_id = new_delivery_id()
            payload = build_payload(event, delivery_id, public_job)
            try:
                self.deliveries.create_delivery(
                    webhook_id=str(webhook["id"]),
                    event=event,
                    job_id=str(job.get("id")),
                    payload_json=payload,
                    delivery_id=delivery_id,
                )
            except Exception:  # noqa: BLE001
                logger.exception(
                    "Webhook teslimat kaydı oluşturulamadı [webhook_id=%s job_id=%s]", webhook.get("id"), job.get("id")
                )
                continue
            self._spawn(self._run_delivery(delivery_id, webhook_id=str(webhook["id"])))

    # ------------------------------------------------------------------ HTTP
    async def _post_once(
        self,
        *,
        url: str,
        raw_body: bytes,
        secret: str,
        event: str,
        delivery_id: str,
    ) -> tuple[bool, int | None, str | None, int]:
        """Tek POST denemesi: `(ok, status_code|None, error|None, duration_ms)`."""
        started = time.perf_counter()
        headers = {
            "Content-Type": "application/json",
            "User-Agent": WEBHOOK_USER_AGENT,
            "X-TGAI-Event": event,
            "X-TGAI-Delivery": delivery_id,
            "X-TGAI-Signature": sign_payload(secret, raw_body),
        }

        def elapsed_ms() -> int:
            return int(round((time.perf_counter() - started) * 1000))

        try:
            client = self._client
            if client is not None:
                response = await client.post(url, content=raw_body, headers=headers)
            else:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(self.request_timeout), follow_redirects=False
                ) as temp:
                    response = await temp.post(url, content=raw_body, headers=headers)
            status = int(response.status_code)
            if 200 <= status < 300:
                return True, status, None, elapsed_ms()
            return False, status, f"HTTP {status}", elapsed_ms()
        except httpx.TimeoutException as exc:
            return False, None, f"timeout: {type(exc).__name__}", elapsed_ms()
        except httpx.HTTPError as exc:
            return False, None, f"{type(exc).__name__}: {exc}", elapsed_ms()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            return False, None, f"{type(exc).__name__}: {exc}", elapsed_ms()

    async def _run_delivery(self, delivery_id: str, *, webhook_id: str | None = None) -> None:
        """Bir teslimatı en fazla `max_attempts` kez dener; arada 1 sn ve 5 sn bekler."""
        try:
            while True:
                row = self.deliveries.get_delivery(delivery_id)
                if row is None or row["status"] != "pending":
                    return
                wh = self.webhooks.get_webhook(webhook_id or str(row["webhook_id"]))
                if wh is None:
                    self.deliveries.update_delivery(
                        delivery_id, status="failed", last_error="webhook kaydı bulunamadı", next_attempt_at=None
                    )
                    return
                attempt_no = int(row.get("attempts") or 0) + 1
                raw = str(row.get("payload_json") or "").encode("utf-8")
                ok, status_code, error, duration_ms = await self._post_once(
                    url=str(wh["url"]),
                    raw_body=raw,
                    secret=str(wh["secret"]),
                    event=str(row["event"]),
                    delivery_id=str(row["id"]),
                )
                logger.info(
                    "Webhook denemesi [webhook_id=%s delivery_id=%s event=%s deneme=%s/%s ok=%s status=%s süre=%sms]",
                    wh["id"],
                    delivery_id,
                    row["event"],
                    attempt_no,
                    self.max_attempts,
                    ok,
                    status_code,
                    duration_ms,
                )
                if ok:
                    self.deliveries.update_delivery(
                        delivery_id,
                        status="delivered",
                        attempts=attempt_no,
                        last_status_code=status_code,
                        last_error=None,
                        delivered_at=utc_now(),
                        next_attempt_at=None,
                    )
                    return
                if attempt_no >= self.max_attempts:
                    self.deliveries.update_delivery(
                        delivery_id,
                        status="failed",
                        attempts=attempt_no,
                        last_status_code=status_code,
                        last_error=error,
                        next_attempt_at=None,
                    )
                    logger.warning(
                        "Webhook teslim edilemedi (deneme tükendi) [webhook_id=%s delivery_id=%s]: %s",
                        wh["id"],
                        delivery_id,
                        error,
                    )
                    return
                delay = self.retry_delays[min(attempt_no - 1, len(self.retry_delays) - 1)] if self.retry_delays else 0.0
                next_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
                self.deliveries.update_delivery(
                    delivery_id,
                    status="pending",
                    attempts=attempt_no,
                    last_status_code=status_code,
                    last_error=error,
                    next_attempt_at=iso_utc(next_at),
                )
                if delay > 0:
                    await asyncio.sleep(delay)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Webhook teslimatı beklenmedik hata [delivery_id=%s]", delivery_id)

    # ------------------------------------------------------------------ `POST .../test`
    async def test_webhook(self, webhook: dict[str, Any]) -> dict[str, Any]:
        """Kayıtlı URL'ye `webhook.test` ile tek deneme POST atar; sonucu döner (hata fırlatmaz)."""
        delivery_id = new_delivery_id()
        created_at = utc_now()
        payload = build_payload("webhook.test", delivery_id, None, created_at=created_at)
        self.deliveries.create_delivery(
            webhook_id=str(webhook["id"]),
            event="webhook.test",
            job_id=None,
            payload_json=payload,
            delivery_id=delivery_id,
        )
        ok, status_code, error, duration_ms = await self._post_once(
            url=str(webhook["url"]),
            raw_body=payload.encode("utf-8"),
            secret=str(webhook["secret"]),
            event="webhook.test",
            delivery_id=delivery_id,
        )
        self.deliveries.update_delivery(
            delivery_id,
            status="delivered" if ok else "failed",
            attempts=1,
            last_status_code=status_code,
            last_error=error,
            delivered_at=utc_now() if ok else None,
            next_attempt_at=None,
        )
        logger.info(
            "Webhook test [webhook_id=%s delivery_id=%s ok=%s status=%s süre=%sms]",
            webhook["id"],
            delivery_id,
            ok,
            status_code,
            duration_ms,
        )
        return {
            "delivered": bool(ok),
            "status_code": status_code,
            "error": error,
            "duration_ms": int(duration_ms),
            "event": "webhook.test",
            "delivery_id": delivery_id,
        }
