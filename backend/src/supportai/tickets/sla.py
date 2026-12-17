"""SLA targets: first-response and resolution due times per priority.

Each workspace sets a policy per priority (or uses the defaults below). A policy counts either
calendar time or business hours in the workspace's timezone. The clock pauses while a ticket is
waiting for the customer or resolved; paused time is stored as minutes (in the policy's own
time units) and added to the targets, so due times are always:

    due = created_at + target + paused   (added on the business calendar when it applies)

A due time that passes without the response or resolution records a breach. The SLA job does
this every minute; replies and resolutions also record a late breach on the spot.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.orgs.models import Organization
from supportai.tickets.models import (
    ACTIVE_STATUSES,
    SlaPolicy,
    Ticket,
    TicketPriority,
    TicketStatus,
)

PAUSED_STATUSES = (TicketStatus.WAITING_FOR_CUSTOMER, TicketStatus.RESOLVED)

# Minutes (first response, resolution). Calendar time unless a workspace changes it.
DEFAULT_TARGETS: dict[TicketPriority, tuple[int, int]] = {
    TicketPriority.CRITICAL: (30, 4 * 60),
    TicketPriority.HIGH: (60, 8 * 60),
    TicketPriority.MEDIUM: (4 * 60, 24 * 60),
    TicketPriority.LOW: (8 * 60, 72 * 60),
}

DEFAULT_BUSINESS_HOURS: dict[str, Any] = {"days": [1, 2, 3, 4, 5], "start": "09:00", "end": "17:00"}
_MAX_DAYS = 3660  # guard against impossible calendars


@dataclass(frozen=True, slots=True)
class Targets:
    priority: TicketPriority
    first_response_minutes: int
    resolution_minutes: int
    business_hours_only: bool
    is_default: bool


@dataclass(frozen=True, slots=True)
class BusinessHours:
    """Working days (ISO weekday 1-7) and daily hours in a timezone."""

    tz: ZoneInfo
    days: frozenset[int]
    start: time
    end: time

    @classmethod
    def from_settings(cls, settings: dict[str, Any]) -> BusinessHours:
        raw = settings.get("business_hours") or DEFAULT_BUSINESS_HOURS
        return cls(
            tz=ZoneInfo(settings.get("timezone") or "UTC"),
            days=frozenset(int(d) for d in raw.get("days", [])),
            start=time.fromisoformat(raw.get("start", "09:00")),
            end=time.fromisoformat(raw.get("end", "17:00")),
        )

    @property
    def usable(self) -> bool:
        return bool(self.days) and self.start < self.end

    def _window(self, day: date) -> tuple[datetime, datetime] | None:
        if day.isoweekday() not in self.days:
            return None
        # Wall-clock times in the workspace timezone, converted to UTC for arithmetic (DST-safe).
        opens = datetime.combine(day, self.start, self.tz).astimezone(UTC)
        closes = datetime.combine(day, self.end, self.tz).astimezone(UTC)
        return opens, closes

    def add(self, start: datetime, minutes: float) -> datetime:
        remaining = minutes
        day = start.astimezone(self.tz).date()
        for _ in range(_MAX_DAYS):
            window = self._window(day)
            if window:
                cursor = max(start, window[0])
                if cursor < window[1]:
                    available = (window[1] - cursor).total_seconds() / 60
                    if remaining <= available:
                        return cursor + timedelta(minutes=remaining)
                    remaining -= available
            day += timedelta(days=1)
        raise ValueError("Business hours never open")

    def minutes_between(self, start: datetime, end: datetime) -> float:
        if end <= start:
            return 0.0
        total = 0.0
        day = start.astimezone(self.tz).date()
        last = end.astimezone(self.tz).date()
        while day <= last:
            window = self._window(day)
            if window:
                lo, hi = max(start, window[0]), min(end, window[1])
                if hi > lo:
                    total += (hi - lo).total_seconds() / 60
            day += timedelta(days=1)
        return total


class Clock:
    """Adds and measures time for one policy: calendar or business hours."""

    def __init__(self, hours: BusinessHours | None) -> None:
        self.hours = hours if hours and hours.usable else None

    def add(self, start: datetime, minutes: float) -> datetime:
        if self.hours is None:
            return start + timedelta(minutes=minutes)
        return self.hours.add(start, minutes)

    def minutes_between(self, start: datetime, end: datetime) -> float:
        if self.hours is None:
            return max(0.0, (end - start).total_seconds() / 60)
        return self.hours.minutes_between(start, end)


# ---------------------------------------------------------------- policies


async def list_targets(db: AsyncSession, org_id: uuid.UUID) -> list[Targets]:
    rows = await db.scalars(select(SlaPolicy).where(SlaPolicy.org_id == org_id))
    by_priority = {p.priority: p for p in rows.all()}
    out = []
    for priority in (
        TicketPriority.CRITICAL,
        TicketPriority.HIGH,
        TicketPriority.MEDIUM,
        TicketPriority.LOW,
    ):
        policy = by_priority.get(priority)
        if policy:
            out.append(
                Targets(
                    priority,
                    policy.first_response_minutes,
                    policy.resolution_minutes,
                    policy.business_hours_only,
                    is_default=False,
                )
            )
        else:
            first, resolution = DEFAULT_TARGETS[priority]
            out.append(Targets(priority, first, resolution, False, is_default=True))
    return out


async def targets_for(db: AsyncSession, org_id: uuid.UUID, priority: TicketPriority) -> Targets:
    return next(t for t in await list_targets(db, org_id) if t.priority == priority)


async def clock_for(db: AsyncSession, org_id: uuid.UUID, targets: Targets) -> Clock:
    if not targets.business_hours_only:
        return Clock(None)
    org = await db.get(Organization, org_id)
    return Clock(BusinessHours.from_settings(org.settings if org else {}))


# ---------------------------------------------------------------- ticket timers


async def apply_targets(db: AsyncSession, ticket: Ticket) -> None:
    """(Re)compute due times from the ticket's priority, creation time and paused time."""
    targets = await targets_for(db, ticket.org_id, ticket.priority)
    clock = await clock_for(db, ticket.org_id, targets)
    paused = ticket.sla_paused_minutes or 0
    ticket.first_response_due_at = clock.add(
        ticket.created_at, targets.first_response_minutes + paused
    )
    ticket.resolution_due_at = clock.add(ticket.created_at, targets.resolution_minutes + paused)


