"""Support analytics for staff: /analytics."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import Response

from supportai.analytics import service
from supportai.analytics.schemas import Overview
from supportai.audit.service import record
from supportai.auth.deps import DbSession, Meta, StaffPrincipal, require
from supportai.core.permissions import Permission

router = APIRouter(prefix="/analytics", tags=["Analytics"])
Days = Annotated[int, Query(ge=1, le=365)]


@router.get("/overview", summary="Volume, response times, SLA, ratings and agents")
async def overview(
    db: DbSession,
    principal: StaffPrincipal = require(Permission.TICKETS_READ),
    days: Days = 30,
) -> Overview:
    return await service.overview(db, principal.org_id, days)


@router.get(
    "/tickets.csv",
    summary="Tickets created in the period, as CSV (owners and admins; audited)",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
async def export_tickets(
    db: DbSession,
    meta: Meta,
    principal: StaffPrincipal = require(Permission.AUDIT_READ),
    days: Days = 30,
) -> Response:
    body, count = await service.tickets_csv(db, principal.org_id, days)
    await record(
        db,
        "analytics.tickets_exported",
        org_id=principal.org_id,
        actor_user_id=principal.user_id,
        meta=meta,
        data={"days": days, "rows": count},
    )
    await db.commit()
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return Response(
        content="\ufeff" + body,  # BOM: Excel reads the file as UTF-8
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="tickets-{stamp}-{days}d.csv"'},
    )
