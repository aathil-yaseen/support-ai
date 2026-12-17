"""Test configuration.

Unit tests need nothing external. Integration tests need PostgreSQL (see
infra/local/setup_local_db.sql); Redis is replaced by fakeredis and the task broker runs tasks
in-process, so no Redis server is needed for tests.
"""

from __future__ import annotations

import os
import tempfile

# Must be set before any supportai module reads settings.
os.environ["APP_ENV"] = "test"
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://supportai_app:supportai_app_local@localhost:5432/supportai_v2_test",
)
os.environ.setdefault(
    "MIGRATION_DATABASE_URL",
    "postgresql+asyncpg://supportai_owner:supportai_owner_local@localhost:5432/supportai_v2_test",
)
os.environ["EMAIL_BACKEND"] = "memory"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["REFRESH_REUSE_GRACE_SECONDS"] = "0"
os.environ["FILE_STORAGE_DIR"] = tempfile.mkdtemp(prefix="supportai-files-")
