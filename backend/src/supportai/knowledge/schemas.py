from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from supportai.core.schemas import RequestModel, ResponseModel
from supportai.knowledge.models import KnowledgeVisibility, SourceStatus, SourceType

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
Answer = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5_000)]
ArticleBody = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200_000)
]
Url = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=2048)]


class SourceOut(ResponseModel):
    id: uuid.UUID
    type: SourceType
    title: str
    visibility: KnowledgeVisibility
    status: SourceStatus
    error: str | None
    current_version: int
    chunk_count: int
    source_url: str | None
    file_name: str | None
    size_bytes: int | None
    last_ingested_at: datetime | None
    created_at: datetime
    updated_at: datetime


class VersionOut(ResponseModel):
    version: int
    chunk_count: int
    created_at: datetime


class SourceDetail(SourceOut):
    # The editable text: FAQ answer or article body (Markdown). None for files and web pages.
    content: str | None
    embedding_model: str | None
    versions: list[VersionOut]


class ChunkOut(ResponseModel):
    id: uuid.UUID
    chunk_index: int
    heading_path: str
    content: str
    token_count: int
    page: int | None


class CreateUrlSource(RequestModel):
    url: Url
    title: Title | None = None
    visibility: KnowledgeVisibility = KnowledgeVisibility.PUBLIC


class CreateFaqSource(RequestModel):
    question: Question
    answer: Answer
    visibility: KnowledgeVisibility = KnowledgeVisibility.PUBLIC


class CreateArticleSource(RequestModel):
    title: Title
    content: ArticleBody
    visibility: KnowledgeVisibility = KnowledgeVisibility.PUBLIC


class UpdateSource(RequestModel):
    """Title (the question, for an FAQ), visibility, and the text of FAQs and articles."""

    title: Title | None = None
    visibility: KnowledgeVisibility | None = None
    content: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200_000)]
        | None
    ) = None


class SourceCounts(ResponseModel):
    total: int
    ready: int
    processing: int
    failed: int
    chunks: int = Field(description="Searchable chunks across ready sources")


# ---------------------------------------------------------------- search

SearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class SearchRequest(RequestModel):
    query: SearchText
    limit: int = Field(default=5, ge=1, le=20)
    mode: Literal["hybrid", "vector", "keyword"] = "hybrid"
    rerank: bool = True
    include_internal: bool = Field(
        default=True, description="False searches only what customers could be shown"
    )


class SearchHitOut(ResponseModel):
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    source_title: str
    source_type: SourceType
    source_url: str | None
    visibility: KnowledgeVisibility
    heading_path: str
    content: str
    page: int | None
    similarity: float = Field(description="Cosine similarity of the embeddings (0-1)")
    vector_rank: int | None
    keyword_rank: int | None
    fused_score: float = Field(description="Reciprocal rank fusion score")
    rerank_score: float | None = Field(description="Cross-encoder score (higher is better)")


class SearchResponse(ResponseModel):
    hits: list[SearchHitOut]
    candidates: int
    reranked: bool
    rerank_model: str | None
    min_similarity: float
    min_rerank_score: float
    timings_ms: dict[str, float]


class SuggestionInsights(ResponseModel):
    days: int
    sessions: int = Field(description="New requests where the portal showed suggestions")
    resolved: int = Field(description="Customer said a suggestion answered the question")
    tickets: int = Field(description="Customer sent the request anyway")
    abandoned: int = Field(description="Neither: the customer left without saying")


# ---------------------------------------------------------------- portal suggestions


class SuggestRequest(RequestModel):
    query: SearchText
    session_key: uuid.UUID = Field(description="Random id the portal makes per new request")


class SuggestionOut(ResponseModel):
    source_id: uuid.UUID
    title: str
    type: SourceType
    url: str | None
    heading_path: str
    excerpt: str
