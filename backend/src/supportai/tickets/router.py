from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, status

from supportai.auth.deps import DbSession, StaffPrincipal, require
from supportai.core.permissions import Permission
from supportai.core.schemas import Page, ResponseModel
from supportai.tickets import service
from supportai.tickets.models import TicketPriority, TicketStatus
from supportai.tickets.schemas import (
    CreateMessageRequest,
    CreateTicketRequest,
    EventOut,
    MessageOut,
    TicketOut,
    UpdateTicketRequest,
)

router = APIRouter(prefix="/tickets", tags=["Tickets"])


class TicketCounts(ResponseModel):
    mine: int
    unassigned: int
    active: int
    waiting: int


@router.get("", summary="List and search tickets")
async def list_tickets(
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_READ),
    status_: Annotated[list[TicketStatus] | None, Query(alias="status")] = None,
    priority: Annotated[list[TicketPriority] | None, Query()] = None,
    assignee: Annotated[
        str | None, Query(max_length=36, description="me, unassigned or a member id")
    ] = None,
    customer: uuid.UUID | None = None,
    tag: Annotated[str | None, Query(max_length=40)] = None,
    q: Annotated[str | None, Query(max_length=200, description="Words, #number or email")] = None,
    sort: Literal["-updated_at", "-created_at", "created_at"] = "-updated_at",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[TicketOut]:
    items, next_cursor = await service.list_tickets(
        db,
        principal,
        statuses=status_,
        priorities=priority,
        assignee=assignee,
        customer_id=customer,
        tag=tag,
        q=q.strip() if q and q.strip() else None,
        sort=sort,
        limit=limit,
        cursor=cursor,
    )
    return Page[TicketOut](items=items, next_cursor=next_cursor)


@router.get("/counts", summary="Ticket counts for the inbox views")
async def counts(
    db: DbSession, principal: StaffPrincipal = require(Permission.TICKETS_READ)
) -> TicketCounts:
    return TicketCounts(**await service.ticket_counts(db, principal))


@router.post("", status_code=status.HTTP_201_CREATED, summary="Open a ticket for a customer")
async def create_ticket(
    body: CreateTicketRequest,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_WRITE),
) -> TicketOut:
    ticket = await service.create_ticket(db, principal, body)
    return (await service.hydrate(db, [ticket]))[0]


@router.get("/by-number/{number}", summary="Get a ticket by its number")
async def get_by_number(
    number: Annotated[int, Path(ge=1, le=2_000_000_000)],
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_READ),
) -> TicketOut:
    ticket = await service.get_ticket_by_number(db, principal.org_id, number)
    return (await service.hydrate(db, [ticket]))[0]


@router.get("/{ticket_id}", summary="Get a ticket")
async def get_ticket(
    ticket_id: uuid.UUID,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_READ),
) -> TicketOut:
    ticket = await service.get_ticket(db, principal.org_id, ticket_id)
    return (await service.hydrate(db, [ticket]))[0]


@router.patch("/{ticket_id}", summary="Change status, priority, assignee or tags")
async def update_ticket(
    ticket_id: uuid.UUID,
    body: UpdateTicketRequest,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_WRITE),
) -> TicketOut:
    ticket = await service.update_ticket(db, principal, ticket_id, body)
    return (await service.hydrate(db, [ticket]))[0]


@router.get("/{ticket_id}/messages", summary="Public replies and internal notes")
async def list_messages(
    ticket_id: uuid.UUID,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_READ),
) -> list[MessageOut]:
    return await service.list_messages(db, principal.org_id, ticket_id, include_internal=True)


@router.post(
    "/{ticket_id}/messages",
    status_code=status.HTTP_201_CREATED,
    summary="Reply to the customer or add an internal note",
)
async def add_message(
    ticket_id: uuid.UUID,
    body: CreateMessageRequest,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_WRITE),
) -> MessageOut:
    message = await service.add_message(db, principal, ticket_id, body)
    return await service.message_view(db, principal.org_id, message)


@router.get("/{ticket_id}/events", summary="The ticket's timeline")
async def list_events(
    ticket_id: uuid.UUID,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_READ),
) -> list[EventOut]:
    return await service.list_events(db, principal.org_id, ticket_id)
