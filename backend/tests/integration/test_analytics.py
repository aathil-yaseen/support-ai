"""Support analytics and the CSV export."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .conftest import register
from .test_orgs import invite_and_accept
from .test_portal import signup, slug_of

API = "/api/v1"


async def test_overview_counts_times_sla_and_ratings(client, app, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    numbers = []
    for subject in ("Login fails", "Refund please", "Invoice address"):
        res = await maria.client.post(
            maria.url("/tickets"), headers=maria.headers, json={"subject": subject, "body": "Hi"}
        )
        numbers.append(res.json()["number"])
    tickets = {
        t["number"]: t
        for t in (await client.get(f"{API}/tickets?view=all_open", headers=owner.headers)).json()[
            "items"
        ]
    }
    first = tickets[numbers[0]]["id"]

    # Make the first ticket an hour old, then answer and resolve it: 60 minutes to respond.
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE tickets SET created_at = :at WHERE id = :id"),
            {"at": datetime.now(UTC) - timedelta(hours=1), "id": first},
        )
    res = await client.post(
        f"{API}/tickets/{first}/messages",
        headers=owner.headers,
        json={"body": "Fixed it for you.", "status": "RESOLVED"},
    )
    assert res.status_code == 201, res.text
    res = await maria.client.post(
        maria.url(f"/tickets/{numbers[0]}/csat"), headers=maria.headers, json={"score": 4}
    )
    assert res.status_code in (200, 201), res.text
    # The customer writes again: the ticket is reopened.
    await maria.client.post(
        maria.url(f"/tickets/{numbers[0]}/messages"),
        headers=maria.headers,
        json={"body": "It broke again."},
    )

    res = await client.get(f"{API}/analytics/overview?days=7", headers=owner.headers)
    assert res.status_code == 200, res.text
    o = res.json()
    assert o["created"] == 3 and o["resolved"] == 1 and o["reopened"] == 1
    assert o["open_now"] == 3 and o["timezone"] == "UTC"
    assert o["first_response"]["count"] == 1
    assert 59 <= o["first_response"]["median_minutes"] <= 61
    assert o["resolution"]["count"] == 0  # reopened, so not resolved now
    assert o["sla_first_response_measured"] == 1 and o["sla_first_response_met"] == 1.0
    assert o["csat_average"] == 4.0 and o["csat_distribution"]["4"] == 1
    assert o["csat_response_rate"] == 1.0
    assert len(o["by_day"]) in (8, 9) and sum(d["created"] for d in o["by_day"]) == 3
    assert o["by_channel"] == [{"key": "PORTAL", "count": 3}]
    [agent] = o["agents"]
    assert agent["name"] == "Owner Person" and agent["resolved"] == 1


async def test_empty_workspace_has_no_made_up_numbers(client):
    owner = await register(client, "owner@acme.example.com")
    o = (await client.get(f"{API}/analytics/overview", headers=owner.headers)).json()
    assert o["created"] == 0 and o["first_response"]["median_minutes"] is None
    assert o["sla_first_response_met"] is None and o["csat_average"] is None
    assert len(o["by_day"]) in (31, 32) and all(d["created"] == 0 for d in o["by_day"])


async def test_csv_export_is_for_admins_audited_and_safe(client, app):
    owner = await register(client, "owner@acme.example.com")
    await client.post(
        f"{API}/tickets",
        headers=owner.headers,
        json={
            "customer": {"email": "jane@customer.example.com", "name": "Jane"},
            "subject": '=HYPERLINK("http://evil.example")',
            "body": "Formula in the subject.",
        },
    )
    res = await client.get(f"{API}/analytics/tickets.csv?days=7", headers=owner.headers)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert "attachment" in res.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(res.text.lstrip("\ufeff"))))
    assert rows[0][:3] == ["number", "subject", "status"]
    assert rows[1][1].startswith("'=")  # a spreadsheet won't run it as a formula
    assert rows[1][5] == "jane@customer.example.com"

    audit = (await client.get(f"{API}/audit", headers=owner.headers)).json()
    assert any(e["action"] == "analytics.tickets_exported" for e in audit["items"])

    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    assert (
        await client.get(f"{API}/analytics/tickets.csv", headers=agent.headers)
    ).status_code == 403
    assert (await client.get(f"{API}/analytics/overview", headers=agent.headers)).status_code == 200
    globex = await register(client, "owner@globex.example.com")
    o = (await client.get(f"{API}/analytics/overview", headers=globex.headers)).json()
    assert o["created"] == 0  # another workspace's tickets are not counted
