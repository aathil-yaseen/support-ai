"""Customer accounts for a workspace's support portal.

A customer signs in with the same global user account type as staff, but the session is a
separate *portal* session: its own refresh cookie (path /api/v1/portal), its own access token
type, and it is bound to one workspace and one customer record.

The email address must be verified before a portal session starts. That matters because
signing in links the account to the workspace's customer record with the same email, which
can hold tickets an agent logged earlier (phone, chat): only the owner of the address may see
them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.audit.service import RequestMeta, record
from supportai.auth.models import AuthToken, AuthTokenPurpose, Principal, RefreshToken, User
from supportai.auth.service import family_alive, revoke_family
from supportai.core.config import Settings
from supportai.core.db import set_context, utcnow
from supportai.core.errors import AppError, unauthorized
from supportai.core.ids import uuid7
from supportai.core.passwords import check_password_policy
from supportai.core.rate_limit import RateLimiter
from supportai.core.security import (
    create_portal_token,
    hash_password,
    hash_token,
    new_opaque_token,
    verify_password,
)
from supportai.customers.models import Customer
from supportai.notifications.email import portal_already_registered_email, portal_verify_email
from supportai.portal.deps import PortalOrg
from supportai.portal.schemas import PortalCustomer, PortalInfo, PortalSession
from supportai.worker.tasks import enqueue_email

log = structlog.get_logger(__name__)


@dataclass(slots=True)
class IssuedPortalSession:
    response: PortalSession
    refresh_token: str
    refresh_expires_at: datetime


async def _send_verification(
    db: AsyncSession, settings: Settings, org: PortalOrg, user: User
) -> None:
    raw = new_opaque_token()
    db.add(
        AuthToken(
            user_id=user.id,
            purpose=AuthTokenPurpose.EMAIL_VERIFY,
            token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(hours=settings.portal_verify_ttl_hours),
        )
    )
    await db.commit()
    link = f"{settings.web_base_url}/portal/{org.slug}/verify?token={raw}"
    await enqueue_email(portal_verify_email(user.email, user.name, org.name, link))


async def register(
    db: AsyncSession,
    settings: Settings,
    limiter: RateLimiter,
    org: PortalOrg,
    *,
    name: str,
    email: str,
    password: str,
    meta: RequestMeta,
) -> None:
    """Always answers the same way, so the form cannot be used to discover accounts."""
    await limiter.hit("portal_register_ip", meta.ip or "unknown", limit=10, window_seconds=3600)
    await limiter.hit("portal_register_email", email.lower(), limit=3, window_seconds=3600)
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        check_password_policy(password, email=email)
        user = User(email=email, name=name, password_hash=hash_password(password))
        db.add(user)
        await db.flush()
        await _send_verification(db, settings, org, user)
        return
    if user.email_verified_at is None:
        await _send_verification(db, settings, org, user)
        return
    await enqueue_email(
        portal_already_registered_email(
            user.email, org.name, f"{settings.web_base_url}/portal/{org.slug}/login"
        )
    )


async def verify(
    db: AsyncSession, settings: Settings, org: PortalOrg, *, raw_token: str, meta: RequestMeta
) -> IssuedPortalSession:
    token = await db.scalar(
        select(AuthToken)
        .where(
            AuthToken.token_hash == hash_token(raw_token),
            AuthToken.purpose == AuthTokenPurpose.EMAIL_VERIFY,
        )
        .with_for_update()
    )
    if token is None or token.used_at is not None or token.expires_at <= utcnow():
        raise AppError(
            400, "auth.invalid_verify_token", "This confirmation link is invalid or expired."
        )
    user = await db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise AppError(
            400, "auth.invalid_verify_token", "This confirmation link is invalid or expired."
        )
    token.used_at = utcnow()
    user.email_verified_at = user.email_verified_at or token.used_at
    return await _start_session(db, settings, org, user, meta)


async def login(
    db: AsyncSession,
    settings: Settings,
    limiter: RateLimiter,
    org: PortalOrg,
    *,
    email: str,
    password: str,
    meta: RequestMeta,
) -> IssuedPortalSession:
    await limiter.hit("login_ip", meta.ip or "unknown", limit=20, window_seconds=60)
    await limiter.hit("login_ip_email", f"{meta.ip}:{email.lower()}", limit=5, window_seconds=60)
    user = await db.scalar(select(User).where(User.email == email))
    valid, needs_rehash = verify_password(user.password_hash if user else None, password)
    if user is None or not valid:
        raise unauthorized("auth.invalid_credentials", "Incorrect email or password.")
    if not user.is_active:
        raise unauthorized("auth.account_disabled", "This account has been disabled.")
    if user.email_verified_at is None:
        await limiter.hit("portal_verify_resend", email.lower(), limit=3, window_seconds=3600)
        await _send_verification(db, settings, org, user)
        raise AppError(
            403,
            "auth.email_unverified",
            "Confirm your email first",
            "We sent you a confirmation link. Open it to finish signing in.",
        )
    if needs_rehash:
        user.password_hash = hash_password(password)
    await limiter.reset("login_ip_email", f"{meta.ip}:{email.lower()}")
    return await _start_session(db, settings, org, user, meta)


async def _link_customer(db: AsyncSession, org: PortalOrg, user: User) -> Customer:
    """The workspace's customer record for this (verified) user, linked or created."""
    await set_context(db, org_id=org.id, user_id=user.id)
    customer = await db.scalar(
        select(Customer).where(Customer.org_id == org.id, Customer.user_id == user.id)
    )
    if customer:
        return customer
    customer = await db.scalar(
        select(Customer)
        .where(Customer.org_id == org.id, Customer.email == user.email)
        .with_for_update()
    )
    if customer and customer.user_id is None:
        customer.user_id = user.id
        customer.name = customer.name or user.name
        return customer
    customer = Customer(org_id=org.id, user_id=user.id, email=user.email, name=user.name)
    db.add(customer)
    await db.flush()
    return customer


