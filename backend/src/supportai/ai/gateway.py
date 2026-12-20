"""The only way features call Claude.

Every call goes through `run()`, which:

1. refuses when AI is not configured or the workspace's daily token budget is used up,
2. calls the Messages API with the feature's model and effort (adaptive thinking stays on),
   and the server-side refusal fallback on models that support it,
3. checks `stop_reason` before reading anything (refusal, truncation),
4. records an `ai_runs` row (tokens, estimated cost, latency, outcome) whatever happens.

Prompts and replies are not stored, because they contain customer data.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

import anthropic
import structlog
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.ai.models import AiFeature, AiRun, AiRunStatus
from supportai.core.config import Settings
from supportai.core.errors import AppError

log = structlog.get_logger(__name__)

# Models with a server-side refusal fallback: a policy decline is retried on the model
# Anthropic recommends for that category, inside the same call. Haiku has none.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MODELS_WITH_FALLBACK = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}

# US$ per million tokens: input, output, cache write (5 minutes), cache read. Used for cost
# estimates in reports; the invoice from Anthropic is the source of truth.
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.0, 20.0, 5.0, 0.20),
    "claude-opus-5": (5.0, 25.0, 6.25, 0.50),
    "claude-opus-4-8": (5.0, 25.0, 6.25, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}


class MessagesApi(Protocol):
    async def create(self, **kwargs: Any) -> Any: ...
    async def parse(self, **kwargs: Any) -> Any: ...


class LlmClient(Protocol):
    """The part of `anthropic.AsyncAnthropic` the gateway uses (tests pass a scripted stand-in)."""

    @property
    def beta(self) -> Any: ...


_client: LlmClient | None = None


def install_client(client: LlmClient | None) -> None:
    """Replace the Claude client (tests only)."""
    global _client
    _client = client


def get_client(settings: Settings) -> LlmClient:
    global _client
    if _client is None:
        key = settings.anthropic_api_key
        _client = anthropic.AsyncAnthropic(
            api_key=key.get_secret_value() if key else None,
            timeout=settings.ai_timeout_seconds,
        )
    return _client


def not_configured() -> AppError:
    return AppError(
        503,
        "ai.not_configured",
        "AI is not configured",
        "Set ANTHROPIC_API_KEY on the server to use AI features.",
    )


def budget_exceeded() -> AppError:
    return AppError(
        429,
        "ai.budget_exceeded",
        "Daily AI budget used up",
        "This workspace has used its AI tokens for today. It resets at midnight UTC.",
    )


class AiFailed(AppError):
    """The call was made but gave no usable result (recorded in `run`)."""

    def __init__(self, run: AiRun, detail: str) -> None:
        super().__init__(502, f"ai.{run.status.lower()}", "AI could not do this", detail)
        self.run = run


@dataclass(slots=True)
class Call:
    feature: AiFeature
    prompt_version: str
    model: str
    effort: str
    max_tokens: int
    system: str
    messages: list[dict[str, Any]]
    ticket_id: uuid.UUID | None = None
    membership_id: uuid.UUID | None = None
    retrieval: list[dict[str, Any]] | None = None
    tools: list[dict[str, Any]] | None = None
    conversation_id: uuid.UUID | None = None


@dataclass(slots=True)
class Result:
    run: AiRun
    message: Any  # BetaMessage, or ParsedBetaMessage when an output type was given
    parsed: Any = None


def estimate_cost(model: str, usage: Any) -> Decimal:
    price = PRICES.get(model)
    if price is None or usage is None:
        return Decimal(0)
    tokens = (
        usage.input_tokens or 0,
        usage.output_tokens or 0,
        usage.cache_creation_input_tokens or 0,
        usage.cache_read_input_tokens or 0,
    )
    total = sum(n * p for n, p in zip(tokens, price, strict=True)) / 1_000_000
    return Decimal(str(round(total, 6)))


async def tokens_used_today(db: AsyncSession, org_id: uuid.UUID) -> int:
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    used = await db.scalar(
        select(
            func.coalesce(
                func.sum(
                    AiRun.input_tokens
                    + AiRun.output_tokens
                    + AiRun.cache_read_tokens
                    + AiRun.cache_write_tokens
                ),
                0,
            )
        ).where(AiRun.org_id == org_id, AiRun.created_at >= start)
    )
    return int(used or 0)


async def check_available(db: AsyncSession, org_id: uuid.UUID, settings: Settings) -> None:
    if not settings.ai_configured:
        raise not_configured()
    budget = settings.ai_daily_token_budget
    if budget and await tokens_used_today(db, org_id) >= budget:
        raise budget_exceeded()


async def run(
    db: AsyncSession,
    org_id: uuid.UUID,
    call: Call,
    settings: Settings,
    *,
    output_type: type[BaseModel] | None = None,
) -> Result:
    """Call Claude once and record the run. Raises AiFailed when there is no usable result."""
    await check_available(db, org_id, settings)
    client = get_client(settings)
    request: dict[str, Any] = {
        "model": call.model,
        "max_tokens": call.max_tokens,
        "system": call.system,
        "messages": call.messages,
        "output_config": {"effort": call.effort},
    }
    if call.tools:
        request["tools"] = call.tools
    if call.model in MODELS_WITH_FALLBACK:
        request["betas"] = [FALLBACK_BETA]
        request["fallbacks"] = "default"

    record = AiRun(
        org_id=org_id,
        feature=call.feature,
        prompt_version=call.prompt_version,
        model=call.model,
        status=AiRunStatus.ERROR,
        ticket_id=call.ticket_id,
        membership_id=call.membership_id,
        conversation_id=call.conversation_id,
        retrieval=call.retrieval,
    )
    started = time.monotonic()
    message: Any = None
    parsed: Any = None
    detail = "The AI service did not respond. Try again in a moment."
    try:
        if output_type is not None:
            message = await client.beta.messages.parse(output_format=output_type, **request)
        else:
            message = await client.beta.messages.create(**request)
    except anthropic.APIStatusError as exc:
        record.error_code = f"http_{exc.status_code}"
        record.request_id = exc.request_id
        log.warning("ai.call_failed", feature=call.feature, status=exc.status_code)
    except anthropic.APIConnectionError as exc:  # includes timeouts
        record.error_code = "timeout" if isinstance(exc, anthropic.APITimeoutError) else "network"
        log.warning("ai.call_failed", feature=call.feature, error=record.error_code)
    except (ValidationError, ValueError):
        record.status = AiRunStatus.INVALID_OUTPUT
        detail = "The AI reply was not in the expected format."
    record.latency_ms = int((time.monotonic() - started) * 1000)

    if message is not None:
        usage = message.usage
        record.model_served = message.model
        record.request_id = getattr(message, "_request_id", None)
        record.input_tokens = usage.input_tokens or 0
        record.output_tokens = usage.output_tokens or 0
        record.cache_read_tokens = usage.cache_read_input_tokens or 0
        record.cache_write_tokens = usage.cache_creation_input_tokens or 0
        record.cost_usd = estimate_cost(message.model, usage)
        # Check why the model stopped before reading the content.
        if message.stop_reason == "refusal":
            record.status = AiRunStatus.REFUSAL
            category = getattr(message.stop_details, "category", None)
            record.error_code = f"refusal:{category}" if category else "refusal"
            detail = "The AI declined this request."
        elif message.stop_reason == "max_tokens":
            record.status = AiRunStatus.TRUNCATED
            detail = "The AI reply was too long and was cut off."
        elif output_type is not None:
            parsed = getattr(message, "parsed_output", None)
            if parsed is None:
                record.status = AiRunStatus.INVALID_OUTPUT
                detail = "The AI reply was not in the expected format."
            else:
                record.status = AiRunStatus.SUCCESS
        else:
            record.status = AiRunStatus.SUCCESS

    db.add(record)
    await db.commit()
    log.info(
        "ai.run",
        feature=call.feature,
        status=record.status,
        model=record.model_served or record.model,
        latency_ms=record.latency_ms,
        tokens=record.input_tokens + record.output_tokens,
    )
    if record.status != AiRunStatus.SUCCESS:
        raise AiFailed(record, detail)
    return Result(run=record, message=message, parsed=parsed)
