"""Background tasks. Tasks must be idempotent or safe to retry."""

from __future__ import annotations

import structlog

from supportai.core.config import get_settings
from supportai.notifications.email import Email, get_email_backend
from supportai.worker.broker import broker

log = structlog.get_logger(__name__)


@broker.task(task_name="send_email", retry_on_error=True, max_retries=3)
async def send_email(email: dict) -> None:
    message = Email.model_validate(email)
    await get_email_backend(get_settings()).send(message)
    log.info("email.sent", subject=message.subject)


async def enqueue_email(email: Email) -> None:
    await send_email.kiq(email.model_dump())


@broker.task(task_name="ticket_maintenance", schedule=[{"cron": "* * * * *"}])
async def ticket_maintenance() -> None:
    """Every minute: record SLA breaches and auto-close long-resolved tickets."""
    from redis.asyncio import Redis

    from supportai.core.db import Database
    from supportai.realtime.hub import Realtime
    from supportai.tickets.effects import Effects
    from supportai.tickets.jobs import auto_close_resolved, record_sla_breaches

    settings = get_settings()
    db = Database(settings.database_url)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        fx = Effects()
        breaches = await record_sla_breaches(db.sessionmaker, fx)
        closed = await auto_close_resolved(db.sessionmaker, settings, fx)
        await fx.flush(Realtime(redis))
        if breaches or closed:
            log.info("tickets.maintenance", sla_breaches=breaches, auto_closed=closed)
    finally:
        await redis.aclose()
        await db.dispose()
