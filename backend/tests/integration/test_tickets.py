"""Tickets, messages, internal notes, attachments and the timeline."""

from __future__ import annotations

import asyncio
import io
import zipfile

from sqlalchemy import text

from .conftest import Session, new_client, register
from .test_orgs import invite_and_accept

API = "/api/v1"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


async def open_ticket(s: Session, **overrides) -> dict:
    body = {
        "customer": {"email": "jane@customer.example.com", "name": "Jane Customer"},
        "subject": "Cannot log in to the dashboard",
        "body": "I reset my password twice and still get an error.",
    } | overrides
    res = await s.client.post(f"{API}/tickets", headers=s.headers, json=body)
    assert res.status_code == 201, res.text
    return res.json()


async def test_create_ticket_numbers_and_first_message(client):
    owner = await register(client, "owner@acme.example.com")
    first = await open_ticket(owner, tags=["Login", "login", "urgent fix"])
    second = await open_ticket(owner, subject="Billing question", body="Why two charges?")

    assert (first["number"], second["number"]) == (1, 2)
    assert first["status"] == "OPEN" and first["priority"] == "MEDIUM"
    assert first["channel"] == "AGENT"
    assert first["tags"] == ["login", "urgent fix"]
    # The same email reuses the existing customer.
    assert first["customer"]["id"] == second["customer"]["id"]

    messages = (
        await client.get(f"{API}/tickets/{first['id']}/messages", headers=owner.headers)
    ).json()
    assert len(messages) == 1
    assert messages[0]["author"] == {
        "type": "CUSTOMER",
        "id": first["customer"]["id"],
        "name": "Jane Customer",
    }

    by_number = await client.get(f"{API}/tickets/by-number/2", headers=owner.headers)
    assert by_number.json()["id"] == second["id"]


async def test_ticket_numbers_are_unique_under_concurrency(client):
    owner = await register(client, "owner@acme.example.com")
    created = await asyncio.gather(*(open_ticket(owner, subject=f"T{i}") for i in range(8)))
    assert sorted(t["number"] for t in created) == list(range(1, 9))


async def test_public_reply_sets_first_response_and_moves_to_in_progress(client):
    owner = await register(client, "owner@acme.example.com")
    ticket = await open_ticket(owner)
    url = f"{API}/tickets/{ticket['id']}"

    note = await client.post(
        f"{url}/messages",
        headers=owner.headers,
        json={"body": "Checking the auth logs first.", "visibility": "INTERNAL"},
    )
    assert note.status_code == 201
    after_note = (await client.get(url, headers=owner.headers)).json()
    assert after_note["status"] == "OPEN" and after_note["first_responded_at"] is None

    reply = await client.post(
        f"{url}/messages", headers=owner.headers, json={"body": "Could you try again now?"}
    )
    assert reply.status_code == 201
    assert reply.json()["author"]["name"] == "Owner Person"
    after_reply = (await client.get(url, headers=owner.headers)).json()
    assert after_reply["status"] == "IN_PROGRESS"
    assert after_reply["first_responded_at"] is not None

    # Reply and resolve in one action.
    done = await client.post(
        f"{url}/messages",
        headers=owner.headers,
        json={"body": "Fixed on our side.", "status": "RESOLVED"},
    )
    assert done.status_code == 201
    resolved = (await client.get(url, headers=owner.headers)).json()
    assert resolved["status"] == "RESOLVED" and resolved["resolved_at"] is not None

    events = (await client.get(f"{url}/events", headers=owner.headers)).json()
    changes = [
        (e["data"]["from"], e["data"]["to"]) for e in events if e["type"] == "status_changed"
    ]
    assert changes == [("OPEN", "IN_PROGRESS"), ("IN_PROGRESS", "RESOLVED")]
    assert events[0]["type"] == "created" and events[0]["actor_name"] == "Owner Person"


