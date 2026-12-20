"""The only way features call the language model (OpenAI, through the Responses API).

Every call goes through `run()`, which:

1. refuses when AI is not configured or the workspace's daily token budget is used up,
2. calls the Responses API with the feature's model and reasoning effort, statelessly
   (`store=False`: OpenAI keeps no response object to fetch later),
3. checks for a refusal or a cut-off reply before reading anything,
4. records an `ai_runs` row (tokens, estimated cost, latency, outcome) whatever happens.

Prompts and replies are not stored here, because they contain customer data.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

import openai
import structlog
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from supportai.ai.models import AiFeature, AiRun, AiRunStatus
from supportai.core.config import Settings
from supportai.core.errors import AppError

log = structlog.get_logger(__name__)

# US$ per million tokens (standard tier, requests up to 272K input tokens): input, cached
# input, output. From OpenAI's pricing page, December 2026. Used for cost estimates in
# reports; the invoice from OpenAI is the source of truth.
PRICES: dict[str, tuple[float, float, float]] = {
    "gpt-6.3-astra": (8.00, 0.40, 40.00),
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
}


class LlmClient(Protocol):
    """The part of `openai.AsyncOpenAI` the gateway uses (tests pass a scripted stand-in)."""

    @property
    def responses(self) -> Any: ...  # create(...) and parse(...)


_client: LlmClient | None = None


def install_client(client: LlmClient | None) -> None:
    """Replace the OpenAI client (tests only)."""
    global _client
    _client = client


def get_client(settings: Settings) -> LlmClient:
    global _client
    if _client is None:
        key = settings.openai_api_key
        _client = openai.AsyncOpenAI(
            api_key=key.get_secret_value() if key else None,
            timeout=settings.ai_timeout_seconds,
        )
    return _client


def not_configured() -> AppError:
    return AppError(
        503,
        "ai.not_configured",
        "AI is not configured",
        "Set OPENAI_API_KEY on the server to use AI features.",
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
    instructions: str
    input: list[dict[str, Any]]
    ticket_id: uuid.UUID | None = None
    membership_id: uuid.UUID | None = None
    retrieval: list[dict[str, Any]] | None = None
    tools: list[dict[str, Any]] | None = None
    conversation_id: uuid.UUID | None = None


@dataclass(slots=True)
class Result:
    run: AiRun
    response: Any  # openai Response, or ParsedResponse when an output type was given
    parsed: Any = None


@dataclass(slots=True)
class Tokens:
    """Usage split so nothing is counted twice: OpenAI's input_tokens includes cached ones."""

    input: int
    cached: int
    cache_write: int
    output: int

    @classmethod
    def of(cls, usage: Any) -> Tokens:
        if usage is None:
            return cls(0, 0, 0, 0)
        details = getattr(usage, "input_tokens_details", None)
        cached = getattr(details, "cached_tokens", 0) or 0
        written = getattr(details, "cache_write_tokens", 0) or 0
        total_in = usage.input_tokens or 0
        return cls(
            input=max(0, total_in - cached - written),
            cached=cached,
            cache_write=written,
            output=usage.output_tokens or 0,  # includes reasoning tokens
        )


def estimate_cost(model: str, tokens: Tokens) -> Decimal:
    price = _price(model)
    if price is None:
        return Decimal(0)
    in_price, cached_price, out_price = price
    # Cache writes are billed as ordinary input here (no separate rate is listed).
    total = (
        (tokens.input + tokens.cache_write) * in_price
        + tokens.cached * cached_price
        + tokens.output * out_price
    ) / 1_000_000
    return Decimal(str(round(total, 6)))


def _price(model: str) -> tuple[float, float, float] | None:
    # The API reports dated snapshots (gpt-6.2-sol-2026-11-04); price them as their model.
    for name, price in sorted(PRICES.items(), key=lambda kv: -len(kv[0])):
        if model == name or model.startswith(f"{name}-"):
            return price
    return None


def refusal_of(response: Any) -> str | None:
    """The model's refusal text, if it declined (a `refusal` part in an output message)."""
    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", None) != "message":
            continue
        for part in getattr(item, "content", None) or []:
            if getattr(part, "type", None) == "refusal":
                return getattr(part, "refusal", "") or ""
    return None


def function_calls(response: Any) -> list[Any]:
    return [i for i in getattr(response, "output", None) or [] if i.type == "function_call"]


def output_items(response: Any) -> list[dict[str, Any]]:
    """The output items as plain dicts, ready to send back as input on the next turn.

    The SDK's parse helper adds `parsed` / `parsed_arguments`; the API does not know them.
    """
    items = []
    for item in getattr(response, "output", None) or []:
        data = item.model_dump(mode="json", exclude_none=True, by_alias=True)
        data.pop("parsed_arguments", None)
        for part in data.get("content", None) or []:
            if isinstance(part, dict):
                part.pop("parsed", None)
        items.append(data)
    return items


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
    """Call the model once and record the run. Raises AiFailed when there is no usable result.

    With `output_type`, the final answer must match it (structured outputs). A reply that
    calls tools instead is still a success: the caller runs the tools and calls again.
    """
    await check_available(db, org_id, settings)
    client = get_client(settings)
    request: dict[str, Any] = {
        "model": call.model,
        "instructions": call.instructions,
        "input": call.input,
        "max_output_tokens": call.max_tokens,
        "reasoning": {"effort": call.effort},
        "store": False,
    }
    if call.tools:
        request["tools"] = call.tools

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
    response: Any = None
    parsed: Any = None
    detail = "The AI service did not respond. Try again in a moment."
    try:
        if output_type is not None:
            response = await client.responses.parse(text_format=output_type, **request)
        else:
            response = await client.responses.create(**request)
    except openai.APIStatusError as exc:
        record.error_code = f"http_{exc.status_code}"
        record.request_id = exc.request_id
        log.warning("ai.call_failed", feature=call.feature, status=exc.status_code)
    except openai.APIConnectionError as exc:  # includes timeouts
        record.error_code = "timeout" if isinstance(exc, openai.APITimeoutError) else "network"
        log.warning("ai.call_failed", feature=call.feature, error=record.error_code)
    except (ValidationError, ValueError):
        record.status = AiRunStatus.INVALID_OUTPUT
        detail = "The AI reply was not in the expected format."
    record.latency_ms = int((time.monotonic() - started) * 1000)

    if response is not None:
        tokens = Tokens.of(response.usage)
        record.model_served = response.model
        record.request_id = getattr(response, "_request_id", None)
        record.input_tokens = tokens.input
        record.output_tokens = tokens.output
        record.cache_read_tokens = tokens.cached
        record.cache_write_tokens = tokens.cache_write
        record.cost_usd = estimate_cost(response.model, tokens)
        # Check how the reply ended before reading the content.
        reason = getattr(response.incomplete_details, "reason", None)
        if response.status == "incomplete" and reason == "content_filter":
            record.status = AiRunStatus.REFUSAL
            record.error_code = "refusal:content_filter"
            detail = "The AI declined this request."
        elif response.status == "incomplete":
            record.status = AiRunStatus.TRUNCATED
            record.error_code = reason
            detail = "The AI reply was too long and was cut off."
        elif response.status != "completed":
            record.error_code = f"status:{response.status}"
        elif refusal_of(response) is not None:
            record.status = AiRunStatus.REFUSAL
            record.error_code = "refusal"
            detail = "The AI declined this request."
        elif output_type is not None and not function_calls(response):
            parsed = getattr(response, "output_parsed", None)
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
    return Result(run=record, response=response, parsed=parsed)
