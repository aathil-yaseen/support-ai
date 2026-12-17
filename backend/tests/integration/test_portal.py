"""Customer portal: accounts, own tickets only, public messages only, replies, CSAT."""

from __future__ import annotations

from dataclasses import dataclass

from httpx import AsyncClient

from supportai.notifications.email import MemoryEmailBackend

from .conftest import CSRF, STRONG_PASSWORD, Session, last_email_link, new_client, register
from .test_tickets import open_ticket

API = "/api/v1"


@dataclass
class Customer:
    client: AsyncClient
    token: str
    slug: str
    body: dict

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def url(self, path: str = "") -> str:
        return f"{API}/portal/{self.slug}{path}"


def slug_of(owner: Session) -> str:
    return owner.body["organization"]["slug"]


async def signup(app, slug: str, email: str, name: str = "Maria Lopez") -> Customer:
    client = new_client(app)
    res = await client.post(
        f"{API}/portal/{slug}/auth/register",
        json={"name": name, "email": email, "password": STRONG_PASSWORD},
    )
    assert res.status_code == 202, res.text
    token = last_email_link(r"/verify\?token=([\w-]+)")
    res = await client.post(f"{API}/portal/{slug}/auth/verify", json={"token": token})
    assert res.status_code == 200, res.text
    body = res.json()
    return Customer(client=client, token=body["access_token"], slug=slug, body=body)


def emails_to(address: str) -> list:
    return [m for m in MemoryEmailBackend.outbox if m.to == address]


async def test_customer_ticket_lifecycle(client, app):
    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")

    created = await maria.client.post(
        maria.url("/tickets"),
        headers=maria.headers,
        json={"subject": "Charged twice", "body": "Two charges of $49 on March 3."},
    )
    assert created.status_code == 201, created.text
    ticket = created.json()
    assert ticket["number"] == 1 and ticket["status"] == "OPEN"
    assert set(ticket) >= {"can_reply", "can_rate"} and "assignee" not in ticket
    assert any(
        "We received your request" in m.subject for m in emails_to(maria.body["customer"]["email"])
    )

    # The agent sees it as a portal ticket and answers with a note and a reply.
    staff_view = (await client.get(f"{API}/tickets/by-number/1", headers=owner.headers)).json()
    assert staff_view["channel"] == "PORTAL"
    tid = staff_view["id"]
    await client.post(
        f"{API}/tickets/{tid}/messages",
        headers=owner.headers,
        json={"body": "Secret: refund approved by finance", "visibility": "INTERNAL"},
    )
    await client.post(
        f"{API}/tickets/{tid}/messages",
        headers=owner.headers,
        json={"body": "Refunded! Can you confirm?", "status": "WAITING_FOR_CUSTOMER"},
    )
    assert any("New reply" in m.subject for m in emails_to("maria@customer.example.com"))

    thread = (
        await maria.client.get(maria.url("/tickets/1/messages"), headers=maria.headers)
    ).json()
    assert [m["body"] for m in thread] == [
        "Two charges of $49 on March 3.",
        "Refunded! Can you confirm?",
    ]
    assert all(m["visibility"] == "PUBLIC" for m in thread)

    # The customer's reply moves a waiting ticket back to the agent.
    res = await maria.client.post(
        maria.url("/tickets/1/messages"), headers=maria.headers, json={"body": "Yes, got it."}
    )
    assert res.status_code == 201
    assert (await client.get(f"{API}/tickets/{tid}", headers=owner.headers)).json()[
        "status"
    ] == "IN_PROGRESS"

    # Rating is only possible once resolved, and only once.
    res = await maria.client.post(
        maria.url("/tickets/1/csat"), headers=maria.headers, json={"score": 5}
    )
    assert res.status_code == 409 and res.json()["code"] == "csat.not_resolved"
    await client.post(
        f"{API}/tickets/{tid}/messages",
        headers=owner.headers,
        json={"body": "All sorted.", "status": "RESOLVED"},
    )
    last = emails_to("maria@customer.example.com")[-1]  # one email for reply + resolve
    assert last.subject.startswith("[#1] Resolved:") and "Rate the help" in last.text
    mine = (await maria.client.get(maria.url("/tickets/1"), headers=maria.headers)).json()
    assert mine["status"] == "RESOLVED" and mine["can_rate"] is True
    res = await maria.client.post(
        maria.url("/tickets/1/csat"), headers=maria.headers, json={"score": 4, "comment": "Quick!"}
    )
    assert res.status_code == 201
    again = await maria.client.post(
        maria.url("/tickets/1/csat"), headers=maria.headers, json={"score": 1}
    )
    assert again.status_code == 409
    staff_view = (await client.get(f"{API}/tickets/{tid}", headers=owner.headers)).json()
    assert staff_view["csat"]["score"] == 4

    # Replying to a resolved request reopens it; a closed one is final.
    await maria.client.post(
        maria.url("/tickets/1/messages"), headers=maria.headers, json={"body": "Charged again!"}
    )
    reopened = (await client.get(f"{API}/tickets/{tid}", headers=owner.headers)).json()
    assert reopened["status"] == "IN_PROGRESS"
    events = (await client.get(f"{API}/tickets/{tid}/events", headers=owner.headers)).json()
    assert events[-1]["data"].get("reason") == "reopened"
    assert events[-1]["actor_name"] == "Maria Lopez"
    for step in ("RESOLVED", "CLOSED"):
        await client.patch(f"{API}/tickets/{tid}", headers=owner.headers, json={"status": step})
    res = await maria.client.post(
        maria.url("/tickets/1/messages"), headers=maria.headers, json={"body": "Hi?"}
    )
    assert res.status_code == 409 and res.json()["code"] == "ticket.closed"
    await maria.client.aclose()


