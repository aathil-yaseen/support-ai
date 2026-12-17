from __future__ import annotations

from supportai.notifications.email import MemoryEmailBackend

from .conftest import CSRF, STRONG_PASSWORD, last_email_link, new_client, register

API = "/api/v1"


async def test_register_creates_owner_session(client):
    s = await register(client, "owner@acme.example.com")
    assert s.body["role"] == "OWNER"
    assert s.body["organization"]["slug"] == "acme-support"
    assert "members:invite" in s.body["permissions"]
    assert client.cookies.get("supportai_refresh")

    me = await client.get(f"{API}/auth/me", headers=s.headers)
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "owner@acme.example.com"
    assert len(me.json()["memberships"]) == 1


async def test_register_duplicate_email_conflicts(client):
    await register(client, "dup@acme.example.com")
    res = await client.post(
        f"{API}/auth/register",
        json={
            "name": "X",
            "email": "DUP@acme.example.com",
            "password": STRONG_PASSWORD,
            "organization_name": "Other",
        },
    )
    assert res.status_code == 409
    assert res.json()["code"] == "auth.email_taken"
    assert res.headers["content-type"].startswith("application/problem+json")


async def test_register_rejects_weak_and_short_passwords(client):
    common = await client.post(
        f"{API}/auth/register",
        json={
            "name": "X",
            "email": "a@acme.example.com",
            "password": "password123",
            "organization_name": "Org",
        },
    )
    assert common.status_code == 422
    assert common.json()["code"] == "auth.weak_password"
    short = await client.post(
        f"{API}/auth/register",
        json={
            "name": "X",
            "email": "b@acme.example.com",
            "password": "short",
            "organization_name": "Org",
        },
    )
    assert short.status_code == 422
    assert short.json()["code"] == "validation_error"


async def test_register_rejects_unknown_fields(client):
    res = await client.post(
        f"{API}/auth/register",
        json={
            "name": "X",
            "email": "c@acme.example.com",
            "password": STRONG_PASSWORD,
            "organization_name": "Org",
            "role": "OWNER",
        },
    )
    assert res.status_code == 422


async def test_duplicate_org_names_get_unique_slugs(client, app):
    a = await register(client, "a@one.example.com", org="Same Name")
    async with new_client(app) as other:
        b = await register(other, "b@two.example.com", org="Same Name")
    assert a.body["organization"]["slug"] == "same-name"
    assert b.body["organization"]["slug"].startswith("same-name-")


async def test_login_success_and_failure(client, app):
    await register(client, "login@acme.example.com")
    async with new_client(app) as c:
        bad = await c.post(
            f"{API}/auth/login",
            json={"email": "login@acme.example.com", "password": "wrong-password-123"},
        )
        assert bad.status_code == 401
        assert bad.json()["code"] == "auth.invalid_credentials"
        unknown = await c.post(
            f"{API}/auth/login",
            json={"email": "nobody@acme.example.com", "password": "whatever-123"},
        )
        assert unknown.status_code == 401
        assert unknown.json()["code"] == "auth.invalid_credentials"
        ok = await c.post(
            f"{API}/auth/login",
            json={"email": "LOGIN@acme.example.com", "password": STRONG_PASSWORD},
        )
        assert ok.status_code == 200
        assert ok.json()["role"] == "OWNER"


async def test_login_is_rate_limited_per_email(client, app):
    await register(client, "rl@acme.example.com")
    async with new_client(app) as c:
        codes = []
        for _ in range(6):
            r = await c.post(
                f"{API}/auth/login",
                json={"email": "rl@acme.example.com", "password": "wrong-password-123"},
            )
            codes.append(r.status_code)
        assert codes[:5] == [401] * 5
        assert codes[5] == 429


