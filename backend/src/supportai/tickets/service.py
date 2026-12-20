"""Ticket workflows: create, list, update, reply, internal notes and the timeline.

Staff, customers (through the portal) and the system act on tickets through the same functions,
identified by an `Actor`. Every change writes a `ticket_events` row in the same transaction, so
the timeline is a complete history. Closed tickets are read-only. Live events and emails are
collected in `Effects` and sent after the commit.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ColumnElement,
    DateTime,
    Select,
    and_,
    delete,
    func,
    literal,
    literal_column,
    or_,
    select,
    text,
    tuple_,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.auth.deps import StaffPrincipal
from supportai.auth.models import User
from supportai.core.db import utcnow
from supportai.core.errors import AppError, conflict, not_found
from supportai.core.schemas import decode_cursor
from supportai.customers import service as customers
from supportai.customers.models import Customer
from supportai.customers.schemas import CustomerSummary
from supportai.files.models import Attachment
from supportai.orgs.models import Membership, MembershipStatus
from supportai.tickets import routing, sla
from supportai.tickets.effects import Effects, email_assignee, email_customer
from supportai.tickets.models import (
    ACTIVE_STATUSES,
    ActorType,
    CsatRating,
    Tag,
    Ticket,
    TicketChannel,
    TicketEvent,
    TicketMessage,
    TicketPriority,
    TicketStatus,
    Visibility,
    ticket_tags,
)
from supportai.tickets.schemas import (
    AttachmentOut,
    CreateMessageRequest,
    CreateTicketRequest,
    CsatOut,
    EventOut,
    MemberSummary,
    MessageAuthor,
    MessageOut,
    SlaState,
    TicketOut,
    UpdateTicketRequest,
)
from supportai.tickets.state_machine import check_transition

SORTS = {
    "-updated_at": (Ticket.updated_at, True),
    "-created_at": (Ticket.created_at, True),
    "created_at": (Ticket.created_at, False),
}


AT_RISK_FRACTION = 4  # at risk once less than 1/4 of the target time remains


@dataclass(frozen=True, slots=True)
class Actor:
    """Who is acting: a staff member (membership id), a customer (customer id) or the system."""

    type: ActorType
    id: uuid.UUID | None = None

    @classmethod
    def staff(cls, principal: StaffPrincipal) -> Actor:
        return cls(ActorType.AGENT, principal.membership_id)

    @classmethod
    def customer(cls, customer_id: uuid.UUID) -> Actor:
        return cls(ActorType.CUSTOMER, customer_id)


SYSTEM = Actor(ActorType.SYSTEM)


# ---------------------------------------------------------------- helpers


async def _next_number(db: AsyncSession, org_id: uuid.UUID) -> int:
    """Allocate the next ticket number; the counter row is locked until commit."""
    result = await db.execute(
        text(
            "INSERT INTO org_counters (org_id, next_ticket_number) VALUES (:org_id, 2) "
            "ON CONFLICT (org_id) DO UPDATE "
            "SET next_ticket_number = org_counters.next_ticket_number + 1 "
            "RETURNING next_ticket_number - 1"
        ),
        {"org_id": org_id},
    )
    return int(result.scalar_one())


def _search_vector(subject: str, body: str) -> Any:
    return func.setweight(func.to_tsvector("simple", subject), literal_column("'A'")).op("||")(
        func.setweight(func.to_tsvector("simple", body[:5000]), literal_column("'B'"))
    )


def _event(ticket: Ticket, actor: Actor, type_: str, data: dict[str, Any]) -> TicketEvent:
    return TicketEvent(
        org_id=ticket.org_id,
        ticket_id=ticket.id,
        actor_type=actor.type,
        actor_id=actor.id,
        type=type_,
        data=data,
    )


async def _member_names(
    db: AsyncSession, org_id: uuid.UUID, ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    rows = await db.execute(
        select(Membership.id, User.name)
        .join(User, User.id == Membership.user_id)
        .where(Membership.org_id == org_id, Membership.id.in_(wanted))
    )
    return {mid: name for mid, name in rows.all()}


async def _active_member(db: AsyncSession, org_id: uuid.UUID, member_id: uuid.UUID) -> str:
    row = (
        await db.execute(
            select(Membership, User.name)
            .join(User, User.id == Membership.user_id)
            .where(Membership.id == member_id, Membership.org_id == org_id)
        )
    ).one_or_none()
    if row is None or row[0].status != MembershipStatus.ACTIVE:
        raise AppError(422, "ticket.invalid_assignee", "Choose an active member of this workspace.")
    return row[1]


async def _tags_by_ticket(
    db: AsyncSession, ticket_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    if not ticket_ids:
        return {}
    rows = await db.execute(
        select(ticket_tags.c.ticket_id, Tag.name)
        .join(Tag, Tag.id == ticket_tags.c.tag_id)
        .where(ticket_tags.c.ticket_id.in_(ticket_ids))
        .order_by(Tag.name)
    )
    out: dict[uuid.UUID, list[str]] = {}
    for ticket_id, name in rows.all():
        out.setdefault(ticket_id, []).append(name)
    return out


async def _set_tags(db: AsyncSession, ticket: Ticket, names: list[str]) -> tuple[list, list]:
    """Replace a ticket's tags. Returns (added, removed)."""
    current = (await _tags_by_ticket(db, [ticket.id])).get(ticket.id, [])
    added = [n for n in names if n not in current]
    removed = [n for n in current if n not in names]
    if added:
        await db.execute(
            pg_insert(Tag)
            .values([{"org_id": ticket.org_id, "name": n} for n in added])
            .on_conflict_do_nothing(constraint="uq_tags_org_name")
        )
        tag_ids = (
            await db.scalars(select(Tag.id).where(Tag.org_id == ticket.org_id, Tag.name.in_(added)))
        ).all()
        await db.execute(
            pg_insert(ticket_tags)
            .values(
                [{"ticket_id": ticket.id, "tag_id": t, "org_id": ticket.org_id} for t in tag_ids]
            )
            .on_conflict_do_nothing()
        )
    if removed:
        remove_ids = select(Tag.id).where(Tag.org_id == ticket.org_id, Tag.name.in_(removed))
        await db.execute(
            delete(ticket_tags).where(
                ticket_tags.c.ticket_id == ticket.id, ticket_tags.c.tag_id.in_(remove_ids)
            )
        )
    return added, removed


