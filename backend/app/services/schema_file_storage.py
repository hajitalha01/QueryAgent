"""
Per-connection schema JSON files (derived copies of JSONB snapshots).

The PostgreSQL ``database_schema_snapshots`` row remains the authoritative
source of truth. For every customer database connection this module maintains
one JSON file -- ``<connection-uuid>_schema.json`` -- inside the configured
storage directory (default ``backend/schema_storage/``) so later phases
(e.g. Text-to-SQL) can load a connection's schema without a database query.

Reliability rules enforced here:

* Files are written only by callers *after* the relevant database
  transaction has committed; this module never writes before a commit.
* Writes are atomic: content goes to a unique temporary file in the same
  directory and is moved into place with ``os.replace``, so a reader never
  sees a partially written file and a failed write keeps the previous
  valid file intact.
* A per-connection lock serializes simultaneous refreshes/writes for the
  same connection (locks are per-process, matching the single-worker
  assumption documented in ``app.core.rate_limit``).
* File paths are built exclusively from validated ``uuid.UUID`` values
  taken from database rows -- never from user-supplied filenames -- and
  the resolved parent directory is checked against the storage directory.
* The document contains schema metadata only: no passwords (plain or
  encrypted), no host/user credentials, no customer rows.

All public functions log failures and return ``None``/``False`` instead of
raising, so a file problem can never roll back or fail a database operation
that has already committed. The next successful refresh (or connection
save) regenerates the file from the JSONB snapshot.
"""

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import settings
from app.models.database_connection import DatabaseConnection
from app.models.database_schema_snapshot import DatabaseSchemaSnapshot
from app.services.schema_introspection_service import summarize_schema

logger = logging.getLogger("queryagent.schemafile")

_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[uuid.UUID, threading.RLock] = {}


def _lock_for(connection_id: uuid.UUID) -> threading.RLock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(connection_id)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[connection_id] = lock
        return lock


def _coerce_connection_id(connection_id: uuid.UUID | str) -> uuid.UUID:
    """Accept only a real UUID; anything else is a programming error."""
    if isinstance(connection_id, uuid.UUID):
        return connection_id
    return uuid.UUID(str(connection_id))


def storage_dir() -> Path:
    return settings.schema_storage_dir


