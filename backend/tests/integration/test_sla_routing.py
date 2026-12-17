"""SLA targets and breaches, auto-close, routing to online agents, and live updates."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from httpx_ws import WebSocketDisconnect, WebSocketUpgradeError, aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport
from sqlalchemy import text

from supportai.notifications.email import MemoryEmailBackend
from supportai.tickets.effects import Effects
from supportai.tickets.jobs import auto_close_resolved, record_sla_breaches

from .conftest import Session, register
from .test_orgs import invite_and_accept
from .test_tickets import open_ticket

API = "/api/v1"


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


async def go_online(s: Session, availability: str = "ONLINE") -> None:
    res = await s.client.patch(
        f"{API}/org/members/me/availability",
        headers=s.headers,
        json={"availability": availability},
    )
    assert res.status_code == 200, res.text


async def set_auto_assign(owner: Session, enabled: bool) -> None:
    res = await owner.client.patch(
        f"{API}/org", headers=owner.headers, json={"auto_assign": enabled}
    )
    assert res.status_code == 200, res.text


# ---------------------------------------------------------------- SLA


async def test_due_dates_follow_priority_and_policies(client):
    owner = await register(client, "owner@acme.example.com")
    await set_auto_assign(owner, False)
    ticket = await open_ticket(owner, priority="HIGH")
    sla = ticket["sla"]
    created = ts(ticket["created_at"])
    assert ts(sla["first_response_due_at"]) - created == timedelta(minutes=60)
    assert ts(sla["resolution_due_at"]) - created == timedelta(minutes=480)
    assert sla["next_due_at"] == sla["first_response_due_at"] and sla["paused"] is False

    policies = (await client.get(f"{API}/sla-policies", headers=owner.headers)).json()
    assert [p["priority"] for p in policies] == ["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    assert all(p["is_default"] for p in policies)

    res = await client.put(
        f"{API}/sla-policies/HIGH",
        headers=owner.headers,
        json={
            "first_response_minutes": 15,
            "resolution_minutes": 120,
            "business_hours_only": False,
        },
    )
    assert res.status_code == 200, res.text
    assert res.json() == {
        "priority": "HIGH",
        "first_response_minutes": 15,
        "resolution_minutes": 120,
        "business_hours_only": False,
        "is_default": False,
    }
    bad = await client.put(
        f"{API}/sla-policies/HIGH",
        headers=owner.headers,
        json={
            "first_response_minutes": 120,
            "resolution_minutes": 60,
            "business_hours_only": False,
        },
    )
    assert bad.status_code == 422

    # New tickets use the workspace's policy.
    newer = await open_ticket(owner, priority="HIGH")
    assert ts(newer["sla"]["first_response_due_at"]) - ts(newer["created_at"]) == timedelta(
        minutes=15
    )


async def test_first_reply_meets_target_and_waiting_pauses_the_clock(client):
    owner = await register(client, "owner@acme.example.com")
    await set_auto_assign(owner, False)
    ticket = await open_ticket(owner, priority="MEDIUM")
    url = f"{API}/tickets/{ticket['id']}"
    due = ts(ticket["sla"]["resolution_due_at"])

    await client.post(
        f"{url}/messages",
        headers=owner.headers,
        json={"body": "Can you send a screenshot?", "status": "WAITING_FOR_CUSTOMER"},
    )
    waiting = (await client.get(url, headers=owner.headers)).json()
    assert waiting["sla"]["paused"] is True and waiting["sla"]["next_due_at"] is None
    assert waiting["sla"]["first_response_breached_at"] is None

    await client.patch(url, headers=owner.headers, json={"status": "IN_PROGRESS"})
    resumed = (await client.get(url, headers=owner.headers)).json()
    assert resumed["sla"]["paused"] is False
    # At least the (rounded-up) paused minute is added; first response is met.
    assert ts(resumed["sla"]["resolution_due_at"]) >= due
    assert resumed["sla"]["next_due_at"] == resumed["sla"]["resolution_due_at"]


async def test_breach_job_records_events_and_alerts_the_assignee(client, app):
    owner = await register(client, "owner@acme.example.com")
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    await set_auto_assign(owner, False)
    ticket = await open_ticket(owner, priority="CRITICAL", assignee_id=agent.body["membership_id"])
    url = f"{API}/tickets/{ticket['id']}"
    MemoryEmailBackend.outbox.clear()

    sessionmaker = app.state.db.sessionmaker
    fx = Effects()
    now = datetime.now(UTC)
    assert await record_sla_breaches(sessionmaker, fx, now) == 0  # not due yet

    later = now + timedelta(minutes=31)
    assert await record_sla_breaches(sessionmaker, fx, later) == 1
    assert await record_sla_breaches(sessionmaker, fx, later) == 0  # recorded once
    await fx.flush(app.state.realtime)

    body = (await client.get(url, headers=owner.headers)).json()
    assert body["sla"]["first_response_breached_at"] == body["sla"]["first_response_due_at"]
    events = (await client.get(f"{url}/events", headers=owner.headers)).json()
    assert events[-1]["type"] == "sla_breached" and events[-1]["data"]["kind"] == "first_response"
    assert [m.to for m in MemoryEmailBackend.outbox] == ["agent@acme.example.com"]
    assert "SLA missed (first response)" in MemoryEmailBackend.outbox[0].subject

    counts = (await client.get(f"{API}/tickets/counts", headers=owner.headers)).json()
    assert counts["breached"] == 1
    listed = (await client.get(f"{API}/tickets?sla=breached", headers=owner.headers)).json()
    assert [t["id"] for t in listed["items"]] == [ticket["id"]]

    # Later, the resolution target is missed too.
    await record_sla_breaches(sessionmaker, Effects(), now + timedelta(hours=5))
    body = (await client.get(url, headers=owner.headers)).json()
    assert body["sla"]["resolution_breached_at"] is not None


async def test_at_risk_counts_tickets_close_to_their_target(client, app):
    owner = await register(client, "owner@acme.example.com")
    await set_auto_assign(owner, False)
    await client.put(
        f"{API}/sla-policies/LOW",
        headers=owner.headers,
        json={"first_response_minutes": 5, "resolution_minutes": 60, "business_hours_only": False},
    )
    fresh = await open_ticket(owner, priority="HIGH")
    assert fresh["sla"]["next_due_at"]
    counts = (await client.get(f"{API}/tickets/counts", headers=owner.headers)).json()
    assert counts["at_risk"] == 0
    # Backdate a ticket so less than a quarter of its first-response time is left.
    tight = await open_ticket(owner, priority="LOW")
    async with app.state.db.engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": owner.org_id})
        await conn.execute(
            text(
                "UPDATE tickets SET created_at = created_at - interval '4 minutes', "
                "first_response_due_at = created_at + interval '1 minute' WHERE id = :id"
            ),
            {"id": tight["id"]},
        )
    counts = (await client.get(f"{API}/tickets/counts", headers=owner.headers)).json()
    assert counts["at_risk"] == 1
    listed = (await client.get(f"{API}/tickets?sla=at_risk", headers=owner.headers)).json()
    assert [t["id"] for t in listed["items"]] == [tight["id"]]


async def test_resolved_tickets_close_automatically(client, app):
    owner = await register(client, "owner@acme.example.com")
    await set_auto_assign(owner, False)
    ticket = await open_ticket(owner)
    url = f"{API}/tickets/{ticket['id']}"
    await client.patch(url, headers=owner.headers, json={"status": "RESOLVED"})
    sessionmaker = app.state.db.sessionmaker
    settings = app.state.settings
    now = datetime.now(UTC)
    assert await auto_close_resolved(sessionmaker, settings, Effects(), now) == 0
    closed = await auto_close_resolved(sessionmaker, settings, Effects(), now + timedelta(days=8))
    assert closed == 1
    body = (await client.get(url, headers=owner.headers)).json()
    assert body["status"] == "CLOSED"
    events = (await client.get(f"{url}/events", headers=owner.headers)).json()
    assert events[-1]["actor_type"] == "SYSTEM" and events[-1]["data"]["reason"] == "auto"


async def test_business_hours_settings_are_validated(client):
    owner = await register(client, "owner@acme.example.com")
    url = f"{API}/org"
    hours = {"days": [5, 1, 2, 3, 4, 1], "start": "08:30", "end": "16:00"}
    res = await client.patch(url, headers=owner.headers, json={"business_hours": hours})
    assert res.status_code == 200, res.text
    assert res.json()["settings"]["business_hours"] == {
        "days": [1, 2, 3, 4, 5],
        "start": "08:30",
        "end": "16:00",
    }
    for bad in (
        {"days": [1], "start": "17:00", "end": "09:00"},
        {"days": [], "start": "09:00", "end": "17:00"},
        {"days": [8], "start": "09:00", "end": "17:00"},
        {"days": [1], "start": "9am", "end": "17:00"},
    ):
        res = await client.patch(url, headers=owner.headers, json={"business_hours": bad})
        assert res.status_code == 422, bad


# ---------------------------------------------------------------- routing


async def test_new_tickets_go_to_the_least_busy_online_agent(client, app):
    owner = await register(client, "owner@acme.example.com")
    a = await invite_and_accept(owner, app, "a@acme.example.com")
    b = await invite_and_accept(owner, app, "b@acme.example.com")
    c = await invite_and_accept(owner, app, "c@acme.example.com")
    await go_online(a)
    await go_online(b)
    await go_online(c, "AWAY")
    a_id, b_id = a.body["membership_id"], b.body["membership_id"]

    first = await open_ticket(owner, subject="One")
    second = await open_ticket(owner, subject="Two")
    assert {first["assignee"]["id"], second["assignee"]["id"]} == {a_id, b_id}
    events = (await client.get(f"{API}/tickets/{first['id']}/events", headers=owner.headers)).json()
    assert any(e["type"] == "assigned" and e["actor_type"] == "SYSTEM" for e in events)

    # A cap of one: both are full, so the next ticket waits unassigned.
    for member in (a_id, b_id):
        res = await client.patch(
            f"{API}/org/members/{member}",
            headers=owner.headers,
            json={"max_open_tickets": 1},
        )
        assert res.status_code == 200 and res.json()["max_open_tickets"] == 1
    third = await open_ticket(owner, subject="Three")
    assert third["assignee"] is None

    # Resolving frees a slot.
    await client.patch(
        f"{API}/tickets/{first['id']}", headers=owner.headers, json={"status": "RESOLVED"}
    )
    fourth = await open_ticket(owner, subject="Four")
    assert fourth["assignee"]["id"] == first["assignee"]["id"]

    # An explicit assignee wins; with auto-assign off, nothing is assigned.
    explicit = await open_ticket(owner, subject="Five", assignee_id=b_id)
    assert explicit["assignee"]["id"] == b_id
    await set_auto_assign(owner, False)
    await client.patch(
        f"{API}/org/members/{a_id}", headers=owner.headers, json={"max_open_tickets": 50}
    )
    assert (await open_ticket(owner, subject="Six"))["assignee"] is None


async def test_members_cannot_raise_their_own_cap_without_permission(client, app):
    owner = await register(client, "owner@acme.example.com")
    agent = await invite_and_accept(owner, app, "a@acme.example.com")
    res = await agent.client.patch(
        f"{API}/org/members/{agent.body['membership_id']}",
        headers=agent.headers,
        json={"max_open_tickets": 500},
    )
    assert res.status_code == 403


# ---------------------------------------------------------------- live updates


async def test_websocket_delivers_ticket_events(client, app):
    owner = await register(client, "owner@acme.example.com")
    await set_auto_assign(owner, False)
    async with AsyncClient(
        transport=ASGIWebSocketTransport(app), base_url="http://test"
    ) as ws_client:
        res = await client.post(f"{API}/realtime/ticket", headers=owner.headers)
        assert res.status_code == 200
        ticket = res.json()["ticket"]
        async with aconnect_ws(f"{API}/ws?ticket={ticket}", ws_client) as ws:
            created = await open_ticket(owner)
            event = json.loads(await ws.receive_text(timeout=5))
            assert event["type"] == "ticket.created"
            assert event["data"]["id"] == created["id"]
            assert event["data"]["number"] == created["number"]
            assert set(event["data"]) == {"id", "number", "by", "subject"}  # for the toast

        # Tickets are single use, and foreign origins are refused.
        assert await refused(ws_client, f"{API}/ws?ticket={ticket}")
        assert await refused(ws_client, f"{API}/ws?ticket=made-up")
        fresh = (await client.post(f"{API}/realtime/ticket", headers=owner.headers)).json()
        evil = {"Origin": "https://evil.example.com"}
        assert await refused(ws_client, f"{API}/ws?ticket={fresh['ticket']}", headers=evil)
        assert not await refused(ws_client, f"{API}/ws?ticket={fresh['ticket']}")


async def refused(client: AsyncClient, url: str, **kwargs) -> bool:
    """True if the server rejects the socket (HTTP 403 or a policy-violation close)."""
    was_refused = False
    try:
        async with aconnect_ws(url, client, **kwargs):
            pass
    except* WebSocketUpgradeError:
        was_refused = True
    except* WebSocketDisconnect as group:
        was_refused = all(e.code == 1008 for e in group.exceptions)  # type: ignore[attr-defined]
    return was_refused
