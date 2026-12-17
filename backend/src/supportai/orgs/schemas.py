from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any
from zoneinfo import available_timezones

from pydantic import EmailStr, StringConstraints, field_validator

from supportai.core.permissions import StaffRole
from supportai.core.schemas import RequestModel, ResponseModel
from supportai.orgs.models import Availability, MembershipStatus

OrgName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]


class OrgSettings(ResponseModel):
    timezone: str = "UTC"


class OrganizationOut(ResponseModel):
    id: uuid.UUID
    name: str
    slug: str
    settings: OrgSettings
    created_at: datetime

    @field_validator("settings", mode="before")
    @classmethod
    def _settings(cls, value: Any) -> Any:
        return value or {}


class UpdateOrganizationRequest(RequestModel):
    name: OrgName | None = None
    timezone: str | None = None

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str | None) -> str | None:
        if value is not None and value not in available_timezones():
            raise ValueError("Unknown timezone")
        return value


class MemberOut(ResponseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    email: str
    role: StaffRole
    status: MembershipStatus
    availability: Availability
    joined_at: datetime


class UpdateMemberRequest(RequestModel):
    role: StaffRole | None = None
    status: MembershipStatus | None = None


class UpdateAvailabilityRequest(RequestModel):
    availability: Availability


class CreateInvitationRequest(RequestModel):
    email: EmailStr
    role: StaffRole = StaffRole.AGENT


class InvitationOut(ResponseModel):
    id: uuid.UUID
    email: str
    role: StaffRole
    expires_at: datetime
    created_at: datetime
