"""
Helpers for one-time passwords and reset tokens.

Codes and tokens are never stored in clear text. They are stored as an
HMAC-SHA256 keyed with the server SECRET_KEY, so a leaked table is useless
without the key, and comparisons are constant-time.
"""

import hashlib
import hmac
import secrets
import string

from app.core.config import settings


def generate_otp(length: int | None = None) -> str:
    size = length or settings.OTP_LENGTH
    return "".join(secrets.choice(string.digits) for _ in range(size))


def generate_reset_token() -> str:
    return secrets.token_urlsafe(32)


def _digest(purpose: str, *parts: str, secret: str | None = None) -> str:
    key = (secret or settings.SECRET_KEY).encode("utf-8")
    message = ":".join((purpose, *parts)).encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def hash_otp(otp: str, user_id: str, secret: str | None = None) -> str:
    return _digest("otp", str(user_id), otp, secret=secret)


def verify_otp_hash(
    otp: str,
    user_id: str,
    expected_hash: str,
    secret: str | None = None
) -> bool:
    return hmac.compare_digest(
        hash_otp(otp, user_id, secret=secret),
        expected_hash
    )


def hash_reset_token(token: str, user_id: str, secret: str | None = None) -> str:
    return _digest("reset", str(user_id), token, secret=secret)
