"""Periodic ticket maintenance: record SLA breaches and close long-resolved tickets.

Runs every minute from the scheduler. Candidate ids come from SECURITY DEFINER functions (one
cross-tenant query); each workspace is then processed in its own transaction with its tenant
context, so row-level security stays in force for the writes.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from supportai.core.config import Settings
from supportai.core.db import set_context, utcnow
from supportai.tickets import sla
from supportai.tickets.effects import Effects, email_assignee
from supportai.tickets.models import Ticket, TicketStatus
from supportai.tickets.service import SYSTEM, _apply_status, _event

log = structlog.get_logger(__name__)


async def _candidates(sessionmaker: async_sessionmaker, sql: str, at: datetime) -> dict:
    async with sessionmaker() as db:
        rows = (await db.execute(text(sql), {"at": at})).all()
    by_org: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for org_id, ticket_id in rows:
        by_org[org_id].append(ticket_id)
    return by_org


async def record_sla_breaches(
    sessionmaker: async_sessionmaker, fx: Effects, now: datetime | None = None
) -> int:
    now = now or utcnow()
    by_org = await _candidates(
        sessionmaker, "SELECT org_id, ticket_id FROM sla_due_tickets(:at)", now
    )
    count = 0
    for org_id, ids in by_org.items():
        async with sessionmaker() as db:
            await set_context(db, org_id=org_id)
            rows = await db.scalars(
                select(Ticket)
                .where(Ticket.org_id == org_id, Ticket.id.in_(ids))
                .with_for_update(skip_locked=True)
            )
            breached: list[tuple[Ticket, str]] = []
            for ticket in rows.all():
                for kind in sla.detect_breaches(ticket, now):
                    due = (
                        ticket.first_response_due_at
                        if kind == "first_response"
                        else ticket.resolution_due_at
                    )
                    db.add(
                        _event(
                            ticket,
                            SYSTEM,
                            "sla_breached",
                            {"kind": kind, "due_at": due.isoformat() if due else None},
                        )
                    )
                    breached.append((ticket, kind))
            await db.commit()
            for ticket, kind in breached:
                fx.staff(ticket, "sla.breached", kind=kind)
                await email_assignee(db, fx, ticket, "sla_breached", sla_kind=kind)
            count += len(breached)
    return count


async def auto_close_resolved(
    sessionmaker: async_sessionmaker,
    settings: Settings,
    fx: Effects,
    now: datetime | None = None,
) -> int:
    now = now or utcnow()
    cutoff = now - timedelta(days=settings.auto_close_days)
    by_org = await _candidates(
        sessionmaker, "SELECT org_id, ticket_id FROM autoclose_due_tickets(:at)", cutoff
    )
    count = 0
    for org_id, ids in by_org.items():
        async with sessionmaker() as db:
            await set_context(db, org_id=org_id)
            rows = await db.scalars(
                select(Ticket)
                .where(
                    Ticket.org_id == org_id,
                    Ticket.id.in_(ids),
                    Ticket.status == TicketStatus.RESOLVED,
                )
                .with_for_update(skip_locked=True)
            )
            closed = []
            for ticket in rows.all():
                events: list = []
                await _apply_status(
                    db, ticket, SYSTEM, TicketStatus.CLOSED, events, now, reason="auto"
                )
                ticket.updated_at = now
                db.add_all(events)
                closed.append(ticket)
            await db.commit()
            for ticket in closed:
                fx.staff(ticket, "ticket.updated")
                fx.customer(ticket, "ticket.updated")
            count += len(closed)
    return count
