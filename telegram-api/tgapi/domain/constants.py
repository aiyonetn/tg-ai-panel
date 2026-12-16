"""Durum ve limit sabitleri."""
from __future__ import annotations

TERMINAL_STATUSES = ("done", "failed", "canceled")
ACTIVE_STATUSES = ("running", "uploading", "sending", "downloading")
ALL_STATUSES = ("queued", "running", "uploading", "sending", "downloading", "done", "failed", "canceled")
