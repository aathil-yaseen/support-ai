from __future__ import annotations

from .conftest import CSRF, STRONG_PASSWORD, Session, last_email_link, new_client, register

API = "/api/v1"


async def invite_and_accept(owner: Session, app, email: str, role: str = "AGENT") -> Session:
    res = await owner.client.post(
        f"{API}/org/invitations", headers=owner.headers, json={"email": email, "role": role}
    )
    assert res.status_code == 201, res.text
    token = last_email_link(r"/invite/([\w-]+)")
    client = new_client(app)
    info = await client.get(f"{API}/auth/invitations/{token}")
    assert info.status_code == 200
    assert info.json()["role"] == role
    accepted = await client.post(
        f"{API}/auth/invitations/accept",
        json={"token": token, "password": STRONG_PASSWORD, "name": "Invited Person"},
    )
    assert accepted.status_code == 200, accepted.text
    body = accepted.json()
    return Session(client=client, token=body["access_token"], body=body)


async def test_get_and_update_org(client):
    s = await register(client, "o@acme.example.com")
    res = await client.get(f"{API}/org", headers=s.headers)
    assert res.json()["settings"]["timezone"] == "UTC"
    upd = await client.patch(
        f"{API}/org", headers=s.headers, json={"name": "Acme Help", "timezone": "Asia/Colombo"}
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Acme Help"
    assert upd.json()["settings"]["timezone"] == "Asia/Colombo"
    bad = await client.patch(f"{API}/org", headers=s.headers, json={"timezone": "Mars/Base"})
    assert bad.status_code == 422


async def test_invitation_flow_and_agent_permissions(client, app):
    owner = await register(client, "owner@acme.example.com")
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    assert agent.body["role"] == "AGENT"
    assert agent.body["organization"]["id"] == owner.org_id

    members = await agent.client.get(f"{API}/org/members", headers=agent.headers)
    assert {m["email"] for m in members.json()} == {
        "owner@acme.example.com",
        "agent@acme.example.com",
    }

    # Agents cannot invite, manage members, change settings or read the audit log.
    for method, path, body in [
        ("post", "/org/invitations", {"email": "x@acme.example.com"}),
        ("patch", "/org", {"name": "Nope"}),
        ("get", "/audit", None),
    ]:
        res = await agent.client.request(method, f"{API}{path}", headers=agent.headers, json=body)
        assert res.status_code == 403, (path, res.text)

    avail = await agent.client.patch(
        f"{API}/org/members/me/availability", headers=agent.headers, json={"availability": "ONLINE"}
    )
    assert avail.json()["availability"] == "ONLINE"
    await agent.client.aclose()


async def test_invitation_cannot_be_reused(client, app):
    owner = await register(client, "owner@acme.example.com")
    await owner.client.post(
        f"{API}/org/invitations", headers=owner.headers, json={"email": "once@acme.example.com"}
    )
    token = last_email_link(r"/invite/([\w-]+)")
    async with new_client(app) as c:
        first = await c.post(
            f"{API}/auth/invitations/accept",
            json={"token": token, "password": STRONG_PASSWORD, "name": "A"},
        )
        assert first.status_code == 200
        second = await c.post(
            f"{API}/auth/invitations/accept",
            json={"token": token, "password": STRONG_PASSWORD, "name": "A"},
        )
        assert second.status_code == 404


async def test_revoked_invitation_is_invalid(client, app):
    owner = await register(client, "owner@acme.example.com")
    res = await owner.client.post(
        f"{API}/org/invitations", headers=owner.headers, json={"email": "rev@acme.example.com"}
    )
    token = last_email_link(r"/invite/([\w-]+)")
    pending = await owner.client.get(f"{API}/org/invitations", headers=owner.headers)
    assert [i["email"] for i in pending.json()] == ["rev@acme.example.com"]
    deleted = await owner.client.delete(
        f"{API}/org/invitations/{res.json()['id']}", headers=owner.headers
    )
    assert deleted.status_code == 204
    async with new_client(app) as c:
        assert (await c.get(f"{API}/auth/invitations/{token}")).status_code == 404


async def test_inviting_existing_member_conflicts(client):
    owner = await register(client, "owner@acme.example.com")
    res = await owner.client.post(
        f"{API}/org/invitations", headers=owner.headers, json={"email": "owner@acme.example.com"}
    )
    assert res.status_code == 409


async def test_role_change_and_disable(client, app):
    owner = await register(client, "owner@acme.example.com")
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    member_id = agent.body["membership_id"]

    promote = await client.patch(
        f"{API}/org/members/{member_id}", headers=owner.headers, json={"role": "ADMIN"}
    )
    assert promote.json()["role"] == "ADMIN"
    # Role comes from the database, so the agent's existing token now has admin rights.
    assert (await agent.client.get(f"{API}/audit", headers=agent.headers)).status_code == 200

    make_owner = await client.patch(
        f"{API}/org/members/{member_id}", headers=owner.headers, json={"role": "OWNER"}
    )
    assert make_owner.status_code == 403

    # An admin cannot modify the owner or themselves.
    owner_member = owner.body["membership_id"]
    res = await agent.client.patch(
        f"{API}/org/members/{owner_member}", headers=agent.headers, json={"status": "DISABLED"}
    )
    assert res.status_code == 403
    res = await agent.client.patch(
        f"{API}/org/members/{member_id}", headers=agent.headers, json={"role": "AGENT"}
    )
    assert res.status_code == 403

    disable = await client.patch(
        f"{API}/org/members/{member_id}", headers=owner.headers, json={"status": "DISABLED"}
    )
    assert disable.json()["status"] == "DISABLED"
    blocked = await agent.client.get(f"{API}/auth/me", headers=agent.headers)
    assert blocked.status_code == 401
    assert blocked.json()["code"] == "auth.account_disabled"
    assert (await agent.client.post(f"{API}/auth/refresh", headers=CSRF)).status_code == 401
    await agent.client.aclose()


async def test_existing_user_joins_second_org_and_switches(client, app):
    owner_a = await register(client, "a-owner@acme.example.com", org="Org A")
    async with new_client(app) as c2:
        owner_b = await register(c2, "b-owner@acme.example.com", org="Org B")
        await c2.post(
            f"{API}/org/invitations",
            headers=owner_b.headers,
            json={"email": "a-owner@acme.example.com", "role": "AGENT"},
        )
        token = last_email_link(r"/invite/([\w-]+)")

    async with new_client(app) as c3:
        accepted = await c3.post(
            f"{API}/auth/invitations/accept", json={"token": token, "password": STRONG_PASSWORD}
        )
        assert accepted.status_code == 200
        body = accepted.json()
        assert body["organization"]["name"] == "Org B"
        assert {m["organization"]["name"] for m in body["memberships"]} == {"Org A", "Org B"}

        switched = await c3.post(
            f"{API}/auth/switch-org",
            headers={"Authorization": f"Bearer {body['access_token']}"},
            json={"org_id": owner_a.org_id},
        )
        assert switched.status_code == 200
        assert switched.json()["organization"]["name"] == "Org A"
        assert switched.json()["role"] == "OWNER"


async def test_audit_log_records_actions(client, app):
    owner = await register(client, "owner@acme.example.com")
    await invite_and_accept(owner, app, "agent@acme.example.com")
    res = await client.get(f"{API}/audit", headers=owner.headers, params={"limit": 2})
    page = res.json()
    assert len(page["items"]) == 2
    assert page["next_cursor"]
    rest = await client.get(
        f"{API}/audit", headers=owner.headers, params={"cursor": page["next_cursor"]}
    )
    actions = {e["action"] for e in page["items"] + rest.json()["items"]}
    assert {"auth.registered", "member.invited", "member.joined"} <= actions
    filtered = await client.get(f"{API}/audit", headers=owner.headers, params={"action": "member"})
    assert {e["action"] for e in filtered.json()["items"]} == {"member.invited", "member.joined"}
