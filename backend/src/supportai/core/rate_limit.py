"""Fixed-window rate limiting on Redis."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Request
from redis.asyncio import Redis

from supportai.core.config import Settings
from supportai.core.errors import AppError


def client_ip(request: Request, settings: Settings) -> str:
    """The caller's IP address.

    With TRUST_FORWARDED_FOR, the rightmost X-Forwarded-For entry is used: the one appended by
    the reverse proxy directly in front of the app. Earlier entries are client-supplied and can
    be forged. Enable it only behind a proxy that appends the real client address (nginx with
    $proxy_add_x_forwarded_for, Caddy, cloud load balancers). The Next.js proxy alone does not:
    it passes a client-sent header through unchanged.
    """
    if settings.trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            entries = [part.strip() for part in forwarded.split(",") if part.strip()]
            if entries:
                return entries[-1]
    return request.client.host if request.client else "unknown"


class RateLimiter:
    def __init__(self, redis: Redis, *, enabled: bool = True, prefix: str = "rl") -> None:
        self.redis = redis
        self.enabled = enabled
        self.prefix = prefix

    async def hit(self, bucket: str, key: str, *, limit: int, window_seconds: int) -> None:
        """Count one request; raise 429 when the limit for the current window is exceeded."""
        if not self.enabled:
            return
        redis_key = f"{self.prefix}:{bucket}:{key}"
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_seconds, nx=True)
            pipe.ttl(redis_key)
            count, _, ttl = await pipe.execute()
        if int(count) > limit:
            retry_after = max(int(ttl), 1)
            raise AppError(
                429,
                "rate_limited",
                "Too many requests",
                f"Try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)},
            )

    async def reset(self, bucket: str, key: str) -> None:
        await self.redis.delete(f"{self.prefix}:{bucket}:{key}")


def limit_by_ip(
    bucket: str, *, limit: int, window_seconds: int
) -> Callable[[Request], Awaitable[None]]:
    """FastAPI dependency that rate-limits a route per client IP."""

    async def dependency(request: Request) -> None:
        limiter: RateLimiter = request.app.state.rate_limiter
        settings: Settings = request.app.state.settings
        await limiter.hit(
            bucket, client_ip(request, settings), limit=limit, window_seconds=window_seconds
        )

    return dependency
