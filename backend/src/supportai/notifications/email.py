"""Outgoing email: message model, delivery backends and templates.

Backends: `smtp` (real delivery; Mailpit in development), `console` (prints the message to the
log for local development without an SMTP server), `memory` (tests only; refused in production).
"""

from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Protocol

import structlog
from pydantic import BaseModel, EmailStr

from supportai.core.config import Settings

log = structlog.get_logger(__name__)


class Email(BaseModel):
    to: EmailStr
    subject: str
    text: str


class EmailBackend(Protocol):
    async def send(self, email: Email) -> None: ...


class ConsoleEmailBackend:
    async def send(self, email: Email) -> None:
        log.info("email.console", to=email.to, subject=email.subject, body=email.text)


class MemoryEmailBackend:
    outbox: list[Email] = []

    async def send(self, email: Email) -> None:
        MemoryEmailBackend.outbox.append(email)


class SmtpEmailBackend:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _send_sync(self, email: Email) -> None:
        s = self.settings
        msg = EmailMessage()
        msg["From"] = s.email_from
        msg["To"] = email.to
        msg["Subject"] = email.subject
        msg["Message-ID"] = make_msgid(domain="supportai")
        msg.set_content(email.text)
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
            if s.smtp_starttls:
                smtp.starttls()
            if s.smtp_username and s.smtp_password:
                smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
            smtp.send_message(msg)

    async def send(self, email: Email) -> None:
        await asyncio.to_thread(self._send_sync, email)


def get_email_backend(settings: Settings) -> EmailBackend:
    match settings.email_backend:
        case "smtp":
            return SmtpEmailBackend(settings)
        case "memory":
            return MemoryEmailBackend()
        case _:
            return ConsoleEmailBackend()


# --- Templates -------------------------------------------------------------------------------


def password_reset_email(to: str, name: str, link: str, ttl_minutes: int) -> Email:
    return Email(
        to=to,
        subject="Reset your SupportAI password",
        text=(
            f"Hi {name},\n\n"
            "We received a request to reset your SupportAI password. Open this link to choose a "
            f"new one (valid for {ttl_minutes} minutes):\n\n{link}\n\n"
            "If you did not ask for this, you can ignore this email; your password stays the same."
        ),
    )


def invitation_email(to: str, org_name: str, inviter: str, role: str, link: str) -> Email:
    return Email(
        to=to,
        subject=f"{inviter} invited you to {org_name} on SupportAI",
        text=(
            f"{inviter} invited you to join {org_name} on SupportAI as {role.lower()}.\n\n"
            f"Accept the invitation:\n\n{link}\n\n"
            "If you were not expecting this invitation, you can ignore this email."
        ),
    )
