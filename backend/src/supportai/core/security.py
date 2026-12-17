"""Password hashing, access tokens and opaque tokens."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from supportai.core.config import Settings
from supportai.core.errors import unauthorized
from supportai.core.ids import uuid7

_hasher = PasswordHasher()  # Argon2id with the library's current recommended parameters
# Verifying against this hash when a user does not exist keeps login timing uniform.
_DUMMY_HASH = _hasher.hash("timing-equalizer-not-a-real-password")

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "supportai"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> tuple[bool, bool]:
    """Return (is_valid, needs_rehash)."""
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False
    if password_hash is None:
        return False, False
    return True, _hasher.check_needs_rehash(password_hash)


def new_opaque_token() -> str:
    """A random URL-safe token with 256 bits of entropy."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class AccessClaims:
    user_id: uuid.UUID
    org_id: uuid.UUID
    membership_id: uuid.UUID
    session_id: uuid.UUID  # refresh-token family
    role: str
    expires_at: datetime


def create_access_token(
    settings: Settings,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    session_id: uuid.UUID,
    role: str,
) -> tuple[str, datetime]:
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.access_token_ttl_minutes)
    payload = {
        "iss": JWT_ISSUER,
        "typ": "access",
        "sub": str(user_id),
        "org": str(org_id),
        "mid": str(membership_id),
        "sid": str(session_id),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid7()),
    }
    token = jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=JWT_ALGORITHM)
    return token, expires_at


def decode_access_token(settings: Settings, token: str) -> AccessClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["exp", "iat", "sub", "org", "mid", "sid", "typ"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise unauthorized("auth.token_expired", "Access token expired") from exc
    except jwt.PyJWTError as exc:
        raise unauthorized("auth.invalid_token", "Invalid access token") from exc
    if payload.get("typ") != "access":
        raise unauthorized("auth.invalid_token", "Invalid access token")
    try:
        return AccessClaims(
            user_id=uuid.UUID(payload["sub"]),
            org_id=uuid.UUID(payload["org"]),
            membership_id=uuid.UUID(payload["mid"]),
            session_id=uuid.UUID(payload["sid"]),
            role=str(payload.get("role", "")),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (ValueError, KeyError) as exc:
        raise unauthorized("auth.invalid_token", "Invalid access token") from exc


# --- Customer portal tokens ----------------------------------------------------------------------
# A separate token type: staff endpoints only accept typ="access", portal endpoints only
# typ="portal", so a customer session can never call staff APIs (and the reverse).


@dataclass(frozen=True, slots=True)
class PortalClaims:
    user_id: uuid.UUID
    org_id: uuid.UUID
    customer_id: uuid.UUID
    session_id: uuid.UUID


def create_portal_token(
    settings: Settings,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    customer_id: uuid.UUID,
    session_id: uuid.UUID,
) -> tuple[str, datetime]:
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.access_token_ttl_minutes)
    payload = {
        "iss": JWT_ISSUER,
        "typ": "portal",
        "sub": str(user_id),
        "org": str(org_id),
        "cid": str(customer_id),
        "sid": str(session_id),
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid7()),
    }
    token = jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=JWT_ALGORITHM)
    return token, expires_at


def decode_portal_token(settings: Settings, token: str) -> PortalClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["exp", "iat", "sub", "org", "cid", "sid", "typ"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise unauthorized("auth.token_expired", "Access token expired") from exc
    except jwt.PyJWTError as exc:
        raise unauthorized("auth.invalid_token", "Invalid access token") from exc
    if payload.get("typ") != "portal":
        raise unauthorized("auth.invalid_token", "Invalid access token")
    try:
        return PortalClaims(
            user_id=uuid.UUID(payload["sub"]),
            org_id=uuid.UUID(payload["org"]),
            customer_id=uuid.UUID(payload["cid"]),
            session_id=uuid.UUID(payload["sid"]),
        )
    except (ValueError, KeyError) as exc:
        raise unauthorized("auth.invalid_token", "Invalid access token") from exc