async def test_existing_phone_ticket_appears_after_email_is_verified(client, app):
    owner = await register(client, "owner@acme.example.com")
    await open_ticket(owner, customer={"email": "maria@customer.example.com", "name": "Maria"})
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    items = (await maria.client.get(maria.url("/tickets"), headers=maria.headers)).json()["items"]
    assert [t["number"] for t in items] == [1]
    await maria.client.aclose()


async def test_unverified_accounts_cannot_sign_in(client, app):
    owner = await register(client, "owner@acme.example.com")
    slug = slug_of(owner)
    # A victim's phone ticket exists. An attacker registers a *staff* workspace with the
    # victim's email (no verification there) and then tries the victim's portal.
    await open_ticket(owner, customer={"email": "victim@customer.example.com", "name": "Victim"})
    async with new_client(app) as attacker:
        await register(attacker, "victim@customer.example.com", org="Evil Inc")
        res = await attacker.post(
            f"{API}/portal/{slug}/auth/login",
            json={"email": "victim@customer.example.com", "password": STRONG_PASSWORD},
        )
        assert res.status_code == 403 and res.json()["code"] == "auth.email_unverified"
        # The confirmation link goes to the real owner of the address, not the attacker.
        assert emails_to("victim@customer.example.com")[-1].subject.startswith("Confirm your email")


async def test_register_never_reveals_existing_accounts(client, app):
    owner = await register(client, "owner@acme.example.com")
    slug = slug_of(owner)
    maria = await signup(app, slug, "maria@customer.example.com")
    async with new_client(app) as other:
        res = await other.post(
            f"{API}/portal/{slug}/auth/register",
            json={
                "name": "Someone",
                "email": "maria@customer.example.com",
                "password": STRONG_PASSWORD,
            },
        )
        assert res.status_code == 202
        assert "already have one" in emails_to("maria@customer.example.com")[-1].text
        weak = await other.post(
            f"{API}/portal/{slug}/auth/register",
            json={"name": "New", "email": "new@customer.example.com", "password": "password123"},
        )
        assert weak.status_code == 422
    await maria.client.aclose()


