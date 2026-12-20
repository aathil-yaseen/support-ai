"""AI request/response shapes, and the structured output the triage call must return."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from supportai.core.schemas import RequestModel, ResponseModel
from supportai.knowledge.models import KnowledgeVisibility, SourceType
from supportai.tickets.models import TicketPriority, TicketStatus

UrgencySignal = Literal["outage", "security", "legal", "payment_failure", "data_loss", "churn_risk"]


class TriageOutput(BaseModel):
    """What the model returns for a new ticket (enforced by structured outputs)."""

    priority: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    sentiment: Literal["NEGATIVE", "NEUTRAL", "POSITIVE"]
    intent: str
    language: str
    summary: str
    urgency_signals: list[UrgencySignal]
    suggested_tags: list[str]
    confidence: Literal["low", "medium", "high"]


class DraftSegment(BaseModel):
    text: str
    # Numbers of the knowledge passages this text relies on ([1] is the first passage).
    sources: list[int]


class DraftOutput(BaseModel):
    """A cited reply draft. Segments are joined as they are, so each carries its own spacing."""

    segments: list[DraftSegment]


class ChatSegment(BaseModel):
    text: str
    # Ids of the help center passages this text relies on, as given by search_knowledge.
    sources: list[str]


class ChatOutput(BaseModel):
    """The assistant's answer to the customer, with the passages each part relies on."""

    segments: list[ChatSegment]


class TriageOut(ResponseModel):
    priority: TicketPriority
    sentiment: str
    intent: str
    language: str
    summary: str
    urgency_signals: list[str]
    suggested_tags: list[str]
    confidence: str
    # What triage changed on the ticket, if anything (for example the priority).
    applied: dict[str, str] = Field(default_factory=dict)


class SummaryOut(ResponseModel):
    text: str
    created_at: datetime
    # The conversation has new messages since this summary was written.
    outdated: bool


class TicketAiOut(ResponseModel):
    configured: bool
    triage: TriageOut | None
    triaged_at: datetime | None
    summary: SummaryOut | None


class SimilarTicketOut(ResponseModel):
    id: uuid.UUID
    number: int
    subject: str
    status: TicketStatus
    similarity: float
    same_customer: bool
    created_at: datetime


class DraftRequest(RequestModel):
    # Optional guidance from the agent, such as "shorter" or "offer a call".
    instruction: str | None = Field(default=None, max_length=500)


class DraftSourceOut(ResponseModel):
    index: int  # 1-based, as shown next to cited text
    source_id: uuid.UUID
    title: str
    heading_path: str
    type: SourceType
    url: str | None
    visibility: KnowledgeVisibility
    similarity: float


class DraftSegmentOut(ResponseModel):
    text: str
    sources: list[int]  # indexes into DraftOut.sources backing this text


class DraftOut(ResponseModel):
    text: str
    segments: list[DraftSegmentOut]
    sources: list[DraftSourceOut]
    # no_sources: the knowledge base had nothing relevant; check every fact.
    # needs_input: the draft has [Agent: ...] notes to fill in.
    warnings: list[Literal["no_sources", "needs_input"]]
    run_id: uuid.UUID
    model: str


# --- Customer chat -----------------------------------------------------------------------


class ChatSendRequest(RequestModel):
    text: str = Field(min_length=1, max_length=2000)


class ChatSourceOut(BaseModel):
    index: int
    source_id: uuid.UUID
    title: str
    heading_path: str = ""
    url: str | None = None
    type: SourceType


class ChatMessageOut(ResponseModel):
    id: uuid.UUID
    role: Literal["USER", "ASSISTANT"]
    text: str
    segments: list[DraftSegmentOut] = []
    sources: list[ChatSourceOut] = []
    created_at: datetime


class ConversationOut(ResponseModel):
    id: uuid.UUID
    status: Literal["ACTIVE", "HANDED_OFF", "CLOSED"]
    ticket_number: int | None
    resolved_by_ai: bool | None
    created_at: datetime
    last_message_at: datetime
    messages: list[ChatMessageOut]


class ConversationSummaryOut(ResponseModel):
    id: uuid.UUID
    status: Literal["ACTIVE", "HANDED_OFF", "CLOSED"]
    customer_name: str | None = None
    customer_email: str | None = None
    first_message: str | None
    message_count: int
    ticket_number: int | None
    resolved_by_ai: bool | None
    created_at: datetime
    last_message_at: datetime


class StaffChatMessageOut(ChatMessageOut):
    tools_used: list[str] = []


class StaffConversationOut(ConversationSummaryOut):
    messages: list[StaffChatMessageOut]


# --- AI usage ----------------------------------------------------------------------------


class UsageRowOut(BaseModel):
    feature: str
    runs: int
    failed: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    avg_latency_ms: int


class UsageDayOut(BaseModel):
    day: date
    runs: int
    tokens: int
    cost_usd: float


class AiUsageOut(BaseModel):
    configured: bool
    days: int
    daily_token_budget: int
    tokens_today: int
    by_feature: list[UsageRowOut]
    by_day: list[UsageDayOut]
    failures: dict[str, int]
    chats: int
    chats_resolved_by_ai: int
    chats_handed_off: int
