"""
Metadata-only introspection of a customer PostgreSQL schema.

This module never selects business rows. It uses SQLAlchemy's Inspector for
tables, views, columns, primary keys, foreign keys and indexes, then produces
a deterministic, JSON-serializable metadata document.
"""

import hashlib
import json
import logging
import re
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings

logger = logging.getLogger("queryagent.schemainspect")

SYSTEM_SCHEMAS = frozenset(
    {"pg_catalog", "information_schema", "pg_toast", "temp"}
)
SYSTEM_SCHEMA_PREFIXES = ("pg_temp_", "pg_toast_temp_")

_MAX_DEFAULT_LENGTH = 2000
_MAX_TYPE_LENGTH = 500


class SchemaIntrospectionError(Exception):
    """A safe, user-facing schema introspection failure."""


def _is_system_schema(name: str) -> bool:
    normalized = (name or "").strip().lower()
    return (
        normalized in SYSTEM_SCHEMAS
        or any(normalized.startswith(prefix) for prefix in SYSTEM_SCHEMA_PREFIXES)
    )


def _configured_schemas() -> list[str]:
    return [
        entry.strip()
        for entry in (settings.DB_SCHEMA_ALLOWLIST or "").split(",")
        if entry.strip()
    ]


def _selected_schemas(inspector) -> list[str]:
    try:
        available = inspector.get_schema_names()
    except (SQLAlchemyError, NotImplementedError) as exc:
        raise SchemaIntrospectionError(
            "The database schema list could not be read."
        ) from exc

    allowed = _configured_schemas()
    selected = [
        schema
        for schema in sorted(set(available))
        if not _is_system_schema(schema)
        and (not allowed or schema in allowed)
    ]

    return selected


def _safe_text(value: Any, limit: int) -> str | None:
    if value is None:
        return None

    try:
        text = str(value)
    except Exception:
        text = type(value).__name__

    if len(text) > limit:
        return text[:limit]

    return text


def _type_text(value: Any) -> str:
    if value is None:
        return "unknown"

    try:
        text = str(value)
    except Exception:
        text = type(value).__name__

    # A plain object's repr contains a memory address, which would make the
    # fingerprint unstable. SQLAlchemy type objects have meaningful stable
    # string forms, so this only affects unsupported/custom types.
    if not text or " object at 0x" in text:
        return type(value).__name__

    return text[:_MAX_TYPE_LENGTH]


def _columns_for_table(
    inspector,
    table_name: str,
    schema: str,
    primary_key_columns: list[str]
) -> list[dict[str, Any]]:
    try:
        columns = inspector.get_columns(table_name, schema=schema)
    except (SQLAlchemyError, NotImplementedError) as exc:
        raise SchemaIntrospectionError(
            f"Columns could not be read for {schema}.{table_name}."
        ) from exc

    primary_key_set = set(primary_key_columns)
    result = []

    for position, column in enumerate(columns, start=1):
        name = str(column.get("name", ""))
        column_type = _type_text(column.get("type"))
        result.append(
            {
                "name": name,
                "data_type": column_type,
                "nullable": bool(column.get("nullable", True)),
                "default": _safe_text(
                    column.get("default"),
                    _MAX_DEFAULT_LENGTH
                ),
                "primary_key": name in primary_key_set,
                "ordinal_position": position
            }
        )

    return result


def _primary_key_for_table(
    inspector,
    table_name: str,
    schema: str
) -> dict[str, Any]:
    try:
        constraint = inspector.get_pk_constraint(table_name, schema=schema)
    except (SQLAlchemyError, NotImplementedError):
        return {"name": None, "columns": []}

    columns = [str(column) for column in constraint.get("constrained_columns") or []]
    return {
        "name": constraint.get("name"),
        "columns": columns
    }


def _foreign_keys_for_table(
    inspector,
    table_name: str,
    schema: str
) -> list[dict[str, Any]]:
    try:
        foreign_keys = inspector.get_foreign_keys(table_name, schema=schema)
    except (SQLAlchemyError, NotImplementedError):
        return []

    result = []

    for foreign_key in foreign_keys:
        result.append(
            {
                "name": foreign_key.get("name"),
                "constrained_columns": [
                    str(column)
                    for column in foreign_key.get("constrained_columns") or []
                ],
                "referred_schema": foreign_key.get("referred_schema"),
                "referred_table": foreign_key.get("referred_table"),
                "referred_columns": [
                    str(column)
                    for column in foreign_key.get("referred_columns") or []
                ]
            }
        )

    return sorted(
        result,
        key=lambda item: (
            item["name"] or "",
            item["constrained_columns"],
            item["referred_table"] or "",
            item["referred_columns"]
        )
    )


def _indexes_for_table(
    inspector,
    table_name: str,
    schema: str,
    primary_key: dict[str, Any]
) -> list[dict[str, Any]]:
    try:
        indexes = inspector.get_indexes(table_name, schema=schema)
    except (SQLAlchemyError, NotImplementedError):
        indexes = []

    result = []

    for index in indexes:
        result.append(
            {
                "name": index.get("name"),
                "columns": [
                    str(column)
                    for column in index.get("column_names") or []
                ],
                "unique": bool(index.get("unique", False)),
                "primary": False
            }
        )

    primary_columns = primary_key.get("columns") or []
    if primary_columns:
        primary_name = primary_key.get("name") or f"{table_name}_pkey"
        primary_index = {
            "name": primary_name,
            "columns": list(primary_columns),
            "unique": True,
            "primary": True
        }
        if not any(
            index["name"] == primary_name
            or (
                index["columns"] == primary_columns
                and index["unique"]
            )
            for index in result
        ):
            result.append(primary_index)

    return sorted(
        result,
        key=lambda item: (
            item["name"] or "",
            item["columns"]
        )
    )


