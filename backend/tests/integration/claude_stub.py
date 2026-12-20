"""A scripted stand-in for Claude that returns real SDK response types (tests only)."""

from __future__ import annotations

from typing import Any

from anthropic.types.beta import BetaMessage
from anthropic.types.beta.parsed_beta_message import ParsedBetaMessage, ParsedBetaTextBlock
from pydantic import BaseModel

USAGE = {
    "input_tokens": 1200,
    "output_tokens": 300,
    "cache_read_input_tokens": 0,
    "cache_creation_input_tokens": 0,
}


def message(
    content: list[dict[str, Any]], *, stop_reason: str = "end_turn", **extra
) -> BetaMessage:
    return BetaMessage.model_validate(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": USAGE,
            **extra,
        }
    )


def parsed(output: BaseModel) -> ParsedBetaMessage:
    block = ParsedBetaTextBlock.model_construct(
        type="text", text=output.model_dump_json(), citations=None, parsed_output=output
    )
    base = message([{"type": "text", "text": output.model_dump_json()}])
    return ParsedBetaMessage.model_construct(**{**dict(base), "content": [block]})


class FakeMessages:
    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.requests: list[dict[str, Any]] = []

    async def _next(self, kwargs: dict[str, Any]) -> Any:
        self.requests.append(kwargs)
        assert self.replies, "the test did not script a reply for this call"
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):  # builds the reply from the request it answers
            return reply(kwargs)
        return reply

    async def create(self, **kwargs: Any) -> Any:
        return await self._next(kwargs)

    async def parse(self, **kwargs: Any) -> Any:
        return await self._next(kwargs)


class FakeClaude:
    def __init__(self) -> None:
        self.messages = FakeMessages()
        self.beta = self
