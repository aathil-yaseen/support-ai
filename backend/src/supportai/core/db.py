"""Database engine, ORM base, sessions and tenant context.

Tenant isolation works in two layers:

1. Services always filter by the caller's organization.
2. PostgreSQL row-level security policies compare each row's `org_id` with the transaction
   setting `app.org_id` (and `app.user_id` for a user's own memberships).

The settings are transaction-local (`set_config(..., true)`), so they can never leak to another
request through the connection pool. Because a session may run several transactions (services
commit explicitly), the context is stored in `session.info` and re-applied at the start of every
transaction by the `after_begin` listener below.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi import Request
from sqlalchemy import DateTime, MetaData, event, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, SessionTransaction, mapped_column

from supportai.core.ids import uuid7

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
    }


class UUIDPrimaryKey:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Database:
    def __init__(self, url: str, *, echo: bool = False) -> None:
        self.engine: AsyncEngine = create_async_engine(
            url, pool_pre_ping=True, pool_size=10, max_overflow=10, echo=echo
        )
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def dispose(self) -> None:
        await self.engine.dispose()


_SET_CONTEXT_SQL = text(
    "SELECT set_config('app.org_id', :org_id, true), set_config('app.user_id', :user_id, true)"
)


def _context_params(session_info: dict[str, Any]) -> dict[str, str]:
    org_id = session_info.get("org_id")
    user_id = session_info.get("user_id")
    return {"org_id": str(org_id) if org_id else "", "user_id": str(user_id) if user_id else ""}


@event.listens_for(Session, "after_begin")
def _apply_tenant_context(session: Session, _tx: SessionTransaction, connection: Any) -> None:
    if session.info.get("org_id") or session.info.get("user_id"):
        connection.execute(_SET_CONTEXT_SQL, _context_params(session.info))


async def set_context(
    session: AsyncSession,
    *,
    org_id: uuid.UUID | object | None = ...,
    user_id: uuid.UUID | object | None = ...,
) -> None:
    """Set the tenant/user context for this session (now and for later transactions)."""
    if org_id is not ...:
        session.info["org_id"] = org_id
    if user_id is not ...:
        session.info["user_id"] = user_id
    if session.in_transaction():
        await session.execute(_SET_CONTEXT_SQL, _context_params(session.info))


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    db: Database = request.app.state.db
    async with db.sessionmaker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
