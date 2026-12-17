from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime

import structlog
from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect, status

from supportai.auth.deps import CurrentPrincipal
from supportai.core.schemas import ResponseModel
from supportai.realtime.hub import Realtime, Subscriber

log = structlog.get_logger(__name__)
router = APIRouter(tags=["Realtime"])

# Sockets are closed after this long; the client reconnects with a fresh ticket, which
# re-checks the session (so a disabled account stops receiving events).
MAX_CONNECTION_SECONDS = 15 * 60


class RealtimeTicket(ResponseModel):
    ticket: str
    expires_in: int


def get_realtime(request: Request) -> Realtime:
    return request.app.state.realtime


@router.post("/realtime/ticket", summary="Get a single-use ticket to open the live-updates socket")
async def staff_ticket(request: Request, principal: CurrentPrincipal) -> RealtimeTicket:
    raw = await get_realtime(request).issue_ticket(
        Subscriber(kind="staff", org_id=str(principal.org_id), user_id=str(principal.user_id))
    )
    return RealtimeTicket(ticket=raw, expires_in=30)


@router.websocket("/ws")
async def socket(websocket: WebSocket, ticket: str = "") -> None:
    settings = websocket.app.state.settings
    origin = websocket.headers.get("origin")
    if origin and origin not in settings.cors_origins:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    realtime: Realtime = websocket.app.state.realtime
    subscriber = await realtime.redeem_ticket(ticket)
    if subscriber is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    pubsub = realtime.redis.pubsub()
    await pubsub.subscribe(*subscriber.channels())
    started = datetime.now(UTC)

    async def forward() -> None:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message and message.get("type") == "message":
                data = message["data"]
                await websocket.send_text(data if isinstance(data, str) else data.decode())
            if (datetime.now(UTC) - started).total_seconds() > MAX_CONNECTION_SECONDS:
                await websocket.close(code=status.WS_1000_NORMAL_CLOSURE)
                return

    async def drain() -> None:
        # The client sends nothing meaningful; reading detects disconnects.
        while True:
            await websocket.receive_text()

    tasks = [asyncio.create_task(forward()), asyncio.create_task(drain())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                await task
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe()
            await pubsub.aclose()
