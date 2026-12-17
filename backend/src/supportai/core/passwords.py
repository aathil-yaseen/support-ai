"""Password policy: length-based (NIST SP 800-63B style) plus a common-password block list."""

from __future__ import annotations

from supportai.core.errors import AppError

MIN_LENGTH = 10
MAX_LENGTH = 128

# A short list of the most frequently breached passwords that meet the length rule.
_COMMON = {
    "1234567890",
    "12345678910",
    "0123456789",
    "qwertyuiop",
    "password12",
    "password123",
    "password1234",
    "passw0rd123",
    "iloveyou123",
    "1q2w3e4r5t",
    "qwerty1234",
    "qwerty12345",
    "abcdefghij",
    "abc1234567",
    "welcome123",
    "letmein123",
    "admin12345",
    "administrator",
    "changeme123",
    "1111111111",
    "0000000000",
    "aaaaaaaaaa",
    "supportai123",
}


def check_password_policy(password: str, *, email: str | None = None) -> None:
    errors: list[str] = []
    if len(password) < MIN_LENGTH:
        errors.append(f"Use at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        errors.append(f"Use at most {MAX_LENGTH} characters.")
    lowered = password.lower()
    if lowered in _COMMON or len(set(lowered)) <= 2:
        errors.append("This password is too common. Choose something harder to guess.")
    if email and lowered == email.lower():
        errors.append("The password cannot be your email address.")
    if errors:
        raise AppError(
            422,
            "auth.weak_password",
            "Password does not meet the requirements",
            errors=[{"field": "password", "message": m} for m in errors],
        )
