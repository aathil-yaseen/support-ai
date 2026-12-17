from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import EmailStr, StringConstraints, model_validator

from supportai.core.schemas import RequestModel, ResponseModel

OptionalName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]


class CustomerOut(ResponseModel):
    id: uuid.UUID
    email: str | None
    name: str | None
    phone: str | None
    company: str | None
    created_at: datetime


class CustomerSummary(ResponseModel):
    id: uuid.UUID
    name: str | None
    email: str | None


class CreateCustomerRequest(RequestModel):
    email: EmailStr | None = None
    name: OptionalName | None = None
    phone: Phone | None = None
    company: OptionalName | None = None

    @model_validator(mode="after")
    def _needs_identity(self) -> CreateCustomerRequest:
        if not (self.email or self.name):
            raise ValueError("Give the customer an email address or a name")
        return self


class UpdateCustomerRequest(RequestModel):
    email: EmailStr | None = None
    name: OptionalName | None = None
    phone: Phone | None = None
    company: OptionalName | None = None
