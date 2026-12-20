from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import EmailStr, Field, StringConstraints, field_validator, model_validator

from supportai.core.schemas import RequestModel, ResponseModel
from supportai.customers.schemas import CustomerSummary, OptionalName
from supportai.tickets.models import (
    ActorType,
    TicketChannel,
    TicketPriority,
    TicketStatus,
    Visibility,
)

Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]
TagName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9 _-]*$")


def normalize_tags(tags: list[str] | None) -> list[str] | None:
    if tags is None:
        return None
    cleaned: list[str] = []
    for tag in tags:
        tag = " ".join(tag.lower().split())
        if not TAG_RE.match(tag):
            raise ValueError("Tags may use letters, numbers, spaces, '-' and '_'")
        if tag not in cleaned:
            cleaned.append(tag)
    return cleaned


class MemberSummary(ResponseModel):
    id: uuid.UUID
    name: str


class AttachmentOut(ResponseModel):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class CsatOut(ResponseModel):
    score: int
    comment: str | None
    created_at: datetime


class SlaState(ResponseModel):
    first_response_due_at: datetime | None
    resolution_due_at: datetime | None
    first_response_breached_at: datetime | None
    resolution_breached_at: datetime | None
    paused: bool
    # The earliest target still running; None when paused, met or breached.
    next_due_at: datetime | None


class TicketOut(ResponseModel):
    id: uuid.UUID
    number: int
    subject: str
    status: TicketStatus
    priority: TicketPriority
    channel: TicketChannel
    customer: CustomerSummary
    assignee: MemberSummary | None
    tags: list[str]
    first_responded_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    sla: SlaState
    csat: CsatOut | None
    created_at: datetime
    updated_at: datetime


class MessageAuthor(ResponseModel):
    type: ActorType
    id: uuid.UUID | None
    name: str


class MessageOut(ResponseModel):
    id: uuid.UUID
    author: MessageAuthor
    visibility: Visibility
    body: str
    attachments: list[AttachmentOut]
    created_at: datetime


class EventOut(ResponseModel):
    id: uuid.UUID
    actor_type: ActorType
    actor_name: str | None
    type: str
    data: dict[str, Any]
    created_at: datetime


class NewTicketCustomer(RequestModel):
    """Either an existing customer's id, or details to find-or-create one by email."""

    id: uuid.UUID | None = None
    email: EmailStr | None = None
    name: OptionalName | None = None

    @model_validator(mode="after")
    def _one_way(self) -> NewTicketCustomer:
        if self.id is None and not (self.email or self.name):
            raise ValueError("Choose a customer or enter their email or name")
        return self


class CreateTicketRequest(RequestModel):
    customer: NewTicketCustomer
    subject: Subject
    body: Body
    priority: TicketPriority = TicketPriority.MEDIUM
    assignee_id: uuid.UUID | None = None
    tags: list[TagName] = Field(default_factory=list, max_length=10)
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)

    _tags = field_validator("tags")(normalize_tags)


class UpdateTicketRequest(RequestModel):
    status: TicketStatus | None = None
    priority: TicketPriority | None = None
    # Explicit null unassigns, so "set" is tracked separately from "not given".
    assignee_id: uuid.UUID | None = None
    tags: list[TagName] | None = Field(default=None, max_length=10)

    _tags = field_validator("tags")(normalize_tags)


class CreateMessageRequest(RequestModel):
    body: Body
    visibility: Visibility = Visibility.PUBLIC
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    # Optional status change in the same action ("Send and mark resolved").
    status: TicketStatus | None = None


class SlaPolicyOut(ResponseModel):
    priority: TicketPriority
    first_response_minutes: int
    resolution_minutes: int
    business_hours_only: bool
    is_default: bool


Minutes = Annotated[int, Field(ge=5, le=60 * 24 * 90)]


class UpdateSlaPolicyRequest(RequestModel):
    first_response_minutes: Minutes
    resolution_minutes: Minutes
    business_hours_only: bool = False

    @model_validator(mode="after")
    def _order(self) -> UpdateSlaPolicyRequest:
        if self.resolution_minutes < self.first_response_minutes:
            raise ValueError("The resolution target must not be shorter than the first response")
        return self


# --- customer portal ---------------------------------------------------------------------------


class PortalTicketOut(ResponseModel):
    """What a customer sees: no assignee details, tags, SLA or internal data."""

    id: uuid.UUID
    number: int
    subject: str
    status: TicketStatus
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    csat: CsatOut | None
    can_rate: bool
    can_reply: bool


class PortalCreateTicketRequest(RequestModel):
    subject: Subject
    body: Body
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    suggestion_session: uuid.UUID | None = Field(
        default=None, description="The session_key used for suggestions while writing it"
    )


class PortalReplyRequest(RequestModel):
    body: Body
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class CsatRequest(RequestModel):
    score: Annotated[int, Field(ge=1, le=5)]
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