async def test_missing_or_invalid_token(client):
    assert (await client.get(f"{API}/auth/me")).status_code == 401
    res = await client.get(f"{API}/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert res.status_code == 401
    assert res.json()["code"] == "auth.invalid_token"


async def test_refresh_rotates_and_detects_reuse(client):
    await register(client, "rot@acme.example.com")
    first_cookie = client.cookies.get("supportai_refresh")

    res = await client.post(f"{API}/auth/refresh", headers=CSRF)
    assert res.status_code == 200
    second_cookie = client.cookies.get("supportai_refresh")
    assert second_cookie and second_cookie != first_cookie

    # Replaying the old (rotated) token = theft signal: the whole family is revoked.
    client.cookies.set("supportai_refresh", first_cookie, path="/api/v1/auth")
    reuse = await client.post(f"{API}/auth/refresh", headers=CSRF)
    assert reuse.status_code == 401
    assert reuse.json()["code"] == "auth.session_revoked"

    client.cookies.set("supportai_refresh", second_cookie, path="/api/v1/auth")
    after = await client.post(f"{API}/auth/refresh", headers=CSRF)
    assert after.status_code == 401


async def test_refresh_requires_csrf_header(client):
    await register(client, "csrf@acme.example.com")
    res = await client.post(f"{API}/auth/refresh")
    assert res.status_code == 403


async def test_logout_revokes_session(client):
    await register(client, "out@acme.example.com")
    cookie = client.cookies.get("supportai_refresh")
    res = await client.post(f"{API}/auth/logout", headers=CSRF)
    assert res.status_code == 204
    client.cookies.set("supportai_refresh", cookie, path="/api/v1/auth")
    again = await client.post(f"{API}/auth/refresh", headers=CSRF)
    assert again.status_code == 401


async def test_password_reset_flow(client, app):
    await register(client, "reset@acme.example.com")
    old_cookie = client.cookies.get("supportai_refresh")

    async with new_client(app) as anon:
        res = await anon.post(
            f"{API}/auth/password/forgot", json={"email": "reset@acme.example.com"}
        )
        assert res.status_code == 202
        token = last_email_link(r"reset-password\?token=([\w-]+)")

        new_password = "a-brand-new-passphrase"
        done = await anon.post(
            f"{API}/auth/password/reset", json={"token": token, "password": new_password}
        )
        assert done.status_code == 204
        reused = await anon.post(
            f"{API}/auth/password/reset", json={"token": token, "password": "another-passphrase-1"}
        )
        assert reused.status_code == 400

        login = await anon.post(
            f"{API}/auth/login", json={"email": "reset@acme.example.com", "password": new_password}
        )
        assert login.status_code == 200

    # Existing sessions were signed out.
    client.cookies.set("supportai_refresh", old_cookie, path="/api/v1/auth")
    assert (await client.post(f"{API}/auth/refresh", headers=CSRF)).status_code == 401


async def test_forgot_password_unknown_email_sends_nothing(client):
    res = await client.post(f"{API}/auth/password/forgot", json={"email": "ghost@acme.example.com"})
    assert res.status_code == 202
    assert MemoryEmailBackend.outbox == []


async def test_change_password(client, app):
    s = await register(client, "chg@acme.example.com")
    wrong = await client.post(
        f"{API}/auth/password/change",
        headers=s.headers,
        json={"current_password": "not-my-password", "new_password": "a-new-strong-pass"},
    )
    assert wrong.status_code == 400
    ok = await client.post(
        f"{API}/auth/password/change",
        headers=s.headers,
        json={"current_password": STRONG_PASSWORD, "new_password": "a-new-strong-pass"},
    )
    assert ok.status_code == 204
    # The current session survives a password change.
    assert (await client.post(f"{API}/auth/refresh", headers=CSRF)).status_code == 200
    async with new_client(app) as c:
        res = await c.post(
            f"{API}/auth/login",
            json={"email": "chg@acme.example.com", "password": "a-new-strong-pass"},
        )
        assert res.status_code == 200


async def test_update_profile(client):
    s = await register(client, "prof@acme.example.com")
    res = await client.patch(f"{API}/auth/me", headers=s.headers, json={"name": "New Name"})
    assert res.status_code == 200
    assert res.json()["user"]["name"] == "New Name"


async def test_refresh_retry_within_grace_window_keeps_session(client, app):
    """A lost refresh response (tab closed, network drop) must not sign the user out."""
    original = app.state.settings
    app.state.settings = original.model_copy(update={"refresh_reuse_grace_seconds": 30})
    try:
        await register(client, "grace@acme.example.com")
        first = client.cookies.get("supportai_refresh")
        rotated = await client.post(f"{API}/auth/refresh", headers=CSRF)
        assert rotated.status_code == 200
        second = rotated.cookies.get("supportai_refresh")

        # The browser never stored `second` and sends `first` again.
        _use_refresh_cookie(client, first)
        retry = await client.post(f"{API}/auth/refresh", headers=CSRF)
        assert retry.status_code == 200
        assert retry.cookies.get("supportai_refresh") not in (first, second)

        # The other tab's token is still valid too.
        _use_refresh_cookie(client, second)
        assert (await client.post(f"{API}/auth/refresh", headers=CSRF)).status_code == 200

        # After logout, even an in-grace replay is refused.
        assert (await client.post(f"{API}/auth/logout", headers=CSRF)).status_code == 204
        _use_refresh_cookie(client, first)
        after = await client.post(f"{API}/auth/refresh", headers=CSRF)
        assert after.status_code == 401
        assert after.json()["code"] == "auth.session_revoked"
    finally:
        app.state.settings = original


def _use_refresh_cookie(client, value):
    client.cookies.clear()
    client.cookies.set("supportai_refresh", value, path="/api/v1/auth")
