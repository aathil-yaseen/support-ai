"""AI records: one row per model call (cost, tokens, outcome) and per-ticket AI results."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import ForeignKey, Index, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from supportai.auth.models import pg_enum
from supportai.core.db import Base, UUIDPrimaryKey, utcnow
from supportai.knowledge.models import EMBEDDING_DIM


class AiFeature(StrEnum):
    TRIAGE = "TRIAGE"
    SUMMARY = "SUMMARY"
    DRAFT = "DRAFT"
    CHAT = "CHAT"


class AiRunStatus(StrEnum):
    SUCCESS = "SUCCESS"
    REFUSAL = "REFUSAL"  # the model (and any fallback model) declined
    TRUNCATED = "TRUNCATED"  # stopped at max_tokens
    INVALID_OUTPUT = "INVALID_OUTPUT"
    ERROR = "ERROR"  # API, network or timeout error after the SDK's retries


class AiRun(UUIDPrimaryKey, Base):
    """One call to the model. Prompts and replies are not stored (they hold customer data)."""

    __tablename__ = "ai_runs"
    __table_args__ = (
        Index("ix_ai_runs_org_id_created_at", "org_id", "created_at"),
        Index("ix_ai_runs_ticket_id", "ticket_id"),
        Index("ix_ai_runs_conversation_id", "conversation_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    feature: Mapped[AiFeature] = mapped_column(pg_enum(AiFeature, "ai_feature"))
    prompt_version: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    model_served: Mapped[str | None] = mapped_column(String(80))  # differs after a fallback
    status: Mapped[AiRunStatus] = mapped_column(pg_enum(AiRunStatus, "ai_run_status"))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cache_read_tokens: Mapped[int] = mapped_column(default=0)
    cache_write_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0))
    latency_ms: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None] = mapped_column(String(80))
    request_id: Mapped[str | None] = mapped_column(String(120))
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="SET NULL")
    )
    membership_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("memberships.id", ondelete="SET NULL")
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL")
    )
    # Knowledge chunks given to the model, with scores (for checking what an answer used).
    retrieval: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class TicketInsight(Base):
    """AI results for one ticket: its embedding (for similar tickets), triage and summary."""

    __tablename__ = "ticket_insights"
    __table_args__ = (
        Index(
            "ix_ticket_insights_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True
    )
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(120))
    triage: Mapped[dict[str, Any] | None] = mapped_column()
    triage_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ai_runs.id", ondelete="SET NULL")
    )
    triaged_at: Mapped[datetime | None]
    summary: Mapped[str | None] = mapped_column(Text)
    summary_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ai_runs.id", ondelete="SET NULL")
    )
    summary_message_count: Mapped[int] = mapped_column(default=0)
    summarized_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class ConversationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    HANDED_OFF = "HANDED_OFF"  # a ticket was opened for a person to take over
    CLOSED = "CLOSED"  # the customer said the answer helped


class ConversationRole(StrEnum):
    USER = "USER"
    ASSISTANT = "ASSISTANT"


class Conversation(UUIDPrimaryKey, Base):
    """A customer's chat with the AI assistant in the portal."""

    __tablename__ = "conversations"
    __table_args__ = (
        Index("ix_conversations_org_id_last_message_at", "org_id", "last_message_at"),
        Index("ix_conversations_customer_id", "customer_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    status: Mapped[ConversationStatus] = mapped_column(
        pg_enum(ConversationStatus, "conversation_status"), default=ConversationStatus.ACTIVE
    )
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="SET NULL")
    )
    resolved_by_ai: Mapped[bool | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_message_at: Mapped[datetime] = mapped_column(default=utcnow)


class ConversationMessage(UUIDPrimaryKey, Base):
    """One message as exchanged with the Messages API.

    `content` keeps the exact blocks (thinking, tool calls and results included), so the next
    request replays the history unchanged. Rows with `display_text` are what people see.
    """

    __tablename__ = "conversation_messages"
    __table_args__ = (
        Index(
            "ix_conversation_messages_conversation_id_created_at", "conversation_id", "created_at"
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    role: Mapped[ConversationRole] = mapped_column(pg_enum(ConversationRole, "conversation_role"))
    content: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    display_text: Mapped[str | None] = mapped_column(Text)
    segments: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # On tool-result rows: what each kb:// source is. On answers: the sources shown.
    sources: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    tools_used: Mapped[list[str] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
