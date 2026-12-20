"""The customer chat assistant in the portal: a bounded tool loop on the Responses API.

The model decides when to search the help center, look up the customer's requests or hand the
chat to a person, but only through the tools below. Every tool acts as the signed-in
customer: the customer and workspace come from the session, never from the model's input,
so a prompt injection cannot reach other customers' data or internal articles.

Each stored message row holds Responses API input items: the customer's message, the
model's output items exactly as returned (reasoning, function calls, the answer) and the tool
results. Replaying them in order rebuilds the conversation; nothing is kept at OpenAI.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.ai import gateway, prompts
from supportai.ai.models import (
    AiFeature,
    Conversation,
    ConversationMessage,
    ConversationRole,
    ConversationStatus,
)
from supportai.ai.schemas import ChatOutput
from supportai.core.config import Settings
from supportai.core.db import utcnow
from supportai.core.errors import AppError, not_found
from supportai.knowledge.embeddings import Embedder, Reranker
from supportai.knowledge.search import SearchOptions, search
from supportai.portal.deps import CustomerPrincipal
from supportai.tickets import service as tickets
from supportai.tickets.effects import Effects
from supportai.tickets.models import (
    ActorType,
    Ticket,
    TicketChannel,
    TicketMessage,
    Visibility,
)

log = structlog.get_logger(__name__)

MAX_STEPS = 4  # model calls per customer message (each tool round is one call)
MAX_USER_MESSAGES = 30  # then the customer starts a new chat (keeps requests bounded)
MAX_OUTPUT_TOKENS = 4000
STEP_LIMIT_REPLY = (
    "Sorry, I could not finish looking this up. You can ask me again in other words, or "
    "talk to a person from our team."
)
HANDOFF_REPLY = (
    "I've passed this to our support team as request #{number}. A person will reply here in "
    "the portal and by email."
)


# --- Conversations -----------------------------------------------------------------------


async def start(db: AsyncSession, principal: CustomerPrincipal) -> Conversation:
    conversation = Conversation(org_id=principal.org_id, customer_id=principal.customer.id)
    db.add(conversation)
    await db.commit()
    return conversation


async def own(
    db: AsyncSession, principal: CustomerPrincipal, conversation_id: uuid.UUID, *, lock=False
) -> Conversation:
    stmt = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.org_id == principal.org_id,
        Conversation.customer_id == principal.customer.id,
    )
    if lock:
        stmt = stmt.with_for_update()
    conversation = await db.scalar(stmt)
    if conversation is None:
        raise not_found("Conversation")
    return conversation


async def mine(
    db: AsyncSession, principal: CustomerPrincipal, limit: int = 20
) -> list[Conversation]:
    rows = await db.scalars(
        select(Conversation)
        .where(
            Conversation.org_id == principal.org_id,
            Conversation.customer_id == principal.customer.id,
        )
        .order_by(Conversation.last_message_at.desc())
        .limit(limit)
    )
    return list(rows)


async def rows_of(db: AsyncSession, conversation: Conversation) -> list[ConversationMessage]:
    rows = await db.scalars(
        select(ConversationMessage)
        .where(
            ConversationMessage.conversation_id == conversation.id,
            ConversationMessage.org_id == conversation.org_id,
        )
        .order_by(ConversationMessage.created_at, ConversationMessage.id)
    )
    return list(rows)


def visible(rows: list[ConversationMessage]) -> list[ConversationMessage]:
    return [r for r in rows if r.display_text is not None]


def _require_active(conversation: Conversation) -> None:
    if conversation.status != ConversationStatus.ACTIVE:
        raise AppError(
            409,
            "chat.ended",
            "This chat has ended",
            "Start a new chat to ask something else.",
        )


# --- Tools -------------------------------------------------------------------------------


class ToolContext:
    def __init__(
        self,
        db: AsyncSession,
        principal: CustomerPrincipal,
        conversation: Conversation,
        settings: Settings,
        embedder: Embedder,
        reranker: Reranker | None,
        fx: Effects,
    ) -> None:
        self.db = db
        self.principal = principal
        self.conversation = conversation
        self.settings = settings
        self.embedder = embedder
        self.reranker = reranker
        self.fx = fx
        self.sources: list[dict[str, Any]] = []
        self.retrieval: list[dict[str, Any]] = []
        self.handed_off: Ticket | None = None


def _said(role: str, text: str) -> list[dict[str, Any]]:
    """A plain message as a Responses API input item."""
    return [{"role": role, "content": text}]


def _quote(value: str) -> str:
    return value.replace('"', "'")


async def _search_knowledge(ctx: ToolContext, args: dict[str, Any]) -> str:
    query = str(args.get("query", "")).strip()[:500]
    if not query:
        return "The query was empty."
    found = await search(
        ctx.db,
        ctx.principal.org_id,
        query,
        embedder=ctx.embedder,
        reranker=ctx.reranker,
        options=SearchOptions(
            limit=5,
            include_internal=False,  # customers never see internal articles
            min_similarity=ctx.settings.search_min_similarity,
            min_rerank_score=ctx.settings.search_min_rerank_score,
        ),
    )
    if not found.hits:
        return "No help center article matches this query."
    passages = []
    for hit in found.hits:
        source = f"kb://{hit.chunk_id}"
        passages.append(
            f'<passage id="{source}" title="{_quote(hit.source_title)}">\n'
            f"{hit.passage()}\n</passage>"
        )
        ctx.sources.append(
            {
                "source": source,
                "source_id": str(hit.source_id),
                "title": hit.source_title,
                "heading_path": hit.heading_path,
                "url": hit.source_url,
                "type": hit.source_type.value,
            }
        )
        ctx.retrieval.append(
            {
                "chunk_id": str(hit.chunk_id),
                "source_id": str(hit.source_id),
                "similarity": round(hit.similarity, 4),
            }
        )
    return "\n".join(passages)


async def _list_my_tickets(ctx: ToolContext, args: dict[str, Any]) -> str:
    rows = list(
        await ctx.db.scalars(
            select(Ticket)
            .where(
                Ticket.org_id == ctx.principal.org_id,
                Ticket.customer_id == ctx.principal.customer.id,
            )
            .order_by(Ticket.updated_at.desc())
            .limit(10)
        )
    )
    if not rows:
        return "The customer has no support requests yet."
    lines = [
        f"#{t.number}: {t.subject} (status {t.status.value}, last update {t.updated_at:%Y-%m-%d})"
        for t in rows
    ]
    return "\n".join(lines)


async def _get_ticket_status(ctx: ToolContext, args: dict[str, Any]) -> str:
    try:
        number = int(args.get("ticket_number", 0))
    except (TypeError, ValueError):
        number = 0
    ticket = await ctx.db.scalar(
        select(Ticket).where(
            Ticket.org_id == ctx.principal.org_id,
            Ticket.customer_id == ctx.principal.customer.id,  # only the customer's own
            Ticket.number == number,
        )
    )
    if ticket is None:
        return f"The customer has no request #{number}."
    reply = await ctx.db.scalar(
        select(TicketMessage)
        .where(
            TicketMessage.ticket_id == ticket.id,
            TicketMessage.org_id == ticket.org_id,
            TicketMessage.visibility == Visibility.PUBLIC,  # never internal notes
            TicketMessage.author_type == ActorType.AGENT,
        )
        .order_by(TicketMessage.created_at.desc())
        .limit(1)
    )
    text = (
        f"Request #{ticket.number}: {ticket.subject}\nStatus: {ticket.status.value}\n"
        f"Opened {ticket.created_at:%Y-%m-%d}, last update {ticket.updated_at:%Y-%m-%d}."
    )
    if reply is not None:
        text += f"\nLatest reply from the team ({reply.created_at:%Y-%m-%d}):\n{reply.body[:1500]}"
    else:
        text += "\nThe team has not replied yet."
    return text


async def _escalate(ctx: ToolContext, args: dict[str, Any]) -> str:
    ticket = await handoff(
        ctx.db,
        ctx.principal,
        ctx.conversation,
        ctx.fx,
        subject=str(args.get("subject", "")),
        summary=str(args.get("summary", "")),
    )
    ctx.handed_off = ticket
    return f"Request #{ticket.number} was opened for the support team. The chat has ended."


TOOLS = {
    "search_knowledge": _search_knowledge,
    "list_my_tickets": _list_my_tickets,
    "get_ticket_status": _get_ticket_status,
    "escalate_to_human": _escalate,
}


# --- Handoff -----------------------------------------------------------------------------


async def handoff(
    db: AsyncSession,
    principal: CustomerPrincipal,
    conversation: Conversation,
    fx: Effects,
    *,
    subject: str = "",
    summary: str = "",
) -> Ticket:
    """Open a request with the chat transcript attached, for a person to take over."""
    _require_active(conversation)
    shown = visible(await rows_of(db, conversation))
    first_question = next(
        (r.display_text for r in shown if r.role == ConversationRole.USER and r.display_text),
        "",
    )
    subject = subject.strip() or first_question.strip() or "Chat with the AI assistant"
    subject = " ".join(subject.split())[:120]
    transcript = "\n\n".join(
        f"{'Customer' if r.role == ConversationRole.USER else 'AI assistant'}: {r.display_text}"
        for r in shown
    )
    body = "Handed over from the AI chat in the portal."
    if summary.strip():
        body += f"\n\nSummary by the assistant: {summary.strip()[:2000]}"
    body += f"\n\nChat transcript:\n\n{transcript or '(no messages)'}"
    ticket = await tickets.open_ticket(
        db,
        org_id=principal.org_id,
        customer=principal.customer,
        subject=subject,
        body=body[:19000],
        channel=TicketChannel.PORTAL,
        actor=tickets.Actor.customer(principal.customer.id),
        fx=fx,
    )
    conversation.status = ConversationStatus.HANDED_OFF
    conversation.ticket_id = ticket.id
    conversation.last_message_at = utcnow()
    await db.commit()
    return ticket


# --- One customer message ----------------------------------------------------------------


def _replay(rows: list[ConversationMessage]) -> list[dict[str, Any]]:
    return [item for r in rows for item in r.content]


def _answer(out: ChatOutput, known: dict[str, dict[str, Any]]) -> tuple[str, list, list]:
    """Text, cited segments and the sources they cite (numbered in order of first use).

    Only ids of passages a search really returned in this chat count as sources.
    """
    order: list[str] = []
    segments = []
    for segment in out.segments:
        refs: list[int] = []
        for source in segment.sources:
            if source not in known:
                continue
            if source not in order:
                order.append(source)
            n = order.index(source) + 1
            if n not in refs:
                refs.append(n)
        segments.append({"text": segment.text, "sources": refs})
    text = "".join(s["text"] for s in segments).strip()
    sources = [{"index": i + 1, **known[s]} for i, s in enumerate(order)]
    return text, segments, sources


async def send(
    db: AsyncSession,
    principal: CustomerPrincipal,
    conversation_id: uuid.UUID,
    text: str,
    settings: Settings,
    fx: Effects,
    *,
    embedder: Embedder,
    reranker: Reranker | None,
) -> Conversation:
    """Add the customer's message and run the assistant until it answers (or hands off)."""
    conversation = await own(db, principal, conversation_id, lock=True)
    _require_active(conversation)
    await gateway.check_available(db, principal.org_id, settings)
    history = await rows_of(db, conversation)
    asked = sum(
        1 for r in history if r.display_text is not None and r.role == ConversationRole.USER
    )
    if asked >= MAX_USER_MESSAGES:
        raise AppError(409, "chat.too_long", "This chat is long", "Start a new chat to keep going.")

    ctx = ToolContext(db, principal, conversation, settings, embedder, reranker, fx)
    known = {s["source"]: s for r in history for s in (r.sources or []) if "source" in s}
    added: list[ConversationMessage] = []

    def add(
        role: ConversationRole, content: list[dict[str, Any]], **extra: Any
    ) -> ConversationMessage:
        row = ConversationMessage(
            org_id=conversation.org_id,
            conversation_id=conversation.id,
            role=role,
            content=content,
            **extra,
        )
        db.add(row)
        history.append(row)
        added.append(row)
        return row

    add(ConversationRole.USER, _said("user", text), display_text=text)
    system = prompts.CHAT_SYSTEM.format(org_name=principal.org.name)
    try:
        for _ in range(MAX_STEPS):
            result = await gateway.run(
                db,
                principal.org_id,
                gateway.Call(
                    feature=AiFeature.CHAT,
                    prompt_version=prompts.CHAT_VERSION,
                    model=settings.ai_model_chat,
                    effort="low",
                    max_tokens=MAX_OUTPUT_TOKENS,
                    instructions=system,
                    input=_replay(history),
                    tools=list(prompts.CHAT_TOOLS),  # type: ignore[arg-type]
                    conversation_id=conversation.id,
                    retrieval=ctx.retrieval or None,
                ),
                settings,
                output_type=ChatOutput,
            )
            calls = gateway.function_calls(result.response)
            if not calls:
                answer, segments, sources = _answer(result.parsed, known)
                add(
                    ConversationRole.ASSISTANT,
                    gateway.output_items(result.response),
                    display_text=answer or STEP_LIMIT_REPLY,
                    segments=segments,
                    sources=sources,
                )
                break

            add(
                ConversationRole.ASSISTANT,
                gateway.output_items(result.response),
                tools_used=[c.name for c in calls],
            )
            ctx.sources = []
            results = []
            for call in calls:  # few and quick; run in order so they share the session
                tool = TOOLS.get(call.name)
                try:
                    args = json.loads(call.arguments or "{}")
                except json.JSONDecodeError:
                    args = None
                if tool is None or ctx.handed_off is not None or not isinstance(args, dict):
                    output = "This tool is not available."
                else:
                    output = await tool(ctx, args)
                results.append(
                    {"type": "function_call_output", "call_id": call.call_id, "output": output}
                )
            add(ConversationRole.USER, results, sources=ctx.sources or None)
            known.update({s["source"]: s for s in ctx.sources})
            if ctx.handed_off is not None:
                add(
                    ConversationRole.ASSISTANT,
                    _said("assistant", HANDOFF_REPLY.format(number=ctx.handed_off.number)),
                    display_text=HANDOFF_REPLY.format(number=ctx.handed_off.number),
                )
                break
        else:
            add(
                ConversationRole.ASSISTANT,
                _said("assistant", STEP_LIMIT_REPLY),
                display_text=STEP_LIMIT_REPLY,
            )
    except gateway.AiFailed:
        if ctx.handed_off is None:
            # Leave the history as it was, so the customer can simply send again.
            await db.execute(
                delete(ConversationMessage).where(
                    ConversationMessage.id.in_([r.id for r in added if r.id is not None])
                )
            )
            await db.commit()
        raise

    conversation.last_message_at = utcnow()
    await db.commit()
    return conversation


async def mark_resolved(
    db: AsyncSession, principal: CustomerPrincipal, conversation_id: uuid.UUID
) -> Conversation:
    conversation = await own(db, principal, conversation_id, lock=True)
    _require_active(conversation)
    conversation.status = ConversationStatus.CLOSED
    conversation.resolved_by_ai = True
    await db.commit()
    return conversation


async def message_counts(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    rows = await db.execute(
        select(ConversationMessage.conversation_id, func.count())
        .where(
            ConversationMessage.conversation_id.in_(ids),
            ConversationMessage.display_text.is_not(None),
        )
        .group_by(ConversationMessage.conversation_id)
    )
    return {cid: n for cid, n in rows.all()}
