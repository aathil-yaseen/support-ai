"""Customer chat in the portal (/portal/{org_slug}/conversations) and its staff review."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import distinct_on

from supportai.ai import chat
from supportai.ai.gateway import tokens_used_today
from supportai.ai.models import (
    AiRun,
    AiRunStatus,
    Conversation,
    ConversationMessage,
    ConversationStatus,
)
from supportai.ai.schemas import (
    AiUsageOut,
    ChatMessageOut,
    ChatSendRequest,
    ChatSourceOut,
    ConversationOut,
    ConversationSummaryOut,
    DraftSegmentOut,
    StaffChatMessageOut,
    StaffConversationOut,
    UsageDayOut,
    UsageRowOut,
)
from supportai.auth.deps import AppSettings, DbSession, Limiter, StaffPrincipal, require
from supportai.core.errors import AppError, not_found
from supportai.core.permissions import Permission
from supportai.customers.models import Customer
from supportai.knowledge.embeddings import get_embedder, get_reranker
from supportai.portal.deps import CurrentCustomer
from supportai.tickets.effects import Fx
from supportai.tickets.models import Ticket

portal_router = APIRouter(prefix="/portal/{org_slug}/conversations", tags=["Customer chat"])
staff_router = APIRouter(tags=["AI"])


def _pairs(rows: Any) -> dict[Any, Any]:
    return {key: value for key, value in rows}


def _message(row: ConversationMessage) -> ChatMessageOut:
    return ChatMessageOut(
        id=row.id,
        role=row.role.value,  # type: ignore[arg-type]
        text=row.display_text or "",
        segments=[DraftSegmentOut.model_validate(s) for s in row.segments or []],
        sources=[ChatSourceOut.model_validate(s) for s in row.sources or []],
        created_at=row.created_at,
    )


async def _ticket_number(db: DbSession, conversation: Conversation) -> int | None:
    if conversation.ticket_id is None:
        return None
    return await db.scalar(select(Ticket.number).where(Ticket.id == conversation.ticket_id))


async def _view(db: DbSession, conversation: Conversation) -> ConversationOut:
    rows = chat.visible(await chat.rows_of(db, conversation))
    return ConversationOut(
        id=conversation.id,
        status=conversation.status.value,  # type: ignore[arg-type]
        ticket_number=await _ticket_number(db, conversation),
        resolved_by_ai=conversation.resolved_by_ai,
        created_at=conversation.created_at,
        last_message_at=conversation.last_message_at,
        messages=[_message(r) for r in rows],
    )


# --- Customers ---------------------------------------------------------------------------


@portal_router.get("", summary="Your chats with the AI assistant, newest first")
async def my_conversations(principal: CurrentCustomer, db: DbSession) -> list[ConversationOut]:
    return [await _view(db, c) for c in await chat.mine(db, principal, limit=10)]


@portal_router.post("", status_code=status.HTTP_201_CREATED, summary="Start a chat")
async def start_conversation(
    principal: CurrentCustomer, db: DbSession, limiter: Limiter
) -> ConversationOut:
    await limiter.hit("chat_start", str(principal.customer.id), limit=20, window_seconds=3600)
    return await _view(db, await chat.start(db, principal))


@portal_router.get("/{conversation_id}", summary="One of your chats")
async def get_conversation(
    conversation_id: uuid.UUID, principal: CurrentCustomer, db: DbSession
) -> ConversationOut:
    return await _view(db, await chat.own(db, principal, conversation_id))


@portal_router.post("/{conversation_id}/messages", summary="Ask the AI assistant")
async def send_message(
    conversation_id: uuid.UUID,
    body: ChatSendRequest,
    request: Request,
    principal: CurrentCustomer,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    fx: Fx,
) -> ConversationOut:
    await limiter.hit("chat", str(principal.customer.id), limit=20, window_seconds=60)
    redis = request.app.state.redis
    lock = f"chat-lock:{conversation_id}"
    # One reply at a time per chat (the model calls commit between steps).
    if not await redis.set(lock, "1", nx=True, ex=180):
        raise AppError(409, "chat.busy", "Still answering", "Wait for the current reply.")
    try:
        conversation = await chat.send(
            db,
            principal,
            conversation_id,
            body.text,
            settings,
            fx,
            embedder=get_embedder(settings),
            reranker=get_reranker(settings),
        )
    finally:
        await redis.delete(lock)
    return await _view(db, conversation)


@portal_router.post("/{conversation_id}/handoff", summary="Talk to a person (no AI needed)")
async def hand_off(
    conversation_id: uuid.UUID, principal: CurrentCustomer, db: DbSession, fx: Fx
) -> ConversationOut:
    conversation = await chat.own(db, principal, conversation_id, lock=True)
    await chat.handoff(db, principal, conversation, fx)
    return await _view(db, conversation)


@portal_router.post("/{conversation_id}/resolved", summary="The assistant answered my question")
async def resolved(
    conversation_id: uuid.UUID, principal: CurrentCustomer, db: DbSession
) -> ConversationOut:
    return await _view(db, await chat.mark_resolved(db, principal, conversation_id))


# --- Staff -------------------------------------------------------------------------------

READ = require(Permission.TICKETS_READ)


async def _summaries(db: DbSession, rows: list[Conversation]) -> list[ConversationSummaryOut]:
    ids = [c.id for c in rows]
    counts = await chat.message_counts(db, ids)
    customers = (
        {
            c.id: c
            for c in await db.scalars(
                select(Customer).where(Customer.id.in_({r.customer_id for r in rows}))
            )
        }
        if rows
        else {}
    )
    numbers = (
        _pairs(
            (
                await db.execute(
                    select(Ticket.id, Ticket.number).where(
                        Ticket.id.in_({r.ticket_id for r in rows if r.ticket_id})
                    )
                )
            ).all()
        )
        if any(r.ticket_id for r in rows)
        else {}
    )
    firsts = (
        _pairs(
            (
                await db.execute(
                    select(ConversationMessage.conversation_id, ConversationMessage.display_text)
                    .where(
                        ConversationMessage.conversation_id.in_(ids),
                        ConversationMessage.display_text.is_not(None),
                    )
                    .ext(distinct_on(ConversationMessage.conversation_id))
                    .order_by(ConversationMessage.conversation_id, ConversationMessage.created_at)
                )
            ).all()
        )
        if ids
        else {}
    )
    out = []
    for c in rows:
        customer = customers.get(c.customer_id)
        out.append(
            ConversationSummaryOut(
                id=c.id,
                status=c.status.value,  # type: ignore[arg-type]
                customer_name=customer.name if customer else None,
                customer_email=customer.email if customer else None,
                first_message=(firsts.get(c.id) or "")[:200] or None,
                message_count=counts.get(c.id, 0),
                ticket_number=numbers.get(c.ticket_id) if c.ticket_id else None,
                resolved_by_ai=c.resolved_by_ai,
                created_at=c.created_at,
                last_message_at=c.last_message_at,
            )
        )
    return out


@staff_router.get("/conversations", summary="Customer chats with the AI assistant")
async def list_conversations(
    db: DbSession,
    principal: StaffPrincipal = READ,
    status_: Annotated[ConversationStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ConversationSummaryOut]:
    stmt = select(Conversation).where(Conversation.org_id == principal.org_id)
    if status_:
        stmt = stmt.where(Conversation.status == status_)
    rows = list(await db.scalars(stmt.order_by(Conversation.last_message_at.desc()).limit(limit)))
    return await _summaries(db, rows)


@staff_router.get("/conversations/{conversation_id}", summary="A chat transcript with sources")
async def get_staff_conversation(
    conversation_id: uuid.UUID, db: DbSession, principal: StaffPrincipal = READ
) -> StaffConversationOut:
    conversation = await db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.org_id == principal.org_id
        )
    )
    if conversation is None:
        raise not_found("Conversation")
    rows = await chat.rows_of(db, conversation)
    messages: list[StaffChatMessageOut] = []
    pending_tools: list[str] = []
    for r in rows:
        pending_tools += r.tools_used or []
        if r.display_text is None:
            continue
        base = _message(r)
        tools = pending_tools if r.role.value == "ASSISTANT" else []
        messages.append(StaffChatMessageOut(**base.model_dump(), tools_used=list(tools)))
        if r.role.value == "ASSISTANT":
            pending_tools = []
    [summary] = await _summaries(db, [conversation])
    return StaffConversationOut(**summary.model_dump(), messages=messages)


@staff_router.get("/ai/usage", summary="AI calls, tokens and estimated cost")
async def ai_usage(
    db: DbSession,
    settings: AppSettings,
    principal: StaffPrincipal = require(Permission.AUDIT_READ),
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> AiUsageOut:
    since = datetime.now(UTC) - timedelta(days=days)
    scope = (AiRun.org_id == principal.org_id, AiRun.created_at >= since)
    failed = func.sum(case((AiRun.status != AiRunStatus.SUCCESS, 1), else_=0))
    by_feature = [
        UsageRowOut(
            feature=f.value,
            runs=runs,
            failed=int(fails or 0),
            input_tokens=int(inp or 0),
            output_tokens=int(out or 0),
            cost_usd=float(cost or 0),
            avg_latency_ms=int(lat or 0),
        )
        for f, runs, fails, inp, out, cost, lat in (
            await db.execute(
                select(
                    AiRun.feature,
                    func.count(),
                    failed,
                    func.sum(
                        AiRun.input_tokens + AiRun.cache_read_tokens + AiRun.cache_write_tokens
                    ),
                    func.sum(AiRun.output_tokens),
                    func.sum(AiRun.cost_usd),
                    func.avg(AiRun.latency_ms),
                )
                .where(*scope)
                .group_by(AiRun.feature)
                .order_by(AiRun.feature)
            )
        ).all()
    ]
    day = func.date_trunc("day", AiRun.created_at).label("day")
    by_day = [
        UsageDayOut(day=d.date(), runs=runs, tokens=int(tokens or 0), cost_usd=float(cost or 0))
        for d, runs, tokens, cost in (
            await db.execute(
                select(
                    day,
                    func.count(),
                    func.sum(
                        AiRun.input_tokens
                        + AiRun.output_tokens
                        + AiRun.cache_read_tokens
                        + AiRun.cache_write_tokens
                    ),
                    func.sum(AiRun.cost_usd),
                )
                .where(*scope)
                .group_by(day)
                .order_by(day)
            )
        ).all()
    ]
    failures = {
        (code or status_.value): n
        for status_, code, n in (
            await db.execute(
                select(AiRun.status, AiRun.error_code, func.count())
                .where(*scope, AiRun.status != AiRunStatus.SUCCESS)
                .group_by(AiRun.status, AiRun.error_code)
            )
        ).all()
    }
    chats = (
        await db.execute(
            select(
                func.count(),
                func.sum(case((Conversation.resolved_by_ai.is_(True), 1), else_=0)),
                func.sum(case((Conversation.status == ConversationStatus.HANDED_OFF, 1), else_=0)),
            ).where(Conversation.org_id == principal.org_id, Conversation.created_at >= since)
        )
    ).one()
    return AiUsageOut(
        configured=settings.ai_configured,
        days=days,
        daily_token_budget=settings.ai_daily_token_budget,
        tokens_today=await tokens_used_today(db, principal.org_id),
        by_feature=by_feature,
        by_day=by_day,
        failures=failures,
        chats=int(chats[0] or 0),
        chats_resolved_by_ai=int(chats[1] or 0),
        chats_handed_off=int(chats[2] or 0),
    )
