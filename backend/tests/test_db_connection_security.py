"""
Phase 2 security tests for customer database connections.

All DNS and PostgreSQL connections are mocked. No external host or customer
database is contacted.
"""
import socket

import psycopg
import pytest

from app.core.config import settings
from app.schemas.database_connection import DatabaseConnectionSave
from app.services import db_connection_service as service
from app.services.db_connection_service import (
    ConnectionTestError,
    test_postgres_connection as run_connection_test,
)

PUBLIC_V4 = "93.184.216.34"
PUBLIC_V6 = "2606:4700:4700::1111"


class FakeCursor:
    def __init__(self, error=None):
        self.error = error
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        self.executed.append(statement)
        if self.error:
            raise self.error

    def fetchone(self):
        return ("PostgreSQL 16.2",)


class FakeConnection:
    def __init__(self, cursor=None):
        self._cursor = cursor or FakeCursor()
        self.closed = False
        self.read_only = None

    def cursor(self):
        return self._cursor

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def secure_defaults(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "DB_HOST_ALLOWLIST", "")
    monkeypatch.setattr(settings, "DB_CONNECT_TIMEOUT_SECONDS", 5)
    monkeypatch.setattr(settings, "DB_READ_TIMEOUT_SECONDS", 7)
    monkeypatch.setattr(settings, "DB_ALLOW_INSECURE_SSL", False)
    monkeypatch.setattr(settings, "DB_SSL_CA_CERT", None)


def install_fake_connect(monkeypatch, connection=None, error=None):
    calls = []

    def fake_connect(**kwargs):
        calls.append(kwargs)
        if error is not None:
            raise error
        return connection or FakeConnection()

    monkeypatch.setattr(service.psycopg, "connect", fake_connect)
    return calls


def install_dns(monkeypatch, *addresses, error=None):
    calls = []

    def fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        calls.append((host, port))
        if error is not None:
            raise error

        results = []
        for address in addresses:
            address_family = socket.AF_INET6 if ":" in address else socket.AF_INET
            results.append(
                (address_family, socket.SOCK_STREAM, 6, "", (address, port))
            )
        return results

    monkeypatch.setattr(service.socket, "getaddrinfo", fake_getaddrinfo)
    return calls


def test_public_ipv4_is_allowed_and_pinned(monkeypatch):
    connection = FakeConnection()
    calls = install_fake_connect(monkeypatch, connection)

    version = run_connection_test(
        PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-full"
    )

    assert version == "PostgreSQL 16.2"
    assert calls[0]["host"] == PUBLIC_V4
    assert calls[0]["hostaddr"] == PUBLIC_V4
    assert connection.closed is True


def test_public_ipv6_is_allowed_and_pinned(monkeypatch):
    connection = FakeConnection()
    calls = install_fake_connect(monkeypatch, connection)

    run_connection_test(
        PUBLIC_V6, 5432, "sales", "readonly", "dbpass", "verify-full"
    )

    assert calls[0]["host"] == PUBLIC_V6
    assert calls[0]["hostaddr"] == PUBLIC_V6
    assert connection.closed is True


def test_bracketed_ipv6_host_is_normalized(monkeypatch):
    calls = install_fake_connect(monkeypatch)

    run_connection_test(
        f"[{PUBLIC_V6}]", 5432, "sales", "readonly", "dbpass", "verify-full"
    )

    assert calls[0]["host"] == PUBLIC_V6
    assert calls[0]["hostaddr"] == PUBLIC_V6


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.1.1",
        "100.100.100.200",
        "0.0.0.0",
        "224.0.0.1",
        "255.255.255.255",
        "192.0.2.1",
        "::1",
        "fd00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
    ],
)
def test_non_public_addresses_are_rejected_by_default(monkeypatch, host):
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            host, 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert calls == []


@pytest.mark.parametrize(
    "host",
    [
        "169.254.169.254",
        "metadata.google.internal",
        "instance-data.ec2.internal",
        "metadata.tencentyun.com",
    ],
)
def test_cloud_metadata_destinations_are_rejected(monkeypatch, host):
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            host, 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert calls == []


def test_metadata_ip_is_not_allowed_by_allowlist(monkeypatch):
    monkeypatch.setattr(
        settings,
        "DB_HOST_ALLOWLIST",
        "169.254.169.254,100.100.100.200,169.254.0.0/16"
    )
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            "169.254.169.254", 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert calls == []


