"""Authentication and authorization dependencies."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.audit.service import RequestMeta
from supportai.auth.models import User
from supportai.core.config import Settings
from supportai.core.db import get_db, set_context
from supportai.core.errors import forbidden, unauthorized
from supportai.core.permissions import Permission, StaffRole, permissions_for
from supportai.core.rate_limit import RateLimiter, client_ip
from supportai.core.security import decode_access_token
from supportai.orgs.models import Membership, MembershipStatus

_bearer = HTTPBearer(auto_error=False, description="Access token from /auth/login")


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_rate_limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


def get_request_meta(request: Request) -> RequestMeta:
    return RequestMeta(
        ip=client_ip(request, request.app.state.settings),
        user_agent=request.headers.get("user-agent"),
    )


DbSession = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings_dep)]
Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]
Meta = Annotated[RequestMeta, Depends(get_request_meta)]


@dataclass(frozen=True, slots=True)
class StaffPrincipal:
    user_id: uuid.UUID
    org_id: uuid.UUID
    membership_id: uuid.UUID
    session_id: uuid.UUID
    role: StaffRole
    email: str
    name: str

    @property
    def permissions(self) -> frozenset[Permission]:
        return permissions_for(self.role)

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions


async def get_principal(
    db: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> StaffPrincipal:
    """Validate the access token and load the membership.

    The role is read from the database, not trusted from the token, so role changes and
    deactivation take effect on the next request rather than when the token expires.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    claims = decode_access_token(settings, credentials.credentials)
    await set_context(db, org_id=claims.org_id, user_id=claims.user_id)
    row = (
        await db.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.id == claims.membership_id,
                Membership.org_id == claims.org_id,
                Membership.user_id == claims.user_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise unauthorized("auth.invalid_token", "Session is no longer valid")
    membership, user = row
    if membership.status != MembershipStatus.ACTIVE or not user.is_active:
        raise unauthorized("auth.account_disabled", "This account has been disabled")
    return StaffPrincipal(
        user_id=user.id,
        org_id=membership.org_id,
        membership_id=membership.id,
        session_id=claims.session_id,
        role=membership.role,
        email=user.email,
        name=user.name,
    )


CurrentPrincipal = Annotated[StaffPrincipal, Depends(get_principal)]


def require(*permissions: Permission):
    """Dependency factory: the caller must hold every listed permission."""

    async def dependency(principal: CurrentPrincipal) -> StaffPrincipal:
        missing = [p for p in permissions if not principal.has(p)]
        if missing:
            raise forbidden()
        return principal

    return Depends(dependency)


async def require_csrf_header(request: Request) -> None:
    """Cookie-authenticated endpoints require a custom header that cross-site forms cannot set."""
    if request.headers.get("x-requested-with", "").lower() != "supportai":
        raise forbidden("Missing X-Requested-With header.")