def sla_state(t: Ticket) -> SlaState:
    return SlaState(
        first_response_due_at=t.first_response_due_at,
        resolution_due_at=t.resolution_due_at,
        first_response_breached_at=t.first_response_breached_at,
        resolution_breached_at=t.resolution_breached_at,
        paused=t.sla_paused_at is not None,
        next_due_at=sla.next_due(t),
    )


async def csat_by_ticket(
    db: AsyncSession, ticket_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, CsatOut]:
    if not ticket_ids:
        return {}
    rows = await db.scalars(select(CsatRating).where(CsatRating.ticket_id.in_(ticket_ids)))
    return {r.ticket_id: CsatOut.model_validate(r) for r in rows.all()}


async def hydrate(db: AsyncSession, tickets: Sequence[Ticket]) -> list[TicketOut]:
    """Build API views with customer, assignee and tags loaded in three queries."""
    if not tickets:
        return []
    org_id = tickets[0].org_id
    customer_rows = await db.scalars(
        select(Customer).where(Customer.id.in_({t.customer_id for t in tickets}))
    )
    customers_by_id = {c.id: c for c in customer_rows.all()}
    names = await _member_names(db, org_id, (t.assignee_id for t in tickets))
    tags = await _tags_by_ticket(db, [t.id for t in tickets])
    ratings = await csat_by_ticket(db, [t.id for t in tickets])
    out: list[TicketOut] = []
    for t in tickets:
        c = customers_by_id[t.customer_id]
        out.append(
            TicketOut(
                id=t.id,
                number=t.number,
                subject=t.subject,
                status=t.status,
                priority=t.priority,
                channel=t.channel,
                customer=CustomerSummary(id=c.id, name=c.name, email=c.email),
                assignee=(
                    MemberSummary(id=t.assignee_id, name=names.get(t.assignee_id, "Former member"))
                    if t.assignee_id
                    else None
                ),
                tags=tags.get(t.id, []),
                first_responded_at=t.first_responded_at,
                resolved_at=t.resolved_at,
                closed_at=t.closed_at,
                sla=sla_state(t),
                csat=ratings.get(t.id),
                created_at=t.created_at,
                updated_at=t.updated_at,
            )
        )
    return out


