"""Ingestion: source -> text blocks -> chunks -> embeddings -> a new searchable version.

1. Snapshot the source (its revision, content or file) and mark it PROCESSING.
2. Extract text outside any transaction: parse the file, fetch and clean the web page, or take
   the FAQ/article text. Limits and timeouts apply; content problems become a FAILED status with
   a message the user can act on.
3. If the normalized text is unchanged since the last version (same checksum and model), mark
   READY without embedding again.
4. Otherwise chunk, embed in batches, and publish in one transaction: lock the source, check the
   revision is still the one this job started with (an edit made meanwhile has queued a newer
   job), replace the chunks, record the version. Searches never see half a version.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Awaitable, Callable

import structlog
from sqlalchemy import delete, select

from supportai.core.config import Settings
from supportai.core.db import set_context, utcnow
from supportai.knowledge.chunking import Chunk, chunk_blocks, faq_chunk
from supportai.knowledge.embeddings import Embedder
from supportai.knowledge.fetch import FetchedPage, fetch_page
from supportai.knowledge.models import (
    KnowledgeChunk,
    KnowledgeSource,
    KnowledgeSourceVersion,
    SourceStatus,
    SourceType,
)
from supportai.knowledge.parsing import (
    MAX_TEXT_CHARS,
    Block,
    ParseError,
    normalize,
    parse_file,
    parse_html,
    parse_markdown,
)
from supportai.realtime.hub import staff_channel
from supportai.worker.context import WorkerResources

log = structlog.get_logger(__name__)

PARSE_TIMEOUT_SECONDS = 60
FETCH_TIMEOUT_SECONDS = 30
EMBED_BATCH = 64

Fetcher = Callable[[str], Awaitable[FetchedPage]]


class _Snapshot:
    def __init__(self, s: KnowledgeSource) -> None:
        self.type = s.type
        self.title = s.title
        self.content = s.content
        self.source_url = s.source_url
        self.file_storage_key = s.file_storage_key
        self.file_name = s.file_name or ""
        self.checksum = s.checksum
        self.embedding_model = s.embedding_model
        self.current_version = s.current_version


def file_kind(file_name: str) -> str:
    return file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""


def _checksum(chunks: list[Chunk]) -> str:
    digest = hashlib.sha256()
    for c in chunks:
        digest.update(c.heading_path.encode())
        digest.update(b"\x00")
        digest.update(c.content.encode())
        digest.update(b"\x01")
    return digest.hexdigest()


async def _extract(
    snap: _Snapshot, res: WorkerResources, fetch: Fetcher
) -> tuple[list[Chunk], str | None]:
    """Chunks for the source, plus a page title discovered while fetching (URL sources)."""
    if snap.type == SourceType.FAQ:
        answer = normalize(snap.content or "")
        if not answer:
            raise ParseError("The answer is empty.")
        return faq_chunk(normalize(snap.title), answer), None
    if snap.type == SourceType.ARTICLE:
        blocks = parse_markdown(snap.content or "")
        return chunk_blocks([Block(snap.title, heading_level=1), *blocks]), None
    if snap.type == SourceType.URL:
        try:
            page = await asyncio.wait_for(fetch(snap.source_url or ""), FETCH_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            raise ParseError("The page took too long to download.") from exc
        title, blocks = await asyncio.wait_for(
            asyncio.to_thread(parse_html, page.html, page.url), PARSE_TIMEOUT_SECONDS
        )
        return chunk_blocks(blocks), title
    # FILE
    if not snap.file_storage_key:
        raise ParseError("The uploaded file is missing.")
    path = res.storage.path_for(snap.file_storage_key)
    if not path.is_file():
        raise ParseError("The uploaded file is missing.")
    data = await asyncio.to_thread(path.read_bytes)
    try:
        blocks = await asyncio.wait_for(
            asyncio.to_thread(parse_file, file_kind(snap.file_name), data), PARSE_TIMEOUT_SECONDS
        )
    except TimeoutError as exc:
        raise ParseError("The file took too long to process.") from exc
    return chunk_blocks(blocks), None


async def _publish_status(res: WorkerResources, source: KnowledgeSource) -> None:
    try:
        await res.realtime.publish(
            staff_channel(source.org_id),
            "knowledge.source_status",
            {"id": str(source.id), "status": source.status.value, "error": source.error},
        )
    except Exception:  # live updates are best effort
        log.warning("knowledge.status_publish_failed", source_id=str(source.id))


async def _locked(db, org_id: uuid.UUID, source_id: uuid.UUID) -> KnowledgeSource | None:
    return await db.scalar(
        select(KnowledgeSource)
        .where(KnowledgeSource.org_id == org_id, KnowledgeSource.id == source_id)
        .with_for_update()
    )


async def ingest_source(
    org_id: uuid.UUID,
    source_id: uuid.UUID,
    revision: int,
    *,
    res: WorkerResources,
    settings: Settings,
    embedder: Embedder,
    fetch: Fetcher = fetch_page,
) -> SourceStatus | None:
    """Process one source revision. Returns the final status, or None if the job was stale."""
    sessionmaker = res.db.sessionmaker

    # 1. Snapshot and mark PROCESSING.
    async with sessionmaker() as db:
        await set_context(db, org_id=org_id)
        source = await _locked(db, org_id, source_id)
        if source is None or source.deleted_at is not None or source.revision != revision:
            return None
        source.status = SourceStatus.PROCESSING
        source.error = None
        snap = _Snapshot(source)
        await db.commit()
        await _publish_status(res, source)

    # 2-3. Extract text and decide whether anything changed.
    title_found: str | None = None
    error: str | None = None
    chunks: list[Chunk] = []
    try:
        chunks, title_found = await _extract(snap, res, fetch)
        if sum(len(c.content) for c in chunks) > MAX_TEXT_CHARS:
            raise ParseError("This source has too much text (more than 2 million characters).")
    except ParseError as exc:
        error = str(exc)
    except Exception:
        log.exception("knowledge.extract_failed", source_id=str(source_id))
        error = "This source could not be processed. Try again, or contact support."

    checksum = _checksum(chunks) if chunks else None
    unchanged = (
        error is None
        and snap.current_version > 0
        and checksum == snap.checksum
        and snap.embedding_model == embedder.model_name
    )

    # 4. Embed (only when the content changed).
    vectors: list[list[float]] = []
    if error is None and not unchanged:
        try:
            texts = [c.embedding_text() for c in chunks]
            for start in range(0, len(texts), EMBED_BATCH):
                vectors.extend(await embedder.embed_documents(texts[start : start + EMBED_BATCH]))
        except Exception:
            log.exception("knowledge.embed_failed", source_id=str(source_id))
            error = "Embedding failed. Try re-indexing the source in a moment."

    # 5. Publish atomically, unless a newer revision was requested meanwhile.
    async with sessionmaker() as db:
        await set_context(db, org_id=org_id)
        source = await _locked(db, org_id, source_id)
        if source is None or source.deleted_at is not None or source.revision != revision:
            return None
        now = utcnow()
        if error is not None:
            source.status = SourceStatus.FAILED
            source.error = error[:500]
        elif unchanged:
            source.status = SourceStatus.READY
            source.last_ingested_at = now
        else:
            assert checksum is not None
            version = source.current_version + 1
            await db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == source.id))
            db.add_all(
                KnowledgeChunk(
                    org_id=org_id,
                    source_id=source.id,
                    source_version=version,
                    chunk_index=i,
                    visibility=source.visibility,
                    heading_path=c.heading_path,
                    content=c.content,
                    token_count=c.token_count,
                    page=c.page,
                    embedding=vectors[i],
                    embedding_model=embedder.model_name,
                )
                for i, c in enumerate(chunks)
            )
            db.add(
                KnowledgeSourceVersion(
                    org_id=org_id,
                    source_id=source.id,
                    version=version,
                    checksum=checksum,
                    chunk_count=len(chunks),
                )
            )
            source.current_version = version
            source.chunk_count = len(chunks)
            source.checksum = checksum
            source.embedding_model = embedder.model_name
            source.status = SourceStatus.READY
            source.last_ingested_at = now
            if source.type == SourceType.URL and title_found and source.title == source.source_url:
                source.title = title_found[:300]
        await db.commit()
        await _publish_status(res, source)
        log.info(
            "knowledge.ingested",
            source_id=str(source_id),
            status=source.status.value,
            chunks=source.chunk_count,
            reused=unchanged,
        )
        return source.status
