"""Saf kimlik üreticileri."""
from __future__ import annotations

import secrets


def new_job_id() -> str:
    """`job_<12 hex>` biçiminde job kimliği."""
    return "job_" + secrets.token_hex(6)


def new_webhook_id() -> str:
    """`wh_<12 hex>` biçiminde webhook kimliği."""
    return "wh_" + secrets.token_hex(6)


def new_delivery_id() -> str:
    """`dl_<12 hex>` biçiminde teslimat kimliği."""
    return "dl_" + secrets.token_hex(6)
