"""Customer records (staff side)."""

from __future__ import annotations

import uuid

from sqlalchemy import or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.core.errors import conflict, not_found
from supportai.core.schemas import decode_cursor
from supportai.customers.models import Customer


def like_pattern(q: str) -> str:
    """Escape LIKE wildcards so user input matches literally."""
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def list_customers(
    db: AsyncSession, org_id: uuid.UUID, *, q: str | None, limit: int, cursor: str | None
) -> tuple[list[Customer], Customer | None]:
    stmt = select(Customer).where(Customer.org_id == org_id)
    if q:
        pattern = like_pattern(q)
        stmt = stmt.where(
            or_(
                Customer.name.ilike(pattern, escape="\\"),
                Customer.email.ilike(pattern, escape="\\"),
                Customer.company.ilike(pattern, escape="\\"),
            )
        )
    if cursor:
        at, row_id = decode_cursor(cursor)
        stmt = stmt.where(tuple_(Customer.created_at, Customer.id) < tuple_(at, row_id))
    rows = list(
        (
            await db.scalars(
                stmt.order_by(Customer.created_at.desc(), Customer.id.desc()).limit(limit + 1)
            )
        ).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, (rows[-1] if more else None)


async def get_customer(db: AsyncSession, org_id: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    customer = await db.scalar(
        select(Customer).where(Customer.id == customer_id, Customer.org_id == org_id)
    )
    if customer is None:
        raise not_found("Customer")
    return customer


async def find_by_email(db: AsyncSession, org_id: uuid.UUID, email: str) -> Customer | None:
    return await db.scalar(
        select(Customer).where(Customer.org_id == org_id, Customer.email == email)
    )


async def create_customer(
    db: AsyncSession,
    org_id: uuid.UUID,
    *,
    email: str | None,
    name: str | None,
    phone: str | None = None,
    company: str | None = None,
) -> Customer:
    """Add a customer to the session (flushed, not committed)."""
    if email and await find_by_email(db, org_id, email):
        raise conflict("customer.email_taken", "A customer with this email already exists.")
    customer = Customer(
        org_id=org_id, email=email, name=name or None, phone=phone or None, company=company or None
    )
    try:
        # Added inside the savepoint, so a duplicate is removed from the session again.
        async with db.begin_nested():
            db.add(customer)
            await db.flush()
    except IntegrityError as exc:
        raise conflict(
            "customer.email_taken", "A customer with this email already exists."
        ) from exc
    return customer


async def update_customer(
    db: AsyncSession, org_id: uuid.UUID, customer_id: uuid.UUID, changes: dict[str, str | None]
) -> Customer:
    customer = await get_customer(db, org_id, customer_id)
    new_email = changes.get("email")
    if "email" in changes and new_email and new_email != customer.email:
        existing = await find_by_email(db, org_id, new_email)
        if existing and existing.id != customer.id:
            raise conflict("customer.email_taken", "A customer with this email already exists.")
    for field in ("email", "name", "phone", "company"):
        if field in changes:
            setattr(customer, field, changes[field] or None)
    if not (customer.email or customer.name):
        raise conflict("customer.identity_required", "A customer needs an email or a name.")
    await db.commit()
    return customer
