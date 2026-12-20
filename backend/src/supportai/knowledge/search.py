"""Hybrid retrieval over knowledge chunks.

1. Vector search: the question's embedding against chunk embeddings (pgvector HNSW, cosine).
2. Keyword search: PostgreSQL full-text search (English stemming), any of the question's words,
   ranked by cover density. Catches exact terms embeddings can blur: codes, names, numbers.
3. The two ranked lists are merged with reciprocal rank fusion (RRF): a chunk's score is the sum
   of 1 / (60 + rank) over the lists it appears in. It needs no score calibration between the
   two methods.
4. Optionally a cross-encoder re-orders the best fused candidates. Off by default: on the eval
   set it did not improve ranking and took ~0.7-1 s per query on CPU (backend/eval/RESULTS.md).
5. Weak matches are dropped (re-rank score, or cosine similarity without a re-ranker), so "no
   answer" is a possible result instead of the least-bad chunk.

Customers only ever search PUBLIC chunks. Tenant isolation is by org_id and row-level security.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import Text, cast, func, select, text
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.knowledge.embeddings import Embedder, Reranker
from supportai.knowledge.models import (
    KnowledgeChunk,
    KnowledgeSource,
    KnowledgeVisibility,
    SourceType,
)

RRF_K = 60
Mode = Literal["hybrid", "vector", "keyword"]


@dataclass(slots=True)
class Hit:
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    source_title: str
    source_type: SourceType
    source_url: str | None
    visibility: KnowledgeVisibility
    heading_path: str
    content: str
    page: int | None
    similarity: float
    vector_rank: int | None = None
    keyword_rank: int | None = None
    fused_score: float = 0.0
    rerank_score: float | None = None

    def passage(self) -> str:
        return f"{self.heading_path}\n\n{self.content}" if self.heading_path else self.content


@dataclass(slots=True)
class SearchResult:
    hits: list[Hit]
    candidates: int  # distinct chunks found by vector + keyword search, before filtering
    reranked: bool
    timings_ms: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class SearchOptions:
    limit: int = 5
    mode: Mode = "hybrid"
    rerank: bool = True  # used only when a re-ranker is configured
    include_internal: bool = True
    candidates: int = 40  # per method
    rerank_top: int = 20  # fused candidates the cross-encoder reads
    min_similarity: float = 0.65
    min_rerank_score: float = -9.0
    # Weight of the keyword list in the fusion (the vector list has 1.0). A light tie-breaker:
    # on the eval set, embeddings alone ranked as well (0.1 = 0.3 > 1.0), but matching exact
    # terms still helps with codes and names a model may not know (backend/eval/RESULTS.md).
    keyword_weight: float = 0.1
    keyword_match: Literal["any", "all"] = "any"  # words a chunk must contain
    per_source: int | None = None  # at most this many hits from one source
    apply_threshold: bool = True


def _keyword_query(question: str, match: Literal["any", "all"]):
    """The question's words (stemmed, stop words removed) as a tsquery: all of them, or any."""
    anded = func.plainto_tsquery("english", question)
    if match == "all":
        return anded
    return cast(func.replace(cast(anded, Text), "&", "|"), TSQUERY)