async def test_customers_only_see_their_own_tickets_and_public_files(client, app):
    owner = await register(client, "owner@acme.example.com")
    slug = slug_of(owner)
    maria = await signup(app, slug, "maria@customer.example.com")
    bob = await signup(app, slug, "bob@customer.example.com", name="Bob")
    await maria.client.post(
        maria.url("/tickets"), headers=maria.headers, json={"subject": "Mine", "body": "x"}
    )
    tid = (await client.get(f"{API}/tickets/by-number/1", headers=owner.headers)).json()["id"]

    # Files: one on an internal note, one on a public reply.
    async def staff_file(name: str, visibility: str) -> str:
        up = await client.post(
            f"{API}/files", headers=owner.headers, files={"file": (name, b"data", "text/plain")}
        )
        await client.post(
            f"{API}/tickets/{tid}/messages",
            headers=owner.headers,
            json={"body": name, "visibility": visibility, "attachment_ids": [up.json()["id"]]},
        )
        return up.json()["id"]

    internal = await staff_file("internal.txt", "INTERNAL")
    public = await staff_file("public.txt", "PUBLIC")
    assert (
        await maria.client.get(maria.url(f"/files/{public}"), headers=maria.headers)
    ).status_code == 200
    assert (
        await maria.client.get(maria.url(f"/files/{internal}"), headers=maria.headers)
    ).status_code == 404

    for path in ("/tickets/1", "/tickets/1/messages", f"/files/{public}"):
        res = await bob.client.get(bob.url(path), headers=bob.headers)
        assert res.status_code == 404, path
    res = await bob.client.post(
        bob.url("/tickets/1/messages"), headers=bob.headers, json={"body": "hi"}
    )
    assert res.status_code == 404
    assert (await bob.client.get(bob.url("/tickets"), headers=bob.headers)).json()["items"] == []

    # Customers upload their own files and attach them; nobody else can use them.
    up = await bob.client.post(
        bob.url("/files"), headers=bob.headers, files={"file": ("b.txt", b"bob", "text/plain")}
    )
    assert up.status_code == 201
    res = await maria.client.post(
        maria.url("/tickets/1/messages"),
        headers=maria.headers,
        json={"body": "using bob's file", "attachment_ids": [up.json()["id"]]},
    )
    assert res.status_code == 422
    await maria.client.aclose()
    await bob.client.aclose()


async def test_portal_and_staff_tokens_are_not_interchangeable(client, app):
    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    # Customer token on the staff API.
    for path in ("/tickets", "/auth/me", "/customers"):
        assert (await maria.client.get(f"{API}{path}", headers=maria.headers)).status_code == 401
    # Staff token on the portal API.
    res = await client.get(maria.url("/tickets"), headers=owner.headers)
    assert res.status_code == 401
    # A portal token for workspace A is refused by workspace B's portal.
    async with new_client(app) as cb:
        other = await register(cb, "b@two.example.com", org="Org Two")
        res = await maria.client.get(
            f"{API}/portal/{slug_of(other)}/tickets", headers=maria.headers
        )
        assert res.status_code == 401
    assert (await maria.client.get(f"{API}/portal/no-such-portal")).status_code == 404
    await maria.client.aclose()


async def test_portal_session_refresh_and_logout(client, app):
    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    url = maria.url("/auth/refresh")
    assert (await maria.client.post(url)).status_code == 403  # CSRF header required
    res = await maria.client.post(url, headers=CSRF)
    assert res.status_code == 200, res.text
    assert res.json()["customer"]["email"] == "maria@customer.example.com"
    # The staff refresh endpoint does not accept portal sessions (different cookie).
    assert (await maria.client.post(f"{API}/auth/refresh", headers=CSRF)).status_code == 401
    await maria.client.post(maria.url("/auth/logout"), headers=CSRF)
    assert (await maria.client.post(url, headers=CSRF)).status_code == 401
    await maria.client.aclose()


async def test_portal_password_reset_link_returns_to_portal(client, app):
    owner = await register(client, "owner@acme.example.com")
    slug = slug_of(owner)
    maria = await signup(app, slug, "maria@customer.example.com")
    res = await maria.client.post(
        maria.url("/auth/password/forgot"), json={"email": "maria@customer.example.com"}
    )
    assert res.status_code == 202
    assert (
        f"/portal/{slug}/reset-password?token=" in emails_to("maria@customer.example.com")[-1].text
    )
    await maria.client.aclose()
