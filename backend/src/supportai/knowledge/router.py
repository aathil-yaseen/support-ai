"""Knowledge base sources: add (file, web page, FAQ, article), edit, re-index, delete, inspect."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, UploadFile, status

from supportai.auth.deps import AppSettings, DbSession, Limiter, Meta, StaffPrincipal, require
from supportai.core.permissions import Permission
from supportai.core.schemas import Page, decode_cursor, encode_cursor
from supportai.files.service import storage
from supportai.knowledge import service, suggestions
from supportai.knowledge.embeddings import get_embedder, get_reranker
from supportai.knowledge.models import KnowledgeVisibility, SourceStatus, SourceType
from supportai.knowledge.schemas import (
    ChunkOut,
    CreateArticleSource,
    CreateFaqSource,
    CreateUrlSource,
    SearchHitOut,
    SearchRequest,
    SearchResponse,
    SourceCounts,
    SourceDetail,
    SourceOut,
    SuggestionInsights,
    UpdateSource,
)
from supportai.knowledge.search import SearchOptions, search

router = APIRouter(prefix="/knowledge", tags=["Knowledge base"])
READ = require(Permission.KNOWLEDGE_READ)
WRITE = require(Permission.KNOWLEDGE_WRITE)


@router.get("/sources", summary="List knowledge sources")
async def list_sources(
    db: DbSession,
    type: SourceType | None = None,
    status_: Annotated[SourceStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    principal: StaffPrincipal = READ,
) -> Page[SourceOut]:
    rows, more = await service.list_sources(
        db,
        principal.org_id,
        type_=type,
        status=status_,
        q=q,
        limit=limit,
        cursor=decode_cursor(cursor) if cursor else None,
    )
    next_cursor = encode_cursor(rows[-1].updated_at, rows[-1].id) if more and rows else None
    return Page[SourceOut](
        items=[SourceOut.model_validate(r) for r in rows], next_cursor=next_cursor
    )


@router.get("/counts", summary="Source and chunk counts")
async def counts(db: DbSession, principal: StaffPrincipal = READ) -> SourceCounts:
    return await service.counts(db, principal.org_id)


@router.post(
    "/sources/files",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a document",
)
async def upload_file(
    request: Request,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    meta: Meta,
    file: Annotated[UploadFile, File(description="PDF, DOCX, TXT, Markdown or CSV, max 20 MB")],
    title: Annotated[str | None, Form(max_length=300)] = None,
    visibility: Annotated[KnowledgeVisibility, Form()] = KnowledgeVisibility.PUBLIC,
    principal: StaffPrincipal = WRITE,
) -> SourceOut:
    await limiter.hit("knowledge_add", str(principal.user_id), limit=30, window_seconds=60)
    data = await file.read(settings.knowledge_max_upload_mb * 1024 * 1024 + 1)
    source = await service.create_file(
        db,
        storage(request),
        settings,
        principal,
        filename=file.filename,
        data=data,
        title=(title or "").strip() or None,
        visibility=visibility,
        meta=meta,
    )
    return SourceOut.model_validate(source)


@router.post("/sources/url", status_code=status.HTTP_201_CREATED, summary="Import a web page")
async def add_url(
    body: CreateUrlSource,
    db: DbSession,
    limiter: Limiter,
    meta: Meta,
    principal: StaffPrincipal = WRITE,
) -> SourceOut:
    await limiter.hit("knowledge_add", str(principal.user_id), limit=30, window_seconds=60)
    source = await service.create_url(
        db, principal, url=body.url, title=body.title, visibility=body.visibility, meta=meta
    )
    return SourceOut.model_validate(source)


@router.post("/sources/faq", status_code=status.HTTP_201_CREATED, summary="Add an FAQ entry")
async def add_faq(
    body: CreateFaqSource, db: DbSession, meta: Meta, principal: StaffPrincipal = WRITE
) -> SourceOut:
    source = await service.create_text(
        db,
        principal,
        type_=SourceType.FAQ,
        title=body.question,
        content=body.answer,
        visibility=body.visibility,
        meta=meta,
    )
    return SourceOut.model_validate(source)


@router.post("/sources/article", status_code=status.HTTP_201_CREATED, summary="Write an article")
async def add_article(
    body: CreateArticleSource, db: DbSession, meta: Meta, principal: StaffPrincipal = WRITE
) -> SourceOut:
    source = await service.create_text(
        db,
        principal,
        type_=SourceType.ARTICLE,
        title=body.title,
        content=body.content,
        visibility=body.visibility,
        meta=meta,
    )
    return SourceOut.model_validate(source)


@router.get("/sources/{source_id}", summary="Get a source")
async def get_source(
    source_id: uuid.UUID, db: DbSession, principal: StaffPrincipal = READ
) -> SourceDetail:
    return await service.detail(db, await service.get_source(db, principal.org_id, source_id))


@router.patch("/sources/{source_id}", summary="Edit a source")
async def update_source(
    source_id: uuid.UUID,
    body: UpdateSource,
    db: DbSession,
    meta: Meta,
    principal: StaffPrincipal = WRITE,
) -> SourceDetail:
    source = await service.get_source(db, principal.org_id, source_id)
    source = await service.update_source(db, principal, source, body, meta)
    return await service.detail(db, source)


@router.post("/sources/{source_id}/reingest", summary="Re-index a source")
async def reingest(
    source_id: uuid.UUID, db: DbSession, limiter: Limiter, principal: StaffPrincipal = WRITE
) -> SourceOut:
    """Process the source again: re-read the file, re-download the page or re-embed the text."""
    await limiter.hit("knowledge_add", str(principal.user_id), limit=30, window_seconds=60)
    source = await service.get_source(db, principal.org_id, source_id)
    return SourceOut.model_validate(await service.reingest(db, principal, source))


@router.delete(
    "/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a source"
)
async def delete_source(
    request: Request,
    source_id: uuid.UUID,
    db: DbSession,
    meta: Meta,
    principal: StaffPrincipal = WRITE,
) -> None:
    source = await service.get_source(db, principal.org_id, source_id)
    await service.delete_source(db, storage(request), principal, source, meta)


@router.get("/sources/{source_id}/chunks", summary="List a source's indexed chunks")
async def list_chunks(
    source_id: uuid.UUID, db: DbSession, principal: StaffPrincipal = READ
) -> list[ChunkOut]:
    source = await service.get_source(db, principal.org_id, source_id)
    return [ChunkOut.model_validate(c) for c in await service.list_chunks(db, source)]


@router.post("/search", summary="Search the knowledge base")
async def search_knowledge(
    body: SearchRequest,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
    principal: StaffPrincipal = READ,
) -> SearchResponse:
    """Hybrid search (vector + keyword, fused, optionally re-ranked) with per-stage details."""
    await limiter.hit("knowledge_search", str(principal.user_id), limit=60, window_seconds=60)
    reranker = get_reranker(settings)
    result = await search(
        db,
        principal.org_id,
        body.query,
        embedder=get_embedder(settings),
        reranker=reranker,
        options=SearchOptions(
            limit=body.limit,
            mode=body.mode,
            rerank=body.rerank,
            include_internal=body.include_internal,
            min_similarity=settings.search_min_similarity,
            min_rerank_score=settings.search_min_rerank_score,
        ),
    )
    return SearchResponse(
        hits=[SearchHitOut.model_validate(h, from_attributes=True) for h in result.hits],
        candidates=result.candidates,
        reranked=result.reranked,
        rerank_model=reranker.model_name if reranker else None,
        min_similarity=settings.search_min_similarity,
        min_rerank_score=settings.search_min_rerank_score,
        timings_ms=result.timings_ms,
    )


@router.get("/insights", summary="How often portal suggestions answered the question")
async def suggestion_insights(
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    principal: StaffPrincipal = READ,
) -> SuggestionInsights:
    return await suggestions.insights(db, principal.org_id, days)
