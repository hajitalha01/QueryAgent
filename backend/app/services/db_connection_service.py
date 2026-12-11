"""
Testing connections to a customer's PostgreSQL database.

The customer database is never mixed up with the QueryAgent application
database: credentials come from the request or from the encrypted
database_connections table, never from DATABASE_URL.

Security notes:
  * Hostnames are resolved once. Every resolved address is validated, then
    libpq is given the validated address through ``hostaddr`` so a second,
    unrestricted DNS lookup cannot redirect the connection (DNS rebinding).
  * Private/loopback/link-local addresses are refused unless the hostname/IP
    or a containing CIDR is explicitly listed by the administrator in
    DB_HOST_ALLOWLIST.
  * Insecure SSL modes are refused in production and require an explicit
    development opt-in.
"""

import ipaddress
import logging
import socket
from contextlib import closing
from dataclasses import dataclass

import psycopg

from app.core.config import settings

logger = logging.getLogger("queryagent.dbconnect")

SSL_MODES = ("disable", "allow", "prefer", "require", "verify-ca", "verify-full")
INSECURE_SSL_MODES = frozenset({"disable", "allow", "prefer"})
VERIFYING_SSL_MODES = frozenset({"verify-ca", "verify-full"})

_HOST_BLOCKED_MESSAGE = (
    "This database host is not allowed. Use a public host or ask the "
    "administrator to add it to DB_HOST_ALLOWLIST."
)

# Known cloud metadata services. These are blocked even if an allowlist entry
# would otherwise match; they must never be reachable through this feature.
_BLOCKED_HOSTNAMES = frozenset(
    {
        "metadata.google.internal",
        "metadata.google.internal.",
        "metadata.azure.internal",
        "instance-data",
        "instance-data.ec2.internal",
        "metadata.tencentyun.com",
        "metadata.oraclecloud.com",
    }
)

_BLOCKED_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "169.254.169.254/32",  # AWS / Azure / GCP / Oracle IMDS
        "169.254.170.2/32",    # AWS ECS task metadata
        "100.100.100.200/32",  # Alibaba Cloud metadata
        "fd00:ec2::254/128",   # AWS IMDS over IPv6
    )
)


class ConnectionTestError(Exception):
    """A connection problem with a message that is safe to show to the user."""


@dataclass(frozen=True)
class ResolvedHost:
    """A hostname/IP and the exact validated IP that must be connected to."""

    host: str
    hostaddr: str
    addresses: tuple[str, ...]


def _mapped_ipv4(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped

    return ip


def _normalize_host_name(host: str) -> str:
    return host.strip().rstrip(".").casefold()


def _network_contains(
    network: ipaddress.IPv4Network | ipaddress.IPv6Network,
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address
) -> bool:
    mapped = _mapped_ipv4(ip)

    if mapped.version == network.version and mapped in network:
        return True

    return ip.version == network.version and ip in network


def _allowlist() -> tuple[set[str], tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]]:
    names: set[str] = set()
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []

    for raw_entry in (settings.DB_HOST_ALLOWLIST or "").split(","):
        entry = raw_entry.strip()
        if not entry:
            continue

        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
            continue
        except ValueError:
            pass

        # Anything that is not an IP/CIDR is treated as an exact hostname.
        names.add(_normalize_host_name(entry))

    return names, tuple(networks)


def _is_blocked_hostname(host: str) -> bool:
    return _normalize_host_name(host) in _BLOCKED_HOSTNAMES


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    candidate = _mapped_ipv4(ip)

    if candidate.is_unspecified or candidate.is_multicast:
        return True

    # Reserved addresses are refused unless they are loopback/link-local
    # addresses that an administrator explicitly allowlisted for local use.
    if candidate.is_reserved and not (
        candidate.is_loopback or candidate.is_link_local
    ):
        return True

    if any(_network_contains(network, ip) for network in _BLOCKED_NETWORKS):
        return True

    return False


def _is_allowlisted(
    host: str,
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    names: set[str],
    networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]
) -> bool:
    if _normalize_host_name(host) in names:
        return True

    return any(_network_contains(network, ip) for network in networks)


def _is_allowed_ip(
    host: str,
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    names: set[str],
    networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]
) -> bool:
    if _is_blocked_ip(ip):
        return False

    # Global addresses are allowed without an allowlist entry. Everything
    # else (private, loopback, link-local, CGNAT, documentation ranges, ...)
    # needs an explicit administrator-provided exception.
    if _mapped_ipv4(ip).is_global:
        return True

    return _is_allowlisted(host, ip, names, networks)


