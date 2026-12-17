from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from supportai.auth.deps import DbSession, StaffPrincipal, require
from supportai.core.permissions import Permission
from supportai.core.schemas import Page, encode_cursor
from supportai.customers import service
from supportai.customers.schemas import (
    CreateCustomerRequest,
    CustomerOut,
    UpdateCustomerRequest,
)

router = APIRouter(prefix="/customers", tags=["Customers"])


@router.get("", summary="List and search customers")
async def list_customers(
    db: DbSession,
    principal: StaffPrincipal = require(Permission.CUSTOMERS_READ),
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[CustomerOut]:
    rows, last = await service.list_customers(
        db, principal.org_id, q=q.strip() if q else None, limit=limit, cursor=cursor
    )
    return Page[CustomerOut](
        items=[CustomerOut.model_validate(r) for r in rows],
        next_cursor=encode_cursor(last.created_at, last.id) if last else None,
    )


@router.post("", status_code=status.HTTP_201_CREATED, summary="Add a customer")
async def create_customer(
    body: CreateCustomerRequest,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.CUSTOMERS_WRITE),
) -> CustomerOut:
    customer = await service.create_customer(
        db,
        principal.org_id,
        email=body.email,
        name=body.name,
        phone=body.phone,
        company=body.company,
    )
    await db.commit()
    return CustomerOut.model_validate(customer)


@router.get("/{customer_id}", summary="A customer's profile")
async def get_customer(
    customer_id: uuid.UUID,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.CUSTOMERS_READ),
) -> CustomerOut:
    return CustomerOut.model_validate(await service.get_customer(db, principal.org_id, customer_id))


@router.patch("/{customer_id}", summary="Update a customer's profile")
async def update_customer(
    customer_id: uuid.UUID,
    body: UpdateCustomerRequest,
    db: DbSession,
    principal: StaffPrincipal = require(Permission.CUSTOMERS_WRITE),
) -> CustomerOut:
    customer = await service.update_customer(
        db, principal.org_id, customer_id, body.model_dump(exclude_unset=True)
    )
    return CustomerOut.model_validate(customer)
