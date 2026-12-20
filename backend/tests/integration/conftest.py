from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fakeredis import FakeAsyncRedis
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from supportai.ai import gateway
from supportai.core.config import get_settings
from supportai.main import create_app
from supportai.notifications.email import MemoryEmailBackend

from .claude_stub import FakeClaude

BACKEND_DIR = Path(__file__).resolve().parents[2]
CSRF = {"X-Requested-With": "supportai"}

pytestmark = pytest.mark.integration


def _alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = get_settings().migration_database_url
    return cfg


@pytest.fixture(scope="session")
async def migrated_db() -> AsyncIterator[None]:
    cfg = _alembic_config()
    await asyncio.to_thread(command.downgrade, cfg, "base")
    await asyncio.to_thread(command.upgrade, cfg, "head")
    yield


@pytest.fixture(scope="session")
async def owner_engine(migrated_db):
    engine = create_async_engine(get_settings().migration_database_url)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
async def app(migrated_db):
    redis = FakeAsyncRedis(decode_responses=True)
    application = create_app(get_settings(), redis_client=redis)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture(autouse=True)
async def _clean_state(owner_engine, app):
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE audit_logs, auth_tokens, refresh_tokens, invitations, memberships, "
                "organizations, users CASCADE"
            )
        )
    await app.state.redis.flushall()
    MemoryEmailBackend.outbox.clear()
    yield


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def new_client(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@dataclass
class Session:
    client: AsyncClient
    token: str
    body: dict

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    @property
    def org_id(self) -> str:
        return self.body["organization"]["id"]


STRONG_PASSWORD = "correct-horse-battery-staple"


async def register(
    client: AsyncClient, email: str, org: str = "Acme Support", name: str = "Owner Person"
) -> Session:
    res = await client.post(
        "/api/v1/auth/register",
        json={"name": name, "email": email, "password": STRONG_PASSWORD, "organization_name": org},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    return Session(client=client, token=body["access_token"], body=body)


def last_email_link(pattern: str) -> str:
    assert MemoryEmailBackend.outbox, "no email was sent"
    match = re.search(pattern, MemoryEmailBackend.outbox[-1].text)
    assert match, MemoryEmailBackend.outbox[-1].text
    return match.group(1)


@pytest.fixture
def claude(monkeypatch):
    """AI configured, with a scripted Claude."""
    fake = FakeClaude()
    monkeypatch.setattr(get_settings(), "anthropic_api_key", SecretStr("test-key"))
    gateway.install_client(fake)  # type: ignore[arg-type]
    yield fake.messages
    gateway.install_client(None)