def _validate_host_text(host: str) -> str:
    value = host.strip()

    if not value or len(value) > 255:
        raise ConnectionTestError("The database host name could not be resolved.")

    if "\x00" in value or any(char.isspace() for char in value):
        raise ConnectionTestError("The database host name could not be resolved.")

    # These characters are not valid in a hostname/IP and must not be allowed
    # to influence libpq connection-string parsing.
    if any(char in value for char in "/\\?#@%"):
        raise ConnectionTestError("The database host name could not be resolved.")

    return value


def resolve_database_host(host: str, port: int) -> ResolvedHost:
    """
    Resolve and validate a customer database host.

    Returns the hostname/IP to use for TLS verification and the exact numeric
    address to use for the TCP connection. Raises ConnectionTestError with a
    safe message when the host is invalid or not permitted.
    """
    normalized = _validate_host_text(host)

    if normalized.startswith("[") and normalized.endswith("]"):
        normalized = normalized[1:-1]

    if not normalized:
        raise ConnectionTestError("The database host name could not be resolved.")

    if _is_blocked_hostname(normalized):
        raise ConnectionTestError(_HOST_BLOCKED_MESSAGE)

    try:
        literal_ip = ipaddress.ip_address(normalized)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        addresses = [literal_ip]
        connect_host = normalized
    else:
        try:
            infos = socket.getaddrinfo(
                normalized,
                port,
                family=socket.AF_UNSPEC,
                type=socket.SOCK_STREAM
            )
        except (socket.gaierror, UnicodeError, OSError) as exc:
            raise ConnectionTestError(
                "The database host name could not be resolved."
            ) from exc

        addresses = []
        for info in infos:
            address_text = info[4][0]
            if not address_text:
                continue

            try:
                ip = ipaddress.ip_address(address_text.split("%", 1)[0])
            except ValueError:
                continue

            if ip not in addresses:
                addresses.append(ip)

        if not addresses:
            raise ConnectionTestError("The database host name could not be resolved.")

        connect_host = normalized.rstrip(".")
        if not connect_host:
            raise ConnectionTestError("The database host name could not be resolved.")

    names, networks = _allowlist()

    # All resolved addresses must be acceptable. Do not accept a hostname that
    # resolves to a mix of public and private addresses.
    for ip in addresses:
        if not _is_allowed_ip(connect_host, ip, names, networks):
            raise ConnectionTestError(_HOST_BLOCKED_MESSAGE)

    chosen = addresses[0]

    return ResolvedHost(
        host=connect_host,
        hostaddr=str(chosen),
        addresses=tuple(str(ip) for ip in addresses)
    )


def ensure_host_allowed(host: str) -> None:
    """Backward-compatible wrapper around resolve_database_host()."""
    resolve_database_host(host, 5432)


def validate_ssl_mode(ssl_mode: str) -> None:
    if ssl_mode not in SSL_MODES:
        raise ConnectionTestError("Unsupported SSL mode.")

    if ssl_mode not in INSECURE_SSL_MODES:
        # require: encrypted, but libpq does not verify the certificate.
        # verify-ca / verify-full: encrypted and certificate-verified.
        return

    if settings.is_production:
        raise ConnectionTestError(
            "Unencrypted database connections are not allowed in production. "
            "Use verify-full with a trusted CA certificate."
        )

    if not settings.DB_ALLOW_INSECURE_SSL:
        raise ConnectionTestError(
            "Unencrypted database connections are disabled. Set "
            "DB_ALLOW_INSECURE_SSL=true explicitly for local development only."
        )


def _ssl_options(ssl_mode: str) -> dict[str, str]:
    options = {"sslmode": ssl_mode}

    if ssl_mode in VERIFYING_SSL_MODES and settings.DB_SSL_CA_CERT:
        ca_path = str(settings.DB_SSL_CA_CERT).strip()
        if ca_path:
            options["sslrootcert"] = ca_path

    return options