def schema_file_path(connection_id: uuid.UUID | str) -> Path:
    """Return the JSON file path for one connection, built from its UUID."""
    parsed = _coerce_connection_id(connection_id)
    directory = storage_dir()
    path = directory / f"{parsed}_schema.json"

    # Defense in depth: the file must live directly in the storage directory.
    if path.resolve().parent != directory.resolve():
        raise ValueError("Invalid schema file path")

    return path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso_or_none(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def build_initial_document(connection: DatabaseConnection) -> dict:
    """Empty-schema document created when a connection is first saved."""
    return {
        "connection_id": str(connection.id),
        "company_id": str(connection.company_id),
        "database_type": connection.db_type or "postgresql",
        "database_name": connection.database_name,
        "format_version": 1,
        "extraction_status": "not_extracted",
        "schema_version": 0,
        "fingerprint": None,
        "last_introspected_at": None,
        "exported_at": _now_iso(),
        "summary": summarize_schema({"schemas": [], "relationships": []}),
        "schemas": [],
        "relationships": [],
    }


def build_schema_document(
    connection: DatabaseConnection, snapshot: DatabaseSchemaSnapshot
) -> dict:
    """
    Document for a committed snapshot. The metadata dict is reused as-is;
    ``fingerprint`` is the snapshot's own value (defined over the metadata
    only) and is deliberately not recomputed over this envelope.
    """
    metadata = snapshot.metadata_json or {}
    return {
        "connection_id": str(connection.id),
        "company_id": str(connection.company_id),
        "database_type": connection.db_type or "postgresql",
        "database_name": connection.database_name,
        "format_version": metadata.get("format_version", 1),
        "extraction_status": "extracted",
        "schema_version": snapshot.schema_version,
        "fingerprint": snapshot.fingerprint,
        "last_introspected_at": _iso_or_none(snapshot.last_introspected_at),
        "exported_at": _now_iso(),
        "summary": summarize_schema(metadata),
        "schemas": metadata.get("schemas") or [],
        "relationships": metadata.get("relationships") or [],
    }


def _atomic_write(path: Path, document: dict) -> None:
    """Write ``document`` to ``path`` atomically. Caller holds the lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f".{path.stem}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2, ensure_ascii=False, sort_keys=False)
            handle.write("\n")
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _write_document(connection_id: uuid.UUID | str, document: dict) -> Path | None:
    """Locked atomic write with logging; returns the path or None on failure."""
    try:
        parsed = _coerce_connection_id(connection_id)
        path = schema_file_path(parsed)
    except (ValueError, TypeError) as exc:
        logger.error(
            "Refusing to write schema file for invalid connection id %r: %s",
            connection_id,
            exc,
        )
        return None

    with _lock_for(parsed):
        try:
            _atomic_write(path, document)
        except OSError as exc:
            logger.error(
                "Failed to write schema file for connection %s (%s): %s",
                parsed,
                type(exc).__name__,
                exc,
            )
            return None

    logger.info("Wrote schema file for connection %s", parsed)
    return path


def write_initial_schema_file(connection: DatabaseConnection) -> Path | None:
    """Create (or reset) the connection's file with empty schema state."""
    return _write_document(connection.id, build_initial_document(connection))


def ensure_initial_schema_file(connection: DatabaseConnection) -> Path | None:
    """Write the initial file only when the connection has no file yet."""
    try:
        path = schema_file_path(connection.id)
    except (ValueError, TypeError) as exc:
        logger.error(
            "Cannot check schema file for connection %s: %s", connection.id, exc
        )
        return None

    with _lock_for(_coerce_connection_id(connection.id)):
        if path.exists():
            return path
    return write_initial_schema_file(connection)


def _existing_document_matches(
    path: Path, connection_id: uuid.UUID, snapshot: DatabaseSchemaSnapshot
) -> bool:
    """True when the file on disk already describes this exact snapshot."""
    try:
        with open(path, encoding="utf-8") as handle:
            existing = json.load(handle)
    except (OSError, ValueError):
        return False

    return (
        existing.get("connection_id") == str(connection_id)
        and existing.get("fingerprint") == snapshot.fingerprint
        and existing.get("schema_version") == snapshot.schema_version
        and existing.get("extraction_status") == "extracted"
    )


def update_schema_file(
    connection: DatabaseConnection, snapshot: DatabaseSchemaSnapshot
) -> Path | None:
    """
    Refresh the connection's file from a committed snapshot.

    When the schema did not change and the existing file already matches
    the snapshot fingerprint/version, the file is left untouched.
    """
    try:
        parsed = _coerce_connection_id(connection.id)
        path = schema_file_path(parsed)
    except (ValueError, TypeError) as exc:
        logger.error(
            "Refusing to update schema file for invalid connection id %r: %s",
            connection.id,
            exc,
        )
        return None

    with _lock_for(parsed):
        if path.exists() and _existing_document_matches(path, parsed, snapshot):
            logger.info(
                "Schema file for connection %s already matches fingerprint %s; "
                "skipping rewrite",
                parsed,
                snapshot.fingerprint,
            )
            return path

    return _write_document(
        parsed, build_schema_document(connection, snapshot)
    )


def delete_schema_file(connection_id: uuid.UUID | str) -> bool:
    """Delete one connection's file. Idempotent; safe when already missing."""
    try:
        parsed = _coerce_connection_id(connection_id)
        path = schema_file_path(parsed)
    except (ValueError, TypeError) as exc:
        logger.error(
            "Refusing to delete schema file for invalid connection id %r: %s",
            connection_id,
            exc,
        )
        return False

    with _lock_for(parsed):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.error(
                "Failed to delete schema file for connection %s (%s): %s",
                parsed,
                type(exc).__name__,
                exc,
            )
            return False

    logger.info("Deleted schema file for connection %s", parsed)
    return True


def reset_schema_file(connection: DatabaseConnection) -> Path | None:
    """
    Retargeting support: remove the old target's file, then create a fresh
    empty-schema file for the same connection UUID. Caller must invoke this
    only after the retarget transaction has committed.
    """
    with _lock_for(_coerce_connection_id(connection.id)):
        delete_schema_file(connection.id)
        return write_initial_schema_file(connection)