def test_invalid_hostname_is_rejected(monkeypatch):
    install_dns(monkeypatch, error=socket.gaierror("not found"))
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError) as exc_info:
        run_connection_test(
            "bad.example", 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert "could not be resolved" in str(exc_info.value).lower()
    assert calls == []


def test_empty_bracketed_host_is_rejected(monkeypatch):
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            "[]", 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert calls == []


def test_dns_resolving_to_private_ip_is_rejected(monkeypatch):
    install_dns(monkeypatch, "10.0.0.5")
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            "db.example.com", 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert calls == []


def test_mixed_public_and_private_dns_answers_are_rejected(monkeypatch):
    install_dns(monkeypatch, PUBLIC_V4, "10.0.0.5")
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            "db.example.com", 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert calls == []


def test_dns_rebinding_cannot_change_the_connection_destination(monkeypatch):
    dns_calls = []

    def rebinding_resolver(host, port, family=0, type=0, proto=0, flags=0):
        dns_calls.append((host, port))
        # A second lookup would return an internal address. The service must
        # resolve only once and pin the validated public address.
        address = PUBLIC_V4 if len(dns_calls) == 1 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(service.socket, "getaddrinfo", rebinding_resolver)
    connection = FakeConnection()
    connect_calls = install_fake_connect(monkeypatch, connection)

    run_connection_test(
        "db.example.com", 5432, "sales", "readonly", "dbpass", "verify-full"
    )

    assert len(dns_calls) == 1
    assert connect_calls[0]["host"] == "db.example.com"
    assert connect_calls[0]["hostaddr"] == PUBLIC_V4
    assert connect_calls[0]["hostaddr"] != "127.0.0.1"
    assert connection.closed is True


def test_allowlisted_hostname_can_resolve_to_private_ip(monkeypatch):
    monkeypatch.setattr(settings, "DB_HOST_ALLOWLIST", "db.internal")
    install_dns(monkeypatch, "10.0.0.5")
    connection = FakeConnection()
    calls = install_fake_connect(monkeypatch, connection)

    run_connection_test(
        "db.internal", 5432, "sales", "readonly", "dbpass", "verify-full"
    )

    assert calls[0]["host"] == "db.internal"
    assert calls[0]["hostaddr"] == "10.0.0.5"
    assert connection.closed is True


def test_allowlisted_cidr_can_permit_private_ip(monkeypatch):
    monkeypatch.setattr(settings, "DB_HOST_ALLOWLIST", "10.0.0.0/24")
    calls = install_fake_connect(monkeypatch)

    run_connection_test(
        "10.0.0.5", 5432, "sales", "readonly", "dbpass", "verify-full"
    )

    assert calls[0]["hostaddr"] == "10.0.0.5"


def test_explicitly_allowlisted_localhost_can_use_ipv4_and_ipv6(monkeypatch):
    monkeypatch.setattr(settings, "DB_HOST_ALLOWLIST", "localhost")
    install_dns(monkeypatch, "::1", "127.0.0.1")
    connection = FakeConnection()
    calls = install_fake_connect(monkeypatch, connection)

    run_connection_test(
        "localhost", 5432, "sales", "readonly", "dbpass", "verify-full"
    )

    # Both localhost answers are accepted because the administrator explicitly
    # allowlisted the hostname; the first validated address is pinned.
    assert calls[0]["hostaddr"] == "::1"
    assert connection.closed is True


def test_default_schema_ssl_mode_is_verify_full():
    connection = DatabaseConnectionSave(
        name="Main DB",
        host="db.example.com",
        port=5432,
        database_name="sales",
        username="readonly",
        password="dbpass",
    )

    assert connection.ssl_mode == "verify-full"


def test_verify_full_passes_ca_timeouts_and_statement_timeout(monkeypatch, tmp_path):
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("test CA", encoding="utf-8")
    monkeypatch.setattr(settings, "DB_SSL_CA_CERT", str(ca_file))
    calls = install_fake_connect(monkeypatch)

    run_connection_test(
        PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-full"
    )

    kwargs = calls[0]
    assert kwargs["sslmode"] == "verify-full"
    assert kwargs["sslrootcert"] == str(ca_file)
    assert kwargs["connect_timeout"] == 5
    assert kwargs["tcp_user_timeout"] == 7000
    assert kwargs["options"] == "-c statement_timeout=7000"


@pytest.mark.parametrize("ssl_mode", ["disable", "allow", "prefer"])
def test_insecure_ssl_modes_are_rejected_by_default(monkeypatch, ssl_mode):
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", ssl_mode
        )

    assert calls == []


