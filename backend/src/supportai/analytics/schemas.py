"""Analytics response shapes."""

from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel


class Duration(BaseModel):
    """Elapsed (wall-clock) minutes; null when there is nothing to measure."""

    median_minutes: float | None
    p90_minutes: float | None
    count: int


class DayPoint(BaseModel):
    day: date
    created: int
    resolved: int


class CountOut(BaseModel):
    key: str
    count: int


class AgentRow(BaseModel):
    membership_id: uuid.UUID
    name: str
    open_now: int
    resolved: int
    first_response: Duration
    csat_average: float | None
    csat_count: int


class Overview(BaseModel):
    days: int
    timezone: str
    created: int
    resolved: int
    open_now: int
    unassigned_now: int
    reopened: int
    first_response: Duration
    resolution: Duration
    sla_first_response_met: float | None  # share of measured tickets, 0..1
    sla_first_response_measured: int
    sla_resolution_met: float | None
    sla_resolution_measured: int
    csat_average: float | None
    csat_count: int
    csat_response_rate: float | None
    csat_distribution: dict[int, int]
    by_day: list[DayPoint]
    by_channel: list[CountOut]
    by_priority: list[CountOut]
    agents: list[AgentRow]
