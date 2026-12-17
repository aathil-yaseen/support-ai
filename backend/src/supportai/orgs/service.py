"""Organization settings, members and invitations (staff side)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.audit.service import RequestMeta, record
from supportai.auth.deps import StaffPrincipal
from supportai.auth.models import User
from supportai.auth.service import revoke_user_sessions
from supportai.core.config import Settings
from supportai.core.db import utcnow
from supportai.core.errors import AppError, conflict, forbidden, not_found
from supportai.core.permissions import GRANTABLE_ROLES, StaffRole
from supportai.core.security import hash_token, new_opaque_token
from supportai.notifications.email import invitation_email
from supportai.orgs.models import Invitation, Membership, MembershipStatus, Organization
from supportai.orgs.schemas import MemberOut
from supportai.worker.tasks import enqueue_email


async def get_org(db: AsyncSession, org_id: uuid.UUID) -> Organization:
    org = await db.get(Organization, org_id)
    if org is None:
        raise not_found("Organization")
    return org


async def update_org(
    db: AsyncSession,
    principal: StaffPrincipal,
    *,
    name: str | None,
    timezone: str | None,
    meta: RequestMeta,
    business_hours: dict[str, Any] | None = None,
    auto_assign: bool | None = None,
) -> Organization:
    org = await get_org(db, principal.org_id)
    changes: dict[str, Any] = {}
    if name is not None and name != org.name:
        changes["name"] = name
        org.name = name
    if timezone is not None and timezone != org.settings.get("timezone"):
        changes["timezone"] = timezone
        org.settings = {**org.settings, "timezone": timezone}
    if business_hours is not None and business_hours != org.settings.get("business_hours"):
        changes["business_hours"] = business_hours
        org.settings = {**org.settings, "business_hours": business_hours}
    if auto_assign is not None and auto_assign != org.settings.get("auto_assign", True):
        changes["auto_assign"] = auto_assign
        org.settings = {**org.settings, "auto_assign": auto_assign}
    if changes:
        await record(
            db,
            "settings.updated",
            org_id=org.id,
            actor_user_id=principal.user_id,
            target_type="organization",
            target_id=org.id,
            meta=meta,
            data=changes,
        )
        await db.commit()
    return org


def _member_out(m: Membership, u: User) -> MemberOut:
    return MemberOut(
        id=m.id,
        user_id=u.id,
        name=u.name,
        email=u.email,
        role=m.role,
        status=m.status,
        availability=m.availability,
        max_open_tickets=m.max_open_tickets,
        joined_at=m.created_at,
    )


async def list_members(db: AsyncSession, org_id: uuid.UUID) -> list[MemberOut]:
    rows = (
        await db.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.org_id == org_id)
            .order_by(Membership.created_at)
        )
    ).all()
    return [_member_out(m, u) for m, u in rows]


async def _get_member(
    db: AsyncSession, org_id: uuid.UUID, member_id: uuid.UUID
) -> tuple[Membership, User]:
    row = (
        await db.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.id == member_id, Membership.org_id == org_id)
        )
    ).one_or_none()
    if row is None:
        raise not_found("Member")
    return row[0], row[1]


async def update_member(
    db: AsyncSession,
    principal: StaffPrincipal,
    member_id: uuid.UUID,
    *,
    role: StaffRole | None,
    status: MembershipStatus | None,
    meta: RequestMeta,
    max_open_tickets: int | None = None,
) -> MemberOut:
    member, user = await _get_member(db, principal.org_id, member_id)
    if role is not None or status is not None:
        if member.id == principal.membership_id:
            raise forbidden("You cannot change your own role or status.")
        if member.role == StaffRole.OWNER:
            raise forbidden("The workspace owner cannot be changed here.")
    changes: dict[str, str] = {}
    if max_open_tickets is not None and max_open_tickets != member.max_open_tickets:
        changes["max_open_tickets"] = f"{member.max_open_tickets} -> {max_open_tickets}"
        member.max_open_tickets = max_open_tickets
    if role is not None and role != member.role:
        if role not in GRANTABLE_ROLES[principal.role]:
            raise forbidden(f"You cannot assign the {role.value} role.")
        changes["role"] = f"{member.role.value} -> {role.value}"
        member.role = role
    if status is not None and status != member.status:
        changes["status"] = f"{member.status.value} -> {status.value}"
        member.status = status
        if status == MembershipStatus.DISABLED:
            await revoke_user_sessions(db, member.user_id, org_id=principal.org_id)
    if changes:
        await record(
            db,
            "member.updated",
            org_id=principal.org_id,
            actor_user_id=principal.user_id,
            target_type="membership",
            target_id=member.id,
            meta=meta,
            data=changes,
        )
        await db.commit()
    return _member_out(member, user)


async def set_availability(db: AsyncSession, principal: StaffPrincipal, availability) -> MemberOut:
    member, user = await _get_member(db, principal.org_id, principal.membership_id)
    member.availability = availability
    await db.commit()
    return _member_out(member, user)


async def list_invitations(db: AsyncSession, org_id: uuid.UUID) -> list[Invitation]:
    return list(
        (
            await db.scalars(
                select(Invitation)
                .where(
                    Invitation.org_id == org_id,
                    Invitation.accepted_at.is_(None),
                    Invitation.revoked_at.is_(None),
                    Invitation.expires_at > utcnow(),
                )
                .order_by(Invitation.created_at.desc())
            )
        ).all()
    )


async def create_invitation(
    db: AsyncSession,
    settings: Settings,
    principal: StaffPrincipal,
    *,
    email: str,
    role: StaffRole,
    meta: RequestMeta,
) -> Invitation:
    if role not in GRANTABLE_ROLES[principal.role]:
        raise forbidden(f"You cannot invite someone as {role.value}.")
    existing_member = await db.scalar(
        select(Membership.id)
        .join(User, User.id == Membership.user_id)
        .where(Membership.org_id == principal.org_id, User.email == email)
    )
    if existing_member:
        raise conflict("invitation.already_member", "This person is already a member.")
    # Re-inviting replaces any pending invitation for the same email.
    for pending in (
        await db.scalars(
            select(Invitation).where(
                Invitation.org_id == principal.org_id,
                Invitation.email == email,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
            )
        )
    ).all():
        pending.revoked_at = utcnow()
    await db.flush()

    raw = new_opaque_token()
    invitation = Invitation(
        org_id=principal.org_id,
        email=email,
        role=role,
        token_hash=hash_token(raw),
        invited_by=principal.membership_id,
        expires_at=utcnow() + timedelta(days=settings.invitation_ttl_days),
    )
    db.add(invitation)
    org = await get_org(db, principal.org_id)
    await db.flush()
    await record(
        db,
        "member.invited",
        org_id=principal.org_id,
        actor_user_id=principal.user_id,
        target_type="invitation",
        target_id=invitation.id,
        meta=meta,
        data={"email": email, "role": role.value},
    )
    await db.commit()
    link = f"{settings.web_base_url}/invite/{raw}"
    await enqueue_email(invitation_email(email, org.name, principal.name, role.value, link))
    return invitation


async def revoke_invitation(
    db: AsyncSession, principal: StaffPrincipal, invitation_id: uuid.UUID, *, meta: RequestMeta
) -> None:
    invitation = await db.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id, Invitation.org_id == principal.org_id
        )
    )
    if invitation is None or invitation.accepted_at is not None:
        raise not_found("Invitation")
    if invitation.revoked_at is None:
        invitation.revoked_at = utcnow()
        await record(
            db,
            "member.invitation_revoked",
            org_id=principal.org_id,
            actor_user_id=principal.user_id,
            target_type="invitation",
            target_id=invitation.id,
            meta=meta,
        )
        await db.commit()


def ensure_role_value(role: str) -> StaffRole:
    try:
        return StaffRole(role)
    except ValueError as exc:
        raise AppError(422, "validation_error", "Unknown role") from exc
