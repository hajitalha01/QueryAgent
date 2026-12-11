import pytest
import psycopg
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.crypto import encrypt_secret
from app.models.company import Company
from app.models.database_connection import DatabaseConnection
from app.models.user import User
from app.services import customer_database_service as customer_db
from app.services.customer_database_service import (
    CustomerDatabaseAccessError,
    CustomerDatabaseConnectionError,
    CustomerDatabaseQueryError,
    build_metadata_engine,
    customer_connection,
    execute_read_only,
    get_authorized_database_connection,
    read_only_customer_transaction,
)
from app.services.db_connection_service import (
    ResolvedHost,
    customer_connect_kwargs,
)


def _make_connection(db_session, email="owner@example.com", password="secret-password"):
    user = User(
        full_name="Owner User",
        email=email,
        password_hash="not-a-real-hash",
    )
    db_session.add(user)
    db_session.flush()

    company = Company(name="Owner Company", owner_user_id=user.id)
    db_session.add(company)
    db_session.flush()

    connection = DatabaseConnection(
        company_id=company.id,
        name="Customer DB",
        db_type="postgresql",
        host="db.example.com",
        port=5432,
        database_name="customer_db",
        username="reader",
        password_encrypted=encrypt_secret(password),
        ssl_mode="verify-full",
    )
    db_session.add(connection)
    db_session.commit()
    db_session.refresh(connection)

    return user, company, connection


class FakeCursor:
    def __init__(self, owner):
        self.owner = owner
        self.executed = []
        self.description = None
        self.rows = []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self.owner.fail_on and self.owner.fail_on in sql:
            raise self.owner.fail_exc
        if sql.strip().upper().startswith("SELECT") and "set_config" not in sql:
            self.description = [
                ("id", None, None, None, None, None, None),
                ("name", None, None, None, None, None, None),
            ]
            self.rows = [(1, "one"), (2, "two"), (3, "three")]
        return self

    def fetchmany(self, size):
        return self.rows[:size]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, fail_on=None):
        self.autocommit = True
        self.fail_on = fail_on
        self.fail_exc = psycopg.errors.ReadOnlySqlTransaction(
            "cannot execute INSERT in a read-only transaction"
        )
        self.cursor_obj = FakeCursor(self)
        self.rollback_called = 0
        self.close_called = 0

    def cursor(self):
        return self.cursor_obj

    def rollback(self):
        self.rollback_called += 1

    def close(self):
        self.close_called += 1


def test_authorized_connection_lookup_enforces_company_ownership(db_session):
    owner, company, connection = _make_connection(db_session)

    authorized = get_authorized_database_connection(
        db_session,
        connection.id,
        owner.id,
    )
    assert authorized.id == connection.id

    other = User(
        full_name="Other User",
        email="other@example.com",
        password_hash="not-a-real-hash",
    )
    db_session.add(other)
    db_session.commit()

    with pytest.raises(CustomerDatabaseAccessError):
        get_authorized_database_connection(db_session, connection.id, other.id)


def test_customer_connect_kwargs_reuses_phase_two_hardening(monkeypatch):
    monkeypatch.setattr(
        "app.services.db_connection_service.resolve_database_host",
        lambda host, port: ResolvedHost(
            host=host,
            hostaddr="203.0.113.10",
            addresses=("203.0.113.10",),
        ),
    )
    monkeypatch.setattr(settings, "DB_CONNECT_TIMEOUT_SECONDS", 4)
    monkeypatch.setattr(settings, "DB_READ_TIMEOUT_SECONDS", 9)
    monkeypatch.setattr(settings, "DB_SSL_CA_CERT", "/tmp/ca.pem")

    kwargs = customer_connect_kwargs(
        "db.example.com",
        5432,
        "customer_db",
        "reader",
        "secret-password",
        "verify-full",
        application_name="queryagent-readonly",
        statement_timeout_seconds=11,
        read_only=True,
    )

    assert kwargs["host"] == "db.example.com"
    assert kwargs["hostaddr"] == "203.0.113.10"
    assert kwargs["sslmode"] == "verify-full"
    assert kwargs["sslrootcert"] == "/tmp/ca.pem"
    assert kwargs["connect_timeout"] == 4
    assert kwargs["tcp_user_timeout"] == 11000
    assert kwargs["options"] == (
        "-c statement_timeout=11000 "
        "-c default_transaction_read_only=on"
    )
    assert kwargs["application_name"] == "queryagent-readonly"


