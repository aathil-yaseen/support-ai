"""A scripted stand-in for OpenAI that returns real SDK response types (tests only).

`parse()` runs each scripted reply through the SDK's own response parser, so structured
outputs are parsed and validated exactly as `client.responses.parse` does it.
"""

from __future__ import annotations

import copy
import json
from itertools import count
from typing import Any

from openai.lib._parsing._responses import parse_response
from openai.types.responses import Response
from pydantic import BaseModel

MODEL = "gpt-6.2-sol-2026-11-04"
USAGE = {
    "input_tokens": 1200,
    "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
    "output_tokens": 300,
    "output_tokens_details": {"reasoning_tokens": 120},
    "total_tokens": 1500,
}
_ids = count(1)

# What a reasoning model returns before acting; it must be replayed with the next turn.
REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc-abc"}


def response(
    output: list[dict[str, Any]],
    *,
    status: str = "completed",
    incomplete: str | None = None,
) -> Response:
    return Response.model_validate(
        {
            "id": f"resp_{next(_ids)}",
            "object": "response",
            "created_at": 1766000000,
            "model": MODEL,
            "status": status,
            "incomplete_details": {"reason": incomplete} if incomplete else None,
            "output": output,
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            "usage": USAGE,
        }
    )


def say(text: str) -> dict[str, Any]:
    """An assistant output message."""
    return {
        "type": "message",
        "id": f"msg_{next(_ids)}",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def text(value: str) -> Response:
    return response([say(value)])


def structured(output: BaseModel | dict[str, Any]) -> Response:
    data = output.model_dump_json() if isinstance(output, BaseModel) else json.dumps(output)
    return response([REASONING, say(data)])


def refusal(reason: str = "I can't help with that.") -> Response:
    return response(
        [
            {
                "type": "message",
                "id": f"msg_{next(_ids)}",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "refusal", "refusal": reason}],
            }
        ]
    )


def call(name: str, args: dict[str, Any], call_id: str = "call_1") -> dict[str, Any]:
    return {
        "type": "function_call",
        "id": f"fc_{next(_ids)}",
        "call_id": call_id,
        "name": name,
        "arguments": json.dumps(args),
        "status": "completed",
    }


def calls(*items: dict[str, Any]) -> Response:
    return response([REASONING, *items])


class FakeResponses:
    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.requests: list[dict[str, Any]] = []

    async def _next(self, kwargs: dict[str, Any]) -> Any:
        # Keep a deep copy: the caller keeps mutating its history list.
        self.requests.append(copy.deepcopy(kwargs))
        assert self.replies, "the test did not script a reply for this call"
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):  # builds the reply from the request it answers
            reply = reply(self.requests[-1])
        return reply

    async def create(self, **kwargs: Any) -> Any:
        return await self._next(kwargs)

    async def parse(self, **kwargs: Any) -> Any:
        reply = await self._next(kwargs)
        return parse_response(
            text_format=kwargs["text_format"], input_tools=kwargs.get("tools"), response=reply
        )


class FakeOpenAI:
    def __init__(self) -> None:
        self.responses = FakeResponses()
