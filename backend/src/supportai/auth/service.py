"""Authentication flows: registration, login, refresh rotation, logout, passwords, invitations."""

from __future__ import annotations

import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import structlog
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.audit.service import RequestMeta, record
from supportai.auth.models import AuthToken, AuthTokenPurpose, Principal, RefreshToken, User
from supportai.auth.schemas import (
    InvitationInfo,
    MembershipSummary,
    MeResponse,
    OrgSummary,
    SessionResponse,
    UserOut,
)
from supportai.core.config import Settings
from supportai.core.db import set_context, utcnow
from supportai.core.errors import AppError, conflict, unauthorized
from supportai.core.ids import uuid7
from supportai.core.passwords import check_password_policy
from supportai.core.permissions import StaffRole, permissions_for
from supportai.core.rate_limit import RateLimiter
from supportai.core.security import (
    create_access_token,
    hash_password,
    hash_token,
    new_opaque_token,
    verify_password,
)
from supportai.notifications.email import password_reset_email
from supportai.orgs.models import Invitation, Membership, MembershipStatus, Organization
from supportai.worker.tasks import enqueue_email

log = structlog.get_logger(__name__)


@dataclass(slots=True)
class IssuedSession:
    response: SessionResponse
    refresh_token: str
    refresh_expires_at: datetime


# --- helpers ---------------------------------------------------------------------------------


def _slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    return (slug or "workspace")[:40].rstrip("-")


async def _create_organization(db: AsyncSession, name: str) -> Organization:
    """Insert an organization with a unique slug. The caller sets the tenant context first."""
    org_id = uuid7()
    await set_context(db, org_id=org_id)
    base = _slugify(name)
    for attempt in range(6):
        slug = base if attempt == 0 else f"{base}-{secrets.token_hex(2)}"
        org = Organization(
            id=org_id,
            name=name,
            slug=slug,
            widget_public_key=f"wk_{secrets.token_urlsafe(18)}",
            settings={"timezone": "UTC"},
        )
        try:
            async with db.begin_nested():
                db.add(org)
                await db.flush()
            return org
        except IntegrityError:
            continue
    raise AppError(409, "org.slug_unavailable", "Could not create a unique workspace address")


async def _active_memberships(db: AsyncSession, user_id: uuid.UUID) -> list[MembershipSummary]:
    rows = (
        await db.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.org_id)
            .where(Membership.user_id == user_id, Membership.status == MembershipStatus.ACTIVE)
            .order_by(Membership.created_at)
        )
    ).all()
    return [
        MembershipSummary(
            membership_id=m.id, role=m.role, organization=OrgSummary.model_validate(o)
        )
        for m, o in rows
    ]


async def build_me(
    db: AsyncSession, user: User, membership: Membership, org: Organization
) -> MeResponse:
    return MeResponse(
        user=UserOut.model_validate(user),
        organization=OrgSummary.model_validate(org),
        membership_id=membership.id,
        role=membership.role,
        permissions=sorted(p.value for p in permissions_for(membership.role)),
        memberships=await _active_memberships(db, user.id),
    )


async def _issue_session(
    db: AsyncSession,
    settings: Settings,
    *,
    user: User,
    membership: Membership,
    org: Organization,
    meta: RequestMeta,
    family_id: uuid.UUID | None = None,
) -> IssuedSession:
    """Create a refresh token (new family unless given) and an access token. Commits."""
    family = family_id or uuid7()
    raw_refresh = new_opaque_token()
    refresh_expires = utcnow() + timedelta(days=settings.refresh_token_ttl_days)
    db.add(
        RefreshToken(
            user_id=user.id,
            org_id=org.id,
            principal=Principal.STAFF,
            family_id=family,
            token_hash=hash_token(raw_refresh),
            expires_at=refresh_expires,
            user_agent=(meta.user_agent or "")[:300] or None,
            ip=meta.ip,
        )
    )
    access, access_expires = create_access_token(
        settings,
        user_id=user.id,
        org_id=org.id,
        membership_id=membership.id,
        session_id=family,
        role=membership.role.value,
    )
    me = await build_me(db, user, membership, org)
    await db.commit()
    return IssuedSession(
        response=SessionResponse(**me.model_dump(), access_token=access, expires_at=access_expires),
        refresh_token=raw_refresh,
        refresh_expires_at=refresh_expires,
    )