async def _claim_attachments(
    db: AsyncSession,
    actor: Actor,
    ticket: Ticket,
    message: TicketMessage,
    ids: list[uuid.UUID],
) -> None:
    """Attach the actor's own unsent uploads to a message."""
    if not ids:
        return
    rows = (
        await db.scalars(
            select(Attachment)
            .where(
                Attachment.id.in_(set(ids)),
                Attachment.org_id == ticket.org_id,
                Attachment.uploaded_by_type == actor.type,
                Attachment.uploaded_by_id == actor.id,
                Attachment.message_id.is_(None),
            )
            .with_for_update()
        )
    ).all()
    if len(rows) != len(set(ids)):
        raise AppError(
            422,
            "attachment.invalid",
            "One or more attachments were not found or are already used. Upload them again.",
        )
    for a in rows:
        a.ticket_id = ticket.id
        a.message_id = message.id


# ---------------------------------------------------------------- queries


async def get_ticket(
    db: AsyncSession, org_id: uuid.UUID, ticket_id: uuid.UUID, *, lock: bool = False
) -> Ticket:
    stmt = select(Ticket).where(Ticket.id == ticket_id, Ticket.org_id == org_id)
    if lock:
        stmt = stmt.with_for_update()
    ticket = await db.scalar(stmt)
    if ticket is None:
        raise not_found("Ticket")
    return ticket


async def get_ticket_by_number(db: AsyncSession, org_id: uuid.UUID, number: int) -> Ticket:
    ticket = await db.scalar(select(Ticket).where(Ticket.org_id == org_id, Ticket.number == number))
    if ticket is None:
        raise not_found("Ticket")
    return ticket


def _apply_filters(
    stmt: Select[Ticket],
    principal: StaffPrincipal,
    *,
    statuses: list[TicketStatus] | None,
    priorities: list[TicketPriority] | None,
    assignee: str | None,
    customer_id: uuid.UUID | None,
    tag: str | None,
    q: str | None,
    sla_filter: str | None = None,
) -> Select[Ticket]:
    if sla_filter == "breached":
        stmt = stmt.where(Ticket.status.in_(ACTIVE_STATUSES), _breached())
    elif sla_filter == "at_risk":
        stmt = stmt.where(_at_risk(utcnow()))
    if statuses:
        stmt = stmt.where(Ticket.status.in_(statuses))
    if priorities:
        stmt = stmt.where(Ticket.priority.in_(priorities))
    if assignee == "me":
        stmt = stmt.where(Ticket.assignee_id == principal.membership_id)
    elif assignee == "unassigned":
        stmt = stmt.where(Ticket.assignee_id.is_(None))
    elif assignee:
        try:
            stmt = stmt.where(Ticket.assignee_id == uuid.UUID(assignee))
        except ValueError as exc:
            raise AppError(
                422, "invalid_filter", "assignee must be me, unassigned or an id"
            ) from exc
    if customer_id:
        stmt = stmt.where(Ticket.customer_id == customer_id)
    if tag:
        stmt = stmt.where(
            Ticket.id.in_(
                select(ticket_tags.c.ticket_id)
                .join(Tag, Tag.id == ticket_tags.c.tag_id)
                .where(Tag.org_id == principal.org_id, Tag.name == tag.strip().lower())
            )
        )
    if q:
        conditions: list[ColumnElement[bool]] = [
            Ticket.search.op("@@")(func.websearch_to_tsquery("simple", q))
        ]
        number = re.fullmatch(r"#?(\d{1,9})", q)
        if number:
            conditions.append(Ticket.number == int(number.group(1)))
        pattern = customers.like_pattern(q)
        conditions.append(
            Ticket.customer_id.in_(
                select(Customer.id).where(
                    Customer.org_id == principal.org_id,
                    or_(
                        Customer.email.ilike(pattern, escape="\\"),
                        Customer.name.ilike(pattern, escape="\\"),
                    ),
                )
            )
        )
        stmt = stmt.where(or_(*conditions))
    return stmt


