"""
Forgot-password logic (OTP request, verification and password reset).

Pure database logic, no HTTP. The API layer decides what to tell the client;
this module only enforces the rules:

* OTP expires after OTP_EXPIRE_MINUTES
* only OTP_MAX_ATTEMPTS wrong guesses, then the code is dead
* a new code cannot be requested for OTP_RESEND_COOLDOWN_SECONDS
* at most OTP_MAX_REQUESTS_PER_HOUR codes per account per hour
* requesting a new code invalidates every older code and reset token
* a code works once; the reset token it produces works once
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.otp import (
    generate_otp,
    generate_reset_token,
    hash_otp,
    hash_reset_token,
    verify_otp_hash,
)
from app.models.password_reset_otp import PasswordResetOTP
from app.models.user import User


def _now() -> datetime:
    return datetime.now(timezone.utc)


def find_user_by_identifier(db: Session, identifier: str) -> User | None:
    """Look an account up by email or username."""
    value = identifier.strip().lower()

    if not value:
        return None

    if "@" in value:
        return db.scalar(select(User).where(User.email == value))

    return db.scalar(select(User).where(User.username == value))


def purge_old_records(db: Session) -> None:
    """Delete finished reset records older than one day."""
    db.execute(
        delete(PasswordResetOTP).where(
            PasswordResetOTP.created_at < _now() - timedelta(days=1)
        )
    )
    db.commit()


def invalidate_active_records(db: Session, user_id) -> None:
    """Kill every unused code and every unused reset token of this user."""
    now = _now()

    db.execute(
        update(PasswordResetOTP)
        .where(
            PasswordResetOTP.user_id == user_id,
            PasswordResetOTP.consumed_at.is_(None)
        )
        .values(consumed_at=now)
    )

    db.execute(
        update(PasswordResetOTP)
        .where(
            PasswordResetOTP.user_id == user_id,
            PasswordResetOTP.reset_token_hash.is_not(None),
            PasswordResetOTP.reset_used_at.is_(None)
        )
        .values(reset_used_at=now)
    )


def request_otp(db: Session, user: User) -> str | None:
    """
    Create a new OTP for the user and return the clear-text code so it can be
    emailed. Returns None when the request is throttled (cooldown or hourly
    limit); nothing is created in that case.
    """
    now = _now()

    latest_created = db.scalar(
        select(func.max(PasswordResetOTP.created_at)).where(
            PasswordResetOTP.user_id == user.id
        )
    )

    if latest_created is not None:
        if latest_created.tzinfo is None:
            latest_created = latest_created.replace(tzinfo=timezone.utc)

        if now - latest_created < timedelta(
            seconds=settings.OTP_RESEND_COOLDOWN_SECONDS
        ):
            return None

    sent_last_hour = db.scalar(
        select(func.count())
        .select_from(PasswordResetOTP)
        .where(
            PasswordResetOTP.user_id == user.id,
            PasswordResetOTP.created_at > now - timedelta(hours=1)
        )
    ) or 0

    if sent_last_hour >= settings.OTP_MAX_REQUESTS_PER_HOUR:
        return None

    invalidate_active_records(db, user.id)

    otp = generate_otp()

    db.add(
        PasswordResetOTP(
            user_id=user.id,
            otp_hash=hash_otp(otp, str(user.id)),
            expires_at=now + timedelta(minutes=settings.OTP_EXPIRE_MINUTES),
            created_at=now
        )
    )
    db.commit()

    return otp


def verify_otp(db: Session, user: User, otp: str) -> str | None:
    """
    Check a code. On success the code is consumed and a one-time reset token
    is returned; on any failure None is returned (the caller must not say why).
    """
    now = _now()

    record = db.scalar(
        select(PasswordResetOTP)
        .where(
            PasswordResetOTP.user_id == user.id,
            PasswordResetOTP.consumed_at.is_(None),
            PasswordResetOTP.expires_at > now
        )
        .order_by(PasswordResetOTP.created_at.desc())
        .limit(1)
        .with_for_update()
    )

    if record is None:
        return None

    if record.attempts >= settings.OTP_MAX_ATTEMPTS:
        record.consumed_at = now
        db.commit()
        return None

    # Count the attempt before comparing, so it is saved even on failure
    record.attempts += 1

    if not verify_otp_hash(otp, str(user.id), record.otp_hash):
        if record.attempts >= settings.OTP_MAX_ATTEMPTS:
            record.consumed_at = now

        db.commit()
        return None

    reset_token = generate_reset_token()

    record.consumed_at = now
    record.reset_token_hash = hash_reset_token(reset_token, str(user.id))
    record.reset_token_expires_at = now + timedelta(
        minutes=settings.RESET_TOKEN_EXPIRE_MINUTES
    )
    db.commit()

    return reset_token


def reset_password(
    db: Session,
    user: User,
    reset_token: str,
    new_password_hash: str
) -> bool:
    """Set a new password if the one-time reset token is valid."""
    now = _now()

    record = db.scalar(
        select(PasswordResetOTP)
        .where(
            PasswordResetOTP.user_id == user.id,
            PasswordResetOTP.consumed_at.is_not(None),
            PasswordResetOTP.reset_token_hash == hash_reset_token(
                reset_token, str(user.id)
            ),
            PasswordResetOTP.reset_used_at.is_(None),
            PasswordResetOTP.reset_token_expires_at > now
        )
        .limit(1)
        .with_for_update()
    )

    if record is None:
        return False

    user.password_hash = new_password_hash
    record.reset_used_at = now

    # Nothing from this or any older request may be used again
    invalidate_active_records(db, user.id)
    db.commit()

    return True
