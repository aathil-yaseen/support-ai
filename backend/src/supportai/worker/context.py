"""Shared resources for background tasks: database, live-update publisher and file storage.

The worker process creates them on first use. When tasks run inside the API process (the
in-memory broker used by tests and local runs without Redis), the app installs its own, so
tasks use the same database pool, Redis client and storage.
"""

from __future__ import annotations

from dataclasses import dataclass

from redis.asyncio import Redis

from supportai.core.config import get_settings
from supportai.core.db import Database
from supportai.files.storage import LocalStorage
from supportai.realtime.hub import Realtime


@dataclass(slots=True)
class WorkerResources:
    db: Database
    realtime: Realtime
    storage: LocalStorage


_resources: WorkerResources | None = None


def install(resources: WorkerResources) -> None:
    global _resources
    _resources = resources


def resources() -> WorkerResources:
    global _resources
    if _resources is None:
        settings = get_settings()
        _resources = WorkerResources(
            db=Database(settings.database_url),
            realtime=Realtime(Redis.from_url(settings.redis_url, decode_responses=True)),
            storage=LocalStorage(settings.file_storage_dir),
        )
    return _resources
