"""AI help on a ticket: triage results, summary, similar tickets and reply drafts."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from supportai.ai import service
from supportai.ai.schemas import DraftOut, DraftRequest, SimilarTicketOut, SummaryOut, TicketAiOut
from supportai.ai.service import triage
from supportai.auth.deps import AppSettings, DbSession, Limiter, StaffPrincipal, require
from supportai.core.permissions import Permission
from supportai.knowledge.embeddings import get_embedder, get_reranker
from supportai.tickets.effects import Fx
from supportai.tickets.service import get_ticket

router = APIRouter(prefix="/tickets/{ticket_id}/ai", tags=["AI"])
READ = require(Permission.TICKETS_READ)
WRITE = require(Permission.TICKETS_WRITE)


@router.get("", summary="AI results for a ticket (triage and summary)")
async def get_ticket_ai(
    ticket_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    principal: StaffPrincipal = READ,
) -> TicketAiOut:
    return await service.ticket_ai(db, principal.org_id, ticket_id, settings)


@router.post("/triage", summary="Run AI triage again")
async def retriage(
    ticket_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    fx: Fx,
    limiter: Limiter,
    principal: StaffPrincipal = WRITE,
) -> TicketAiOut:
    await limiter.hit("ai", str(principal.user_id), limit=20, window_seconds=60)
    ticket = await get_ticket(db, principal.org_id, ticket_id)
    fx.by = str(principal.membership_id)
    await triage(db, ticket, settings, fx, membership_id=principal.membership_id)
    return await service.ticket_ai(db, principal.org_id, ticket_id, settings)


@router.post("/summary", summary="Summarize the conversation")
async def summarize(
    ticket_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    principal: StaffPrincipal = READ,
) -> SummaryOut:
    await limiter.hit("ai", str(principal.user_id), limit=20, window_seconds=60)
    return await service.summarize(db, principal, ticket_id, settings)


@router.get("/similar", summary="Earlier tickets that read alike (no AI call)")
async def similar(
    ticket_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    principal: StaffPrincipal = READ,
) -> list[SimilarTicketOut]:
    return await service.similar_tickets(db, principal.org_id, ticket_id, settings)


@router.post("/draft", summary="Draft a reply with knowledge base citations")
async def draft(
    ticket_id: uuid.UUID,
    body: DraftRequest,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    principal: StaffPrincipal = WRITE,
) -> DraftOut:
    await limiter.hit("ai", str(principal.user_id), limit=20, window_seconds=60)
    return await service.draft_reply(
        db,
        principal,
        ticket_id,
        body,
        settings,
        embedder=get_embedder(settings),
        reranker=get_reranker(settings),
    )
