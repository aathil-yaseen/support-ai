"""AI features for tickets: triage, summaries, similar tickets and reply drafts.

AI proposes; people decide. Triage may raise or lower the priority of a request that came
from a customer (portal or email), and only until someone changes the priority by hand.
Everything else is shown to the agent as a suggestion.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import structlog
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.ai import gateway, prompts
from supportai.ai.models import AiFeature, TicketInsight
from supportai.ai.schemas import (
    DraftOut,
    DraftRequest,
    DraftSegmentOut,
    DraftSourceOut,
    SimilarTicketOut,
    SummaryOut,
    TicketAiOut,
    TriageOut,
    TriageOutput,
)
from supportai.auth.deps import StaffPrincipal
from supportai.core.config import Settings
from supportai.core.db import set_context, utcnow
from supportai.core.errors import AppError
from supportai.customers.models import Customer
from supportai.knowledge.embeddings import Embedder, Reranker
from supportai.knowledge.models import KnowledgeVisibility
from supportai.knowledge.search import Hit, SearchOptions, search
from supportai.orgs.models import Organization
from supportai.tickets import sla
from supportai.tickets.effects import Effects
from supportai.tickets.models import (
    ActorType,
    Tag,
    Ticket,
    TicketChannel,
    TicketEvent,
    TicketMessage,
    TicketPriority,
    Visibility,
)
from supportai.tickets.service import get_ticket
from supportai.worker.context import WorkerResources

log = structlog.get_logger(__name__)

# Signals that make a request at least HIGH, whatever the model chose (a fixed rule).
RAISE_TO_HIGH = {"security", "outage", "data_loss"}
MAX_THREAD_MESSAGES = 60
MAX_MESSAGE_CHARS = 6000


# --- Helpers -----------------------------------------------------------------------------


async def _insight(db: AsyncSession, ticket: Ticket) -> TicketInsight:
    insight = await db.get(TicketInsight, ticket.id)
    if insight is None:
        insight = TicketInsight(ticket_id=ticket.id, org_id=ticket.org_id)
        db.add(insight)
    return insight


async def _messages(db: AsyncSession, ticket: Ticket) -> list[TicketMessage]:
    rows = await db.scalars(
        select(TicketMessage)
        .where(TicketMessage.ticket_id == ticket.id, TicketMessage.org_id == ticket.org_id)
        .order_by(TicketMessage.created_at)
    )
    return list(rows)


def _label(message: TicketMessage) -> str:
    if message.author_type == ActorType.CUSTOMER:
        return "Customer"
    if message.visibility == Visibility.INTERNAL:
        return "Internal note (staff only)"
    return "Agent reply"


def _thread(messages: list[TicketMessage]) -> str:
    shown = messages[-MAX_THREAD_MESSAGES:]
    parts = []
    if len(messages) > len(shown):
        parts.append(f"({len(messages) - len(shown)} earlier messages are not included.)")
    for m in shown:
        body = m.body
        if len(body) > MAX_MESSAGE_CHARS:
            body = body[:MAX_MESSAGE_CHARS] + " [message shortened]"
        parts.append(f"[{_label(m)}, {m.created_at:%Y-%m-%d %H:%M} UTC]\n{body}")
    return "\n\n".join(parts)


def _text_of(message: Any) -> str:
    return "".join(b.text for b in message.content if b.type == "text").strip()


def _rank(priority: TicketPriority) -> int:
    return list(TicketPriority).index(priority)  # LOW < MEDIUM < HIGH < CRITICAL


async def _ticket_text(db: AsyncSession, ticket: Ticket) -> str:
    first = await db.scalar(
        select(TicketMessage.body)
        .where(TicketMessage.ticket_id == ticket.id, TicketMessage.org_id == ticket.org_id)
        .order_by(TicketMessage.created_at)
        .limit(1)
    )
    return f"{ticket.subject}\n\n{first or ''}".strip()


# --- Triage ------------------------------------------------------------------------------


async def triage(
    db: AsyncSession,
    ticket: Ticket,
    settings: Settings,
    fx: Effects,
    *,
    membership_id: uuid.UUID | None = None,
) -> TriageOut:
    """Classify the ticket, store the result, and apply the priority when allowed."""
    tag_names = list(
        await db.scalars(
            select(Tag.name).where(Tag.org_id == ticket.org_id).order_by(Tag.name).limit(100)
        )
    )
    request = await _ticket_text(db, ticket)
    user = (
        f"Existing tags in this workspace: {', '.join(tag_names) or '(none yet)'}\n\n"
        f"<request>\n{request[:MAX_MESSAGE_CHARS]}\n</request>"
    )
    result = await gateway.run(
        db,
        ticket.org_id,
        gateway.Call(
            feature=AiFeature.TRIAGE,
            prompt_version=prompts.TRIAGE_VERSION,
            model=settings.ai_model_triage,
            effort="low",
            max_tokens=4000,
            system=prompts.TRIAGE_SYSTEM,
            messages=[{"role": "user", "content": user}],
            ticket_id=ticket.id,
            membership_id=membership_id,
        ),
        settings,
        output_type=TriageOutput,
    )
    out: TriageOutput = result.parsed

    ticket = await get_ticket(db, ticket.org_id, ticket.id, lock=True)
    target = TicketPriority(out.priority)
    if set(out.urgency_signals) & RAISE_TO_HIGH and _rank(target) < _rank(TicketPriority.HIGH):
        target = TicketPriority.HIGH

    applied: dict[str, str] = {}
    if target != ticket.priority and await _may_set_priority(db, ticket):
        db.add(
            TicketEvent(
                org_id=ticket.org_id,
                ticket_id=ticket.id,
                actor_type=ActorType.AI,
                actor_id=None,
                type="priority_changed",
                data={"from": ticket.priority.value, "to": target.value, "reason": "ai_triage"},
            )
        )
        ticket.priority = target
        await sla.apply_targets(db, ticket)
        ticket.updated_at = utcnow()
        applied["priority"] = target.value

    triage_out = TriageOut(
        priority=target,
        sentiment=out.sentiment,
        intent=re.sub(r"[^a-z0-9_]", "_", out.intent.lower())[:60],
        language=out.language.lower()[:10],
        summary=out.summary.strip()[:400],
        urgency_signals=list(dict.fromkeys(out.urgency_signals)),
        suggested_tags=[t.strip().lower()[:40] for t in out.suggested_tags if t.strip()][:3],
        confidence=out.confidence,
        applied=applied,
    )
    insight = await _insight(db, ticket)
    insight.triage = triage_out.model_dump(mode="json")
    insight.triage_run_id = result.run.id
    insight.triaged_at = utcnow()
    await db.commit()
    fx.staff(ticket, "ticket.updated", ai="triage")
    return triage_out


async def _may_set_priority(db: AsyncSession, ticket: Ticket) -> bool:
    """Only for requests customers sent (they cannot choose a priority), and only until a
    person has changed it."""
    if ticket.channel == TicketChannel.AGENT:
        return False
    org = await db.get(Organization, ticket.org_id)
    if org is None or not org.settings.get("ai_set_priority", True):
        return False
    changed_by_person = await db.scalar(
        select(
            exists().where(
                TicketEvent.ticket_id == ticket.id,
                TicketEvent.type == "priority_changed",
                TicketEvent.actor_type == ActorType.AGENT,
            )
        )
    )
    return not changed_by_person


async def analyze_ticket(
    org_id: uuid.UUID,
    ticket_id: uuid.UUID,
    *,
    res: WorkerResources,
    settings: Settings,
    embedder: Embedder,
) -> None:
    """Background work for a new ticket: embed it (for similar tickets), then triage it."""
    async with res.db.sessionmaker() as db:
        await set_context(db, org_id=org_id)
        ticket = await db.get(Ticket, ticket_id)
        if ticket is None:
            return
        insight = await _insight(db, ticket)
        text = await _ticket_text(db, ticket)
        insight.embedding = (await embedder.embed_documents([text[:MAX_MESSAGE_CHARS]]))[0]
        insight.embedding_model = embedder.model_name
        await db.commit()

        if not settings.ai_configured:
            return
        fx = Effects()
        try:
            await triage(db, ticket, settings, fx)
        except AppError as exc:  # not configured, budget, refusal, API error
            log.info("ai.triage_skipped", ticket=str(ticket_id), code=exc.code)
            await db.rollback()
        await fx.flush(res.realtime)


# --- Summary -----------------------------------------------------------------------------


async def summarize(
    db: AsyncSession, principal: StaffPrincipal, ticket_id: uuid.UUID, settings: Settings
) -> SummaryOut:
    ticket = await get_ticket(db, principal.org_id, ticket_id)
    messages = await _messages(db, ticket)
    user = (
        f"<ticket>\nSubject: {ticket.subject}\n</ticket>\n\n"
        f"<conversation>\n{_thread(messages)}\n</conversation>"
    )
    result = await gateway.run(
        db,
        ticket.org_id,
        gateway.Call(
            feature=AiFeature.SUMMARY,
            prompt_version=prompts.SUMMARY_VERSION,
            model=settings.ai_model_summary,
            effort="low",
            max_tokens=4000,
            system=prompts.SUMMARY_SYSTEM,
            messages=[{"role": "user", "content": user}],
            ticket_id=ticket.id,
            membership_id=principal.membership_id,
        ),
        settings,
    )
    text, now = _text_of(result.message), utcnow()
    insight = await _insight(db, ticket)
    insight.summary = text
    insight.summary_run_id = result.run.id
    insight.summary_message_count = len(messages)
    insight.summarized_at = now
    await db.commit()
    return SummaryOut(text=text, created_at=now, outdated=False)


# --- Reading AI results ------------------------------------------------------------------


async def ticket_ai(
    db: AsyncSession, org_id: uuid.UUID, ticket_id: uuid.UUID, settings: Settings
) -> TicketAiOut:
    ticket = await get_ticket(db, org_id, ticket_id)
    insight = await db.get(TicketInsight, ticket.id)
    summary = None
    if insight and insight.summary and insight.summarized_at:
        count = await db.scalar(
            select(func.count()).where(
                TicketMessage.ticket_id == ticket.id, TicketMessage.org_id == org_id
            )
        )
        summary = SummaryOut(
            text=insight.summary,
            created_at=insight.summarized_at,
            outdated=(count or 0) > insight.summary_message_count,
        )
    return TicketAiOut(
        configured=settings.ai_configured,
        triage=TriageOut.model_validate(insight.triage) if insight and insight.triage else None,
        triaged_at=insight.triaged_at if insight else None,
        summary=summary,
    )


async def similar_tickets(
    db: AsyncSession, org_id: uuid.UUID, ticket_id: uuid.UUID, settings: Settings, limit: int = 5
) -> list[SimilarTicketOut]:
    """Earlier tickets that read alike (possible duplicates, or solved before). No AI call."""
    ticket = await get_ticket(db, org_id, ticket_id)
    insight = await db.get(TicketInsight, ticket.id)
    if insight is None or insight.embedding is None:
        return []
    distance = TicketInsight.embedding.cosine_distance(insight.embedding)
    rows = await db.execute(
        select(Ticket, (1 - distance).label("similarity"))
        .join(TicketInsight, TicketInsight.ticket_id == Ticket.id)
        .where(
            Ticket.org_id == org_id,
            Ticket.id != ticket.id,
            TicketInsight.embedding.is_not(None),
            TicketInsight.embedding_model == insight.embedding_model,
        )
        .order_by(distance)
        .limit(limit * 4)
    )
    out = []
    for other, similarity in rows:
        if similarity < settings.similar_ticket_min_similarity:
            break
        out.append(
            SimilarTicketOut(
                id=other.id,
                number=other.number,
                subject=other.subject,
                status=other.status,
                similarity=round(float(similarity), 3),
                same_customer=other.customer_id == ticket.customer_id,
                created_at=other.created_at,
            )
        )
        if len(out) == limit:
            break
    return out


# --- Reply drafts ------------------------------------------------------------------------


def _search_result_block(hit: Hit) -> dict[str, Any]:
    title = hit.source_title
    if hit.visibility == KnowledgeVisibility.INTERNAL:
        title += " (internal: for the agent, do not quote)"
    return {
        "type": "search_result",
        "source": f"kb://{hit.chunk_id}",
        "title": title,
        "content": [{"type": "text", "text": hit.passage()}],
        "citations": {"enabled": True},
    }


async def draft_reply(
    db: AsyncSession,
    principal: StaffPrincipal,
    ticket_id: uuid.UUID,
    body: DraftRequest,
    settings: Settings,
    *,
    embedder: Embedder,
    reranker: Reranker | None,
) -> DraftOut:
    """Draft a reply to the customer's latest message, citing knowledge base passages."""
    await gateway.check_available(db, principal.org_id, settings)
    ticket = await get_ticket(db, principal.org_id, ticket_id)
    messages = await _messages(db, ticket)
    customer = await db.get(Customer, ticket.customer_id)
    latest = next((m for m in reversed(messages) if m.author_type == ActorType.CUSTOMER), None)
    question = f"{ticket.subject}. {latest.body if latest else ''}"[:500]
    found = await search(
        db,
        ticket.org_id,
        question,
        embedder=embedder,
        reranker=reranker,
        options=SearchOptions(
            limit=5,
            include_internal=True,
            min_similarity=settings.search_min_similarity,
            min_rerank_score=settings.search_min_rerank_score,
        ),
    )
    hits = found.hits
    name = customer.name if customer and customer.name else "the customer"
    task = [
        f"<ticket>\nSubject: {ticket.subject}\nCustomer name: {name}\n"
        f"Status: {ticket.status.value}\nPriority: {ticket.priority.value}\n</ticket>",
        f"<conversation>\n{_thread(messages)}\n</conversation>",
    ]
    if not hits:
        task.append("No knowledge base passages matched this request.")
    if body.instruction:
        task.append(f"<agent_instruction>\n{body.instruction}\n</agent_instruction>")
    task.append("Draft the reply to the customer's latest message.")
    content: list[dict[str, Any]] = [_search_result_block(h) for h in hits]
    content.append({"type": "text", "text": "\n\n".join(task)})

    result = await gateway.run(
        db,
        ticket.org_id,
        gateway.Call(
            feature=AiFeature.DRAFT,
            prompt_version=prompts.DRAFT_VERSION,
            model=settings.ai_model_draft,
            effort="medium",
            max_tokens=8000,
            system=prompts.DRAFT_SYSTEM,
            messages=[{"role": "user", "content": content}],
            ticket_id=ticket.id,
            membership_id=principal.membership_id,
            retrieval=[
                {
                    "chunk_id": str(h.chunk_id),
                    "source_id": str(h.source_id),
                    "similarity": round(h.similarity, 4),
                }
                for h in hits
            ],
        ),
        settings,
    )

    by_source = {f"kb://{h.chunk_id}": i for i, h in enumerate(hits)}
    segments: list[DraftSegmentOut] = []
    for block in result.message.content:
        if block.type != "text":
            continue
        refs: list[int] = []
        for citation in getattr(block, "citations", None) or []:
            if getattr(citation, "type", None) != "search_result_location":
                continue
            index = by_source.get(citation.source, citation.search_result_index)
            if index is not None and 0 <= index < len(hits) and index + 1 not in refs:
                refs.append(index + 1)
        segments.append(DraftSegmentOut(text=block.text, sources=refs))
    text = "".join(s.text for s in segments).strip()

    warnings: list[Any] = []
    if not hits:
        warnings.append("no_sources")
    if "[Agent:" in text:
        warnings.append("needs_input")
    return DraftOut(
        text=text,
        segments=segments,
        sources=[
            DraftSourceOut(
                index=i + 1,
                source_id=h.source_id,
                title=h.source_title,
                heading_path=h.heading_path,
                type=h.source_type,
                url=h.source_url,
                visibility=h.visibility,
                similarity=round(h.similarity, 3),
            )
            for i, h in enumerate(hits)
        ],
        warnings=warnings,
        run_id=result.run.id,
        model=result.message.model,
    )