def test_insecure_ssl_is_rejected_in_production_even_if_opted_in(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "DB_ALLOW_INSECURE_SSL", True)
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "disable"
        )

    assert calls == []


def test_insecure_ssl_requires_explicit_development_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "DB_ALLOW_INSECURE_SSL", True)
    connection = FakeConnection()
    calls = install_fake_connect(monkeypatch, connection)

    run_connection_test(
        PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "disable"
    )

    assert calls[0]["sslmode"] == "disable"
    assert "sslrootcert" not in calls[0]
    assert connection.closed is True


def test_require_is_encrypted_but_does_not_use_a_ca(monkeypatch, tmp_path):
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("test CA", encoding="utf-8")
    monkeypatch.setattr(settings, "DB_SSL_CA_CERT", str(ca_file))
    calls = install_fake_connect(monkeypatch)

    run_connection_test(
        PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "require"
    )

    assert calls[0]["sslmode"] == "require"
    assert "sslrootcert" not in calls[0]


def test_verify_ca_also_passes_the_configured_ca(monkeypatch, tmp_path):
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("test CA", encoding="utf-8")
    monkeypatch.setattr(settings, "DB_SSL_CA_CERT", str(ca_file))
    calls = install_fake_connect(monkeypatch)

    run_connection_test(
        PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-ca"
    )

    assert calls[0]["sslmode"] == "verify-ca"
    assert calls[0]["sslrootcert"] == str(ca_file)


def test_invalid_ssl_mode_is_rejected_before_connect(monkeypatch):
    calls = install_fake_connect(monkeypatch)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "bogus"
        )

    assert calls == []


def test_ssl_failure_is_not_retried_with_a_weaker_mode(monkeypatch, tmp_path):
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("test CA", encoding="utf-8")
    monkeypatch.setattr(settings, "DB_SSL_CA_CERT", str(ca_file))
    calls = []

    def failing_connect(**kwargs):
        calls.append(kwargs)
        raise psycopg.OperationalError(
            "SSL error: certificate verify failed; sslrootcert=" + str(ca_file)
        )

    monkeypatch.setattr(service.psycopg, "connect", failing_connect)

    with pytest.raises(ConnectionTestError) as exc_info:
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert len(calls) == 1
    assert calls[0]["sslmode"] == "verify-full"
    assert "SSL/TLS" in str(exc_info.value)
    assert str(ca_file) not in str(exc_info.value)


def test_connection_timeout_is_a_safe_controlled_error(monkeypatch):
    install_fake_connect(
        monkeypatch,
        error=psycopg.OperationalError("connection timeout expired")
    )

    with pytest.raises(ConnectionTestError) as exc_info:
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    detail = str(exc_info.value)
    assert "timed out" in detail.lower()
    assert "connection timeout expired" not in detail


def test_socket_timeout_is_a_safe_controlled_error(monkeypatch):
    install_fake_connect(monkeypatch, error=TimeoutError("timed out"))

    with pytest.raises(ConnectionTestError) as exc_info:
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert "timed out" in str(exc_info.value).lower()


def test_network_os_error_is_a_safe_controlled_error(monkeypatch):
    install_fake_connect(monkeypatch, error=ConnectionResetError("reset by peer"))

    with pytest.raises(ConnectionTestError) as exc_info:
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    detail = str(exc_info.value)
    assert "Could not reach" in detail
    assert "reset by peer" not in detail


def test_query_timeout_closes_the_connection(monkeypatch):
    cursor = FakeCursor(
        psycopg.errors.QueryCanceled("canceling statement due to statement timeout")
    )
    connection = FakeConnection(cursor)
    install_fake_connect(monkeypatch, connection)

    with pytest.raises(ConnectionTestError) as exc_info:
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert connection.closed is True
    assert "timed out" in str(exc_info.value).lower()


def test_connection_is_closed_when_the_query_fails(monkeypatch):
    cursor = FakeCursor(
        psycopg.OperationalError("server closed the connection unexpectedly")
    )
    connection = FakeConnection(cursor)
    install_fake_connect(monkeypatch, connection)

    with pytest.raises(ConnectionTestError):
        run_connection_test(
            PUBLIC_V4, 5432, "sales", "readonly", "dbpass", "verify-full"
        )

    assert connection.closed is True
