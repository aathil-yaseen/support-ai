"""Business-hours arithmetic for SLA due times."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from supportai.tickets.sla import BusinessHours, Clock

LONDON = {
    "timezone": "Europe/London",
    "business_hours": {"days": [1, 2, 3, 4, 5], "start": "09:00", "end": "17:00"},
}


def at(text: str, tz: str = "Europe/London") -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(tz)).astimezone(UTC)


def test_calendar_clock_adds_plain_minutes():
    clock = Clock(None)
    start = at("2026-12-18 16:30")
    assert clock.add(start, 60) == at("2026-12-18 17:30")
    assert clock.minutes_between(start, at("2026-12-18 18:00")) == 90


def test_business_clock_rolls_over_the_weekend():
    clock = Clock(BusinessHours.from_settings(LONDON))
    friday = at("2026-12-18 16:30")  # Friday, 30 minutes before closing
    assert clock.add(friday, 60) == at("2026-12-21 09:30")  # Monday
    assert clock.minutes_between(friday, at("2026-12-21 09:30")) == 60


def test_business_clock_starts_at_opening_time():
    clock = Clock(BusinessHours.from_settings(LONDON))
    assert clock.add(at("2026-12-19 03:00"), 30) == at("2026-12-21 09:30")  # Saturday night
    assert clock.add(at("2026-12-21 07:00"), 8 * 60) == at("2026-12-21 17:00")


def test_business_clock_spans_several_days():
    clock = Clock(BusinessHours.from_settings(LONDON))
    assert clock.add(at("2026-12-21 09:00"), 3 * 8 * 60) == at("2026-12-23 17:00")


def test_business_clock_handles_daylight_saving_change():
    clock = Clock(BusinessHours.from_settings(LONDON))
    # Clocks go forward on Sunday 29 March 2026; Monday opens at 09:00 local (08:00 UTC).
    assert clock.add(at("2026-03-27 16:00"), 120) == at("2026-03-30 10:00")
    assert clock.add(at("2026-03-27 16:00"), 120).hour == 9  # 10:00 BST == 09:00 UTC


def test_workspace_timezone_is_respected():
    tokyo = {**LONDON, "timezone": "Asia/Tokyo"}
    clock = Clock(BusinessHours.from_settings(tokyo))
    start = at("2026-12-21 08:00", "Asia/Tokyo")
    assert clock.add(start, 30) == at("2026-12-21 09:30", "Asia/Tokyo")


def test_unusable_hours_fall_back_to_calendar_time():
    broken = {"timezone": "UTC", "business_hours": {"days": [], "start": "09:00", "end": "17:00"}}
    clock = Clock(BusinessHours.from_settings(broken))
    start = at("2026-12-19 03:00", "UTC")
    assert clock.add(start, 30) == at("2026-12-19 03:30", "UTC")