def _table_metadata(
    inspector,
    table_name: str,
    schema: str,
    table_type: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    primary_key = _primary_key_for_table(inspector, table_name, schema)
    columns = _columns_for_table(
        inspector,
        table_name,
        schema,
        primary_key["columns"]
    )
    foreign_keys = _foreign_keys_for_table(inspector, table_name, schema)
    indexes = _indexes_for_table(
        inspector,
        table_name,
        schema,
        primary_key
    )

    table = {
        "schema": schema,
        "name": str(table_name),
        "type": table_type,
        "columns": columns,
        "primary_key": primary_key,
        "foreign_keys": foreign_keys,
        "indexes": indexes
    }

    relationships = []
    for foreign_key in foreign_keys:
        relationships.append(
            {
                "name": foreign_key["name"],
                "source_schema": schema,
                "source_table": str(table_name),
                "source_columns": foreign_key["constrained_columns"],
                "target_schema": (
                    foreign_key["referred_schema"] or schema
                ),
                "target_table": foreign_key["referred_table"],
                "target_columns": foreign_key["referred_columns"]
            }
        )

    return table, relationships


def inspect_database(engine: Engine) -> dict[str, Any]:
    """
    Inspect all permitted schemas and return a deterministic metadata document.

    Only catalog/metadata APIs are used. No table rows are read.
    """
    try:
        inspector = inspect(engine)
        schemas = _selected_schemas(inspector)
    except SchemaIntrospectionError:
        raise
    except (SQLAlchemyError, NotImplementedError) as exc:
        raise SchemaIntrospectionError(
            "The database schema could not be inspected."
        ) from exc

    schema_documents = []
    relationships: list[dict[str, Any]] = []
    table_count = 0
    column_count = 0

    for schema in schemas:
        try:
            table_names = sorted(set(inspector.get_table_names(schema=schema)))
            view_names = sorted(set(inspector.get_view_names(schema=schema)))
        except (SQLAlchemyError, NotImplementedError) as exc:
            raise SchemaIntrospectionError(
                f"The objects in schema {schema} could not be listed."
            ) from exc

        materialized_view_names: list[str] = []
        get_materialized = getattr(
            inspector,
            "get_materialized_view_names",
            None
        )
        if callable(get_materialized):
            try:
                materialized_view_names = sorted(
                    set(get_materialized(schema=schema))
                )
            except (SQLAlchemyError, NotImplementedError):
                materialized_view_names = []

        tables = []

        objects = (
            [(name, "table") for name in table_names]
            + [(name, "view") for name in view_names]
            + [
                (name, "materialized_view")
                for name in materialized_view_names
                if name not in view_names
            ]
        )

        for table_name, table_type in sorted(objects, key=lambda item: item[0]):
            table_count += 1
            if table_count > settings.DB_SCHEMA_MAX_TABLES:
                raise SchemaIntrospectionError(
                    "The database schema contains too many tables to inspect safely."
                )

            table, table_relationships = _table_metadata(
                inspector,
                table_name,
                schema,
                table_type
            )
            column_count += len(table["columns"])
            if column_count > settings.DB_SCHEMA_MAX_COLUMNS:
                raise SchemaIntrospectionError(
                    "The database schema contains too many columns to inspect safely."
                )

            tables.append(table)
            relationships.extend(table_relationships)

        schema_documents.append(
            {
                "name": schema,
                "tables": tables
            }
        )

    relationships = sorted(
        relationships,
        key=lambda item: (
            item["source_schema"],
            item["source_table"],
            item["source_columns"],
            item["target_schema"],
            item["target_table"] or "",
            item["target_columns"]
        )
    )

    return {
        "format_version": 1,
        "schemas": schema_documents,
        "relationships": relationships
    }


def canonical_metadata(metadata: dict[str, Any]) -> str:
    """Stable serialization used for hashing and change detection."""
    return json.dumps(
        metadata,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True
    )


def fingerprint_schema(metadata: dict[str, Any]) -> str:
    """SHA-256 of the canonical structural metadata (no secrets, no rows)."""
    return hashlib.sha256(
        canonical_metadata(metadata).encode("utf-8")
    ).hexdigest()


_FINGERPRINT_PATTERN = re.compile(r"[0-9a-f]{64}")


def is_valid_schema_fingerprint(value: Any) -> bool:
    """Return True only for a lowercase 64-character SHA-256 hex digest."""
    return (
        isinstance(value, str)
        and _FINGERPRINT_PATTERN.fullmatch(value) is not None
    )


def schema_snapshot_fingerprint_is_valid(
    metadata: Any,
    fingerprint: Any,
) -> bool:
    """Verify a stored fingerprint against the recomputed metadata hash."""
    if not is_valid_schema_fingerprint(fingerprint):
        return False
    try:
        recomputed = fingerprint_schema(metadata)
    except (TypeError, ValueError):
        return False
    return recomputed == fingerprint


def summarize_schema(metadata: dict[str, Any]) -> dict[str, Any]:
    schemas = metadata.get("schemas") or []
    tables = [
        table
        for schema in schemas
        for table in (schema.get("tables") or [])
    ]

    return {
        "schema_names": [str(schema.get("name")) for schema in schemas],
        "table_count": sum(1 for table in tables if table.get("type") == "table"),
        "view_count": sum(
            1 for table in tables if table.get("type") != "table"
        ),
        "column_count": sum(
            len(table.get("columns") or []) for table in tables
        ),
        "relationship_count": len(metadata.get("relationships") or []),
        "index_count": sum(
            len(table.get("indexes") or []) for table in tables
        )
    }
