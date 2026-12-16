"""Job listeleme/iptal/retry/SSE olay araç şemaları (4 araç)."""

from __future__ import annotations

from typing import Any, Dict, List

from .schema_common import ACCOUNT_PROP, schema

JOB_STATUS_VALUES = [
    "queued",
    "running",
    "uploading",
    "sending",
    "downloading",
    "done",
    "failed",
    "canceled",
]
JOB_KIND_VALUES = [
    "upload",
    "send_message",
    "download",
    "forward",
    "album",
]

JOB_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "tg_list_jobs",
        "description": (
            "Job'ları filtreli listeler (GET /v1/jobs; account/status/kind/"
            "limit/offset). Salt okunur."
        ),
        "inputSchema": schema(
            {
                "account": ACCOUNT_PROP,
                "status": {
                    "type": "string",
                    "enum": JOB_STATUS_VALUES,
                    "description": "Durum filtresi.",
                },
                "kind": {
                    "type": "string",
                    "enum": JOB_KIND_VALUES,
                    "description": "Tür filtresi.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "description": "Sayfa boyutu (1..100; verilmezse API varsayılanı 20).",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Başlangıç ofseti (>=0; varsayılan 0).",
                },
            }
        ),
    },
    {
        "name": "tg_cancel_job",
        "description": (
            "Bir job'ı iptal eder (POST /v1/jobs/{job_id}/cancel). queued iş "
            "anında, aktif iş parça bitince durur; mesaj gönderilmez."
        ),
        "inputSchema": schema(
            {
                "job_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "İptal edilecek job ID'si.",
                }
            },
            required=["job_id"],
        ),
    },
    {
        "name": "tg_retry_job",
        "description": (
            "failed/canceled bir job'ı aynı istekle yeniden dener (POST "
            "/v1/jobs/{job_id}/retry; yeni job oluşturur, 202)."
        ),
        "inputSchema": schema(
            {
                "job_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Yeniden denenecek job ID'si.",
                }
            },
            required=["job_id"],
        ),
    },
    {
        "name": "tg_job_events",
        "description": (
            "Job olaylarını SSE akışından dinler ve `{events:[{event,data}]}` "
            "döndürür. `end` (terminal) veya `timeout` olayında ya da "
            "`timeout_seconds` dolunca durur; sonsuza kadar bloklamaz. "
            "`data` mümkünse JSON olarak ayrıştırılır."
        ),
        "inputSchema": schema(
            {
                "job_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Olayları izlenecek job ID'si.",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 300,
                    "description": (
                        "Akışı en fazla bu kadar saniye dinle (1..300; "
                        "varsayılan 30)."
                    ),
                },
            },
            required=["job_id"],
        ),
    },
]