def _breached() -> ColumnElement[bool]:
    return or_(
        Ticket.first_response_breached_at.is_not(None), Ticket.resolution_breached_at.is_not(None)
    )


def _at_risk(now: datetime) -> ColumnElement[bool]:
    """Running targets with less than a quarter of their time left, not yet breached."""
    at = literal(now, DateTime(timezone=True))

    def low(due: Any) -> ColumnElement[bool]:
        left = func.extract("epoch", due - at)
        total = func.extract("epoch", due - Ticket.created_at)
        return left * AT_RISK_FRACTION <= total

    return and_(
        Ticket.status.in_(ACTIVE_STATUSES),
        Ticket.sla_paused_at.is_(None),
        or_(
            and_(
                Ticket.first_responded_at.is_(None),
                Ticket.first_response_breached_at.is_(None),
                low(Ticket.first_response_due_at),
            ),
            and_(Ticket.resolution_breached_at.is_(None), low(Ticket.resolution_due_at)),
        ),
    )


async def list_tickets(
    db: AsyncSession,
    principal: StaffPrincipal,
    *,
    statuses: list[TicketStatus] | None = None,
    priorities: list[TicketPriority] | None = None,
    assignee: str | None = None,
    customer_id: uuid.UUID | None = None,
    tag: str | None = None,
    q: str | None = None,
    sla_filter: str | None = None,
    sort: str = "-updated_at",
    limit: int = 25,
    cursor: str | None = None,
) -> tuple[list[TicketOut], str | None]:
    from supportai.core.schemas import encode_cursor

    column, descending = SORTS[sort]
    stmt = _apply_filters(
        select(Ticket).where(Ticket.org_id == principal.org_id),
        principal,
        statuses=statuses,
        priorities=priorities,
        assignee=assignee,
        customer_id=customer_id,
        tag=tag,
        q=q,
        sla_filter=sla_filter,
    )
    if cursor:
        at, row_id = decode_cursor(cursor)
        key = tuple_(column, Ticket.id)
        stmt = stmt.where(key < tuple_(at, row_id) if descending else key > tuple_(at, row_id))
    order = (column.desc(), Ticket.id.desc()) if descending else (column.asc(), Ticket.id.asc())
    rows = list((await db.scalars(stmt.order_by(*order).limit(limit + 1))).all())
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if more:
        last = rows[-1]
        next_cursor = encode_cursor(getattr(last, column.key), last.id)
    return await hydrate(db, rows), next_cursor


async def ticket_counts(db: AsyncSession, principal: StaffPrincipal) -> dict[str, int]:
    """Counts for the inbox views."""
    active = Ticket.status.in_(ACTIVE_STATUSES)
    row = (
        await db.execute(
            select(
                func.count().filter(active, Ticket.assignee_id == principal.membership_id),
                func.count().filter(active, Ticket.assignee_id.is_(None)),
                func.count().filter(active),
                func.count().filter(Ticket.status == TicketStatus.WAITING_FOR_CUSTOMER),
                func.count().filter(_at_risk(utcnow())),
                func.count().filter(active, _breached()),
            ).where(Ticket.org_id == principal.org_id)
        )
    ).one()
    return {
        "mine": row[0],
        "unassigned": row[1],
        "active": row[2],
        "waiting": row[3],
        "at_risk": row[4],
        "breached": row[5],
    }


# ---------------------------------------------------------------- commands