async def _load_membership(
    db: AsyncSession, user_id: uuid.UUID, org_id: uuid.UUID
) -> tuple[Membership, Organization] | None:
    row = (
        await db.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.org_id)
            .where(
                Membership.user_id == user_id,
                Membership.org_id == org_id,
                Membership.status == MembershipStatus.ACTIVE,
            )
        )
    ).one_or_none()
    return (row[0], row[1]) if row else None


async def revoke_family(db: AsyncSession, family_id: uuid.UUID) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


async def revoke_user_sessions(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    org_id: uuid.UUID | None = None,
    keep_family: uuid.UUID | None = None,
) -> None:
    stmt = update(RefreshToken).where(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    )
    if org_id:
        stmt = stmt.where(RefreshToken.org_id == org_id)
    if keep_family:
        stmt = stmt.where(RefreshToken.family_id != keep_family)
    await db.execute(stmt.values(revoked_at=utcnow()))


# --- flows -----------------------------------------------------------------------------------


async def register(
    db: AsyncSession,
    settings: Settings,
    *,
    name: str,
    email: str,
    password: str,
    organization_name: str,
    meta: RequestMeta,
) -> IssuedSession:
    check_password_policy(password, email=email)
    if await db.scalar(select(User.id).where(User.email == email)):
        raise conflict("auth.email_taken", "An account with this email already exists. Sign in.")
    user = User(id=uuid7(), email=email, name=name, password_hash=hash_password(password))
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise conflict("auth.email_taken", "An account with this email already exists.") from exc
    await set_context(db, user_id=user.id)
    org = await _create_organization(db, organization_name)
    membership = Membership(
        org_id=org.id, user_id=user.id, role=StaffRole.OWNER, status=MembershipStatus.ACTIVE
    )
    db.add(membership)
    user.last_login_at = utcnow()
    await db.flush()
    await record(
        db,
        "auth.registered",
        org_id=org.id,
        actor_user_id=user.id,
        target_type="organization",
        target_id=org.id,
        meta=meta,
    )
    return await _issue_session(db, settings, user=user, membership=membership, org=org, meta=meta)


async def login(
    db: AsyncSession,
    settings: Settings,
    limiter: RateLimiter,
    *,
    email: str,
    password: str,
    org_id: uuid.UUID | None,
    meta: RequestMeta,
) -> IssuedSession:
    await limiter.hit("login_ip", meta.ip or "unknown", limit=20, window_seconds=60)
    await limiter.hit("login_ip_email", f"{meta.ip}:{email.lower()}", limit=5, window_seconds=60)
    user = await db.scalar(select(User).where(User.email == email))
    valid, needs_rehash = verify_password(user.password_hash if user else None, password)
    if user is None or not valid:
        await record(
            db,
            "auth.login_failed",
            org_id=None,
            actor_user_id=user.id if user else None,
            meta=meta,
            data={"email": email.lower()},
        )
        await db.commit()
        raise unauthorized("auth.invalid_credentials", "Incorrect email or password.")
    if not user.is_active:
        raise unauthorized("auth.account_disabled", "This account has been disabled.")

    await set_context(db, user_id=user.id)
    memberships = await _active_memberships(db, user.id)
    if not memberships:
        raise AppError(
            403,
            "auth.no_workspace",
            "No active workspace",
            "Your account is not an active member of any workspace.",
        )
    target = org_id or memberships[0].organization.id
    await set_context(db, org_id=target)
    loaded = await _load_membership(db, user.id, target)
    if loaded is None:
        raise AppError(403, "auth.not_a_member", "You are not a member of this workspace.")
    membership, org = loaded

    if needs_rehash:
        user.password_hash = hash_password(password)
    user.last_login_at = utcnow()
    await limiter.reset("login_ip_email", f"{meta.ip}:{email.lower()}")
    await record(db, "auth.login", org_id=org.id, actor_user_id=user.id, meta=meta)
    return await _issue_session(db, settings, user=user, membership=membership, org=org, meta=meta)


