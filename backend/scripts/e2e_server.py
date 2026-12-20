"""Run the real API for end-to-end tests, with no Redis server and no mail server.

Test-only: APP_ENV=test runs background tasks in-process, Redis is replaced by fakeredis, and
emails are kept in memory. A route that exists only in this launcher, GET /__e2e/emails?to=,
returns them so tests and the demo seed can follow links. The database is real: by default the
local test database, which is reset (all migrations down and up) on every start.

    uv run python scripts/e2e_server.py          # port 8020, or E2E_API_PORT
"""

from __future__ import annotations

import os

os.environ.setdefault("APP_ENV", "test")
os.environ["EMAIL_BACKEND"] = "memory"
os.environ.setdefault("WEB_BASE_URL", "http://localhost:3100")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://supportai_app:supportai_app_local@localhost:5432/supportai_v2_test",
)
os.environ.setdefault(
    "MIGRATION_DATABASE_URL",
    "postgresql+asyncpg://supportai_owner:supportai_owner_local@localhost:5432/supportai_v2_test",
)

from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from fakeredis import FakeAsyncRedis

from supportai.core.config import get_settings
from supportai.main import create_app
from supportai.notifications.email import MemoryEmailBackend

if get_settings().app_env != "test":
    raise SystemExit("e2e_server.py is for tests only (APP_ENV must be test)")


def reset_database() -> None:
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    cfg.attributes["database_url"] = get_settings().migration_database_url
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


app = create_app(redis_client=FakeAsyncRedis(decode_responses=True))


@app.get("/__e2e/emails", include_in_schema=False)
async def emails(to: str) -> list[dict[str, str]]:
    return [{"subject": m.subject, "text": m.text} for m in MemoryEmailBackend.outbox if m.to == to]


if __name__ == "__main__":
    reset_database()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("E2E_API_PORT", "8020")))