async def open_ticket(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    customer: Customer,
    subject: str,
    body: str,
    channel: TicketChannel,
    actor: Actor,
    fx: Effects,
    priority: TicketPriority = TicketPriority.MEDIUM,
    assignee_id: uuid.UUID | None = None,
    tags: list[str] | None = None,
    attachment_ids: list[uuid.UUID] | None = None,
) -> Ticket:
    """Create a ticket with the customer's request as its first message. Commits."""
    assignee_name = await _active_member(db, org_id, assignee_id) if assignee_id else None
    now = utcnow()
    ticket = Ticket(
        org_id=org_id,
        number=await _next_number(db, org_id),
        subject=subject,
        status=TicketStatus.OPEN,
        priority=priority,
        channel=channel,
        customer_id=customer.id,
        assignee_id=assignee_id,
        search=_search_vector(subject, body),
        sla_paused_minutes=0,
        created_at=now,
        updated_at=now,
    )
    await sla.apply_targets(db, ticket)
    db.add(ticket)
    await db.flush()

    message = TicketMessage(
        org_id=org_id,
        ticket_id=ticket.id,
        author_type=ActorType.CUSTOMER,
        author_customer_id=customer.id,
        visibility=Visibility.PUBLIC,
        body=body,
        created_at=now,
    )
    db.add(message)
    await db.flush()
    await _claim_attachments(db, actor, ticket, message, attachment_ids or [])

    db.add(_event(ticket, actor, "created", {"channel": channel.value}))
    if assignee_id:
        db.add(
            _event(
                ticket, actor, "assigned", {"to": {"id": str(assignee_id), "name": assignee_name}}
            )
        )
    elif await routing.auto_assign_enabled(db, org_id):
        picked = await routing.pick_assignee(db, org_id)
        if picked:
            ticket.assignee_id = picked[0]
            db.add(
                _event(
                    ticket,
                    SYSTEM,
                    "assigned",
                    {"to": {"id": str(picked[0]), "name": picked[1]}, "reason": "auto"},
                )
            )
    if tags:
        await _set_tags(db, ticket, tags)
        db.add(_event(ticket, actor, "tagged", {"added": tags, "removed": []}))
    await db.commit()

    fx.staff(ticket, "ticket.created", subject=ticket.subject)
    fx.analyze.append((str(org_id), str(ticket.id)))
    if ticket.assignee_id:
        fx.staff(ticket, "ticket.assigned", assignee_id=str(ticket.assignee_id))
        await email_assignee(
            db,
            fx,
            ticket,
            "assigned",
            skip_membership=actor.id if actor.type == ActorType.AGENT else None,
        )
    await email_customer(db, fx, ticket, "received")
    return ticket


async def create_ticket(
    db: AsyncSession, principal: StaffPrincipal, body: CreateTicketRequest, fx: Effects
) -> Ticket:
    """An agent opens a ticket on a customer's behalf (phone, chat, walk-in)."""
    fx.by = str(principal.membership_id)
    org_id = principal.org_id
    if body.customer.id:
        customer = await customers.get_customer(db, org_id, body.customer.id)
    else:
        customer = None
        if body.customer.email:
            customer = await customers.find_by_email(db, org_id, body.customer.email)
        if customer is None:
            try:
                customer = await customers.create_customer(
                    db, org_id, email=body.customer.email, name=body.customer.name
                )
            except AppError as exc:
                # Another request created this customer a moment ago: use theirs.
                found = (
                    await customers.find_by_email(db, org_id, body.customer.email)
                    if exc.code == "customer.email_taken" and body.customer.email
                    else None
                )
                if found is None:
                    raise
                customer = found
    return await open_ticket(
        db,
        org_id=org_id,
        customer=customer,
        subject=body.subject,
        body=body.body,
        channel=TicketChannel.AGENT,
        actor=Actor.staff(principal),
        fx=fx,
        priority=body.priority,
        assignee_id=body.assignee_id,
        tags=body.tags,
        attachment_ids=body.attachment_ids,
    )


