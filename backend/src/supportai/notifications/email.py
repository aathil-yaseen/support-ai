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


def _line(value: str, limit: int = 120) -> str:
    """Header-safe single line (ticket subjects are user input)."""
    flat = " ".join(value.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _quote(body: str, limit: int = 4000) -> str:
    text = body if len(body) <= limit else body[:limit] + "\n[…]"
    return "\n".join(f"> {line}" for line in text.splitlines())


def portal_verify_email(to: str, name: str, org_name: str, link: str) -> Email:
    return Email(
        to=to,
        subject=f"Confirm your email for {_line(org_name)}",
        text=(
            f"Hi {_line(name, 80)},\n\n"
            f"Confirm your email address to open your {_line(org_name)} help center account:\n\n"
            f"{link}\n\nThe link is valid for 24 hours. If you did not ask for this, ignore it."
        ),
    )


def portal_already_registered_email(to: str, org_name: str, login_link: str) -> Email:
    return Email(
        to=to,
        subject=f"Your {_line(org_name)} help center account",
        text=(
            "Someone (hopefully you) tried to create a support account with this email address, "
            "but you already have one.\n\n"
            f"Sign in here: {login_link}\n\n"
            "Forgot your password? Use the reset link on the sign-in page."
        ),
    )


def ticket_received_email(
    to: str, name: str, org_name: str, number: int, subject: str, link: str
) -> Email:
    return Email(
        to=to,
        subject=f"[#{number}] We received your request: {_line(subject)}",
        text=(
            f"Hi {_line(name, 80)},\n\n"
            f"Thanks for contacting {_line(org_name)}. Your request #{number} is in our queue "
            "and the team will reply soon.\n\n"
            f"Follow it here: {link}\n"
        ),
    )


def agent_reply_email(
    to: str,
    name: str,
    org_name: str,
    number: int,
    subject: str,
    body: str,
    link: str,
    *,
    resolved: bool = False,
) -> Email:
    """A reply; when it also resolved the request, one email says both."""
    follow = (
        f"We marked this request as resolved. How did we do? Rate the help you got, or reply "
        f"if it is not solved: {link}\n"
        if resolved
        else f"Reply or follow the request here: {link}\n"
    )
    return Email(
        to=to,
        subject=f"[#{number}] {'Resolved' if resolved else 'New reply'}: {_line(subject)}",
        text=(
            f"Hi {_line(name, 80)},\n\n{_line(org_name)} replied to your request #{number}:\n\n"
            f"{_quote(body)}\n\n{follow}"
        ),
    )


def ticket_resolved_email(
    to: str, name: str, org_name: str, number: int, subject: str, link: str
) -> Email:
    return Email(
        to=to,
        subject=f"[#{number}] Resolved: {_line(subject)}",
        text=(
            f"Hi {_line(name, 80)},\n\n"
            f"{_line(org_name)} marked your request #{number} as resolved.\n\n"
            f"How did we do? Rate the help you got, or reply if it is not solved: {link}\n"
        ),
    )


def ticket_assigned_email(to: str, agent: str, number: int, subject: str, link: str) -> Email:
    return Email(
        to=to,
        subject=f"[#{number}] Assigned to you: {_line(subject)}",
        text=f"Hi {_line(agent, 80)},\n\nTicket #{number} was assigned to you.\n\n{link}\n",
    )


def customer_replied_email(
    to: str, agent: str, customer: str, number: int, subject: str, body: str, link: str
) -> Email:
    return Email(
        to=to,
        subject=f"[#{number}] Customer replied: {_line(subject)}",
        text=(
            f"Hi {_line(agent, 80)},\n\n{_line(customer, 80)} replied on ticket #{number}:\n\n"
            f"{_quote(body)}\n\n{link}\n"
        ),
    )


def sla_breached_email(
    to: str, agent: str, number: int, subject: str, kind: str, link: str
) -> Email:
    target = "first response" if kind == "first_response" else "resolution"
    return Email(
        to=to,
        subject=f"[#{number}] SLA missed ({target}): {_line(subject)}",
        text=(
            f"Hi {_line(agent, 80)},\n\nTicket #{number} missed its {target} target.\n\n{link}\n"
        ),
    )
