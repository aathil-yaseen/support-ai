"""Live updates over WebSocket, fanned out through Redis pub/sub.

Any API replica (or the worker) publishes an event to a channel; every replica forwards it to
its connected sockets on that channel. Events carry ids and short labels only: clients refetch
the data through the normal, permission-checked API.

Channels:
    org:{org_id}:staff                  every staff member of a workspace
    org:{org_id}:customer:{customer_id} one customer's portal sessions
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from redis.asyncio import Redis

TICKET_TTL_SECONDS = 30


def staff_channel(org_id: uuid.UUID) -> str:
    return f"org:{org_id}:staff"


def customer_channel(org_id: uuid.UUID, customer_id: uuid.UUID) -> str:
    return f"org:{org_id}:customer:{customer_id}"


@dataclass(frozen=True, slots=True)
class Subscriber:
    """Who a socket belongs to; decides which channels it may listen on."""

    kind: Literal["staff", "customer"]
    org_id: str
    user_id: str
    customer_id: str | None = None

    def channels(self) -> list[str]:
        org = uuid.UUID(self.org_id)
        if self.kind == "staff":
            return [staff_channel(org)]
        assert self.customer_id is not None
        return [customer_channel(org, uuid.UUID(self.customer_id))]


class Realtime:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def publish(self, channel: str, type_: str, data: dict[str, Any]) -> None:
        envelope = {"type": type_, "data": data, "ts": datetime.now(UTC).isoformat()}
        await self.redis.publish(channel, json.dumps(envelope, default=str))

    # A single-use, short-lived ticket lets the browser open a socket without putting the
    # access token in a URL (URLs end up in logs).
    async def issue_ticket(self, subscriber: Subscriber) -> str:
        raw = secrets.token_urlsafe(32)
        await self.redis.set(self._key(raw), json.dumps(asdict(subscriber)), ex=TICKET_TTL_SECONDS)
        return raw

    async def redeem_ticket(self, raw: str) -> Subscriber | None:
        if not raw or len(raw) > 100:
            return None
        value = await self.redis.getdel(self._key(raw))
        return Subscriber(**json.loads(value)) if value else None

    @staticmethod
    def _key(raw: str) -> str:
        return "rt:ticket:" + hashlib.sha256(raw.encode()).hexdigest()