async def test_status_transitions_are_enforced(client):
    owner = await register(client, "owner@acme.example.com")
    ticket = await open_ticket(owner)
    url = f"{API}/tickets/{ticket['id']}"

    bad = await client.patch(url, headers=owner.headers, json={"status": "CLOSED"})
    assert bad.status_code == 409
    assert bad.json()["code"] == "ticket.invalid_transition"

    for step in ("RESOLVED", "IN_PROGRESS", "RESOLVED", "CLOSED"):
        res = await client.patch(url, headers=owner.headers, json={"status": step})
        assert res.status_code == 200, (step, res.text)
    closed = res.json()
    assert closed["closed_at"] is not None

    # Closed tickets are read-only.
    for attempt in (
        client.patch(url, headers=owner.headers, json={"priority": "HIGH"}),
        client.post(f"{url}/messages", headers=owner.headers, json={"body": "Hello?"}),
    ):
        res = await attempt
        assert res.status_code == 409 and res.json()["code"] == "ticket.closed"


async def test_assign_priority_and_tags_write_events(client, app):
    owner = await register(client, "owner@acme.example.com")
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    ticket = await open_ticket(owner, tags=["billing"])
    url = f"{API}/tickets/{ticket['id']}"

    res = await client.patch(
        url,
        headers=owner.headers,
        json={
            "assignee_id": agent.body["membership_id"],
            "priority": "HIGH",
            "tags": ["refund", "billing"],
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["assignee"] == {"id": agent.body["membership_id"], "name": "Invited Person"}
    assert body["priority"] == "HIGH"
    assert body["tags"] == ["billing", "refund"]

    mine = await agent.client.get(f"{API}/tickets?assignee=me", headers=agent.headers)
    assert [t["id"] for t in mine.json()["items"]] == [ticket["id"]]
    counts = (await agent.client.get(f"{API}/tickets/counts", headers=agent.headers)).json()
    assert counts == {
        "mine": 1,
        "unassigned": 0,
        "active": 1,
        "waiting": 0,
        "at_risk": 0,
        "breached": 0,
    }

    unassign = await client.patch(url, headers=owner.headers, json={"assignee_id": None})
    assert unassign.json()["assignee"] is None

    events = (await client.get(f"{url}/events", headers=owner.headers)).json()
    types = [e["type"] for e in events]
    assert types == ["created", "tagged", "priority_changed", "assigned", "tagged", "assigned"]
    assert events[3]["data"]["to"]["name"] == "Invited Person"
    assert events[4]["data"] == {"added": ["refund"], "removed": []}
    await agent.client.aclose()


async def test_cannot_assign_disabled_or_foreign_member(client, app):
    owner = await register(client, "owner@acme.example.com")
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    await client.patch(
        f"{API}/org/members/{agent.body['membership_id']}",
        headers=owner.headers,
        json={"status": "DISABLED"},
    )
    ticket = await open_ticket(owner)
    res = await client.patch(
        f"{API}/tickets/{ticket['id']}",
        headers=owner.headers,
        json={"assignee_id": agent.body["membership_id"]},
    )
    assert res.status_code == 422 and res.json()["code"] == "ticket.invalid_assignee"

    async with new_client(app) as other:
        stranger = await register(other, "x@other.example.com", org="Other")
        res = await client.patch(
            f"{API}/tickets/{ticket['id']}",
            headers=owner.headers,
            json={"assignee_id": stranger.body["membership_id"]},
        )
        assert res.status_code == 422
    await agent.client.aclose()


async def test_list_filters_and_search(client):
    owner = await register(client, "owner@acme.example.com")
    login = await open_ticket(owner, subject="Login loop on mobile", priority="HIGH")
    await open_ticket(
        owner,
        customer={"email": "bob@customer.example.com", "name": "Bob"},
        subject="Invoice copy",
        body="Please send the March invoice.",
    )

    async def ids(query: str) -> list[int]:
        res = await client.get(f"{API}/tickets?{query}", headers=owner.headers)
        assert res.status_code == 200, res.text
        return [t["number"] for t in res.json()["items"]]

    assert await ids("") == [2, 1]  # most recently updated first
    assert await ids("priority=HIGH") == [1]
    assert await ids("q=invoice") == [2]
    assert await ids("q=march") == [2]  # first message is searchable
    assert await ids("q=%231") == [1]  # "#1"
    assert await ids("q=bob%40customer") == [2]  # customer email
    assert await ids("assignee=unassigned&status=OPEN&status=IN_PROGRESS") == [2, 1]
    assert await ids(f"customer={login['customer']['id']}") == [1]
    assert await ids("sort=created_at&limit=1") == [1]

    page1 = (await client.get(f"{API}/tickets?limit=1", headers=owner.headers)).json()
    page2 = (
        await client.get(
            f"{API}/tickets?limit=1&cursor={page1['next_cursor']}", headers=owner.headers
        )
    ).json()
    assert [t["number"] for t in page1["items"] + page2["items"]] == [2, 1]
    assert page2["next_cursor"] is None


async def test_validation_errors(client):
    owner = await register(client, "owner@acme.example.com")
    for body in (
        {"customer": {}, "subject": "x", "body": "y"},
        {"customer": {"name": "A"}, "subject": "", "body": "y"},
        {"customer": {"name": "A"}, "subject": "x", "body": "y" * 20_001},
        {"customer": {"name": "A"}, "subject": "x", "body": "y", "tags": ["bad/tag"]},
        {"customer": {"name": "A"}, "subject": "x", "body": "y", "unknown": 1},
    ):
        res = await client.post(f"{API}/tickets", headers=owner.headers, json=body)
        assert res.status_code == 422, body


async def test_attachments_upload_send_and_download(client, app):
    owner = await register(client, "owner@acme.example.com")
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    ticket = await open_ticket(owner)

    up = await client.post(
        f"{API}/files",
        headers=owner.headers,
        files={"file": ("../../screen shot.png", PNG, "image/png")},
    )
    assert up.status_code == 201, up.text
    file = up.json()
    assert file["filename"] == "screen shot.png"
    assert file["content_type"] == "image/png"

    # Before it is sent, only the uploader can see or use it.
    assert (
        await agent.client.get(f"{API}/files/{file['id']}", headers=agent.headers)
    ).status_code == 404
    res = await agent.client.post(
        f"{API}/tickets/{ticket['id']}/messages",
        headers=agent.headers,
        json={"body": "Stealing", "attachment_ids": [file["id"]]},
    )
    assert res.status_code == 422 and res.json()["code"] == "attachment.invalid"

    sent = await client.post(
        f"{API}/tickets/{ticket['id']}/messages",
        headers=owner.headers,
        json={"body": "Here is a screenshot.", "attachment_ids": [file["id"]]},
    )
    assert sent.status_code == 201
    assert [a["id"] for a in sent.json()["attachments"]] == [file["id"]]

    # Once sent, every member of the org can download it, with safe headers.
    dl = await agent.client.get(f"{API}/files/{file['id']}", headers=agent.headers)
    assert dl.status_code == 200
    assert dl.content == PNG
    assert dl.headers["content-disposition"].startswith("attachment;")
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in dl.headers["content-security-policy"]

    # An attachment cannot be reused on a second message.
    again = await client.post(
        f"{API}/tickets/{ticket['id']}/messages",
        headers=owner.headers,
        json={"body": "Again", "attachment_ids": [file["id"]]},
    )
    assert again.status_code == 422
    await agent.client.aclose()


def _docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


async def test_upload_validation(client):
    owner = await register(client, "owner@acme.example.com")

    async def upload(name: str, data: bytes) -> int:
        res = await client.post(
            f"{API}/files", headers=owner.headers, files={"file": (name, data, "application/x")}
        )
        return res.status_code

    assert await upload("notes.txt", b"plain text") == 201
    assert await upload("report.docx", _docx()) == 201
    assert await upload("data.csv", b"a,b\n1,2\n") == 201
    assert await upload("fake.png", b"MZ\x90\x00 executable") == 415  # content is not a PNG
    assert await upload("image.pdf", PNG) == 415  # extension and content disagree
    assert await upload("script.html", b"<script>alert(1)</script>") == 415
    assert await upload("empty.txt", b"") == 422
    assert await upload("big.txt", b"a" * (15 * 1024 * 1024 + 1)) == 413


async def test_tickets_are_isolated_between_orgs(client, app, owner_engine):
    a = await register(client, "a@one.example.com", org="Org One")
    ticket = await open_ticket(a)
    up = await client.post(
        f"{API}/files", headers=a.headers, files={"file": ("a.txt", b"secret", "text/plain")}
    )
    await client.post(
        f"{API}/tickets/{ticket['id']}/messages",
        headers=a.headers,
        json={"body": "File", "attachment_ids": [up.json()["id"]]},
    )

    async with new_client(app) as cb:
        b = await register(cb, "b@two.example.com", org="Org Two")
        tid = ticket["id"]
        for method, path, body in (
            ("GET", f"/tickets/{tid}", None),
            ("PATCH", f"/tickets/{tid}", {"priority": "LOW"}),
            ("GET", f"/tickets/{tid}/messages", None),
            ("POST", f"/tickets/{tid}/messages", {"body": "hi"}),
            ("GET", f"/tickets/{tid}/events", None),
            ("GET", "/tickets/by-number/1", None),
            ("GET", f"/customers/{ticket['customer']['id']}", None),
            ("GET", f"/files/{up.json()['id']}", None),
        ):
            res = await cb.request(method, f"{API}{path}", headers=b.headers, json=body)
            assert res.status_code == 404, (method, path, res.status_code)
        listing = (await cb.get(f"{API}/tickets", headers=b.headers)).json()
        assert listing["items"] == []
        customers = (await cb.get(f"{API}/customers", headers=b.headers)).json()
        assert customers["items"] == []

        # A ticket in org B referencing org A's customer is refused.
        res = await cb.post(
            f"{API}/tickets",
            headers=b.headers,
            json={"customer": {"id": ticket["customer"]["id"]}, "subject": "x", "body": "y"},
        )
        assert res.status_code == 404
        # Org B numbers its own tickets from 1.
        own = await open_ticket(b)
        assert own["number"] == 1

    # Row-level security: the app role sees nothing without a tenant context.
    from sqlalchemy.ext.asyncio import create_async_engine

    from supportai.core.config import get_settings

    engine = create_async_engine(get_settings().database_url)
    try:
        async with engine.connect() as conn:
            for table in (
                "tickets",
                "ticket_messages",
                "customers",
                "attachments",
                "ticket_events",
            ):
                count = (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()  # noqa: S608
                assert count == 0, table
    finally:
        await engine.dispose()


async def test_ticket_events_are_append_only_for_app_role(client):
    owner = await register(client, "owner@acme.example.com")
    await open_ticket(owner)
    from sqlalchemy.ext.asyncio import create_async_engine

    from supportai.core.config import get_settings

    engine = create_async_engine(get_settings().database_url)
    try:
        async with engine.connect() as conn:
            for stmt in ("UPDATE ticket_events SET type = 'x'", "DELETE FROM ticket_events"):
                try:
                    await conn.execute(text(stmt))
                except Exception as exc:
                    assert "permission denied" in str(exc)
                    await conn.rollback()
                else:
                    raise AssertionError(f"{stmt} was allowed")
    finally:
        await engine.dispose()


async def test_customers_crud_and_search(client):
    owner = await register(client, "owner@acme.example.com")
    res = await client.post(
        f"{API}/customers",
        headers=owner.headers,
        json={"email": "Sam@Example.com", "name": "Sam Lee", "company": "Lee & Co"},
    )
    assert res.status_code == 201, res.text
    sam = res.json()
    dup = await client.post(
        f"{API}/customers", headers=owner.headers, json={"email": "sam@example.com"}
    )
    assert dup.status_code == 409  # emails are case-insensitive

    found = (await client.get(f"{API}/customers?q=lee", headers=owner.headers)).json()
    assert [c["id"] for c in found["items"]] == [sam["id"]]
    none = (await client.get(f"{API}/customers?q=%25", headers=owner.headers)).json()
    assert none["items"] == []  # LIKE wildcards are matched literally

    upd = await client.patch(
        f"{API}/customers/{sam['id']}", headers=owner.headers, json={"phone": "+1 555 0100"}
    )
    assert upd.json()["phone"] == "+1 555 0100"
    assert (
        await client.post(f"{API}/customers", headers=owner.headers, json={})
    ).status_code == 422
