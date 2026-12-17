"""Tickets, their messages (public replies and internal notes), tags and timeline events."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Column,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from supportai.auth.models import pg_enum
from supportai.core.db import Base, Timestamps, UUIDPrimaryKey, utcnow


class TicketStatus(StrEnum):
    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    WAITING_FOR_CUSTOMER = "WAITING_FOR_CUSTOMER"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


ACTIVE_STATUSES = (TicketStatus.OPEN, TicketStatus.IN_PROGRESS, TicketStatus.WAITING_FOR_CUSTOMER)


class TicketPriority(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class TicketChannel(StrEnum):
    PORTAL = "PORTAL"
    WIDGET = "WIDGET"
    EMAIL = "EMAIL"
    AGENT = "AGENT"
    API = "API"


class ActorType(StrEnum):
    CUSTOMER = "CUSTOMER"
    AGENT = "AGENT"
    AI = "AI"
    SYSTEM = "SYSTEM"


class Visibility(StrEnum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"


class OrgCounter(Base):
    """Per-organization ticket numbers (#1, #2, ...), allocated under a row lock."""

    __tablename__ = "org_counters"

    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    next_ticket_number: Mapped[int] = mapped_column(default=1)


class Ticket(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("org_id", "number", name="uq_tickets_org_number"),
        Index("ix_tickets_org_status_created", "org_id", "status", "created_at"),
        Index("ix_tickets_org_assignee_status", "org_id", "assignee_id", "status"),
        Index("ix_tickets_org_customer_created", "org_id", "customer_id", "created_at"),
        Index("ix_tickets_org_updated", "org_id", "updated_at"),
        Index("ix_tickets_search", "search", postgresql_using="gin"),
        Index(
            "ix_tickets_sla_first_response",
            "first_response_due_at",
            postgresql_where=text(
                "status IN ('OPEN', 'IN_PROGRESS', 'WAITING_FOR_CUSTOMER') "
                "AND first_responded_at IS NULL"
            ),
        ),
        Index(
            "ix_tickets_sla_resolution",
            "resolution_due_at",
            postgresql_where=text("status IN ('OPEN', 'IN_PROGRESS', 'WAITING_FOR_CUSTOMER')"),
        ),
        Index(
            "ix_tickets_resolved_at", "resolved_at", postgresql_where=text("status = 'RESOLVED'")
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    number: Mapped[int]
    subject: Mapped[str] = mapped_column(String(200))
    status: Mapped[TicketStatus] = mapped_column(
        pg_enum(TicketStatus, "ticket_status"), default=TicketStatus.OPEN
    )
    priority: Mapped[TicketPriority] = mapped_column(
        pg_enum(TicketPriority, "ticket_priority"), default=TicketPriority.MEDIUM
    )
    channel: Mapped[TicketChannel] = mapped_column(pg_enum(TicketChannel, "ticket_channel"))
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="RESTRICT"))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("memberships.id", ondelete="SET NULL")
    )
    first_responded_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    # SLA timers (see tickets/sla.py). Paused while waiting for the customer or resolved.
    first_response_due_at: Mapped[datetime | None]
    resolution_due_at: Mapped[datetime | None]
    first_response_breached_at: Mapped[datetime | None]
    resolution_breached_at: Mapped[datetime | None]
    sla_paused_at: Mapped[datetime | None]
    sla_paused_minutes: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    # Subject (weight A) + first message (weight B), written when the ticket is created.
    search: Mapped[Any] = mapped_column(TSVECTOR, nullable=True)


class TicketMessage(UUIDPrimaryKey, Base):
    __tablename__ = "ticket_messages"
    __table_args__ = (Index("ix_ticket_messages_ticket_created", "ticket_id", "created_at"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"))
    author_type: Mapped[ActorType] = mapped_column(pg_enum(ActorType, "actor_type"))
    author_membership_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("memberships.id", ondelete="SET NULL")
    )
    author_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("customers.id", ondelete="SET NULL")
    )
    visibility: Mapped[Visibility] = mapped_column(pg_enum(Visibility, "message_visibility"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    edited_at: Mapped[datetime | None]


class TicketEvent(UUIDPrimaryKey, Base):
    """Append-only history of a ticket (the app role cannot update or delete rows)."""

    __tablename__ = "ticket_events"
    __table_args__ = (Index("ix_ticket_events_ticket_created", "ticket_id", "created_at"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"))
    actor_type: Mapped[ActorType] = mapped_column(pg_enum(ActorType, "actor_type"))
    actor_id: Mapped[uuid.UUID | None]
    type: Mapped[str] = mapped_column(String(40))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default=text("'{}'"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Tag(UUIDPrimaryKey, Base):
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_tags_org_name"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    # Stored lower-case, so the unique constraint is case-insensitive.
    name: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


ticket_tags = Table(
    "ticket_tags",
    Base.metadata,
    Column("ticket_id", ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    Column("org_id", ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
)


class SlaPolicy(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "sla_policies"
    __table_args__ = (UniqueConstraint("org_id", "priority", name="uq_sla_policies_org_priority"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    priority: Mapped[TicketPriority] = mapped_column(pg_enum(TicketPriority, "ticket_priority"))
    first_response_minutes: Mapped[int]
    resolution_minutes: Mapped[int]
    business_hours_only: Mapped[bool] = mapped_column(default=False, server_default=text("false"))


class CsatRating(UUIDPrimaryKey, Base):
    __tablename__ = "csat_ratings"

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), unique=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    score: Mapped[int] = mapped_column(SmallInteger)
    comment: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
