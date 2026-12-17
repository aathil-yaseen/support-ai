from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status

from supportai.auth.deps import (
    AppSettings,
    CurrentPrincipal,
    DbSession,
    Meta,
    StaffPrincipal,
    require,
)
from supportai.core.permissions import Permission
from supportai.orgs import service
from supportai.orgs.schemas import (
    CreateInvitationRequest,
    InvitationOut,
    MemberOut,
    OrganizationOut,
    UpdateAvailabilityRequest,
    UpdateMemberRequest,
    UpdateOrganizationRequest,
)

router = APIRouter(prefix="/org", tags=["Organization"])


@router.get("", summary="Current workspace")
async def get_org(
    db: DbSession, principal: StaffPrincipal = require(Permission.ORG_READ)
) -> OrganizationOut:
    return OrganizationOut.model_validate(await service.get_org(db, principal.org_id))


@router.patch("", summary="Update workspace name and settings")
async def update_org(
    body: UpdateOrganizationRequest,
    db: DbSession,
    meta: Meta,
    principal: StaffPrincipal = require(Permission.ORG_MANAGE),
) -> OrganizationOut:
    org = await service.update_org(
        db,
        principal,
        name=body.name,
        timezone=body.timezone,
        business_hours=body.business_hours.model_dump() if body.business_hours else None,
        auto_assign=body.auto_assign,
        meta=meta,
    )
    return OrganizationOut.model_validate(org)


@router.get("/members", summary="List workspace members")
async def list_members(
    db: DbSession, principal: StaffPrincipal = require(Permission.MEMBERS_READ)
) -> list[MemberOut]:
    return await service.list_members(db, principal.org_id)


@router.patch("/members/me/availability", summary="Set your availability for ticket routing")
async def set_my_availability(
    body: UpdateAvailabilityRequest, db: DbSession, principal: CurrentPrincipal
) -> MemberOut:
    return await service.set_availability(db, principal, body.availability)


@router.patch("/members/{member_id}", summary="Change a member's role or disable access")
async def update_member(
    member_id: uuid.UUID,
    body: UpdateMemberRequest,
    db: DbSession,
    meta: Meta,
    principal: StaffPrincipal = require(Permission.MEMBERS_MANAGE),
) -> MemberOut:
    return await service.update_member(
        db,
        principal,
        member_id,
        role=body.role,
        status=body.status,
        max_open_tickets=body.max_open_tickets,
        meta=meta,
    )


@router.get("/invitations", summary="Pending invitations")
async def list_invitations(
    db: DbSession, principal: StaffPrincipal = require(Permission.MEMBERS_INVITE)
) -> list[InvitationOut]:
    rows = await service.list_invitations(db, principal.org_id)
    return [InvitationOut.model_validate(r) for r in rows]


@router.post("/invitations", status_code=status.HTTP_201_CREATED, summary="Invite a teammate")
async def create_invitation(
    body: CreateInvitationRequest,
    db: DbSession,
    settings: AppSettings,
    meta: Meta,
    principal: StaffPrincipal = require(Permission.MEMBERS_INVITE),
) -> InvitationOut:
    invitation = await service.create_invitation(
        db, settings, principal, email=body.email, role=body.role, meta=meta
    )
    return InvitationOut.model_validate(invitation)


@router.delete(
    "/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a pending invitation",
)
async def revoke_invitation(
    invitation_id: uuid.UUID,
    db: DbSession,
    meta: Meta,
    principal: StaffPrincipal = require(Permission.MEMBERS_INVITE),
) -> Response:
    await service.revoke_invitation(db, principal, invitation_id, meta=meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
