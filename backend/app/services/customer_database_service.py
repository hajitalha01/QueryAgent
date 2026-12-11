"""
Reusable, secure access to a customer's PostgreSQL database.

The decrypted password never leaves this module. Callers receive either a
short-lived psycopg connection (internal services) or query results/read-only
metadata (future chatbot services).
"""

import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import psycopg
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine, URL
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.crypto import (
    EncryptionError,
    EncryptionNotConfigured,
    decrypt_secret
)
from app.models.company import Company
from app.models.database_connection import DatabaseConnection
from app.services.db_connection_service import (
    ConnectionTestError,
    customer_connect_kwargs,
    friendly_connection_error
)

logger = logging.getLogger("queryagent.customerdb")


class CustomerDatabaseError(Exception):
    """Base class for customer-database errors with safe messages."""


class CustomerDatabaseAccessError(CustomerDatabaseError):
    """The connection is missing or not owned by the requesting user."""


class CustomerDatabaseConnectionError(CustomerDatabaseError):
    """The customer database could not be opened safely."""


class CustomerDatabaseQueryError(CustomerDatabaseError):
    """The customer database rejected a read-only query."""


@dataclass(frozen=True)
class ReadOnlyQueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    row_count: int
    truncated: bool


def get_authorized_database_connection(
    db: Session,
    connection_id: object,
    user_id: object
) -> DatabaseConnection:
    """
    Return a connection only when its company belongs to the user.

    A connection owned by someone else is indistinguishable from a missing one.
    """
    connection = db.scalar(
        select(DatabaseConnection)
        .join(Company, DatabaseConnection.company_id == Company.id)
        .where(
            DatabaseConnection.id == connection_id,
            Company.owner_user_id == user_id
        )
    )

    if connection is None:
        raise CustomerDatabaseAccessError("Database connection not found")

    return connection


def _decrypt_password(connection: DatabaseConnection) -> str:
    try:
        return decrypt_secret(connection.password_encrypted)

    except EncryptionNotConfigured as exc:
        raise CustomerDatabaseConnectionError(
            "The server encryption key is not configured."
        ) from exc

    except EncryptionError as exc:
        raise CustomerDatabaseConnectionError(
            "The saved database password cannot be read. Enter it again."
        ) from exc


def _open_connection(
    connection: DatabaseConnection,
    *,
    application_name: str,
    timeout_seconds: int | None = None,
    read_only: bool = False
) -> psycopg.Connection:
    password = _decrypt_password(connection)

    try:
        kwargs = customer_connect_kwargs(
            connection.host,
            connection.port,
            connection.database_name,
            connection.username,
            password,
            connection.ssl_mode,
            application_name=application_name,
            statement_timeout_seconds=timeout_seconds,
            read_only=read_only
        )
    except ConnectionTestError as exc:
        raise CustomerDatabaseConnectionError(str(exc)) from exc

    try:
        return psycopg.connect(**kwargs)

    except psycopg.Error as exc:
        logger.info(
            "Customer database connection failed: %s",
            type(exc).__name__
        )
        raise CustomerDatabaseConnectionError(
            friendly_connection_error(exc)
        ) from exc

    except TimeoutError as exc:
        logger.info("Customer database connection timed out")
        raise CustomerDatabaseConnectionError(
            "The database connection timed out. Check the host, port and network."
        ) from exc

    except OSError as exc:
        logger.info(
            "Customer database network error: %s",
            type(exc).__name__
        )
        raise CustomerDatabaseConnectionError(
            "Could not reach the database server. Check the host, port and firewall."
        ) from exc


@contextmanager
def customer_connection(
    connection: DatabaseConnection,
    *,
    application_name: str = "queryagent-customer",
    timeout_seconds: int | None = None,
    read_only: bool = False
) -> Iterator[psycopg.Connection]:
    """
    Yield a short-lived customer connection and always close it.

    Internal services should prefer execute_read_only() or the schema
    introspection engine so callers never need the raw connection or password.
    """
    db_connection = _open_connection(
        connection,
        application_name=application_name,
        timeout_seconds=timeout_seconds,
        read_only=read_only
    )

    try:
        yield db_connection

    finally:
        db_connection.close()


@contextmanager
def read_only_customer_transaction(
    connection: DatabaseConnection
) -> Iterator[psycopg.Cursor]:
    """
    Yield a cursor inside an explicitly read-only PostgreSQL transaction.

    PostgreSQL enforces the read-only mode for DML/DDL. The transaction is
    always rolled back and the connection is always closed.
    """
    db_connection = _open_connection(
        connection,
        application_name="queryagent-readonly",
        timeout_seconds=settings.DB_READ_TIMEOUT_SECONDS,
        read_only=True
    )

    try:
        db_connection.autocommit = False

        with db_connection.cursor() as cursor:
            try:
                # This must be the first statement in the transaction.
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (str(settings.DB_READ_TIMEOUT_SECONDS * 1000),)
                )

                yield cursor

            except psycopg.Error as exc:
                logger.info(
                    "Customer read-only query failed: %s",
                    type(exc).__name__
                )
                raise CustomerDatabaseQueryError(
                    "The customer database rejected the read-only query."
                ) from exc

            finally:
                try:
                    db_connection.rollback()
                except psycopg.Error:
                    logger.info("Customer read-only rollback failed")

    finally:
        db_connection.close()


def execute_read_only(
    connection: DatabaseConnection,
    sql: str,
    params: Sequence[Any] | Mapping[str, Any] | None = None,
    *,
    max_rows: int = 1000
) -> ReadOnlyQueryResult:
    """
    Execute a customer query through the read-only interface.

    SQL generation and validation belong to Phase 4. PostgreSQL's read-only
    transaction prevents DML/DDL even if a caller supplies such a statement.
    """
    if max_rows < 1:
        raise ValueError("max_rows must be positive")

    with read_only_customer_transaction(connection) as cursor:
        cursor.execute(sql, params)

        if cursor.description is None:
            return ReadOnlyQueryResult(
                columns=(),
                rows=(),
                row_count=0,
                truncated=False
            )

        columns = tuple(str(column[0]) for column in cursor.description)
        rows = cursor.fetchmany(max_rows + 1)
        truncated = len(rows) > max_rows
        rows = rows[:max_rows]

        return ReadOnlyQueryResult(
            columns=columns,
            rows=tuple(tuple(row) for row in rows),
            row_count=len(rows),
            truncated=truncated
        )


def build_metadata_engine(connection: DatabaseConnection) -> Engine:
    """
    Create a short-lived, NullPool SQLAlchemy engine for introspection only.

    The engine URL contains no credentials. A custom creator opens the
    connection with the Phase 2 validated host/SSL/timeout settings and sets
    the PostgreSQL transaction default to read-only.
    """
    password = _decrypt_password(connection)

    try:
        connect_kwargs = customer_connect_kwargs(
            connection.host,
            connection.port,
            connection.database_name,
            connection.username,
            password,
            connection.ssl_mode,
            application_name="queryagent-schema-introspection",
            statement_timeout_seconds=settings.DB_SCHEMA_TIMEOUT_SECONDS,
            read_only=True
        )
    except ConnectionTestError as exc:
        raise CustomerDatabaseConnectionError(str(exc)) from exc

    def creator():
        return psycopg.connect(**connect_kwargs)

    url = URL.create(
        "postgresql+psycopg",
        database=connection.database_name
    )

    return create_engine(
        url,
        creator=creator,
        poolclass=NullPool
    )