async def search(
    db: AsyncSession,
    org_id: uuid.UUID,
    question: str,
    *,
    embedder: Embedder,
    reranker: Reranker | None,
    options: SearchOptions,
) -> SearchResult:
    timings: dict[str, float] = {}
    started = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal started
        now = time.perf_counter()
        timings[name] = round((now - started) * 1000, 1)
        started = now

    vector = await embedder.embed_query(question)
    lap("embed")

    chunk = KnowledgeChunk
    distance = chunk.embedding.cosine_distance(vector)
    scope = [chunk.org_id == org_id]
    if not options.include_internal:
        scope.append(chunk.visibility == KnowledgeVisibility.PUBLIC)

    similarity: dict[uuid.UUID, float] = {}
    vector_ranked: list[uuid.UUID] = []
    if options.mode in ("hybrid", "vector"):
        # Keep scanning the index until enough rows pass the filters (pgvector 0.8+).
        await db.execute(text("SET LOCAL hnsw.ef_search = 100"))
        await db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        rows = (
            await db.execute(
                select(chunk.id, distance.label("distance"))
                .where(*scope)
                .order_by(distance)
                .limit(options.candidates)
            )
        ).all()
        # relaxed_order may return rows slightly out of order: sort exactly.
        for row in sorted(rows, key=lambda r: r.distance):
            vector_ranked.append(row.id)
            similarity[row.id] = 1.0 - float(row.distance)
    lap("vector")

    keyword_ranked: list[uuid.UUID] = []
    if options.mode in ("hybrid", "keyword"):
        tsquery = _keyword_query(question, options.keyword_match)
        rank = func.ts_rank_cd(chunk.search, tsquery)
        rows = (
            await db.execute(
                select(chunk.id, distance.label("distance"))
                .where(*scope, chunk.search.op("@@")(tsquery))
                .order_by(rank.desc(), chunk.id)
                .limit(options.candidates)
            )
        ).all()
        for row in rows:
            keyword_ranked.append(row.id)
            similarity[row.id] = 1.0 - float(row.distance)
    lap("keyword")

    fused: dict[uuid.UUID, float] = {}
    for ranked, weight in ((vector_ranked, 1.0), (keyword_ranked, options.keyword_weight)):
        for position, chunk_id in enumerate(ranked, start=1):
            fused[chunk_id] = fused.get(chunk_id, 0.0) + weight / (RRF_K + position)
    order = sorted(fused, key=lambda cid: (-fused[cid], -similarity[cid]))
    candidates = len(order)
    pool = order[: max(options.rerank_top, options.limit)]

    hits: list[Hit] = []
    if pool:
        rows = (
            await db.execute(
                select(
                    chunk.id,
                    chunk.source_id,
                    chunk.heading_path,
                    chunk.content,
                    chunk.page,
                    chunk.visibility,
                    KnowledgeSource.title,
                    KnowledgeSource.type,
                    KnowledgeSource.source_url,
                )
                .join(KnowledgeSource, KnowledgeSource.id == chunk.source_id)
                .where(chunk.id.in_(pool), KnowledgeSource.deleted_at.is_(None))
            )
        ).all()
        by_id = {r.id: r for r in rows}
        v_rank = {cid: i for i, cid in enumerate(vector_ranked, start=1)}
        k_rank = {cid: i for i, cid in enumerate(keyword_ranked, start=1)}
        for cid in pool:
            r = by_id.get(cid)
            if r is None:
                continue
            hits.append(
                Hit(
                    chunk_id=cid,
                    source_id=r.source_id,
                    source_title=r.title,
                    source_type=r.type,
                    source_url=r.source_url,
                    visibility=r.visibility,
                    heading_path=r.heading_path,
                    content=r.content,
                    page=r.page,
                    similarity=round(similarity[cid], 4),
                    vector_rank=v_rank.get(cid),
                    keyword_rank=k_rank.get(cid),
                    fused_score=round(fused[cid], 5),
                )
            )
    lap("fetch")

    reranked = False
    if options.rerank and reranker is not None and hits:
        scores = await reranker.score(question, [h.passage() for h in hits])
        for hit, score in zip(hits, scores, strict=True):
            hit.rerank_score = round(score, 3)
        hits.sort(key=lambda h: h.rerank_score or 0.0, reverse=True)
        reranked = True
    lap("rerank")

    if options.apply_threshold:
        if reranked:
            hits = [h for h in hits if (h.rerank_score or 0.0) >= options.min_rerank_score]
        else:
            hits = [h for h in hits if h.similarity >= options.min_similarity]
    if options.per_source:
        seen: dict[uuid.UUID, int] = {}
        kept = []
        for hit in hits:
            seen[hit.source_id] = seen.get(hit.source_id, 0) + 1
            if seen[hit.source_id] <= options.per_source:
                kept.append(hit)
        hits = kept
    return SearchResult(
        hits=hits[: options.limit], candidates=candidates, reranked=reranked, timings_ms=timings
    )
