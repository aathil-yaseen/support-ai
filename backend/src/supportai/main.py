"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text
from taskiq import InMemoryBroker

from supportai.ai.chat_router import portal_router as chat_portal_router
from supportai.ai.chat_router import staff_router as chat_staff_router
from supportai.ai.router import router as ai_router
from supportai.analytics.router import router as analytics_router
from supportai.audit.router import router as audit_router
from supportai.auth.router import router as auth_router
from supportai.core.config import Settings, get_settings
from supportai.core.db import Database
from supportai.core.errors import install_error_handlers
from supportai.core.logging import RequestContextMiddleware, configure_logging
from supportai.core.rate_limit import RateLimiter
from supportai.customers.router import router as customers_router
from supportai.files.router import router as files_router
from supportai.files.storage import LocalStorage
from supportai.knowledge.router import router as knowledge_router
from supportai.orgs.router import router as orgs_router
from supportai.portal.router import router as portal_router
from supportai.realtime.hub import Realtime
from supportai.realtime.router import router as realtime_router
from supportai.tickets.router import router as tickets_router
from supportai.tickets.router import sla_router
from supportai.worker import context as worker_context
from supportai.worker.broker import broker

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None, *, redis_client: Redis | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = Database(settings.database_url)
        redis = redis_client or Redis.from_url(settings.redis_url, decode_responses=True)
        app.state.settings = settings
        app.state.db = db
        app.state.redis = redis
        app.state.rate_limiter = RateLimiter(redis, enabled=settings.rate_limit_enabled)
        app.state.storage = LocalStorage(settings.file_storage_dir)
        app.state.realtime = Realtime(redis)
        if isinstance(broker, InMemoryBroker):
            # Tasks run in this process: let them share the app's connections.
            worker_context.install(
                worker_context.WorkerResources(
                    db=db, realtime=app.state.realtime, storage=app.state.storage
                )
            )
        if not broker.is_worker_process:
            await broker.startup()
        try:
            yield
        finally:
            if not broker.is_worker_process:
                await broker.shutdown()
            if redis_client is None:
                await redis.aclose()
            await db.dispose()

    app = FastAPI(
        title="SupportAI API",
        version="0.2.0",
        description="AI-powered customer support and ticket management.",
        lifespan=lifespan,
        docs_url="/api/docs" if settings.docs_enabled else None,
        redoc_url="/api/redoc" if settings.docs_enabled else None,
        openapi_url="/api/openapi.json" if settings.docs_enabled else None,
        swagger_ui_oauth2_redirect_url=None,
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Requested-With", "Idempotency-Key"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(auth_router)
    api.include_router(orgs_router)
    api.include_router(audit_router)
    api.include_router(customers_router)
    api.include_router(tickets_router)
    api.include_router(files_router)
    api.include_router(sla_router)
    api.include_router(portal_router)
    api.include_router(realtime_router)
    api.include_router(knowledge_router)
    api.include_router(ai_router)
    api.include_router(chat_portal_router)
    api.include_router(chat_staff_router)
    api.include_router(analytics_router)
    app.include_router(api)

    @app.get("/health/live", tags=["Health"], include_in_schema=False)
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Health"], include_in_schema=False)
    async def ready(request: Request) -> JSONResponse:
        checks: dict[str, str] = {}
        try:
            async with request.app.state.db.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "error"
        try:
            await request.app.state.redis.ping()
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "error"
        healthy = all(v == "ok" for v in checks.values())
        return JSONResponse(
            {"status": "ok" if healthy else "degraded", "checks": checks},
            status_code=200 if healthy else 503,
        )

    return app


app = create_app()