async def _apply_status(
    db: AsyncSession,
    ticket: Ticket,
    actor: Actor,
    target: TicketStatus,
    events: list[TicketEvent],
    now: datetime,
    *,
    reason: str | None = None,
) -> bool:
    """Move the ticket to `target` (validated). Returns whether the status changed."""
    if target == ticket.status:
        return False
    check_transition(ticket.status, target)
    previous = ticket.status
    ticket.status = target
    if target == TicketStatus.RESOLVED:
        ticket.resolved_at = now
    elif target == TicketStatus.CLOSED:
        ticket.closed_at = now
    elif previous == TicketStatus.RESOLVED:
        ticket.resolved_at = None  # reopened
    await sla.on_status_change(db, ticket, previous, now)
    data: dict[str, Any] = {"from": previous.value, "to": target.value}
    if reason:
        data["reason"] = reason
    events.append(_event(ticket, actor, "status_changed", data))
    return True


def _ensure_editable(ticket: Ticket) -> None:
    if ticket.status == TicketStatus.CLOSED:
        raise conflict("ticket.closed", "This ticket is closed and can no longer be changed.")


async def update_ticket(
    db: AsyncSession,
    principal: StaffPrincipal,
    ticket_id: uuid.UUID,
    body: UpdateTicketRequest,
    fx: Effects,
) -> Ticket:
    fx.by = str(principal.membership_id)
    ticket = await get_ticket(db, principal.org_id, ticket_id, lock=True)
    _ensure_editable(ticket)
    actor = Actor.staff(principal)
    given = body.model_fields_set
    events: list[TicketEvent] = []
    now = utcnow()
    newly_assigned = False
    resolved = False

    if "priority" in given and body.priority and body.priority != ticket.priority:
        events.append(
            _event(
                ticket,
                actor,
                "priority_changed",
                {"from": ticket.priority.value, "to": body.priority.value},
            )
        )
        ticket.priority = body.priority
        await sla.apply_targets(db, ticket)

    if "assignee_id" in given and body.assignee_id != ticket.assignee_id:
        names = await _member_names(db, principal.org_id, [ticket.assignee_id])
        to_name = (
            await _active_member(db, principal.org_id, body.assignee_id)
            if body.assignee_id
            else None
        )
        events.append(
            _event(
                ticket,
                actor,
                "assigned",
                {
                    "from": (
                        {"id": str(ticket.assignee_id), "name": names.get(ticket.assignee_id)}
                        if ticket.assignee_id
                        else None
                    ),
                    "to": {"id": str(body.assignee_id), "name": to_name}
                    if body.assignee_id
                    else None,
                },
            )
        )
        ticket.assignee_id = body.assignee_id
        newly_assigned = body.assignee_id is not None

    if "tags" in given and body.tags is not None:
        added, removed = await _set_tags(db, ticket, body.tags)
        if added or removed:
            events.append(_event(ticket, actor, "tagged", {"added": added, "removed": removed}))

    status_changed = False
    if "status" in given and body.status:
        status_changed = await _apply_status(db, ticket, actor, body.status, events, now)
        resolved = status_changed and ticket.status == TicketStatus.RESOLVED

    if events:
        ticket.updated_at = now
        db.add_all(events)
    await db.commit()

    if events:
        fx.staff(ticket, "ticket.updated")
    if status_changed:
        fx.customer(ticket, "ticket.updated")
    if newly_assigned:
        fx.staff(ticket, "ticket.assigned", assignee_id=str(ticket.assignee_id))
        await email_assignee(db, fx, ticket, "assigned", skip_membership=principal.membership_id)
    if resolved:
        await email_customer(db, fx, ticket, "resolved")
    return ticket


