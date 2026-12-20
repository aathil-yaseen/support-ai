"""Knowledge source commands and queries. Ingestion itself runs in the worker (ingest.py)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Select, delete, func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.audit.service import RequestMeta, record
from supportai.auth.deps import StaffPrincipal
from supportai.core.config import Settings
from supportai.core.db import utcnow
from supportai.core.errors import AppError, not_found
from supportai.customers.service import like_pattern
from supportai.files.storage import LocalStorage, safe_filename, sniff
from supportai.knowledge.fetch import check_url
from supportai.knowledge.models import (
    KnowledgeChunk,
    KnowledgeSource,
    KnowledgeSourceVersion,
    KnowledgeVisibility,
    SourceStatus,
    SourceType,
)
from supportai.knowledge.parsing import KNOWLEDGE_FILE_TYPES, ParseError
from supportai.knowledge.schemas import SourceCounts, SourceDetail, UpdateSource, VersionOut
from supportai.worker.tasks import enqueue_ingest

EDITABLE_TYPES = (SourceType.FAQ, SourceType.ARTICLE)


def _live(org_id: uuid.UUID) -> Select[KnowledgeSource]:
    return select(KnowledgeSource).where(
        KnowledgeSource.org_id == org_id, KnowledgeSource.deleted_at.is_(None)
    )


async def get_source(db: AsyncSession, org_id: uuid.UUID, source_id: uuid.UUID) -> KnowledgeSource:
    source = await db.scalar(_live(org_id).where(KnowledgeSource.id == source_id))
    if source is None:
        raise not_found("Source")
    return source


async def list_sources(
    db: AsyncSession,
    org_id: uuid.UUID,
    *,
    type_: SourceType | None,
    status: SourceStatus | None,
    q: str | None,
    limit: int,
    cursor: tuple[datetime, uuid.UUID] | None,
) -> tuple[list[KnowledgeSource], bool]:
    stmt = _live(org_id)
    if type_:
        stmt = stmt.where(KnowledgeSource.type == type_)
    if status:
        stmt = stmt.where(KnowledgeSource.status == status)
    if q:
        pattern = like_pattern(q)
        stmt = stmt.where(
            KnowledgeSource.title.ilike(pattern, escape="\\")
            | KnowledgeSource.source_url.ilike(pattern, escape="\\")
            | KnowledgeSource.file_name.ilike(pattern, escape="\\")
        )
    if cursor:
        stmt = stmt.where(tuple_(KnowledgeSource.updated_at, KnowledgeSource.id) < tuple_(*cursor))
    rows = list(
        (
            await db.scalars(
                stmt.order_by(KnowledgeSource.updated_at.desc(), KnowledgeSource.id.desc()).limit(
                    limit + 1
                )
            )
        ).all()
    )
    return rows[:limit], len(rows) > limit


async def counts(db: AsyncSession, org_id: uuid.UUID) -> SourceCounts:
    s = KnowledgeSource
    row = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(s.status == SourceStatus.READY),
                func.count().filter(s.status.in_((SourceStatus.PENDING, SourceStatus.PROCESSING))),
                func.count().filter(s.status == SourceStatus.FAILED),
                func.coalesce(func.sum(s.chunk_count).filter(s.status == SourceStatus.READY), 0),
            ).where(s.org_id == org_id, s.deleted_at.is_(None))
        )
    ).one()
    return SourceCounts(
        total=row[0], ready=row[1], processing=row[2], failed=row[3], chunks=int(row[4])
    )


async def detail(db: AsyncSession, source: KnowledgeSource) -> SourceDetail:
    versions = (
        await db.scalars(
            select(KnowledgeSourceVersion)
            .where(KnowledgeSourceVersion.source_id == source.id)
            .order_by(KnowledgeSourceVersion.version.desc())
            .limit(20)
        )
    ).all()
    base = SourceDetail.model_validate(
        {
            **{k: getattr(source, k) for k in SourceDetail.model_fields if k != "versions"},
            "versions": [],
        }
    )
    base.versions = [VersionOut.model_validate(v) for v in versions]
    return base


async def list_chunks(db: AsyncSession, source: KnowledgeSource) -> list[KnowledgeChunk]:
    return list(
        (
            await db.scalars(
                select(KnowledgeChunk)
                .where(
                    KnowledgeChunk.org_id == source.org_id, KnowledgeChunk.source_id == source.id
                )
                .order_by(KnowledgeChunk.chunk_index)
            )
        ).all()
    )


# ---------------------------------------------------------------- commands


async def _created(
    db: AsyncSession, principal: StaffPrincipal, source: KnowledgeSource, meta: RequestMeta
) -> KnowledgeSource:
    db.add(source)
    await db.flush()
    await record(
        db,
        "knowledge.created",
        org_id=principal.org_id,
        actor_user_id=principal.user_id,
        target_type="knowledge_source",
        target_id=source.id,
        meta=meta,
        data={"type": source.type.value, "title": source.title},
    )
    await db.commit()
    await enqueue_ingest(source.org_id, source.id, source.revision)
    await db.refresh(source)
    return source


def _new(principal: StaffPrincipal, **fields) -> KnowledgeSource:
    return KnowledgeSource(
        org_id=principal.org_id,
        created_by=principal.membership_id,
        status=SourceStatus.PENDING,
        revision=1,
        current_version=0,
        chunk_count=0,
        **fields,
    )


def validate_knowledge_file(
    filename: str | None, data: bytes, settings: Settings
) -> tuple[str, str]:
    """(safe filename, kind) for a knowledge upload, or 413/415/422."""
    if len(data) > settings.knowledge_max_upload_mb * 1024 * 1024:
        raise AppError(
            413,
            "file.too_large",
            f"Knowledge files can be at most {settings.knowledge_max_upload_mb} MB.",
        )
    if not data:
        raise AppError(422, "file.empty", "The file is empty.")
    name = safe_filename(filename)
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    detected = sniff(data)
    ok = (
        (detected == "pdf" and extension == "pdf")
        or (detected == "docx" and extension == "docx")
        or (detected == "text" and extension in ("txt", "md", "csv"))
    )
    if not ok:
        raise AppError(
            415,
            "file.unsupported_type",
            "Unsupported file type. Allowed: PDF, DOCX, TXT, Markdown (.md) and CSV, "
            "with a matching file extension.",
        )
    return name, extension


async def create_file(
    db: AsyncSession,
    storage: LocalStorage,
    settings: Settings,
    principal: StaffPrincipal,
    *,
    filename: str | None,
    data: bytes,
    title: str | None,
    visibility: KnowledgeVisibility,
    meta: RequestMeta,
) -> KnowledgeSource:
    name, kind = validate_knowledge_file(filename, data, settings)
    key = storage.new_key()
    await storage.save(key, data)
    source = _new(
        principal,
        type=SourceType.FILE,
        title=(title or name.rsplit(".", 1)[0] or name)[:300],
        visibility=visibility,
        file_storage_key=key,
        file_name=name,
        mime_type=KNOWLEDGE_FILE_TYPES[kind],
        size_bytes=len(data),
    )
    try:
        return await _created(db, principal, source, meta)
    except Exception:
        await storage.delete(key)
        raise


async def create_url(
    db: AsyncSession,
    principal: StaffPrincipal,
    *,
    url: str,
    title: str | None,
    visibility: KnowledgeVisibility,
    meta: RequestMeta,
) -> KnowledgeSource:
    try:
        check_url(url)  # shape only here; addresses are resolved and checked when fetching
    except ParseError as exc:
        raise AppError(422, "knowledge.invalid_url", str(exc)) from exc
    source = _new(
        principal,
        type=SourceType.URL,
        title=(title or url)[:300],
        visibility=visibility,
        source_url=url,
    )
    return await _created(db, principal, source, meta)


async def create_text(
    db: AsyncSession,
    principal: StaffPrincipal,
    *,
    type_: SourceType,
    title: str,
    content: str,
    visibility: KnowledgeVisibility,
    meta: RequestMeta,
) -> KnowledgeSource:
    source = _new(principal, type=type_, title=title, content=content, visibility=visibility)
    return await _created(db, principal, source, meta)


async def update_source(
    db: AsyncSession,
    principal: StaffPrincipal,
    source: KnowledgeSource,
    body: UpdateSource,
    meta: RequestMeta,
) -> KnowledgeSource:
    changes: dict[str, object] = {}
    reindex = False
    if body.title is not None and body.title != source.title:
        changes["title"] = body.title
        source.title = body.title
        # The title is part of the indexed text for FAQs (the question) and articles.
        reindex = reindex or source.type in EDITABLE_TYPES
    if body.content is not None and body.content != source.content:
        if source.type not in EDITABLE_TYPES:
            raise AppError(
                422,
                "knowledge.not_editable",
                "Only FAQ entries and articles can be edited here. Upload a new file or "
                "re-index the page instead.",
            )
        if source.type == SourceType.FAQ and len(body.content) > 5_000:
            raise AppError(
                422, "knowledge.answer_too_long", "Answers can be at most 5,000 characters."
            )
        changes["content"] = True
        source.content = body.content
        reindex = True
    if body.visibility is not None and body.visibility != source.visibility:
        changes["visibility"] = body.visibility.value
        source.visibility = body.visibility
        # Takes effect at once for search: chunks carry their own visibility.
        await db.execute(
            update(KnowledgeChunk)
            .where(KnowledgeChunk.org_id == source.org_id, KnowledgeChunk.source_id == source.id)
            .values(visibility=body.visibility)
        )
    if not changes:
        return source
    if reindex:
        source.revision += 1
        source.status = SourceStatus.PENDING
        source.error = None
    source.updated_at = utcnow()
    await record(
        db,
        "knowledge.updated",
        org_id=principal.org_id,
        actor_user_id=principal.user_id,
        target_type="knowledge_source",
        target_id=source.id,
        meta=meta,
        data=changes,
    )
    await db.commit()
    if reindex:
        await enqueue_ingest(source.org_id, source.id, source.revision)
    await db.refresh(source)
    return source


async def reingest(
    db: AsyncSession, principal: StaffPrincipal, source: KnowledgeSource
) -> KnowledgeSource:
    source.revision += 1
    source.status = SourceStatus.PENDING
    source.error = None
    source.updated_at = utcnow()
    await db.commit()
    await enqueue_ingest(source.org_id, source.id, source.revision)
    await db.refresh(source)
    return source


async def delete_source(
    db: AsyncSession,
    storage: LocalStorage,
    principal: StaffPrincipal,
    source: KnowledgeSource,
    meta: RequestMeta,
) -> None:
    """Soft delete: the row stays for the audit trail; chunks and the stored file are removed."""
    source.deleted_at = utcnow()
    source.revision += 1  # any running job for this source becomes stale
    await db.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.org_id == source.org_id, KnowledgeChunk.source_id == source.id
        )
    )
    source.chunk_count = 0
    key, source.file_storage_key = source.file_storage_key, None
    await record(
        db,
        "knowledge.deleted",
        org_id=principal.org_id,
        actor_user_id=principal.user_id,
        target_type="knowledge_source",
        target_id=source.id,
        meta=meta,
        data={"type": source.type.value, "title": source.title},
    )
    await db.commit()
    if key:
        await storage.delete(key)
