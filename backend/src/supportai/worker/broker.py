"""Taskiq broker shared by the API (to enqueue) and the worker process (to execute).

Run the worker with:  taskiq worker supportai.worker.broker:broker supportai.worker.tasks
"""

from __future__ import annotations

from taskiq import AsyncBroker, InMemoryBroker, SimpleRetryMiddleware
from taskiq_redis import ListQueueBroker

from supportai.core.config import get_settings


def _make_broker() -> AsyncBroker:
    settings = get_settings()
    if settings.app_env == "test":
        # Executes tasks in-process when they are enqueued: deterministic tests, no Redis.
        return InMemoryBroker(await_inplace=True)
    # Tasks marked retry_on_error=True are retried up to their max_retries.
    return ListQueueBroker(settings.redis_url, queue_name="supportai:tasks").with_middlewares(
        SimpleRetryMiddleware(default_retry_count=3)
    )


broker = _make_broker()