def customer_connect_kwargs(
    host: str,
    port: int,
    database: str,
    username: str,
    password: str,
    ssl_mode: str,
    *,
    application_name: str,
    statement_timeout_seconds: int | None = None,
    read_only: bool = False
) -> dict:
    """
    Build the libpq connection arguments for a customer database.

    This is the single reuse point for Phase 2 SSRF resolution, DNS pinning,
    SSL policy and timeout settings. Callers must never log or return the
    returned dictionary because it contains the decrypted password.
    """
    validate_ssl_mode(ssl_mode)
    resolved = resolve_database_host(host, port)

    timeout_seconds = (
        statement_timeout_seconds
        if statement_timeout_seconds is not None
        else settings.DB_READ_TIMEOUT_SECONDS
    )
    timeout_ms = int(timeout_seconds) * 1000
    options = f"-c statement_timeout={timeout_ms}"

    if read_only:
        # Belt-and-suspenders with SET TRANSACTION READ ONLY in the caller:
        # every transaction on this connection is read-only by default.
        options += " -c default_transaction_read_only=on"

    connect_kwargs = {
        "host": resolved.host,
        # Pin the TCP destination to the address that was validated above.
        # libpq still uses `host` for TLS SNI and verify-full certificate
        # matching, but it does not resolve it again for the connection.
        "hostaddr": resolved.hostaddr,
        "port": port,
        "dbname": database,
        "user": username,
        "password": password,
        "connect_timeout": settings.DB_CONNECT_TIMEOUT_SECONDS,
        "tcp_user_timeout": timeout_ms,
        "options": options,
        "application_name": application_name
    }
    connect_kwargs.update(_ssl_options(ssl_mode))

    return connect_kwargs


def friendly_connection_error(exc: Exception) -> str:
    """Return a safe, user-facing summary without driver details or secrets."""
    return _friendly_error(exc)


def _friendly_error(exc: Exception) -> str:
    text = str(exc).lower()

    if "password authentication failed" in text or "authentication failed" in text:
        return "Authentication failed. Check the username and password."

    if "no pg_hba.conf entry" in text:
        return "The server refused this connection (pg_hba.conf). Ask the database administrator to allow it."

    if "does not exist" in text and "database" in text:
        return "The database name was not found on the server."

    if "role" in text and "does not exist" in text:
        return "Authentication failed. Check the username and password."

    if (
        "statement timeout" in text
        or "query canceled" in text
        or "canceling statement" in text
        or "timeout expired" in text
        or "connection timed out" in text
        or "timed out" in text
    ):
        return "The database connection timed out. Check the host, port and network."

    if "server does not support ssl" in text or "ssl is not enabled" in text:
        return "The database server does not support the selected SSL mode."

    if "certificate" in text or "ssl" in text or "tls" in text:
        return "The SSL/TLS connection could not be verified. Check the server certificate and CA configuration."

    if (
        "refused" in text
        or "could not translate host name" in text
        or "name or service not known" in text
        or "getaddrinfo" in text
        or "network is unreachable" in text
        or "no route to host" in text
    ):
        return "Could not reach the database server. Check the host, port and firewall."

    return "Could not connect to the database. Check the connection details."


def test_postgres_connection(
    host: str,
    port: int,
    database: str,
    username: str,
    password: str,
    ssl_mode: str = "verify-full"
) -> str:
    """
    Open a read-only connection, run SELECT version() and close it.
    Returns the server version string. Raises ConnectionTestError otherwise.
    """
    connect_kwargs = customer_connect_kwargs(
        host,
        port,
        database,
        username,
        password,
        ssl_mode,
        application_name="queryagent-connection-test"
    )

    try:
        # closing() guarantees the connection is closed after success or
        # failure. No engine or pool is created for customer databases.
        with closing(psycopg.connect(**connect_kwargs)) as connection:
            connection.read_only = True

            with connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                row = cursor.fetchone()

            return str(row[0]) if row else "PostgreSQL"

    except psycopg.Error as exc:
        # The raw message is logged without credentials; the user gets a safe summary
        logger.info("Customer database connection test failed: %s", type(exc).__name__)
        raise ConnectionTestError(_friendly_error(exc)) from exc

    except TimeoutError as exc:
        logger.info("Customer database connection test timed out")
        raise ConnectionTestError(
            "The database connection timed out. Check the host, port and network."
        ) from exc

    except OSError as exc:
        logger.info("Customer database connection test network error: %s", type(exc).__name__)
        raise ConnectionTestError(
            "Could not reach the database server. Check the host, port and firewall."
        ) from exc

    except UnicodeError as exc:
        raise ConnectionTestError("The connection details contain invalid characters.") from exc
