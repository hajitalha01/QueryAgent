"""Encryption configuration tests.

These tests never touch a real customer database. They verify that Fernet
keys are validated, that missing/invalid keys fail safely without echoing the
key, and that existing ciphertext remains readable during key rotation.
"""
import logging

import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.core.crypto import (
    EncryptionNotConfigured,
    decrypt_secret,
    encrypt_secret,
    validate_encryption_key,
)
from app.main import validate_encryption_configuration


def test_valid_key_round_trip(monkeypatch):
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", Fernet.generate_key().decode())

    validate_encryption_key()

    token = encrypt_secret("dbpass")
    assert token != "dbpass"
    assert decrypt_secret(token) == "dbpass"


def test_missing_key_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "")

    with pytest.raises(EncryptionNotConfigured):
        validate_encryption_key()

    with pytest.raises(EncryptionNotConfigured):
        encrypt_secret("dbpass")


def test_invalid_key_is_rejected_without_echoing_it(monkeypatch):
    invalid_key = "this-is-not-a-valid-fernet-key"
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", invalid_key)

    with pytest.raises(EncryptionNotConfigured) as exc_info:
        validate_encryption_key()

    assert invalid_key not in str(exc_info.value)

    with pytest.raises(EncryptionNotConfigured):
        encrypt_secret("dbpass")


def test_existing_ciphertext_survives_key_rotation(monkeypatch):
    old_key = Fernet.generate_key().decode()
    new_key = Fernet.generate_key().decode()

    token = encrypt_secret("dbpass", raw_keys=old_key)
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", f"{new_key},{old_key}")

    assert decrypt_secret(token) == "dbpass"
    assert decrypt_secret(encrypt_secret("dbpass")) == "dbpass"


def test_production_startup_rejects_missing_key(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "")

    with pytest.raises(RuntimeError) as exc_info:
        validate_encryption_configuration()

    message = str(exc_info.value)
    assert "ENCRYPTION_KEY" in message
    assert "Fernet" in message


def test_production_startup_rejects_invalid_key_without_echoing_it(monkeypatch):
    invalid_key = "not-a-valid-fernet-key"
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", invalid_key)

    with pytest.raises(RuntimeError) as exc_info:
        validate_encryption_configuration()

    assert invalid_key not in str(exc_info.value)


def test_development_warns_without_logging_the_key(monkeypatch, caplog):
    invalid_key = "not-a-valid-fernet-key"
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", invalid_key)

    with caplog.at_level(logging.WARNING, logger="queryagent"):
        validate_encryption_configuration()

    assert "ENCRYPTION_KEY" in caplog.text
    assert invalid_key not in caplog.text