async def refresh(
    db: AsyncSession, settings: Settings, *, raw_token: str | None, meta: RequestMeta
) -> IssuedSession:
    if not raw_token:
        raise unauthorized("auth.no_session", "No active session.")
    token = await db.scalar(
        select(RefreshToken)
        .where(
            RefreshToken.token_hash == hash_token(raw_token),
            RefreshToken.principal == Principal.STAFF,
        )
        .with_for_update()
    )
    if token is None:
        raise unauthorized("auth.no_session", "Session not found.")
    now = utcnow()

    within_grace = False
    if token.replaced_by is not None:
        # The token was already rotated. A second use shortly after rotation is a lost response
        # (tab closed or network dropped before the new cookie was stored) or two tabs racing:
        # issue a fresh token, as long as the session itself is still alive. Any later reuse is
        # treated as theft and the whole family is revoked.
        grace = timedelta(seconds=settings.refresh_reuse_grace_seconds)
        within_grace = token.revoked_at is not None and now - token.revoked_at <= grace
        if within_grace and not await family_alive(db, token.family_id, now):
            raise unauthorized("auth.session_revoked", "Session ended. Please sign in again.")
    if token.replaced_by is not None and not within_grace:
        await revoke_family(db, token.family_id)
        await set_context(db, org_id=token.org_id)
        await record(
            db,
            "auth.refresh_reuse",
            org_id=token.org_id,
            actor_user_id=token.user_id,
            meta=meta,
            data={"family_id": str(token.family_id)},
        )
        await db.commit()
        log.warning("auth.refresh_reuse_detected", user_id=str(token.user_id))
        raise unauthorized("auth.session_revoked", "Session revoked. Please sign in again.")
    if not within_grace and (token.revoked_at is not None or token.expires_at <= now):
        raise unauthorized("auth.session_expired", "Session expired. Please sign in again.")

    await set_context(db, org_id=token.org_id, user_id=token.user_id)
    user = await db.get(User, token.user_id)
    loaded = await _load_membership(db, token.user_id, token.org_id)
    if user is None or not user.is_active or loaded is None:
        await revoke_family(db, token.family_id)
        await db.commit()
        raise unauthorized("auth.account_disabled", "This account no longer has access.")
    membership, org = loaded

    return await _rotate(
        db,
        settings,
        token,
        user=user,
        membership=membership,
        org=org,
        meta=meta,
        # In the grace window the old token keeps its original rotation time, so replaying it
        # cannot extend the window.
        mark_rotated=not within_grace,
    )


async def family_alive(db: AsyncSession, family_id: uuid.UUID, now: datetime) -> bool:
    """A session family is alive while it has an unrevoked, unexpired token."""
    alive = await db.scalar(
        select(RefreshToken.id)
        .where(
            RefreshToken.family_id == family_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > now,
        )
        .limit(1)
    )
    return alive is not None


async def _rotate(
    db: AsyncSession,
    settings: Settings,
    old: RefreshToken,
    *,
    user: User,
    membership: Membership,
    org: Organization,
    meta: RequestMeta,
    mark_rotated: bool = True,
) -> IssuedSession:
    new_id = uuid7()
    if mark_rotated:
        old.revoked_at = utcnow()
        old.replaced_by = new_id
    raw_refresh = new_opaque_token()
    refresh_expires = utcnow() + timedelta(days=settings.refresh_token_ttl_days)
    db.add(
        RefreshToken(
            id=new_id,
            user_id=user.id,
            org_id=org.id,
            principal=Principal.STAFF,
            family_id=old.family_id,
            token_hash=hash_token(raw_refresh),
            expires_at=refresh_expires,
            user_agent=(meta.user_agent or "")[:300] or None,
            ip=meta.ip,
        )
    )
    access, access_expires = create_access_token(
        settings,
        user_id=user.id,
        org_id=org.id,
        membership_id=membership.id,
        session_id=old.family_id,
        role=membership.role.value,
    )
    me = await build_me(db, user, membership, org)
    await db.commit()
    return IssuedSession(
        response=SessionResponse(**me.model_dump(), access_token=access, expires_at=access_expires),
        refresh_token=raw_refresh,
        refresh_expires_at=refresh_expires,
    )


