"""Side effects of ticket changes: live events and emails, sent after the change commits.

Services collect effects while they work and flush them once the transaction has committed,
so a rolled-back change never notifies anyone, and a delivery failure never undoes a change.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated, Any

import structlog
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.auth.models import User
from supportai.core.config import get_settings
from supportai.customers.models import Customer
from supportai.notifications import email as templates
from supportai.notifications.email import Email
from supportai.orgs.models import Membership, MembershipStatus, Organization
from supportai.realtime.hub import Realtime, customer_channel, staff_channel
from supportai.tickets.models import Ticket

log = structlog.get_logger(__name__)


@dataclass
class Effects:
    events: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    emails: list[Email] = field(default_factory=list)
    # The staff member making the change (membership id), so their own UI can skip the toast.
    by: str | None = None
    # New tickets to analyze in the background (embedding for similar tickets, AI triage).
    analyze: list[tuple[str, str]] = field(default_factory=list)

    def staff(self, ticket: Ticket, type_: str, **extra: Any) -> None:
        self.events.append(
            (
                staff_channel(ticket.org_id),
                type_,
                {"id": str(ticket.id), "number": ticket.number, "by": self.by, **extra},
            )
        )

    def customer(self, ticket: Ticket, type_: str) -> None:
        self.events.append(
            (customer_channel(ticket.org_id, ticket.customer_id), type_, {"number": ticket.number})
        )

    async def flush(self, realtime: Realtime | None) -> None:
        from supportai.worker.tasks import enqueue_analyze, enqueue_email

        emails, events, analyze = list(self.emails), list(self.events), list(self.analyze)
        self.emails.clear()
        self.events.clear()
        self.analyze.clear()
        for org_id, ticket_id in analyze:
            try:
                await enqueue_analyze(org_id, ticket_id)
            except Exception:
                log.exception("ticket.analyze_enqueue_failed", ticket=ticket_id)
        for email in emails:
            try:
                await enqueue_email(email)
            except Exception:
                log.exception("email.enqueue_failed", subject=email.subject)
        if realtime is None:
            return
        for channel, type_, data in events:
            try:
                await realtime.publish(channel, type_, data)
            except Exception:
                log.exception("realtime.publish_failed", type=type_)


def staff_link(ticket: Ticket) -> str:
    return f"{get_settings().web_base_url}/tickets/{ticket.number}"


def portal_link(org: Organization, ticket: Ticket) -> str:
    return f"{get_settings().web_base_url}/portal/{org.slug}/tickets/{ticket.number}"


async def _customer_and_org(
    db: AsyncSession, ticket: Ticket
) -> tuple[Customer | None, Organization | None]:
    return await db.get(Customer, ticket.customer_id), await db.get(Organization, ticket.org_id)


async def member_contact(
    db: AsyncSession, org_id: uuid.UUID, membership_id: uuid.UUID | None
) -> tuple[str, str] | None:
    """(email, name) of an active member, or None."""
    if membership_id is None:
        return None
    row = (
        await db.execute(
            select(User.email, User.name)
            .join(Membership, Membership.user_id == User.id)
            .where(
                Membership.id == membership_id,
                Membership.org_id == org_id,
                Membership.status == MembershipStatus.ACTIVE,
                User.is_active.is_(True),
            )
        )
    ).one_or_none()
    return (row[0], row[1]) if row else None


async def email_customer(
    db: AsyncSession, fx: Effects, ticket: Ticket, kind: str, body: str = ""
) -> None:
    customer, org = await _customer_and_org(db, ticket)
    if customer is None or org is None or not customer.email:
        return
    name = customer.name or "there"
    link = portal_link(org, ticket)
    if kind == "received":
        fx.emails.append(
            templates.ticket_received_email(
                customer.email, name, org.name, ticket.number, ticket.subject, link
            )
        )
    elif kind in ("reply", "reply_resolved"):
        fx.emails.append(
            templates.agent_reply_email(
                customer.email,
                name,
                org.name,
                ticket.number,
                ticket.subject,
                body,
                link,
                resolved=kind == "reply_resolved",
            )
        )
    elif kind == "resolved":
        fx.emails.append(
            templates.ticket_resolved_email(
                customer.email, name, org.name, ticket.number, ticket.subject, link
            )
        )


async def email_assignee(
    db: AsyncSession,
    fx: Effects,
    ticket: Ticket,
    kind: str,
    *,
    skip_membership: uuid.UUID | None = None,
    body: str = "",
    customer_name: str = "",
    sla_kind: str = "",
) -> None:
    if ticket.assignee_id is None or ticket.assignee_id == skip_membership:
        return
    contact = await member_contact(db, ticket.org_id, ticket.assignee_id)
    if contact is None:
        return
    to, name = contact
    link = staff_link(ticket)
    if kind == "assigned":
        fx.emails.append(
            templates.ticket_assigned_email(to, name, ticket.number, ticket.subject, link)
        )
    elif kind == "customer_reply":
        fx.emails.append(
            templates.customer_replied_email(
                to, name, customer_name, ticket.number, ticket.subject, body, link
            )
        )
    elif kind == "sla_breached":
        fx.emails.append(
            templates.sla_breached_email(to, name, ticket.number, ticket.subject, sla_kind, link)
        )


async def get_effects(request: Request) -> AsyncIterator[Effects]:
    """Request-scoped effects, sent only if the endpoint returns without an error."""
    fx = Effects()
    yield fx
    await fx.flush(getattr(request.app.state, "realtime", None))


Fx = Annotated[Effects, Depends(get_effects)]
