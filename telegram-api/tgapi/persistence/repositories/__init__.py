"""Tek SQLite bağlantısını paylaşan repository kompozisyonu."""
from __future__ import annotations

from ..database import Database
from .deliveries import DeliveriesRepository
from .jobs import JobsRepository, default_progress
from .upload_hashes import UploadHashesRepository
from .webhooks import WebhooksRepository

__all__ = [
    "Repositories",
    "JobsRepository",
    "UploadHashesRepository",
    "WebhooksRepository",
    "DeliveriesRepository",
    "default_progress",
]


class Repositories:
    """Aynı `Database` (tek bağlantı + RLock) üzerindeki domain repository'leri."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self.jobs = JobsRepository(database)
        self.upload_hashes = UploadHashesRepository(database)
        self.webhooks = WebhooksRepository(database)
        self.deliveries = DeliveriesRepository(database)
