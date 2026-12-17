"""Tenant isolation: one organization must never see or change another's data."""

from __future__ import annotations

import uuid

from sqlalchemy import text

from .conftest import last_email_link, new_client, register

API = "/api/v1"


async def test_api_isolation_between_orgs(client, app):
    a = await register(client, "a@one.example.com", org="Org One")
    async with new_client(app) as cb:
        b = await register(cb, "b@two.example.com", org="Org Two")
        await cb.post(
            f"{API}/org/invitations", headers=b.headers, json={"email": "z@two.example.com"}
        )
        b_invites = (await cb.get(f"{API}/org/invitations", headers=b.headers)).json()

        members = (await client.get(f"{API}/org/members", headers=a.headers)).json()
        assert [m["email"] for m in members] == ["a@one.example.com"]

        # Another org's member and invitation IDs behave as if they do not exist.
        b_member = b.body["membership_id"]
        res = await client.patch(
            f"{API}/org/members/{b_member}", headers=a.headers, json={"role": "AGENT"}
        )
        assert res.status_code == 404
        res = await client.delete(f"{API}/org/invitations/{b_invites[0]['id']}", headers=a.headers)
        assert res.status_code == 404

        audit_a = (await client.get(f"{API}/audit", headers=a.headers)).json()["items"]
        assert all(e["action"] != "member.invited" for e in audit_a)

        # Switching into an org you do not belong to is refused.
        res = await client.post(
            f"{API}/auth/switch-org", headers=a.headers, json={"org_id": b.org_id}
        )
        assert res.status_code == 403


async def test_tampered_token_org_is_rejected(client, app):
    """A token is bound to its membership; claiming another org fails signature checks."""
    a = await register(client, "a@one.example.com", org="Org One")
    header, payload, sig = a.token.split(".")
    forged = f"{header}.{payload[:-4]}AAAA.{sig}"
    res = await client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert res.status_code == 401


async def test_row_level_security_blocks_cross_tenant_reads(client, app):
    """Even a query with no org filter only returns the current tenant's rows."""
    a = await register(client, "a@one.example.com", org="Org One")
    async with new_client(app) as cb:
        b = await register(cb, "b@two.example.com", org="Org Two")
        await cb.post(
            f"{API}/org/invitations", headers=b.headers, json={"email": "z@two.example.com"}
        )
        assert last_email_link(r"/invite/([\w-]+)")

    engine = app.state.db.engine  # connects as the non-owner application role
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.org_id', :org, true)"), {"org": a.org_id})
        orgs = (await conn.execute(text("SELECT id FROM organizations"))).scalars().all()
        memberships = (await conn.execute(text("SELECT org_id FROM memberships"))).scalars().all()
        invitations = (await conn.execute(text("SELECT id FROM invitations"))).scalars().all()
        audit = (await conn.execute(text("SELECT org_id FROM audit_logs"))).scalars().all()
    assert [str(o) for o in orgs] == [a.org_id]
    assert {str(m) for m in memberships} == {a.org_id}
    assert invitations == []
    assert {str(x) for x in audit} <= {a.org_id}

    # Without any tenant context, tenant tables return nothing (fail closed).
    async with engine.begin() as conn:
        count = await conn.scalar(text("SELECT count(*) FROM invitations"))
        orgs = await conn.scalar(text("SELECT count(*) FROM organizations"))
    assert count == 0
    assert orgs == 0

    # Writing a row for another tenant is rejected by the policy.
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.org_id', :org, false)"), {"org": a.org_id})
        try:
            await conn.execute(
                text(
                    "INSERT INTO invitations (id, org_id, email, role, token_hash, expires_at) "
                    "VALUES (:id, :org, 'x@x.test', 'AGENT', :h, now() + interval '1 day')"
                ),
                {"id": uuid.uuid4(), "org": b.org_id, "h": uuid.uuid4().hex},
            )
            raise AssertionError("cross-tenant insert should have failed")
        except Exception as exc:
            assert "row-level security" in str(exc)
        finally:
            await conn.rollback()
            await conn.execute(text("RESET app.org_id"))
            await conn.commit()


async def test_audit_log_is_append_only_for_app_role(client, app):
    await register(client, "a@one.example.com")
    async with app.state.db.engine.connect() as conn:
        try:
            await conn.execute(text("DELETE FROM audit_logs"))
            raise AssertionError("delete should be denied")
        except Exception as exc:
            assert "permission denied" in str(exc)
        await conn.rollback()
