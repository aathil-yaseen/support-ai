from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import EmailStr, Field

from supportai.core.schemas import Password, PersonName, RequestModel, ResponseModel


class PortalInfo(ResponseModel):
    name: str
    slug: str
    chat_enabled: bool = False  # the AI assistant is available (an API key is set)


class PortalCustomer(ResponseModel):
    id: uuid.UUID
    name: str | None
    email: str | None


class PortalSession(ResponseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105  (OAuth token type, not a secret)
    expires_at: datetime
    customer: PortalCustomer
    organization: PortalInfo


class PortalRegisterRequest(RequestModel):
    name: PersonName
    email: EmailStr
    password: Password


class PortalLoginRequest(RequestModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class PortalVerifyRequest(RequestModel):
    token: str = Field(min_length=10, max_length=200)


class PortalForgotRequest(RequestModel):
    email: EmailStr