async def on_status_change(
    db: AsyncSession, ticket: Ticket, previous: TicketStatus, now: datetime
) -> None:
    """Pause or resume the clock when a ticket enters or leaves a paused status."""
    if ticket.status == TicketStatus.RESOLVED:
        _record_late(ticket, now, resolution=True)
    was_paused = previous in PAUSED_STATUSES
    is_paused = ticket.status in PAUSED_STATUSES or ticket.status == TicketStatus.CLOSED
    if is_paused and not was_paused and ticket.sla_paused_at is None:
        ticket.sla_paused_at = now
    elif was_paused and ticket.status in ACTIVE_STATUSES and ticket.sla_paused_at is not None:
        targets = await targets_for(db, ticket.org_id, ticket.priority)
        clock = await clock_for(db, ticket.org_id, targets)
        ticket.sla_paused_minutes = (ticket.sla_paused_minutes or 0) + math.ceil(
            clock.minutes_between(ticket.sla_paused_at, now)
        )
        ticket.sla_paused_at = None
        await apply_targets(db, ticket)


def on_first_response(ticket: Ticket, now: datetime) -> None:
    _record_late(ticket, now, first_response=True)


def _record_late(
    ticket: Ticket, now: datetime, *, first_response: bool = False, resolution: bool = False
) -> None:
    if (
        first_response
        and ticket.first_response_due_at
        and ticket.first_response_breached_at is None
        and now > ticket.first_response_due_at
    ):
        ticket.first_response_breached_at = ticket.first_response_due_at
    if (
        resolution
        and ticket.resolution_due_at
        and ticket.resolution_breached_at is None
        and ticket.sla_paused_at is None
        and now > ticket.resolution_due_at
    ):
        ticket.resolution_breached_at = ticket.resolution_due_at


def detect_breaches(ticket: Ticket, now: datetime) -> list[str]:
    """Record breaches whose due time has passed. Returns the kinds newly breached."""
    if ticket.status not in ACTIVE_STATUSES or ticket.sla_paused_at is not None:
        return []
    kinds = []
    if (
        ticket.first_responded_at is None
        and ticket.first_response_breached_at is None
        and ticket.first_response_due_at
        and ticket.first_response_due_at <= now
    ):
        ticket.first_response_breached_at = ticket.first_response_due_at
        kinds.append("first_response")
    if (
        ticket.resolution_breached_at is None
        and ticket.resolution_due_at
        and ticket.resolution_due_at <= now
    ):
        ticket.resolution_breached_at = ticket.resolution_due_at
        kinds.append("resolution")
    return kinds


def next_due(ticket: Ticket) -> datetime | None:
    """The earliest target still running (None when paused, met or breached)."""
    if ticket.status not in ACTIVE_STATUSES or ticket.sla_paused_at is not None:
        return None
    candidates = []
    if ticket.first_responded_at is None and ticket.first_response_breached_at is None:
        candidates.append(ticket.first_response_due_at)
    if ticket.resolution_breached_at is None:
        candidates.append(ticket.resolution_due_at)
    present = [c for c in candidates if c is not None]
    return min(present) if present else None