def _issue(
    db: AsyncSession,
    settings: Settings,
    org: PortalOrg,
    user: User,
    customer: Customer,
    family: object,
    meta: RequestMeta,
    token_id: object | None = None,
) -> IssuedPortalSession:
    raw_refresh = new_opaque_token()
    refresh_expires = utcnow() + timedelta(days=settings.refresh_token_ttl_days)
    row = RefreshToken(
        user_id=user.id,
        org_id=org.id,
        principal=Principal.CUSTOMER,
        family_id=family,
        token_hash=hash_token(raw_refresh),
        expires_at=refresh_expires,
        user_agent=(meta.user_agent or "")[:300] or None,
        ip=meta.ip,
    )
    if token_id is not None:
        row.id = token_id  # type: ignore[assignment]
    db.add(row)
    access, expires = create_portal_token(
        settings,
        user_id=user.id,
        org_id=org.id,
        customer_id=customer.id,
        session_id=family,  # type: ignore[arg-type]
    )
    return IssuedPortalSession(
        response=PortalSession(
            access_token=access,
            expires_at=expires,
            customer=PortalCustomer.model_validate(customer),
            organization=PortalInfo(name=org.name, slug=org.slug),
        ),
        refresh_token=raw_refresh,
        refresh_expires_at=refresh_expires,
    )


async def _start_session(
    db: AsyncSession, settings: Settings, org: PortalOrg, user: User, meta: RequestMeta
) -> IssuedPortalSession:
    customer = await _link_customer(db, org, user)
    user.last_login_at = utcnow()
    issued = _issue(db, settings, org, user, customer, uuid7(), meta)
    await record(db, "portal.login", org_id=org.id, actor_user_id=user.id, meta=meta)
    await db.commit()
    return issued


async def refresh(
    db: AsyncSession,
    settings: Settings,
    org: PortalOrg,
    *,
    raw_token: str | None,
    meta: RequestMeta,
) -> IssuedPortalSession:
    """Rotate the portal refresh token, with the same reuse detection as staff sessions."""
    if not raw_token:
        raise unauthorized("auth.no_session", "No active session.")
    token = await db.scalar(
        select(RefreshToken)
        .where(
            RefreshToken.token_hash == hash_token(raw_token),
            RefreshToken.principal == Principal.CUSTOMER,
        )
        .with_for_update()
    )
    if token is None or token.org_id != org.id:
        raise unauthorized("auth.no_session", "Session not found.")
    now = utcnow()
    within_grace = False
    if token.replaced_by is not None:
        grace = timedelta(seconds=settings.refresh_reuse_grace_seconds)
        within_grace = token.revoked_at is not None and now - token.revoked_at <= grace
        if within_grace and not await family_alive(db, token.family_id, now):
            raise unauthorized("auth.session_revoked", "Session ended. Please sign in again.")
        if not within_grace:
            await revoke_family(db, token.family_id)
            await record(
                db,
                "auth.refresh_reuse",
                org_id=org.id,
                actor_user_id=token.user_id,
                meta=meta,
                data={"family_id": str(token.family_id), "portal": True},
            )
            await db.commit()
            log.warning("portal.refresh_reuse_detected", user_id=str(token.user_id))
            raise unauthorized("auth.session_revoked", "Session revoked. Please sign in again.")
    if not within_grace and (token.revoked_at is not None or token.expires_at <= now):
        raise unauthorized("auth.session_expired", "Session expired. Please sign in again.")

    user = await db.get(User, token.user_id)
    if user is None or not user.is_active or user.email_verified_at is None:
        await revoke_family(db, token.family_id)
        await db.commit()
        raise unauthorized("auth.account_disabled", "This account no longer has access.")
    customer = await _link_customer(db, org, user)
    new_id = uuid7()
    if not within_grace:
        token.revoked_at = now
        token.replaced_by = new_id
    issued = _issue(db, settings, org, user, customer, token.family_id, meta, token_id=new_id)
    await db.commit()
    return issued


async def logout(db: AsyncSession, *, raw_token: str | None) -> None:
    if not raw_token:
        return
    token = await db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_token(raw_token),
            RefreshToken.principal == Principal.CUSTOMER,
        )
    )
    if token is not None:
        await revoke_family(db, token.family_id)
        await db.commit()
