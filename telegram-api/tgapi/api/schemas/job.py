"""Job istek/yanıt şemaları."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class RetryRequest(BaseModel):
    """`POST /v1/jobs/{job_id}/retry` opsiyonel gövdesi."""

    model_config = ConfigDict(extra="forbid")
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=128, description="Yoksa `retry:<kaynak_job_id>` kullanılır."
    )


class JobProgress(BaseModel):
    bytes_done: int = 0
    bytes_total: int = 0
    percent: float = 0.0
    speed_mb_s: float = 0.0
    parts_done: int = 0
    parts_total: int = 0
    in_flight: int = 0
    elapsed_s: float = 0.0
    flood_waits: int = 0
    retries: int = 0


class JobError(BaseModel):
    code: str
    message: str
    retryable: bool = False


class Job(BaseModel):
    id: str
    kind: Literal["upload", "send_message", "download", "forward", "album"]
    account: str
    status: Literal["queued", "running", "uploading", "sending", "downloading", "done", "failed", "canceled"]
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    idempotency_key: str | None = None
    request: dict[str, Any] = Field(description="Güvenli, normalize edilmiş istek özeti (varsayılanlar doldurulmuş).")
    progress: JobProgress
    result: dict[str, Any] | None = None
    error: JobError | None = None


class JobEnvelope(BaseModel):
    ok: bool = True
    data: Job
    request_id: str


class JobsData(BaseModel):
    items: list[Job]
    count: int = Field(description="Bu sayfadaki öğe sayısı (`len(items)`).")
    total: int = Field(description="Filtreye uyan toplam job sayısı (limit/offset'ten bağımsız).")
    limit: int
    offset: int


class JobsEnvelope(BaseModel):
    ok: bool = True
    data: JobsData
    request_id: str


class WaitData(BaseModel):
    job: Job
    timed_out: bool = Field(description="`true` ise süre doldu, iş hâlâ terminal değil (iş iptal edilmez).")


class WaitEnvelope(BaseModel):
    ok: bool = True
    data: WaitData
    request_id: str
