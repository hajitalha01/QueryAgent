"""
Symmetric encryption for secrets stored in the QueryAgent database
(customer PostgreSQL passwords). Uses Fernet (AES-128-CBC + HMAC-SHA256).

ENCRYPTION_KEY may hold several comma separated keys: the first one encrypts,
all of them can decrypt. That makes key rotation possible without data loss.
"""

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import settings


class EncryptionError(Exception):
    """Raised when a secret cannot be encrypted or decrypted."""


class EncryptionNotConfigured(EncryptionError):
    """Raised when ENCRYPTION_KEY is missing or invalid."""


def _build_fernet(raw_keys: str | None) -> MultiFernet:
    keys = [key.strip() for key in (raw_keys or "").split(",") if key.strip()]

    if not keys:
        raise EncryptionNotConfigured(
            "ENCRYPTION_KEY is not configured on the server"
        )

    try:
        return MultiFernet([Fernet(key.encode()) for key in keys])
    except (ValueError, TypeError) as exc:
        raise EncryptionNotConfigured(
            "ENCRYPTION_KEY is not a valid Fernet key"
        ) from exc


def validate_encryption_key(raw_keys: str | None = None) -> None:
    """
    Raise EncryptionNotConfigured when the configured Fernet key(s) are
    missing or invalid. The exception message never contains the key itself.
    """
    _build_fernet(raw_keys if raw_keys is not None else settings.ENCRYPTION_KEY)


def encrypt_secret(plaintext: str, raw_keys: str | None = None) -> str:
    fernet = _build_fernet(raw_keys if raw_keys is not None else settings.ENCRYPTION_KEY)
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str, raw_keys: str | None = None) -> str:
    fernet = _build_fernet(raw_keys if raw_keys is not None else settings.ENCRYPTION_KEY)

    try:
        return fernet.decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise EncryptionError(
            "Stored secret cannot be decrypted with the configured key"
        ) from exc
