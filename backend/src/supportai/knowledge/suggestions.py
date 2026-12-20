"""Knowledge suggestions in the customer portal, and how often they answered the question."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.core.config import Settings
from supportai.core.db import utcnow
from supportai.knowledge.embeddings import get_embedder, get_reranker
from supportai.knowledge.models import SuggestionOutcome, SuggestionSession
from supportai.knowledge.schemas import SuggestionInsights, SuggestionOut
from supportai.knowledge.search import SearchOptions, search

MAX_SUGGESTIONS = 3
EXCERPT_CHARS = 600


def _excerpt(text: str) -> str:
    if len(text) <= EXCERPT_CHARS:
        return text
    cut = text[:EXCERPT_CHARS].rsplit(" ", 1)[0]
    return f"{cut}…"


async def suggest(
    db: AsyncSession,
    settings: Settings,
    *,
    org_id: uuid.UUID,
    customer_id: uuid.UUID,
    query: str,
    session_key: uuid.UUID,
) -> list[SuggestionOut]:
    """Public knowledge that may answer the customer's request: one passage per source."""
    result = await search(
        db,
        org_id,
        query,
        embedder=get_embedder(settings),
        reranker=get_reranker(settings),
        options=SearchOptions(
            limit=MAX_SUGGESTIONS,
            include_internal=False,
            per_source=1,
            min_similarity=settings.search_min_similarity,
            min_rerank_score=settings.search_min_rerank_score,
        ),
    )
    out = [
        SuggestionOut(
            source_id=h.source_id,
            title=h.source_title,
            type=h.source_type,
            url=h.source_url,
            heading_path=h.heading_path,
            excerpt=_excerpt(h.content),
        )
        for h in result.hits
    ]
    if out:
        shown = [s.source_id for s in out]
        stmt = insert(SuggestionSession).values(
            org_id=org_id,
            customer_id=customer_id,
            session_key=session_key,
            last_query=query[:500],
            source_ids=shown,
        )
        # Later searches in the same session add what they showed; the outcome is kept.
        stmt = stmt.on_conflict_do_update(
            constraint="uq_knowledge_suggestion_sessions_org_id",
            set_={
                "last_query": stmt.excluded.last_query,
                "source_ids": text(
                    "ARRAY(SELECT DISTINCT unnest("
                    "knowledge_suggestion_sessions.source_ids || excluded.source_ids))"
                ),
                "updated_at": utcnow(),
            },
            where=SuggestionSession.customer_id == customer_id,
        )
        await db.execute(stmt)
        await db.commit()
    return out


async def _own_session(
    db: AsyncSession, org_id: uuid.UUID, customer_id: uuid.UUID, session_key: uuid.UUID
) -> SuggestionSession | None:
    return await db.scalar(
        select(SuggestionSession).where(
            SuggestionSession.org_id == org_id,
            SuggestionSession.session_key == session_key,
            SuggestionSession.customer_id == customer_id,
        )
    )


async def mark_resolved(
    db: AsyncSession, org_id: uuid.UUID, customer_id: uuid.UUID, session_key: uuid.UUID
) -> bool:
    session = await _own_session(db, org_id, customer_id, session_key)
    if session is None:
        return False
    if session.outcome == SuggestionOutcome.SHOWN:
        session.outcome = SuggestionOutcome.RESOLVED
        await db.commit()
    return True


async def mark_ticket(
    db: AsyncSession,
    org_id: uuid.UUID,
    customer_id: uuid.UUID,
    session_key: uuid.UUID,
    ticket_id: uuid.UUID,
) -> None:
    """The customer sent the request after seeing suggestions (also after saying one helped)."""
    session = await _own_session(db, org_id, customer_id, session_key)
    if session is not None and session.ticket_id is None:
        session.outcome = SuggestionOutcome.TICKET
        session.ticket_id = ticket_id
        await db.commit()


async def insights(db: AsyncSession, org_id: uuid.UUID, days: int) -> SuggestionInsights:
    s = SuggestionSession
    row = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(s.outcome == SuggestionOutcome.RESOLVED),
                func.count().filter(s.outcome == SuggestionOutcome.TICKET),
            ).where(s.org_id == org_id, s.created_at >= utcnow() - timedelta(days=days))
        )
    ).one()
    return SuggestionInsights(
        days=days,
        sessions=row[0],
        resolved=row[1],
        tickets=row[2],
        abandoned=row[0] - row[1] - row[2],
    )
