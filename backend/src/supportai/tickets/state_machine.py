"""Allowed ticket status changes.

OPEN ──► IN_PROGRESS ◄──► WAITING_FOR_CUSTOMER
  │           │                  │
  └───────────┴──► RESOLVED ◄────┘
                     │   ▲
          reopen ◄───┘   └── (any active status)
                     ▼
                   CLOSED (final, read-only)
"""

from __future__ import annotations

from supportai.core.errors import conflict
from supportai.tickets.models import TicketStatus

S = TicketStatus

TRANSITIONS: dict[TicketStatus, frozenset[TicketStatus]] = {
    S.OPEN: frozenset({S.IN_PROGRESS, S.WAITING_FOR_CUSTOMER, S.RESOLVED}),
    S.IN_PROGRESS: frozenset({S.WAITING_FOR_CUSTOMER, S.RESOLVED}),
    S.WAITING_FOR_CUSTOMER: frozenset({S.IN_PROGRESS, S.RESOLVED}),
    S.RESOLVED: frozenset({S.IN_PROGRESS, S.CLOSED}),
    S.CLOSED: frozenset(),
}

LABELS = {
    S.OPEN: "Open",
    S.IN_PROGRESS: "In progress",
    S.WAITING_FOR_CUSTOMER: "Waiting for customer",
    S.RESOLVED: "Resolved",
    S.CLOSED: "Closed",
}


def can_transition(current: TicketStatus, target: TicketStatus) -> bool:
    return target in TRANSITIONS[current]


def check_transition(current: TicketStatus, target: TicketStatus) -> None:
    if not can_transition(current, target):
        raise conflict(
            "ticket.invalid_transition",
            f"A ticket that is {LABELS[current].lower()} cannot move to {LABELS[target].lower()}.",
        )
