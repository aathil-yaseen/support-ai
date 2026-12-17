"""Every API route requires authentication unless it is on the explicit public list."""

from __future__ import annotations

import re

from .conftest import register

PUBLIC = {
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),  # cookie + CSRF header
    ("POST", "/api/v1/auth/logout"),  # cookie + CSRF header
    ("POST", "/api/v1/auth/password/forgot"),
    ("POST", "/api/v1/auth/password/reset"),
    ("GET", "/api/v1/auth/invitations/{token}"),
    ("POST", "/api/v1/auth/invitations/accept"),
    # Customer portal: public information and account endpoints.
    ("GET", "/api/v1/portal/{org_slug}"),
    ("POST", "/api/v1/portal/{org_slug}/auth/register"),
    ("POST", "/api/v1/portal/{org_slug}/auth/verify"),
    ("POST", "/api/v1/portal/{org_slug}/auth/login"),
    ("POST", "/api/v1/portal/{org_slug}/auth/refresh"),  # cookie + CSRF header
    ("POST", "/api/v1/portal/{org_slug}/auth/logout"),  # cookie + CSRF header
    ("POST", "/api/v1/portal/{org_slug}/auth/password/forgot"),
}


def _api_operations(app) -> set[tuple[str, str]]:
    schema = app.openapi()
    return {
        (method.upper(), path)
        for path, ops in schema["paths"].items()
        if path.startswith("/api/v1")
        for method in ops
    }


def _concrete(path: str, slug: str) -> str:
    path = path.replace("{org_slug}", slug).replace("{priority}", "HIGH")
    path = path.replace("{number}", "1")
    return re.sub(r"\{[^}]+\}", "00000000-0000-7000-8000-000000000000", path)


async def test_all_non_public_routes_require_auth(app, client):
    # A real workspace, so portal routes reach their authentication check.
    owner = await register(client, "owner@acme.example.com")
    slug = owner.body["organization"]["slug"]
    checked = 0
    for method, path in sorted(_api_operations(app) - PUBLIC):
        res = await client.request(method, _concrete(path, slug), json={})
        assert res.status_code == 401, f"{method} {path} returned {res.status_code}"
        checked += 1
    assert checked >= 10


async def test_public_list_matches_real_routes(app):
    assert _api_operations(app) >= PUBLIC
