"""
Storage and refresh orchestration for customer schema metadata.

Schema introspection happens outside the application database transaction.
Stored metadata is only replaced after a complete, successful inspection.
"""

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.database_connection import DatabaseConnection
from app.models.database_schema_snapshot import DatabaseSchemaSnapshot
from app.services.customer_database_service import (
    CustomerDatabaseConnectionError,
    build_metadata_engine
)
from app.services.schema_file_storage import update_schema_file
from app.services.schema_introspection_service import (
    SchemaIntrospectionError,
    fingerprint_schema,
    inspect_database,
    schema_snapshot_fingerprint_is_valid,
    summarize_schema
)

logger = logging.getLogger("queryagent.schemarefresh")


class SchemaRefreshError(Exception):
    """A safe, user-facing schema refresh/storage failure."""


@dataclass(frozen=True)
class SchemaRefreshResult:
    snapshot: DatabaseSchemaSnapshot
    status: str
    previous_fingerprint: str | None
    changes: dict[str, int]
    summary: dict[str, Any]


def _canonical(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True
    )


def _table_map(metadata: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    result = {}

    for schema in metadata.get("schemas") or []:
        schema_name = str(schema.get("name"))
        for table in schema.get("tables") or []:
            result[(schema_name, str(table.get("name")))] = table

    return result


def _relationship_map(
    metadata: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    return {
        _canonical(relationship): relationship
        for relationship in metadata.get("relationships") or []
    }


def _column_names(table: dict[str, Any]) -> set[str]:
    return {
        str(column.get("name"))
        for column in table.get("columns") or []
    }


def _index_names(table: dict[str, Any]) -> set[str]:
    return {
        str(index.get("name"))
        for index in table.get("indexes") or []
    }


def diff_schema_metadata(
    previous: dict[str, Any] | None,
    current: dict[str, Any]
) -> dict[str, int]:
    """Safe counts of structural changes; never includes table row data."""
    previous = previous or {"schemas": [], "relationships": []}
    old_tables = _table_map(previous)
    new_tables = _table_map(current)

    old_keys = set(old_tables)
    new_keys = set(new_tables)

    added_keys = new_keys - old_keys
    removed_keys = old_keys - new_keys
    common_keys = old_keys & new_keys

    changed_tables = sum(
        1
        for key in common_keys
        if _canonical(old_tables[key]) != _canonical(new_tables[key])
    )

    columns_added = 0
    columns_removed = 0
    indexes_added = 0
    indexes_removed = 0

    for key in common_keys:
        old_columns = _column_names(old_tables[key])
        new_columns = _column_names(new_tables[key])
        columns_added += len(new_columns - old_columns)
        columns_removed += len(old_columns - new_columns)

        old_indexes = _index_names(old_tables[key])
        new_indexes = _index_names(new_tables[key])
        indexes_added += len(new_indexes - old_indexes)
        indexes_removed += len(old_indexes - new_indexes)

    for key in added_keys:
        columns_added += len(_column_names(new_tables[key]))
        indexes_added += len(_index_names(new_tables[key]))

    for key in removed_keys:
        columns_removed += len(_column_names(old_tables[key]))
        indexes_removed += len(_index_names(old_tables[key]))

    old_relationships = _relationship_map(previous)
    new_relationships = _relationship_map(current)

    relationship_keys_added = len(set(new_relationships) - set(old_relationships))
    relationship_keys_removed = len(
        set(old_relationships) - set(new_relationships)
    )

    return {
        "tables_added": len(added_keys),
        "tables_removed": len(removed_keys),
        "tables_changed": changed_tables,
        "columns_added": columns_added,
        "columns_removed": columns_removed,
        "relationships_added": relationship_keys_added,
        "relationships_removed": relationship_keys_removed,
        "indexes_added": indexes_added,
        "indexes_removed": indexes_removed
    }


def introspect_connection(
    connection: DatabaseConnection
) -> tuple[dict[str, Any], str]:
    """
    Open a short-lived metadata engine, inspect the schema, close it, and
    return the metadata document plus fingerprint.
    """
    engine = None

    try:
        engine = build_metadata_engine(connection)
        metadata = inspect_database(engine)
        return metadata, fingerprint_schema(metadata)

    except CustomerDatabaseConnectionError:
        raise

    except SchemaIntrospectionError:
        raise

    except SQLAlchemyError as exc:
        logger.info(
            "Customer schema introspection failed: %s",
            type(exc).__name__
        )
        raise SchemaIntrospectionError(
            "The customer database schema could not be inspected."
        ) from exc

    except Exception as exc:
        logger.info(
            "Customer schema introspection failed unexpectedly: %s",
            type(exc).__name__
        )
        raise SchemaIntrospectionError(
            "The customer database schema could not be inspected."
        ) from exc

    finally:
        if engine is not None:
            engine.dispose()


def get_schema_snapshot(
    db: Session,
    connection_id: object
) -> DatabaseSchemaSnapshot | None:
    return db.scalar(
        select(DatabaseSchemaSnapshot).where(
            DatabaseSchemaSnapshot.connection_id == connection_id
        )
    )


def delete_schema_snapshot(db: Session, connection_id: object) -> None:
    """Remove stale metadata when a connection target changes."""
    db.execute(
        delete(DatabaseSchemaSnapshot).where(
            DatabaseSchemaSnapshot.connection_id == connection_id
        )
    )


def refresh_schema(
    db: Session,
    connection: DatabaseConnection
) -> SchemaRefreshResult:
    """
    Introspect and persist schema metadata.

    Any failure before commit leaves the existing snapshot untouched. A commit
    failure rolls back and surfaces a safe error.
    """
    metadata, fingerprint = introspect_connection(connection)
    summary = summarize_schema(metadata)
    now = datetime.now(timezone.utc)

    snapshot = get_schema_snapshot(db, connection.id)

    if snapshot is None:
        previous_fingerprint = None
        changes = diff_schema_metadata(None, metadata)
        snapshot = DatabaseSchemaSnapshot(
            connection_id=connection.id,
            company_id=connection.company_id,
            fingerprint=fingerprint,
            schema_version=1,
            metadata_json=metadata,
            last_introspected_at=now
        )
        db.add(snapshot)
        status = "created"

    else:
        previous_fingerprint = snapshot.fingerprint

        stored_fingerprint_is_valid = schema_snapshot_fingerprint_is_valid(
            snapshot.metadata_json,
            snapshot.fingerprint,
        )

        if stored_fingerprint_is_valid and snapshot.fingerprint == fingerprint:
            snapshot.last_introspected_at = now
            changes = diff_schema_metadata(
                snapshot.metadata_json,
                metadata
            )
            status = "unchanged"

        else:
            changes = diff_schema_metadata(
                snapshot.metadata_json,
                metadata
            )
            snapshot.fingerprint = fingerprint
            snapshot.schema_version += 1
            snapshot.metadata_json = metadata
            snapshot.last_introspected_at = now
            status = "updated"

    try:
        db.commit()

    except SQLAlchemyError as exc:
        db.rollback()
        logger.info(
            "Customer schema metadata commit failed: %s",
            type(exc).__name__
        )
        raise SchemaRefreshError(
            "The schema metadata could not be saved."
        ) from exc

    try:
        db.refresh(snapshot)

    except SQLAlchemyError:
        # The commit already succeeded. A refresh failure must not report the
        # snapshot as unsaved or tempt callers to roll back committed data.
        logger.info("Customer schema metadata refresh failed after commit")

    # The JSONB snapshot is committed and is the source of truth. Now mirror
    # it into the connection's derived JSON file. A file failure is logged
    # by the storage service and must never fail this committed refresh;
    # the next refresh regenerates the file from the snapshot.
    try:
        update_schema_file(connection, snapshot)
    except Exception:  # logging inside update_schema_file normally handles this
        logger.exception(
            "Failed to update schema JSON file for connection %s", connection.id
        )

    return SchemaRefreshResult(
        snapshot=snapshot,
        status=status,
        previous_fingerprint=previous_fingerprint,
        changes=changes,
        summary=summary
    )
