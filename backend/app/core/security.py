
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

from app.core.config import settings


# Password hashing
password_hash = PasswordHash.recommended()

# JWT configuration
ALGORITHM = "HS256"


# -------------------------
# HASH PASSWORD
# -------------------------

def hash_password(password: str) -> str:
    return password_hash.hash(password)


# -------------------------
# VERIFY PASSWORD
# -------------------------

def verify_password(
    plain_password: str,
    hashed_password: str
) -> bool:
    return password_hash.verify(
        plain_password,
        hashed_password
    )


# -------------------------
# CREATE ACCESS TOKEN
# -------------------------

def create_access_token(
    user_id: str,
    expires_minutes: int | None = None
) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=(
            expires_minutes
            if expires_minutes is not None
            else settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )
    )

    payload = {
        "sub": user_id,
        "exp": expires_at
    }

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=ALGORITHM
    )


# -------------------------
# DECODE ACCESS TOKEN
# -------------------------

def decode_access_token(token: str) -> dict:
    return jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[ALGORITHM]
    )
