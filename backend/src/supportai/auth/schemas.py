from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import EmailStr, Field, StringConstraints

from supportai.core.permissions import StaffRole
from supportai.core.schemas import Password, PersonName, RequestModel, ResponseModel

OrgName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
LoginPassword = Annotated[str, Field(min_length=1, max_length=128)]
Token = Annotated[str, Field(min_length=20, max_length=200)]


class RegisterRequest(RequestModel):
    name: PersonName
    email: EmailStr
    password: Password
    organization_name: OrgName


class LoginRequest(RequestModel):
    email: EmailStr
    password: LoginPassword
    org_id: uuid.UUID | None = None


class SwitchOrgRequest(RequestModel):
    org_id: uuid.UUID


class ForgotPasswordRequest(RequestModel):
    email: EmailStr


class ResetPasswordRequest(RequestModel):
    token: Token
    password: Password


class ChangePasswordRequest(RequestModel):
    current_password: LoginPassword
    new_password: Password


class UpdateMeRequest(RequestModel):
    name: PersonName


class AcceptInvitationRequest(RequestModel):
    token: Token
    password: LoginPassword
    name: PersonName | None = None


class UserOut(ResponseModel):
    id: uuid.UUID
    email: str
    name: str
    avatar_url: str | None


class OrgSummary(ResponseModel):
    id: uuid.UUID
    name: str
    slug: str


class MembershipSummary(ResponseModel):
    membership_id: uuid.UUID
    role: StaffRole
    organization: OrgSummary


class MeResponse(ResponseModel):
    user: UserOut
    organization: OrgSummary
    membership_id: uuid.UUID
    role: StaffRole
    permissions: list[str]
    memberships: list[MembershipSummary]


class SessionResponse(MeResponse):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_at: datetime


class InvitationInfo(ResponseModel):
    organization_name: str
    email: str
    role: StaffRole
    account_exists: bool
    expires_at: datetime
