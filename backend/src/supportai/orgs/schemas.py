from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any
from zoneinfo import available_timezones

from pydantic import EmailStr, Field, StringConstraints, field_validator, model_validator

from supportai.core.permissions import StaffRole
from supportai.core.schemas import RequestModel, ResponseModel
from supportai.orgs.models import Availability, MembershipStatus

OrgName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]


class BusinessHoursSettings(RequestModel):
    days: list[Annotated[int, Field(ge=1, le=7)]] = Field(
        default_factory=lambda: [1, 2, 3, 4, 5], max_length=7, description="ISO weekdays, 1=Monday"
    )
    start: Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] = "09:00"
    end: Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] = "17:00"

    @model_validator(mode="after")
    def _valid(self) -> BusinessHoursSettings:
        if self.start >= self.end:
            raise ValueError("Business hours must end after they start")
        if not self.days:
            raise ValueError("Choose at least one working day")
        self.days = sorted(set(self.days))
        return self


class OrgSettings(ResponseModel):
    timezone: str = "UTC"
    business_hours: BusinessHoursSettings = Field(default_factory=BusinessHoursSettings)
    auto_assign: bool = True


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
    business_hours: BusinessHoursSettings | None = None
    auto_assign: bool | None = None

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
    max_open_tickets: int
    joined_at: datetime


class UpdateMemberRequest(RequestModel):
    role: StaffRole | None = None
    status: MembershipStatus | None = None
    max_open_tickets: Annotated[int, Field(ge=1, le=500)] | None = None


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