async def logout(db: AsyncSession, *, raw_token: str | None, meta: RequestMeta) -> None:
    if not raw_token:
        return
    token = await db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token))
    )
    if token is None:
        return
    await revoke_family(db, token.family_id)
    await set_context(db, org_id=token.org_id, user_id=token.user_id)
    await record(db, "auth.logout", org_id=token.org_id, actor_user_id=token.user_id, meta=meta)
    await db.commit()


async def switch_org(
    db: AsyncSession,
    settings: Settings,
    *,
    user_id: uuid.UUID,
    current_family: uuid.UUID,
    target_org: uuid.UUID,
    meta: RequestMeta,
) -> IssuedSession:
    await set_context(db, org_id=target_org, user_id=user_id)
    loaded = await _load_membership(db, user_id, target_org)
    if loaded is None:
        raise AppError(403, "auth.not_a_member", "You are not a member of this workspace.")
    membership, org = loaded
    user = await db.get(User, user_id)
    if user is None:
        raise unauthorized()
    await revoke_family(db, current_family)
    await record(db, "auth.switch_org", org_id=org.id, actor_user_id=user_id, meta=meta)
    return await _issue_session(db, settings, user=user, membership=membership, org=org, meta=meta)


async def me(db: AsyncSession, *, user_id: uuid.UUID, org_id: uuid.UUID) -> MeResponse:
    user = await db.get(User, user_id)
    loaded = await _load_membership(db, user_id, org_id)
    if user is None or loaded is None:
        raise unauthorized()
    membership, org = loaded
    return await build_me(db, user, membership, org)


# --- passwords -------------------------------------------------------------------------------


async def forgot_password(
    db: AsyncSession,
    settings: Settings,
    limiter: RateLimiter,
    *,
    email: str,
    meta: RequestMeta,
    reset_path: str = "/reset-password",
) -> None:
    await limiter.hit("forgot_ip", meta.ip or "unknown", limit=5, window_seconds=3600)
    await limiter.hit("forgot_email", email.lower(), limit=3, window_seconds=3600)
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active:
        return  # same response either way: no account enumeration
    raw = new_opaque_token()
    db.add(
        AuthToken(
            user_id=user.id,
            purpose=AuthTokenPurpose.PASSWORD_RESET,
            token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(minutes=settings.password_reset_ttl_minutes),
        )
    )
    await record(db, "auth.password_reset_requested", org_id=None, actor_user_id=user.id, meta=meta)
    await db.commit()
    link = f"{settings.web_base_url}{reset_path}?token={raw}"
    await enqueue_email(
        password_reset_email(user.email, user.name, link, settings.password_reset_ttl_minutes)
    )


async def reset_password(
    db: AsyncSession, limiter: RateLimiter, *, raw_token: str, password: str, meta: RequestMeta
) -> None:
    await limiter.hit("reset_ip", meta.ip or "unknown", limit=10, window_seconds=3600)
    token = await db.scalar(
        select(AuthToken)
        .where(
            AuthToken.token_hash == hash_token(raw_token),
            AuthToken.purpose == AuthTokenPurpose.PASSWORD_RESET,
        )
        .with_for_update()
    )
    if token is None or token.used_at is not None or token.expires_at <= utcnow():
        raise AppError(400, "auth.invalid_reset_token", "This reset link is invalid or expired.")
    user = await db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise AppError(400, "auth.invalid_reset_token", "This reset link is invalid or expired.")
    check_password_policy(password, email=user.email)
    user.password_hash = hash_password(password)
    token.used_at = utcnow()
    # The reset link arrived by email, which proves the address belongs to this person.
    user.email_verified_at = user.email_verified_at or token.used_at
    await revoke_user_sessions(db, user.id)
    await record(db, "auth.password_reset", org_id=None, actor_user_id=user.id, meta=meta)
    await db.commit()


