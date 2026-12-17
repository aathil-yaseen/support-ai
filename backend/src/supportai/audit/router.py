from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query

from supportai.audit import service
from supportai.auth.deps import DbSession, StaffPrincipal, require
from supportai.core.permissions import Permission
from supportai.core.schemas import Page, ResponseModel, encode_cursor

router = APIRouter(prefix="/audit", tags=["Audit"])


class AuditEntryOut(ResponseModel):
    id: uuid.UUID
    action: str
    actor_user_id: uuid.UUID | None
    target_type: str | None
    target_id: uuid.UUID | None
    ip: str | None
    data: dict[str, Any]
    created_at: datetime


@router.get("", summary="Audit log for the workspace")
async def list_audit(
    db: DbSession,
    principal: StaffPrincipal = require(Permission.AUDIT_READ),
    action: Annotated[str | None, Query(max_length=80)] = None,
    actor: uuid.UUID | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[AuditEntryOut]:
    rows, last_at, last_id = await service.list_entries(
        db,
        principal.org_id,
        action=action,
        actor_user_id=actor,
        created_from=created_from,
        created_to=created_to,
        limit=limit,
        cursor=cursor,
    )
    return Page[AuditEntryOut](
        items=[AuditEntryOut.model_validate(r) for r in rows],
        next_cursor=encode_cursor(last_at, last_id) if last_at and last_id else None,
    )
