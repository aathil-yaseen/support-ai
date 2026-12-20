from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

import pytest
from fakeredis import FakeAsyncRedis
from pydantic import SecretStr

from supportai.core.config import Settings
from supportai.core.errors import AppError
from supportai.core.ids import uuid7
from supportai.core.passwords import check_password_policy
from supportai.core.permissions import GRANTABLE_ROLES, Permission, StaffRole, permissions_for
from supportai.core.rate_limit import RateLimiter
from supportai.core.schemas import decode_cursor, encode_cursor
from supportai.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_token,
    new_opaque_token,
    verify_password,
)


def test_uuid7_is_version_7_and_time_ordered():
    first = uuid7()
    time.sleep(0.002)
    second = uuid7()
    assert first.version == 7
    assert first < second


def test_password_hash_roundtrip():
    hashed = hash_password("a-very-good-passphrase")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "a-very-good-passphrase") == (True, False)
    assert verify_password(hashed, "wrong")[0] is False
    assert verify_password(None, "anything")[0] is False


def test_opaque_tokens_are_random_and_hashed():
    a, b = new_opaque_token(), new_opaque_token()
    assert a != b and len(a) >= 43
    assert hash_token(a) == hash_token(a) and len(hash_token(a)) == 64


def test_access_token_roundtrip_and_tampering():
    settings = Settings(app_env="test")
    ids = {k: uuid.uuid4() for k in ("user_id", "org_id", "membership_id", "session_id")}
    token, expires = create_access_token(settings, role="AGENT", **ids)
    claims = decode_access_token(settings, token)
    assert claims.user_id == ids["user_id"] and claims.role == "AGENT"
    assert claims.expires_at == expires.replace(microsecond=0)

    other = Settings(app_env="test", jwt_secret=SecretStr("another-secret-that-is-long-enough-123"))
    with pytest.raises(AppError) as exc:
        decode_access_token(other, token)
    assert exc.value.status == 401


def test_production_refuses_default_secret():
    prod = {
        "app_env": "production",
        "email_backend": "smtp",
        "cookie_secure": True,
        "embedding_backend": "fastembed",
    }
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(**prod)
    with pytest.raises(ValueError, match="memory"):
        Settings(**{**prod, "email_backend": "memory", "jwt_secret": SecretStr("x" * 40)})
    with pytest.raises(ValueError, match="EMBEDDING_BACKEND"):
        Settings(**{**prod, "embedding_backend": "hashing", "jwt_secret": SecretStr("x" * 40)})
    Settings(**prod, jwt_secret=SecretStr("x" * 40))


@pytest.mark.parametrize(
    ("password", "ok"),
    [
        ("password123", False),
        ("aaaaaaaaaaaa", False),
        ("short", False),
        ("tide-pool-lantern-42", True),
    ],
)
def test_password_policy(password, ok):
    if ok:
        check_password_policy(password)
    else:
        with pytest.raises(AppError):
            check_password_policy(password)


def test_password_cannot_equal_email():
    with pytest.raises(AppError):
        check_password_policy("someone@example.com", email="someone@example.com")


def test_role_permission_table():
    assert Permission.MEMBERS_INVITE in permissions_for(StaffRole.ADMIN)
    assert Permission.MEMBERS_INVITE not in permissions_for(StaffRole.AGENT)
    assert Permission.AUDIT_READ not in permissions_for(StaffRole.AGENT)
    assert StaffRole.OWNER not in GRANTABLE_ROLES[StaffRole.OWNER]
    assert GRANTABLE_ROLES[StaffRole.AGENT] == frozenset()


def test_cursor_roundtrip_and_garbage():
    now = datetime.now(UTC)
    row_id = uuid7()
    assert decode_cursor(encode_cursor(now, row_id)) == (now, row_id)
    with pytest.raises(AppError):
        decode_cursor("not-a-cursor")


async def test_rate_limiter_blocks_after_limit():
    limiter = RateLimiter(FakeAsyncRedis(decode_responses=True))
    for _ in range(3):
        await limiter.hit("t", "k", limit=3, window_seconds=60)
    with pytest.raises(AppError) as exc:
        await limiter.hit("t", "k", limit=3, window_seconds=60)
    assert exc.value.status == 429
    assert exc.value.headers and int(exc.value.headers["Retry-After"]) > 0
    await limiter.reset("t", "k")
    await limiter.hit("t", "k", limit=3, window_seconds=60)


def test_client_ip_ignores_forged_forwarded_entries():
    from starlette.requests import Request

    from supportai.core.rate_limit import client_ip

    scope = {
        "type": "http",
        "headers": [(b"x-forwarded-for", b"6.6.6.6, 203.0.113.7")],
        "client": ("10.0.0.2", 1234),
    }
    request = Request(scope)
    assert client_ip(request, Settings(app_env="test")) == "10.0.0.2"
    assert client_ip(request, Settings(app_env="test", trust_forwarded_for=True)) == "203.0.113.7"