async def change_password(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    session_id: uuid.UUID,
    current_password: str,
    new_password: str,
    meta: RequestMeta,
) -> None:
    user = await db.get(User, user_id)
    if user is None:
        raise unauthorized()
    valid, _ = verify_password(user.password_hash, current_password)
    if not valid:
        raise AppError(400, "auth.wrong_password", "Current password is incorrect.")
    check_password_policy(new_password, email=user.email)
    user.password_hash = hash_password(new_password)
    await revoke_user_sessions(db, user.id, keep_family=session_id)
    await record(db, "auth.password_changed", org_id=org_id, actor_user_id=user.id, meta=meta)
    await db.commit()


# --- invitations (pre-auth side) -------------------------------------------------------------


async def _find_invitation(db: AsyncSession, raw_token: str) -> Invitation:
    token_hash = hash_token(raw_token)
    # Invitations are tenant-scoped (RLS). A SECURITY DEFINER function maps the token to its
    # organization without exposing any other rows; then the tenant context is set.
    org_id = await db.scalar(
        text("SELECT invitation_org_id(:token_hash)"), {"token_hash": token_hash}
    )
    if org_id is None:
        raise AppError(404, "invitation.invalid", "This invitation is invalid or has expired.")
    await set_context(db, org_id=org_id)
    invitation = await db.scalar(
        select(Invitation).where(Invitation.token_hash == token_hash).with_for_update()
    )
    if (
        invitation is None
        or invitation.accepted_at is not None
        or invitation.revoked_at is not None
        or invitation.expires_at <= utcnow()
    ):
        raise AppError(404, "invitation.invalid", "This invitation is invalid or has expired.")
    return invitation


async def invitation_info(db: AsyncSession, raw_token: str) -> InvitationInfo:
    invitation = await _find_invitation(db, raw_token)
    org = await db.get(Organization, invitation.org_id)
    exists = await db.scalar(select(User.id).where(User.email == invitation.email))
    assert org is not None
    return InvitationInfo(
        organization_name=org.name,
        email=invitation.email,
        role=invitation.role,
        account_exists=exists is not None,
        expires_at=invitation.expires_at,
    )


async def accept_invitation(
    db: AsyncSession,
    settings: Settings,
    limiter: RateLimiter,
    *,
    raw_token: str,
    password: str,
    name: str | None,
    meta: RequestMeta,
) -> IssuedSession:
    await limiter.hit("invite_ip", meta.ip or "unknown", limit=10, window_seconds=600)
    invitation = await _find_invitation(db, raw_token)
    user = await db.scalar(select(User).where(User.email == invitation.email))
    if user is not None:
        valid, _ = verify_password(user.password_hash, password)
        if not valid:
            raise unauthorized("auth.invalid_credentials", "Incorrect password for this account.")
        if not user.is_active:
            raise unauthorized("auth.account_disabled", "This account has been disabled.")
    else:
        if not name:
            raise AppError(
                422,
                "validation_error",
                "Request validation failed",
                errors=[{"field": "name", "message": "Name is required for a new account"}],
            )
        check_password_policy(password, email=invitation.email)
        user = User(
            id=uuid7(),
            email=invitation.email,
            name=name,
            password_hash=hash_password(password),
            email_verified_at=utcnow(),  # they received the invitation at this address
        )
        db.add(user)
        await db.flush()
    await set_context(db, user_id=user.id)

    membership = await db.scalar(
        select(Membership).where(
            Membership.org_id == invitation.org_id, Membership.user_id == user.id
        )
    )
    if membership is None:
        membership = Membership(org_id=invitation.org_id, user_id=user.id, role=invitation.role)
        db.add(membership)
    elif membership.status == MembershipStatus.DISABLED:
        raise AppError(
            403,
            "invitation.member_disabled",
            "Your access to this workspace was disabled. Contact an administrator.",
        )
    invitation.accepted_at = utcnow()
    user.last_login_at = utcnow()
    await db.flush()
    org = await db.get(Organization, invitation.org_id)
    assert org is not None
    await record(
        db,
        "member.joined",
        org_id=org.id,
        actor_user_id=user.id,
        target_type="membership",
        target_id=membership.id,
        meta=meta,
        data={"role": membership.role.value},
    )
    return await _issue_session(db, settings, user=user, membership=membership, org=org, meta=meta)
