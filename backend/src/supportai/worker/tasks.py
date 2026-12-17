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
