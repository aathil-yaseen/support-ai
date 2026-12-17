"""Customer portal: the workspace from the URL and the signed-in customer."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, text

from supportai.auth.deps import AppSettings, DbSession
from supportai.auth.models import User
from supportai.core.db import set_context
from supportai.core.errors import AppError, unauthorized
from supportai.core.security import decode_portal_token
from supportai.customers.models import Customer

_bearer = HTTPBearer(auto_error=False, description="Access token from the portal sign-in")

OrgSlug = Annotated[str, Path(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9-]+$")]


@dataclass(frozen=True, slots=True)
class PortalOrg:
    id: uuid.UUID
    name: str
    slug: str


@dataclass(frozen=True, slots=True)
class CustomerPrincipal:
    user_id: uuid.UUID
    org: PortalOrg
    customer: Customer
    session_id: uuid.UUID

    @property
    def org_id(self) -> uuid.UUID:
        return self.org.id


async def get_portal_org(org_slug: OrgSlug, db: DbSession) -> PortalOrg:
    row = (
        await db.execute(text("SELECT id, name, slug FROM portal_org(:slug)"), {"slug": org_slug})
    ).one_or_none()
    if row is None:
        raise AppError(404, "portal.not_found", "This support portal does not exist.")
    await set_context(db, org_id=row.id)
    return PortalOrg(id=row.id, name=row.name, slug=row.slug)


CurrentPortal = Annotated[PortalOrg, Depends(get_portal_org)]


async def get_customer(
    org: CurrentPortal,
    db: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CustomerPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    claims = decode_portal_token(settings, credentials.credentials)
    if claims.org_id != org.id:
        raise unauthorized("auth.invalid_token", "This session belongs to another portal.")
    await set_context(db, org_id=org.id, user_id=claims.user_id)
    row = (
        await db.execute(
            select(Customer, User)
            .join(User, User.id == Customer.user_id)
            .where(
                Customer.id == claims.customer_id,
                Customer.org_id == org.id,
                Customer.user_id == claims.user_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise unauthorized("auth.invalid_token", "Session is no longer valid")
    customer, user = row
    if not user.is_active or user.email_verified_at is None:
        raise unauthorized("auth.account_disabled", "This account has been disabled")
    return CustomerPrincipal(
        user_id=user.id, org=org, customer=customer, session_id=claims.session_id
    )


CurrentCustomer = Annotated[CustomerPrincipal, Depends(get_customer)]
