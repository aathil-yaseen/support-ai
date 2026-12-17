"""Write and read audit log entries."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.audit.models import AuditLog
from supportai.core.schemas import decode_cursor


@dataclass(frozen=True, slots=True)
class RequestMeta:
    ip: str | None = None
    user_agent: str | None = None


async def record(
    db: AsyncSession,
    action: str,
    *,
    org_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    target_type: str | None = None,
    target_id: uuid.UUID | None = None,
    meta: RequestMeta | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Add an audit entry to the current transaction (committed with the change it describes)."""
    db.add(
        AuditLog(
            org_id=org_id,
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            ip=meta.ip if meta else None,
            user_agent=(meta.user_agent or "")[:300] if meta else None,
            data=data or {},
        )
    )


async def list_entries(
    db: AsyncSession,
    org_id: uuid.UUID,
    *,
    action: str | None,
    actor_user_id: uuid.UUID | None,
    created_from: datetime | None,
    created_to: datetime | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AuditLog], datetime | None, uuid.UUID | None]:
    stmt = select(AuditLog).where(AuditLog.org_id == org_id)
    if action:
        stmt = stmt.where(
            or_(AuditLog.action == action, AuditLog.action.startswith(action.rstrip(".") + "."))
        )
    if actor_user_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
    if created_from:
        stmt = stmt.where(AuditLog.created_at >= created_from)
    if created_to:
        stmt = stmt.where(AuditLog.created_at < created_to)
    if cursor:
        cursor_at, cursor_id = decode_cursor(cursor)
        stmt = stmt.where(tuple_(AuditLog.created_at, AuditLog.id) < tuple_(cursor_at, cursor_id))
    stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1)
    rows = list((await db.scalars(stmt)).all())
    if len(rows) > limit:
        last = rows[limit - 1]
        return rows[:limit], last.created_at, last.id
    return rows, None, None
