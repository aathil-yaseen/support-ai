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


@broker.task(task_name="ingest_knowledge_source", retry_on_error=True, max_retries=2)
async def ingest_knowledge_source(org_id: str, source_id: str, revision: int) -> None:
    """Parse, chunk and embed one knowledge source revision (stale revisions are skipped)."""
    import uuid

    from supportai.knowledge.embeddings import get_embedder
    from supportai.knowledge.ingest import ingest_source
    from supportai.worker.context import resources

    settings = get_settings()
    await ingest_source(
        uuid.UUID(org_id),
        uuid.UUID(source_id),
        revision,
        res=resources(),
        settings=settings,
        embedder=get_embedder(settings),
    )


async def enqueue_ingest(org_id: object, source_id: object, revision: int) -> None:
    await ingest_knowledge_source.kiq(str(org_id), str(source_id), revision)


@broker.task(task_name="analyze_ticket", retry_on_error=True, max_retries=2)
async def analyze_ticket(org_id: str, ticket_id: str) -> None:
    """Embed a new ticket (for similar tickets) and triage it with AI when configured."""
    import uuid

    from supportai.ai.service import analyze_ticket as run_analysis
    from supportai.knowledge.embeddings import get_embedder
    from supportai.worker.context import resources

    settings = get_settings()
    await run_analysis(
        uuid.UUID(org_id),
        uuid.UUID(ticket_id),
        res=resources(),
        settings=settings,
        embedder=get_embedder(settings),
    )


async def enqueue_analyze(org_id: str, ticket_id: str) -> None:
    await analyze_ticket.kiq(org_id, ticket_id)
