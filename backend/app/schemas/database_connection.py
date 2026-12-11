import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

HOST_PATTERN = re.compile(r"^[A-Za-z0-9._:\-\[\]]+$")

# require = encrypted but does NOT verify the server certificate.
# verify-ca / verify-full = encrypted and certificate-verified.
SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Invalid characters")

    return value


class _ConnectionFields(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=5432, ge=1, le=65535)
    database_name: str = Field(min_length=1, max_length=255)
    username: str = Field(min_length=1, max_length=255)
    ssl_mode: SslMode = "verify-full"

    @field_validator("host")
    @classmethod
    def clean_host(cls, value: str) -> str:
        value = value.strip()

        if not HOST_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid host name or IP address")

        return value

    @field_validator("database_name", "username")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = _no_nul(value.strip())

        if not value:
            raise ValueError("This field is required")

        return value


class DatabaseConnectionSave(_ConnectionFields):
    name: str = Field(min_length=1, max_length=150)
    db_type: Literal["postgresql"] = "postgresql"
    # Required when creating; optional when updating (keeps the stored password)
    password: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = _no_nul(value.strip())

        if not value:
            raise ValueError("Enter a connection name")

        return value

    @field_validator("password")
    @classmethod
    def clean_password(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None

        return _no_nul(value)


class DatabaseConnectionTestRequest(BaseModel):
    """Every field is optional: missing ones fall back to the saved connection."""

    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    database_name: str | None = Field(default=None, max_length=255)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=1000)
    ssl_mode: SslMode | None = None

    @field_validator("host")
    @classmethod
    def clean_host(cls, value: str | None) -> str | None:
        if value is None:
            return None

        value = value.strip()

        if not HOST_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid host name or IP address")

        return value

    @field_validator("database_name", "username", "password")
    @classmethod
    def clean_text(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None

        return _no_nul(value)


class DatabaseConnectionResponse(BaseModel):
    """Never contains the password."""

    id: str
    company_id: str
    name: str
    db_type: str
    host: str
    port: int
    database_name: str
    username: str
    ssl_mode: str
    has_password: bool = True
    last_tested_at: datetime | None = None
    last_test_ok: bool | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DatabaseConnectionTestResponse(BaseModel):
    success: bool
    message: str
    server_version: str | None = None