async def add_message(
    db: AsyncSession,
    principal: StaffPrincipal,
    ticket_id: uuid.UUID,
    body: CreateMessageRequest,
    fx: Effects,
) -> TicketMessage:
    """A public reply to the customer, or an internal note only staff can see.

    A public reply records the first response time and moves an OPEN ticket to IN_PROGRESS,
    unless the request asks for another status (for example "send and mark resolved").
    """
    fx.by = str(principal.membership_id)
    ticket = await get_ticket(db, principal.org_id, ticket_id, lock=True)
    _ensure_editable(ticket)
    actor = Actor.staff(principal)
    now = utcnow()
    message = TicketMessage(
        org_id=ticket.org_id,
        ticket_id=ticket.id,
        author_type=ActorType.AGENT,
        author_membership_id=principal.membership_id,
        visibility=body.visibility,
        body=body.body,
        created_at=now,
    )
    db.add(message)
    await db.flush()
    await _claim_attachments(db, actor, ticket, message, body.attachment_ids)

    events: list[TicketEvent] = []
    target = body.status
    public = body.visibility == Visibility.PUBLIC
    if public:
        if ticket.first_responded_at is None:
            ticket.first_responded_at = now
            sla.on_first_response(ticket, now)
        if target is None and ticket.status == TicketStatus.OPEN:
            target = TicketStatus.IN_PROGRESS
    status_changed = False
    if target:
        status_changed = await _apply_status(db, ticket, actor, target, events, now)
    db.add_all(events)
    ticket.updated_at = now
    await db.commit()

    fx.staff(ticket, "message.created", visibility=body.visibility.value)
    if public:
        fx.customer(ticket, "message.created")
        resolved_now = status_changed and ticket.status == TicketStatus.RESOLVED
        kind = "reply_resolved" if resolved_now else "reply"
        await email_customer(db, fx, ticket, kind, body.body)
    elif status_changed:
        fx.customer(ticket, "ticket.updated")
        if ticket.status == TicketStatus.RESOLVED:
            await email_customer(db, fx, ticket, "resolved")
    return message


async def add_customer_message(
    db: AsyncSession,
    customer: Customer,
    ticket: Ticket,
    body: str,
    attachment_ids: list[uuid.UUID],
    fx: Effects,
) -> TicketMessage:
    """A customer's reply from the portal. Reopens a resolved ticket; closed ones are final."""
    if ticket.status == TicketStatus.CLOSED:
        raise conflict(
            "ticket.closed", "This request is closed. Please open a new one if you need more help."
        )
    await db.refresh(ticket, with_for_update=True)
    actor = Actor.customer(customer.id)
    now = utcnow()
    message = TicketMessage(
        org_id=ticket.org_id,
        ticket_id=ticket.id,
        author_type=ActorType.CUSTOMER,
        author_customer_id=customer.id,
        visibility=Visibility.PUBLIC,
        body=body,
        created_at=now,
    )
    db.add(message)
    await db.flush()
    await _claim_attachments(db, actor, ticket, message, attachment_ids)
    events: list[TicketEvent] = []
    if ticket.status in (TicketStatus.WAITING_FOR_CUSTOMER, TicketStatus.RESOLVED):
        reason = "reopened" if ticket.status == TicketStatus.RESOLVED else "customer_replied"
        await _apply_status(db, ticket, actor, TicketStatus.IN_PROGRESS, events, now, reason=reason)
    db.add_all(events)
    ticket.updated_at = now
    await db.commit()

    fx.staff(ticket, "message.created", visibility="PUBLIC")
    fx.customer(ticket, "message.created")
    await email_assignee(
        db,
        fx,
        ticket,
        "customer_reply",
        body=body,
        customer_name=customer.name or customer.email or "The customer",
    )
    return message


async def rate_ticket(
    db: AsyncSession,
    customer: Customer,
    ticket: Ticket,
    score: int,
    comment: str | None,
    fx: Effects,
) -> CsatRating:
    if ticket.status not in (TicketStatus.RESOLVED, TicketStatus.CLOSED):
        raise conflict("csat.not_resolved", "You can rate a request once it has been resolved.")
    if await db.scalar(select(CsatRating.id).where(CsatRating.ticket_id == ticket.id)):
        raise conflict("csat.already_rated", "You have already rated this request.")
    rating = CsatRating(
        org_id=ticket.org_id,
        ticket_id=ticket.id,
        customer_id=customer.id,
        score=score,
        comment=comment or None,
    )
    db.add(rating)
    db.add(_event(ticket, Actor.customer(customer.id), "csat_received", {"score": score}))
    try:
        await db.commit()
    except IntegrityError as exc:  # two submissions at once
        await db.rollback()
        raise conflict("csat.already_rated", "You have already rated this request.") from exc
    fx.staff(ticket, "ticket.updated")
    return rating


