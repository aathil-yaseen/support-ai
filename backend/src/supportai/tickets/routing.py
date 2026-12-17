"""Automatic assignment of new tickets.

A new ticket without an assignee goes to the active, ONLINE member with the fewest open tickets,
as long as they are below their own cap (`max_open_tickets`). Ties go to whoever received a
new ticket least recently. Workspaces can turn this off in settings (`auto_assign`).

Routing runs inside the ticket's transaction under a per-workspace advisory lock, so two
tickets created at once cannot both push the same agent over their cap.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.auth.models import User
from supportai.orgs.models import Availability, Membership, MembershipStatus, Organization
from supportai.tickets.models import ACTIVE_STATUSES, Ticket


async def auto_assign_enabled(db: AsyncSession, org_id: uuid.UUID) -> bool:
    org = await db.get(Organization, org_id)
    return bool(org and org.settings.get("auto_assign", True))


async def pick_assignee(db: AsyncSession, org_id: uuid.UUID) -> tuple[uuid.UUID, str] | None:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"route:{org_id}"},
    )
    open_tickets = (
        select(func.count())
        .where(
            Ticket.org_id == org_id,
            Ticket.assignee_id == Membership.id,
            Ticket.status.in_(ACTIVE_STATUSES),
        )
        .correlate(Membership)
        .scalar_subquery()
    )
    last_received = (
        select(func.max(Ticket.created_at))
        .where(Ticket.org_id == org_id, Ticket.assignee_id == Membership.id)
        .correlate(Membership)
        .scalar_subquery()
    )
    row = (
        await db.execute(
            select(Membership.id, User.name)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.org_id == org_id,
                Membership.status == MembershipStatus.ACTIVE,
                Membership.availability == Availability.ONLINE,
                User.is_active.is_(True),
                open_tickets < Membership.max_open_tickets,
            )
            .order_by(
                open_tickets,
                func.coalesce(last_received, text("'-infinity'::timestamptz")),
                Membership.created_at,
            )
            .limit(1)
        )
    ).one_or_none()
    return (row[0], row[1]) if row else None
