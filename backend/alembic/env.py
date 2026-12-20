"""Alembic environment: runs migrations as the schema owner (MIGRATION_DATABASE_URL)."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from supportai.ai import models as _ai_models  # noqa: F401  (register tables)
from supportai.audit import models as _audit_models  # noqa: F401
from supportai.auth import models as _auth_models  # noqa: F401
from supportai.core.config import get_settings
from supportai.core.db import Base
from supportai.customers import models as _customer_models  # noqa: F401
from supportai.files import models as _file_models  # noqa: F401
from supportai.knowledge import models as _knowledge_models  # noqa: F401
from supportai.orgs import models as _org_models  # noqa: F401
from supportai.tickets import models as _ticket_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    return config.attributes.get("database_url") or get_settings().migration_database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