# ---------------------------------------------------------------- thread and timeline


async def list_messages(
    db: AsyncSession, org_id: uuid.UUID, ticket_id: uuid.UUID, *, include_internal: bool
) -> list[MessageOut]:
    await get_ticket(db, org_id, ticket_id)
    stmt = select(TicketMessage).where(
        TicketMessage.ticket_id == ticket_id, TicketMessage.org_id == org_id
    )
    if not include_internal:
        stmt = stmt.where(TicketMessage.visibility == Visibility.PUBLIC)
    messages = list(
        (await db.scalars(stmt.order_by(TicketMessage.created_at, TicketMessage.id))).all()
    )
    return await _message_views(db, org_id, messages)


async def message_view(db: AsyncSession, org_id: uuid.UUID, message: TicketMessage) -> MessageOut:
    return (await _message_views(db, org_id, [message]))[0]


async def _message_views(
    db: AsyncSession, org_id: uuid.UUID, messages: list[TicketMessage]
) -> list[MessageOut]:
    if not messages:
        return []
    staff = await _member_names(db, org_id, (m.author_membership_id for m in messages))
    customer_ids = {m.author_customer_id for m in messages if m.author_customer_id}
    people = {}
    if customer_ids:
        rows = await db.scalars(select(Customer).where(Customer.id.in_(customer_ids)))
        people = {c.id: c.name or c.email or "Customer" for c in rows.all()}
    files: dict[uuid.UUID, list[AttachmentOut]] = {}
    attachment_rows = await db.scalars(
        select(Attachment)
        .where(Attachment.message_id.in_([m.id for m in messages]))
        .order_by(Attachment.created_at)
    )
    for a in attachment_rows.all():
        if a.message_id:
            files.setdefault(a.message_id, []).append(AttachmentOut.model_validate(a))

    out = []
    for m in messages:
        if m.author_type == ActorType.AGENT:
            author = MessageAuthor(
                type=m.author_type,
                id=m.author_membership_id,
                name=staff.get(m.author_membership_id, "Former member")
                if m.author_membership_id
                else "Former member",
            )
        elif m.author_type == ActorType.CUSTOMER:
            author = MessageAuthor(
                type=m.author_type,
                id=m.author_customer_id,
                name=people.get(m.author_customer_id, "Customer")
                if m.author_customer_id
                else "Customer",
            )
        else:
            author = MessageAuthor(type=m.author_type, id=None, name=m.author_type.title())
        out.append(
            MessageOut(
                id=m.id,
                author=author,
                visibility=m.visibility,
                body=m.body,
                attachments=files.get(m.id, []),
                created_at=m.created_at,
            )
        )
    return out


async def list_events(db: AsyncSession, org_id: uuid.UUID, ticket_id: uuid.UUID) -> list[EventOut]:
    await get_ticket(db, org_id, ticket_id)
    events = (
        await db.scalars(
            select(TicketEvent)
            .where(TicketEvent.ticket_id == ticket_id, TicketEvent.org_id == org_id)
            .order_by(TicketEvent.created_at, TicketEvent.id)
        )
    ).all()
    names = await _member_names(
        db, org_id, (e.actor_id for e in events if e.actor_type == ActorType.AGENT)
    )
    customer_ids = {e.actor_id for e in events if e.actor_type == ActorType.CUSTOMER and e.actor_id}
    if customer_ids:
        rows = await db.scalars(select(Customer).where(Customer.id.in_(customer_ids)))
        names.update({c.id: c.name or c.email or "Customer" for c in rows.all()})
    return [
        EventOut(
            id=e.id,
            actor_type=e.actor_type,
            actor_name=names.get(e.actor_id) if e.actor_id else None,
            type=e.type,
            data=e.data,
            created_at=e.created_at,
        )
        for e in events
    ]
