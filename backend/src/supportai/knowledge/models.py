"""Knowledge base: sources (file, web page, FAQ, article), their versions and searchable chunks."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Computed,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from supportai.auth.models import pg_enum
from supportai.core.db import Base, Timestamps, UUIDPrimaryKey, utcnow

EMBEDDING_DIM = 384


class SourceType(StrEnum):
    FILE = "FILE"
    URL = "URL"
    FAQ = "FAQ"
    ARTICLE = "ARTICLE"


class KnowledgeVisibility(StrEnum):
    PUBLIC = "PUBLIC"  # may be shown to customers (portal suggestions, later the chatbot)
    INTERNAL = "INTERNAL"  # staff only; never retrieved for customers


class SourceStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"


class KnowledgeSource(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "knowledge_sources"
    __table_args__ = (
        Index(
            "ix_knowledge_sources_org_updated",
            "org_id",
            text("updated_at DESC"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    type: Mapped[SourceType] = mapped_column(pg_enum(SourceType, "knowledge_source_type"))
    title: Mapped[str] = mapped_column(String(300))
    visibility: Mapped[KnowledgeVisibility] = mapped_column(
        pg_enum(KnowledgeVisibility, "knowledge_visibility")
    )
    status: Mapped[SourceStatus] = mapped_column(
        pg_enum(SourceStatus, "knowledge_source_status"), default=SourceStatus.PENDING
    )
    error: Mapped[str | None] = mapped_column(String(500))
    # Bumped whenever new content is requested (edit, re-index). A job only publishes chunks
    # for the revision it started with, so an older job never overwrites newer content.
    revision: Mapped[int] = mapped_column(Integer, default=1)
    current_version: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    checksum: Mapped[str | None] = mapped_column(String(64))
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    source_url: Mapped[str | None] = mapped_column(String(2048))
    file_storage_key: Mapped[str | None] = mapped_column(String(100))
    file_name: Mapped[str | None] = mapped_column(String(200))
    mime_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    # FAQ answer or article body (Markdown), edited in the app.
    content: Mapped[str | None] = mapped_column(Text)
    last_ingested_at: Mapped[datetime | None] = mapped_column()
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("memberships.id", ondelete="SET NULL")
    )
    deleted_at: Mapped[datetime | None] = mapped_column()


class KnowledgeSourceVersion(UUIDPrimaryKey, Base):
    __tablename__ = "knowledge_source_versions"

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(64))
    chunk_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class KnowledgeChunk(UUIDPrimaryKey, Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        Index("ix_knowledge_chunks_source", "org_id", "source_id", "chunk_index"),
        Index("ix_knowledge_chunks_search", "search", postgresql_using="gin"),
        Index(
            "ix_knowledge_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_sources.id", ondelete="CASCADE")
    )
    source_version: Mapped[int] = mapped_column(Integer)
    chunk_index: Mapped[int] = mapped_column(Integer)
    # Copied from the source so retrieval can filter by audience without a join.
    visibility: Mapped[KnowledgeVisibility] = mapped_column(
        pg_enum(KnowledgeVisibility, "knowledge_visibility")
    )
    heading_path: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str] = mapped_column(String(100))
    search: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', heading_path || ' ' || content)", persisted=True),
    )


class SuggestionOutcome(StrEnum):
    SHOWN = "SHOWN"  # the customer saw suggestions; nothing else happened (yet)
    RESOLVED = "RESOLVED"  # the customer said a suggestion answered the question
    TICKET = "TICKET"  # the customer sent the request anyway


class SuggestionSession(UUIDPrimaryKey, Timestamps, Base):
    """One customer writing one new request in the portal, and what the suggestions led to.

    It measures deflection honestly: RESOLVED is only recorded when the customer says so, and a
    session that is abandoned stays SHOWN (not counted as deflected).
    """

    __tablename__ = "knowledge_suggestion_sessions"
    __table_args__ = (UniqueConstraint("org_id", "session_key"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    session_key: Mapped[uuid.UUID] = mapped_column()
    last_query: Mapped[str] = mapped_column(String(500))
    source_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    outcome: Mapped[SuggestionOutcome] = mapped_column(
        pg_enum(SuggestionOutcome, "suggestion_outcome"), default=SuggestionOutcome.SHOWN
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="SET NULL")
    )
