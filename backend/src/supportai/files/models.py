"""File attachments. Bytes live in file storage under a random key; this row is the index."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from supportai.auth.models import pg_enum
from supportai.core.db import Base, UUIDPrimaryKey, utcnow
from supportai.tickets.models import ActorType


class Attachment(UUIDPrimaryKey, Base):
    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attachments_ticket", "ticket_id"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    # Null until the upload is sent with a message.
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE")
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ticket_messages.id", ondelete="CASCADE")
    )
    filename: Mapped[str] = mapped_column(String(255))  # display only, never used as a path
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(100), unique=True)
    uploaded_by_type: Mapped[ActorType] = mapped_column(pg_enum(ActorType, "actor_type"))
    uploaded_by_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