def test_read_only_transaction_applies_guards_and_cleans_up(
    db_session,
    monkeypatch,
):
    _, _, connection = _make_connection(db_session)
    fake = FakeConnection(fail_on="INSERT")

    monkeypatch.setattr(
        customer_db,
        "customer_connect_kwargs",
        lambda *args, **kwargs: {"password": "secret-password"},
    )
    monkeypatch.setattr(customer_db.psycopg, "connect", lambda **kwargs: fake)

    with pytest.raises(CustomerDatabaseQueryError):
        with read_only_customer_transaction(connection) as cursor:
            assert cursor.executed[0][0] == "SET TRANSACTION READ ONLY"
            assert cursor.executed[1][0].startswith(
                "SELECT set_config('statement_timeout'"
            )
            cursor.execute("INSERT INTO customers (id) VALUES (1)")

    assert fake.rollback_called == 1
    assert fake.close_called == 1


def test_execute_read_only_returns_rows_without_exposing_connection(
    db_session,
    monkeypatch,
):
    _, _, connection = _make_connection(db_session)
    fake = FakeConnection()

    monkeypatch.setattr(
        customer_db,
        "customer_connect_kwargs",
        lambda *args, **kwargs: {"password": "secret-password"},
    )
    monkeypatch.setattr(customer_db.psycopg, "connect", lambda **kwargs: fake)

    result = execute_read_only(
        connection,
        "SELECT id, name FROM customers",
        max_rows=2,
    )

    assert result.columns == ("id", "name")
    assert result.rows == ((1, "one"), (2, "two"))
    assert result.row_count == 2
    assert result.truncated is True
    assert fake.rollback_called == 1
    assert fake.close_called == 1


def test_connection_failure_does_not_leak_password(db_session, monkeypatch):
    _, _, connection = _make_connection(db_session)

    def fail_connect(**kwargs):
        raise psycopg.OperationalError(
            "password=secret-password host=db.example.com"
        )

    monkeypatch.setattr(
        customer_db,
        "customer_connect_kwargs",
        lambda *args, **kwargs: {"password": "secret-password"},
    )
    monkeypatch.setattr(customer_db.psycopg, "connect", fail_connect)

    with pytest.raises(CustomerDatabaseConnectionError) as exc_info:
        with customer_connection(connection):
            pass

    message = str(exc_info.value)
    assert "secret-password" not in message
    assert "db.example.com" not in message


def test_invalid_encrypted_password_is_safe(db_session):
    _, _, connection = _make_connection(db_session)
    connection.password_encrypted = "not-a-valid-fernet-token"
    db_session.commit()

    with pytest.raises(CustomerDatabaseConnectionError) as exc_info:
        with customer_connection(connection):
            pass

    message = str(exc_info.value)
    assert "cannot be read" in message
    assert "not-a-valid-fernet-token" not in message


def test_metadata_engine_has_no_credentials_in_url(db_session, monkeypatch):
    _, _, connection = _make_connection(db_session)

    monkeypatch.setattr(
        customer_db,
        "customer_connect_kwargs",
        lambda *args, **kwargs: {
            "password": "secret-password",
            "application_name": kwargs["application_name"],
            "options": "-c default_transaction_read_only=on",
        },
    )

    engine = build_metadata_engine(connection)
    try:
        assert isinstance(engine.pool, NullPool)
        assert "secret-password" not in str(engine.url)
        assert "reader" not in str(engine.url)
    finally:
        engine.dispose()
