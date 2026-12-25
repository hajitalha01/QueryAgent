"""
Deterministic schema inventory and candidate selection (Phase 4B, Step 2).

The authoritative schema document is the PostgreSQL JSONB snapshot stored
in ``database_schema_snapshots.metadata_json``. The derived JSON file
mirror is intentionally never read here.

This module performs no LLM calls, no embeddings, no SQL generation and
no customer row access. It only matches terms against the saved structural
metadata and returns fully qualified ``schema.table.column`` references
that provably exist in that metadata.
"""

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Literal

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.models.database_connection import DatabaseConnection
from app.schemas.question_understanding import (
    FieldReference,
    QuestionUnderstanding,
)
from app.services.customer_database_service import (
    CustomerDatabaseAccessError,
    get_authorized_database_connection,
)
from app.services.schema_introspection_service import (
    fingerprint_schema,
    is_valid_schema_fingerprint,
)
from app.services.schema_metadata_service import get_schema_snapshot

logger = logging.getLogger("queryagent.schemaselector")

_MAX_SELECTION_TERMS = 200


class SchemaSelectorError(Exception):
    """Base class for safe, user-facing schema selection failures."""


class SchemaSelectorConnectionError(SchemaSelectorError):
    """The connection is missing, invalid, or not owned by this company."""


class SchemaSnapshotNotFoundError(SchemaSelectorError):
    """No schema snapshot has been saved for this connection yet."""


class SchemaEmptyError(SchemaSelectorError):
    """The saved schema snapshot contains no tables."""


class SchemaMetadataMalformedError(SchemaSelectorError):
    """The saved schema metadata does not match the expected structure."""


class SchemaSnapshotIntegrityError(SchemaSelectorError):
    """The saved snapshot fingerprint or metadata failed integrity checks."""


class SchemaConversationAnchorError(SchemaSelectorError):
    """The conversation is not bound to the current verified schema."""


_SNAPSHOT_INTEGRITY_MESSAGE = (
    "The saved schema metadata failed integrity verification. "
    "Refresh the database schema and try again."
)
_MISSING_ANCHOR_MESSAGE = (
    "The conversation is not bound to a valid verified schema. "
    "Re-anchor the conversation before sending messages."
)
_SCHEMA_DRIFT_MESSAGE = (
    "The database schema has changed since this conversation was anchored. "
    "Re-anchor the conversation to the current verified schema before "
    "sending messages."
)


def _malformed(label: str) -> SchemaMetadataMalformedError:
    return SchemaMetadataMalformedError(
        f"The saved schema metadata is malformed ({label})."
    )


def _require_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _malformed(label)
    return value


def _require_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise _malformed(label)
    return value


def _require_name(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _malformed(label)
    return value


def _optional_name(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _require_name(value, label)


def _str_tuple(value: Any, label: str) -> tuple[str, ...]:
    items = _require_list(value, label)
    return tuple(_require_name(item, label) for item in items)


def _normalize_key(value: str) -> str:
    """Deterministic loose key: case, whitespace and hyphens are ignored."""
    normalized = re.sub(r"[\s\-]+", "_", value.strip().lower())
    return re.sub(r"_+", "_", normalized)


def _sort_key_text(value: str) -> tuple[str, str]:
    return (value.lower(), value)


@dataclass(frozen=True)
class ColumnInfo:
    schema_name: str
    table: str
    name: str
    data_type: str
    nullable: bool
    primary_key: bool
    ordinal_position: int

    @property
    def qualified_name(self) -> str:
        return f"{self.schema_name}.{self.table}.{self.name}"

    @property
    def field_reference(self) -> FieldReference:
        return _field_reference_for(self)


@dataclass(frozen=True)
class ForeignKeyInfo:
    name: str | None
    constrained_columns: tuple[str, ...]
    referred_schema: str | None
    referred_table: str | None
    referred_columns: tuple[str, ...]


@dataclass(frozen=True)
class TableInfo:
    schema_name: str
    name: str
    table_type: str
    columns: tuple[ColumnInfo, ...]
    primary_key_name: str | None
    primary_key_columns: tuple[str, ...]
    foreign_keys: tuple[ForeignKeyInfo, ...]

    @property
    def qualified_name(self) -> str:
        return f"{self.schema_name}.{self.name}"


@dataclass(frozen=True)
class RelationshipInfo:
    """One foreign-key-derived relationship between two tables."""

    name: str | None
    source_schema: str
    source_table: str
    source_columns: tuple[str, ...]
    target_schema: str
    target_table: str | None
    target_columns: tuple[str, ...]

    @property
    def source_qualified_name(self) -> str:
        return f"{self.source_schema}.{self.source_table}"

    @property
    def target_qualified_name(self) -> str | None:
        if self.target_table is None:
            return None
        return f"{self.target_schema}.{self.target_table}"


@dataclass(frozen=True)
class SchemaInventory:
    """
    Deterministic, validated view over one snapshot's metadata document.

    Tables and columns are stored with their canonical (actual) casing
    and sorted deterministically, independent of insertion order.
    """

    connection_id: uuid.UUID
    company_id: uuid.UUID
    fingerprint: str
    schema_version: int
    last_introspected_at: datetime | None
    schemas: tuple[str, ...]
    tables: tuple[TableInfo, ...]
    relationships: tuple[RelationshipInfo, ...]
    _tables_by_lower_key: dict[tuple[str, str], tuple[TableInfo, ...]] = field(
        default_factory=dict, repr=False, compare=False
    )
    _columns_by_lower_key: dict[
        tuple[str, str, str], tuple[ColumnInfo, ...]
    ] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        tables_by_key: dict[tuple[str, str], list[TableInfo]] = {}
        columns_by_key: dict[tuple[str, str, str], list[ColumnInfo]] = {}
        for table in self.tables:
            key = (table.schema_name.lower(), table.name.lower())
            tables_by_key.setdefault(key, []).append(table)
            for column in table.columns:
                column_key = (key[0], key[1], column.name.lower())
                columns_by_key.setdefault(column_key, []).append(column)

        object.__setattr__(
            self,
            "_tables_by_lower_key",
            {key: tuple(items) for key, items in tables_by_key.items()},
        )
        object.__setattr__(
            self,
            "_columns_by_lower_key",
            {key: tuple(items) for key, items in columns_by_key.items()},
        )

    def find_table(
        self, schema_name: str, table_name: str
    ) -> TableInfo | None:
        """Case-insensitive exact lookup; ``None`` if absent or case-ambiguous."""
        matches = self._tables_by_lower_key.get(
            (schema_name.lower(), table_name.lower()), ()
        )
        return matches[0] if len(matches) == 1 else None

    def find_column(self, reference: FieldReference) -> ColumnInfo | None:
        """Case-insensitive exact lookup; ``None`` if absent or case-ambiguous."""
        matches = self._columns_by_lower_key.get(
            (
                reference.schema_name.lower(),
                reference.table.lower(),
                reference.column.lower(),
            ),
            (),
        )
        return matches[0] if len(matches) == 1 else None


def _schema_column_document(column: ColumnInfo) -> dict[str, Any]:
    return {
        "name": column.name,
        "data_type": column.data_type,
        "nullable": column.nullable,
        "primary_key": column.primary_key,
        "ordinal_position": column.ordinal_position,
    }


def _schema_table_document(table: TableInfo) -> dict[str, Any]:
    return {
        "schema": table.schema_name,
        "name": table.name,
        "qualified_name": table.qualified_name,
        "type": table.table_type,
        "columns": [
            _schema_column_document(column) for column in table.columns
        ],
        "primary_key": {
            "name": table.primary_key_name,
            "columns": list(table.primary_key_columns),
        },
        "foreign_keys": [
            {
                "name": foreign_key.name,
                "constrained_columns": list(
                    foreign_key.constrained_columns
                ),
                "referred_schema": foreign_key.referred_schema,
                "referred_table": foreign_key.referred_table,
                "referred_columns": list(foreign_key.referred_columns),
            }
            for foreign_key in table.foreign_keys
        ],
    }


def _schema_relationship_document(
    relationship: RelationshipInfo,
) -> dict[str, Any]:
    return {
        "name": relationship.name,
        "source_schema": relationship.source_schema,
        "source_table": relationship.source_table,
        "source_columns": list(relationship.source_columns),
        "target_schema": relationship.target_schema,
        "target_table": relationship.target_table,
        "target_columns": list(relationship.target_columns),
    }


def _selected_table_names(
    inventory: SchemaInventory,
    selected_tables: Iterable[str] | None,
) -> set[str] | None:
    if selected_tables is None:
        return None

    selected: set[str] = set()
    for item in selected_tables:
        if not isinstance(item, str):
            raise SchemaSelectorError("Selected tables must be strings")
        parts = [part.strip() for part in item.split(".")]
        if len(parts) != 2 or not all(parts):
            raise SchemaSelectorError(
                "Selected tables must be fully qualified as schema.table"
            )
        table = inventory.find_table(parts[0], parts[1])
        if table is None:
            raise SchemaSelectorError(
                "A selected schema table was not found in the inventory"
            )
        selected.add(table.qualified_name)
    return selected


def build_schema_context_document(
    inventory: SchemaInventory,
    *,
    selected_tables: Iterable[str] | None = None,
) -> dict[str, Any]:
    """
    Build one complete, sanitized structured schema document.

    The document contains canonical schemas, tables, columns, data types,
    primary keys, foreign keys and relationships only. It contains no
    connection settings, credentials, table rows or file paths. Passing
    ``selected_tables`` restricts the document to those validated tables
    and relationships whose source and target are both selected; it never
    silently drops a requested selected table.
    """
    if not isinstance(inventory, SchemaInventory):
        raise SchemaSelectorError("A schema inventory is required")

    selected = _selected_table_names(inventory, selected_tables)
    schemas_document: list[dict[str, Any]] = []
    for schema_name in inventory.schemas:
        tables = [
            _schema_table_document(table)
            for table in inventory.tables
            if table.schema_name == schema_name
            and (selected is None or table.qualified_name in selected)
        ]
        if selected is not None and not tables:
            continue
        schemas_document.append({"name": schema_name, "tables": tables})

    relationships = [
        _schema_relationship_document(relationship)
        for relationship in inventory.relationships
        if selected is None
        or (
            relationship.source_qualified_name in selected
            and relationship.target_qualified_name in selected
        )
    ]

    return {
        "format_version": 1,
        "fingerprint": inventory.fingerprint,
        "schema_version": inventory.schema_version,
        "schemas": schemas_document,
        "relationships": relationships,
    }


def render_schema_context_json(
    inventory: SchemaInventory,
    *,
    selected_tables: Iterable[str] | None = None,
) -> str:
    """Serialize the complete sanitized schema document as one JSON text."""
    return json.dumps(
        build_schema_context_document(
            inventory, selected_tables=selected_tables
        ),
        separators=(",", ":"),
        ensure_ascii=True,
    )


def build_schema_catalog_document(
    inventory: SchemaInventory,
) -> dict[str, Any]:
    """
    Build a complete compact catalog of schemas, tables, columns and
    relationship names for Stage 1 schema selection. Nothing is omitted
    or truncated.
    """
    if not isinstance(inventory, SchemaInventory):
        raise SchemaSelectorError("A schema inventory is required")

    schemas_document = [
        {
            "name": schema_name,
            "tables": [
                {
                    "qualified_name": table.qualified_name,
                    "name": table.name,
                    "columns": [column.name for column in table.columns],
                }
                for table in inventory.tables
                if table.schema_name == schema_name
            ],
        }
        for schema_name in inventory.schemas
    ]
    relationships = [
        {
            "name": relationship.name,
            "source": relationship.source_qualified_name,
            "source_columns": list(relationship.source_columns),
            "target": relationship.target_qualified_name,
            "target_columns": list(relationship.target_columns),
        }
        for relationship in inventory.relationships
    ]
    return {
        "format_version": 1,
        "fingerprint": inventory.fingerprint,
        "schema_version": inventory.schema_version,
        "schemas": schemas_document,
        "relationships": relationships,
    }


def render_schema_catalog_json(inventory: SchemaInventory) -> str:
    """Serialize the complete compact schema catalog as one JSON text."""
    return json.dumps(
        build_schema_catalog_document(inventory),
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _field_reference_for(column: ColumnInfo) -> FieldReference:
    try:
        return FieldReference(
            schema_name=column.schema_name,
            table=column.table,
            column=column.name,
        )
    except ValidationError as exc:
        # Exotic identifiers (embedded whitespace/dots, very long names)
        # exist in the metadata but cannot be represented by the Step 1
        # schema. Surface that as malformed metadata, not a crash.
        raise _malformed(
            f"identifier {column.qualified_name!r} cannot be represented"
        ) from exc


def build_schema_inventory_from_metadata(
    metadata: Any,
    *,
    connection_id: uuid.UUID,
    company_id: uuid.UUID,
    fingerprint: str,
    schema_version: int,
    last_introspected_at: datetime | None,
) -> SchemaInventory:
    """
    Validate a snapshot metadata document and build a deterministic inventory.

    Expected shape (produced by ``schema_introspection_service``)::
        {format_version, schemas: [{name, tables: [{schema, name, type,
        columns: [{name, data_type, nullable, primary_key, ordinal_position}],
        primary_key: {name, columns}, foreign_keys: [{name,
        constrained_columns, referred_schema, referred_table,
        referred_columns}], indexes}]}], relationships: [{name,
        source_schema, source_table, source_columns, target_schema,
        target_table, target_columns}]}

    Structural problems raise :class:`SchemaMetadataMalformedError`;
    a structurally valid document with no tables raises
    :class:`SchemaEmptyError`. Unknown extra keys are ignored.
    """
    metadata = _require_mapping(metadata, "metadata")
    if "schemas" not in metadata:
        raise _malformed("schemas")

    schemas_raw = _require_list(metadata.get("schemas"), "schemas")

    schema_names: list[str] = []
    seen_schemas: set[str] = set()
    tables: list[TableInfo] = []

    for schema_index, schema_entry in enumerate(schemas_raw):
        schema_label = f"schemas[{schema_index}]"
        schema_entry = _require_mapping(schema_entry, schema_label)
        schema_name = _require_name(
            schema_entry.get("name"), f"{schema_label}.name"
        )
        if schema_name in seen_schemas:
            raise _malformed(f"duplicate schema {schema_name!r}")
        seen_schemas.add(schema_name)
        schema_names.append(schema_name)

        tables_raw = _require_list(
            schema_entry.get("tables", []), f"{schema_name}.tables"
        )
        seen_tables: set[str] = set()

        for table_index, table_entry in enumerate(tables_raw):
            table_label = f"{schema_name}.tables[{table_index}]"
            table_entry = _require_mapping(table_entry, table_label)

            declared_schema = _optional_name(
                table_entry.get("schema"), f"{table_label}.schema"
            )
            if declared_schema is not None and declared_schema != schema_name:
                raise _malformed(f"{table_label}.schema mismatch")

            table_name = _require_name(
                table_entry.get("name"), f"{table_label}.name"
            )
            if table_name in seen_tables:
                raise _malformed(
                    f"duplicate table {schema_name}.{table_name}"
                )
            seen_tables.add(table_name)

            table_type = _require_name(
                table_entry.get("type", "table"), f"{table_label}.type"
            )

            primary_key_raw = table_entry.get("primary_key") or {}
            primary_key_raw = _require_mapping(
                primary_key_raw, f"{table_label}.primary_key"
            )
            primary_key_name = _optional_name(
                primary_key_raw.get("name"),
                f"{table_label}.primary_key.name",
            )
            declared_pk_columns = _str_tuple(
                primary_key_raw.get("columns", []),
                f"{table_label}.primary_key.columns",
            )

            columns_raw = _require_list(
                table_entry.get("columns", []), f"{table_label}.columns"
            )
            parsed_columns: list[dict[str, Any]] = []
            seen_columns: set[str] = set()
            for column_index, column_entry in enumerate(columns_raw):
                column_label = f"{table_label}.columns[{column_index}]"
                column_entry = _require_mapping(column_entry, column_label)
                column_name = _require_name(
                    column_entry.get("name"), f"{column_label}.name"
                )
                if column_name in seen_columns:
                    raise _malformed(
                        f"duplicate column {schema_name}.{table_name}.{column_name}"
                    )
                seen_columns.add(column_name)

                data_type_raw = column_entry.get("data_type")
                if data_type_raw is None:
                    data_type = "unknown"
                else:
                    data_type = _require_name(
                        data_type_raw, f"{column_label}.data_type"
                    )

                nullable_raw = column_entry.get("nullable", True)
                if nullable_raw is None:
                    nullable = True
                elif isinstance(nullable_raw, bool):
                    nullable = nullable_raw
                else:
                    raise _malformed(f"{column_label}.nullable")

                flagged_pk = column_entry.get("primary_key", False)
                if flagged_pk is None:
                    flagged_pk = False
                elif not isinstance(flagged_pk, bool):
                    raise _malformed(f"{column_label}.primary_key")

                ordinal_raw = column_entry.get(
                    "ordinal_position", column_index + 1
                )
                if isinstance(ordinal_raw, bool) or not isinstance(
                    ordinal_raw, int
                ):
                    raise _malformed(f"{column_label}.ordinal_position")

                parsed_columns.append(
                    {
                        "name": column_name,
                        "data_type": data_type,
                        "nullable": nullable,
                        "flagged_primary_key": flagged_pk,
                        "ordinal_position": ordinal_raw,
                        "index": column_index,
                    }
                )

            column_names = {item["name"] for item in parsed_columns}
            primary_key_columns: list[str] = []
            for pk_column in declared_pk_columns:
                if pk_column not in column_names:
                    raise _malformed(
                        f"{table_label}.primary_key.columns unknown column {pk_column!r}"
                    )
                if pk_column not in primary_key_columns:
                    primary_key_columns.append(pk_column)
            for item in parsed_columns:
                if item["flagged_primary_key"] and (
                    item["name"] not in primary_key_columns
                ):
                    primary_key_columns.append(item["name"])
            primary_key_set = set(primary_key_columns)

            parsed_columns.sort(
                key=lambda item: (item["ordinal_position"], item["index"])
            )
            columns = tuple(
                ColumnInfo(
                    schema_name=schema_name,
                    table=table_name,
                    name=item["name"],
                    data_type=item["data_type"],
                    nullable=item["nullable"],
                    primary_key=item["name"] in primary_key_set,
                    ordinal_position=item["ordinal_position"],
                )
                for item in parsed_columns
            )

            foreign_keys_raw = _require_list(
                table_entry.get("foreign_keys", []),
                f"{table_label}.foreign_keys",
            )
            foreign_keys: list[ForeignKeyInfo] = []
            for fk_index, fk_entry in enumerate(foreign_keys_raw):
                fk_label = f"{table_label}.foreign_keys[{fk_index}]"
                fk_entry = _require_mapping(fk_entry, fk_label)
                foreign_keys.append(
                    ForeignKeyInfo(
                        name=_optional_name(
                            fk_entry.get("name"), f"{fk_label}.name"
                        ),
                        constrained_columns=_str_tuple(
                            fk_entry.get("constrained_columns", []),
                            f"{fk_label}.constrained_columns",
                        ),
                        referred_schema=_optional_name(
                            fk_entry.get("referred_schema"),
                            f"{fk_label}.referred_schema",
                        ),
                        referred_table=_optional_name(
                            fk_entry.get("referred_table"),
                            f"{fk_label}.referred_table",
                        ),
                        referred_columns=_str_tuple(
                            fk_entry.get("referred_columns", []),
                            f"{fk_label}.referred_columns",
                        ),
                    )
                )

            tables.append(
                TableInfo(
                    schema_name=schema_name,
                    name=table_name,
                    table_type=table_type,
                    columns=columns,
                    primary_key_name=primary_key_name,
                    primary_key_columns=tuple(primary_key_columns),
                    foreign_keys=tuple(foreign_keys),
                )
            )

    if not tables:
        raise SchemaEmptyError(
            "The saved schema contains no tables. "
            "Refresh the schema for this connection."
        )

    tables_sorted = tuple(
        sorted(
            tables,
            key=lambda table: (
                _sort_key_text(table.schema_name),
                _sort_key_text(table.name),
            ),
        )
    )
    schemas_sorted = tuple(
        sorted(seen_schemas, key=_sort_key_text)
    )

    relationships: list[RelationshipInfo] = []
    if "relationships" in metadata:
        relationships_raw = _require_list(
            metadata.get("relationships"), "relationships"
        )
        for rel_index, rel_entry in enumerate(relationships_raw):
            rel_label = f"relationships[{rel_index}]"
            rel_entry = _require_mapping(rel_entry, rel_label)
            source_schema = _require_name(
                rel_entry.get("source_schema"), f"{rel_label}.source_schema"
            )
            target_schema = _optional_name(
                rel_entry.get("target_schema"), f"{rel_label}.target_schema"
            )
            relationships.append(
                RelationshipInfo(
                    name=_optional_name(
                        rel_entry.get("name"), f"{rel_label}.name"
                    ),
                    source_schema=source_schema,
                    source_table=_require_name(
                        rel_entry.get("source_table"),
                        f"{rel_label}.source_table",
                    ),
                    source_columns=_str_tuple(
                        rel_entry.get("source_columns", []),
                        f"{rel_label}.source_columns",
                    ),
                    target_schema=target_schema or source_schema,
                    target_table=_optional_name(
                        rel_entry.get("target_table"),
                        f"{rel_label}.target_table",
                    ),
                    target_columns=_str_tuple(
                        rel_entry.get("target_columns", []),
                        f"{rel_label}.target_columns",
                    ),
                )
            )
    else:
        # Fallback for documents without the top-level list: derive the
        # same relationships from the per-table foreign keys.
        for table in tables_sorted:
            for fk in table.foreign_keys:
                relationships.append(
                    RelationshipInfo(
                        name=fk.name,
                        source_schema=table.schema_name,
                        source_table=table.name,
                        source_columns=fk.constrained_columns,
                        target_schema=fk.referred_schema or table.schema_name,
                        target_table=fk.referred_table,
                        target_columns=fk.referred_columns,
                    )
                )

    relationships_sorted = tuple(
        sorted(
            relationships,
            key=lambda rel: (
                _sort_key_text(rel.source_schema),
                _sort_key_text(rel.source_table),
                rel.source_columns,
                _sort_key_text(rel.target_schema),
                _sort_key_text(rel.target_table or ""),
                rel.target_columns,
                rel.name or "",
            ),
        )
    )

    return SchemaInventory(
        connection_id=connection_id,
        company_id=company_id,
        fingerprint=fingerprint,
        schema_version=schema_version,
        last_introspected_at=last_introspected_at,
        schemas=schemas_sorted,
        tables=tables_sorted,
        relationships=relationships_sorted,
    )


def _coerce_connection_id(connection_id: object) -> uuid.UUID:
    if isinstance(connection_id, uuid.UUID):
        return connection_id
    if isinstance(connection_id, str):
        try:
            return uuid.UUID(connection_id)
        except ValueError:
            pass
    raise SchemaSelectorConnectionError("Database connection not found")


def _validated_connection(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    connection_id: object,
) -> DatabaseConnection:
    """
    Return the connection only if it belongs to this user AND this company.

    Mirrors ``conversation_service._validate_connection``: user ownership is
    proven by ``get_authorized_database_connection`` (company owner match),
    then the company match is enforced explicitly. Any mismatch -- invalid
    ID, another user's connection, another company's connection -- is
    reported identically as not found, so no existence information leaks.
    """
    if not isinstance(user_id, uuid.UUID) or not isinstance(
        company_id, uuid.UUID
    ):
        raise SchemaSelectorConnectionError("Database connection not found")

    parsed_connection_id = _coerce_connection_id(connection_id)

    try:
        connection = get_authorized_database_connection(
            db, parsed_connection_id, user_id
        )
    except CustomerDatabaseAccessError as exc:
        raise SchemaSelectorConnectionError(
            "Database connection not found"
        ) from exc

    if connection.company_id != company_id:
        raise SchemaSelectorConnectionError("Database connection not found")

    return connection


def _verified_snapshot_fingerprint(
    metadata: Any,
    stored_fingerprint: Any,
) -> str:
    """Validate fingerprint format and match it to a fresh metadata hash."""
    if not is_valid_schema_fingerprint(stored_fingerprint):
        raise SchemaSnapshotIntegrityError(_SNAPSHOT_INTEGRITY_MESSAGE)
    try:
        recomputed = fingerprint_schema(metadata)
    except (TypeError, ValueError) as exc:
        raise SchemaMetadataMalformedError(
            "The saved schema metadata is malformed (metadata)."
        ) from exc
    if recomputed != stored_fingerprint:
        raise SchemaSnapshotIntegrityError(_SNAPSHOT_INTEGRITY_MESSAGE)
    return recomputed


def verify_conversation_schema_anchor(
    anchor: Any,
    inventory: SchemaInventory,
) -> None:
    """Accept only a well-formed anchor matching the verified inventory."""
    if not is_valid_schema_fingerprint(anchor):
        raise SchemaConversationAnchorError(_MISSING_ANCHOR_MESSAGE)
    if (
        not is_valid_schema_fingerprint(inventory.fingerprint)
        or anchor != inventory.fingerprint
    ):
        raise SchemaConversationAnchorError(_SCHEMA_DRIFT_MESSAGE)


def load_schema_inventory(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    connection_id: object,
) -> SchemaInventory:
    """
    Validate ownership, load the JSONB snapshot, verify its fingerprint,
    and build the inventory.

    The JSON file mirror is never consulted. Raises
    :class:`SchemaSelectorConnectionError` for invalid/unowned connections,
    :class:`SchemaSnapshotNotFoundError` when no snapshot exists yet,
    :class:`SchemaEmptyError` for a snapshot with no tables,
    :class:`SchemaSnapshotIntegrityError` for an invalid/mismatched stored
    fingerprint, and :class:`SchemaMetadataMalformedError` for corrupt
    metadata.
    """
    connection = _validated_connection(
        db, user_id=user_id, company_id=company_id, connection_id=connection_id
    )

    snapshot = get_schema_snapshot(db, connection.id)
    if snapshot is None:
        raise SchemaSnapshotNotFoundError(
            "No schema snapshot has been saved for this connection yet. "
            "Refresh the schema first."
        )

    if snapshot.company_id != company_id:
        raise SchemaSelectorConnectionError("Database connection not found")

    verified_fingerprint = _verified_snapshot_fingerprint(
        snapshot.metadata_json,
        snapshot.fingerprint,
    )

    return build_schema_inventory_from_metadata(
        snapshot.metadata_json,
        connection_id=connection.id,
        company_id=company_id,
        fingerprint=verified_fingerprint,
        schema_version=snapshot.schema_version,
        last_introspected_at=snapshot.last_introspected_at,
    )


@dataclass(frozen=True)
class AmbiguousMatch:
    """A term matching more than one real table/column; never guessed."""

    term: str
    kind: Literal["table", "column"]
    candidates: tuple[str, ...]


@dataclass(frozen=True)
class SchemaSelectionResult:
    """Deterministic outcome of matching terms against an inventory."""

    inventory_fingerprint: str
    selected_tables: tuple[str, ...]
    selected_columns: tuple[FieldReference, ...]
    relevant_relationships: tuple[RelationshipInfo, ...]
    unmatched_terms: tuple[str, ...]
    ambiguous_matches: tuple[AmbiguousMatch, ...]

    @property
    def is_complete(self) -> bool:
        return not self.unmatched_terms and not self.ambiguous_matches


@dataclass(frozen=True)
class _SelectionIndexes:
    tables_by_qualified: dict[tuple[str, str], tuple[TableInfo, ...]]
    tables_by_qualified_normalized: dict[tuple[str, str], tuple[TableInfo, ...]]
    tables_by_name: dict[str, tuple[TableInfo, ...]]
    tables_by_name_normalized: dict[str, tuple[TableInfo, ...]]
    columns_by_qualified: dict[tuple[str, str, str], tuple[ColumnInfo, ...]]
    columns_by_table_column: dict[tuple[str, str], tuple[ColumnInfo, ...]]
    columns_by_table_column_normalized: dict[
        tuple[str, str], tuple[ColumnInfo, ...]
    ]
    columns_by_name: dict[str, tuple[ColumnInfo, ...]]
    columns_by_name_normalized: dict[str, tuple[ColumnInfo, ...]]


def _freeze_index(
    grouped: dict[Any, list[Any]]
) -> dict[Any, tuple[Any, ...]]:
    return {key: tuple(items) for key, items in grouped.items()}


def _selection_indexes(inventory: SchemaInventory) -> _SelectionIndexes:
    tables_by_qualified: dict[tuple[str, str], list[TableInfo]] = {}
    tables_by_qualified_normalized: dict[tuple[str, str], list[TableInfo]] = {}
    tables_by_name: dict[str, list[TableInfo]] = {}
    tables_by_name_normalized: dict[str, list[TableInfo]] = {}
    columns_by_qualified: dict[tuple[str, str, str], list[ColumnInfo]] = {}
    columns_by_table_column: dict[tuple[str, str], list[ColumnInfo]] = {}
    columns_by_table_column_normalized: dict[
        tuple[str, str], list[ColumnInfo]
    ] = {}
    columns_by_name: dict[str, list[ColumnInfo]] = {}
    columns_by_name_normalized: dict[str, list[ColumnInfo]] = {}

    for table in inventory.tables:
        schema_lower = table.schema_name.lower()
        table_lower = table.name.lower()
        tables_by_qualified.setdefault((schema_lower, table_lower), []).append(
            table
        )
        tables_by_qualified_normalized.setdefault(
            (_normalize_key(table.schema_name), _normalize_key(table.name)),
            [],
        ).append(table)
        tables_by_name.setdefault(table_lower, []).append(table)
        tables_by_name_normalized.setdefault(
            _normalize_key(table.name), []
        ).append(table)

        for column in table.columns:
            columns_by_qualified.setdefault(
                (schema_lower, table_lower, column.name.lower()), []
            ).append(column)
            columns_by_table_column.setdefault(
                (table_lower, column.name.lower()), []
            ).append(column)
            columns_by_table_column_normalized.setdefault(
                (_normalize_key(table.name), _normalize_key(column.name)), []
            ).append(column)
            columns_by_name.setdefault(column.name.lower(), []).append(column)
            columns_by_name_normalized.setdefault(
                _normalize_key(column.name), []
            ).append(column)

    return _SelectionIndexes(
        tables_by_qualified=_freeze_index(tables_by_qualified),
        tables_by_qualified_normalized=_freeze_index(
            tables_by_qualified_normalized
        ),
        tables_by_name=_freeze_index(tables_by_name),
        tables_by_name_normalized=_freeze_index(tables_by_name_normalized),
        columns_by_qualified=_freeze_index(columns_by_qualified),
        columns_by_table_column=_freeze_index(columns_by_table_column),
        columns_by_table_column_normalized=_freeze_index(
            columns_by_table_column_normalized
        ),
        columns_by_name=_freeze_index(columns_by_name),
        columns_by_name_normalized=_freeze_index(columns_by_name_normalized),
    )


def _split_term(term: str) -> list[str]:
    return [part.strip() for part in term.split(".")]


def _resolve_table_term(
    term: str, indexes: _SelectionIndexes
) -> tuple[TableInfo | None, tuple[str, ...] | None]:
    """Return ``(selected, ambiguous_candidates)``; both ``None`` = unmatched."""
    parts = _split_term(term)

    if len(parts) == 1 and parts[0]:
        candidates = indexes.tables_by_name.get(parts[0].lower(), ())
        if not candidates:
            candidates = indexes.tables_by_name_normalized.get(
                _normalize_key(parts[0]), ()
            )
    elif len(parts) == 2 and all(parts):
        candidates = indexes.tables_by_qualified.get(
            (parts[0].lower(), parts[1].lower()), ()
        )
        if not candidates:
            candidates = indexes.tables_by_qualified_normalized.get(
                (_normalize_key(parts[0]), _normalize_key(parts[1])), ()
            )
    else:
        return None, None

    if not candidates:
        return None, None
    if len(candidates) == 1:
        return candidates[0], None
    return None, tuple(
        sorted((table.qualified_name for table in candidates), key=_sort_key_text)
    )


def _resolve_column_term(
    term: str, indexes: _SelectionIndexes
) -> tuple[ColumnInfo | None, tuple[str, ...] | None]:
    """Return ``(selected, ambiguous_candidates)``; both ``None`` = unmatched."""
    parts = _split_term(term)

    if len(parts) == 3 and all(parts):
        candidates = indexes.columns_by_qualified.get(
            (parts[0].lower(), parts[1].lower(), parts[2].lower()), ()
        )
    elif len(parts) == 2 and all(parts):
        candidates = indexes.columns_by_table_column.get(
            (parts[0].lower(), parts[1].lower()), ()
        )
        if not candidates:
            candidates = indexes.columns_by_table_column_normalized.get(
                (_normalize_key(parts[0]), _normalize_key(parts[1])), ()
            )
    elif len(parts) == 1 and parts[0]:
        candidates = indexes.columns_by_name.get(parts[0].lower(), ())
        if not candidates:
            candidates = indexes.columns_by_name_normalized.get(
                _normalize_key(parts[0]), ()
            )
    else:
        return None, None

    if not candidates:
        return None, None
    if len(candidates) == 1:
        return candidates[0], None
    return None, tuple(
        sorted(
            (column.qualified_name for column in candidates),
            key=_sort_key_text,
        )
    )


def _resolve_field_parts(
    schema_name: str,
    table: str,
    column: str,
    indexes: _SelectionIndexes,
) -> tuple[ColumnInfo | None, tuple[str, ...] | None]:
    candidates = indexes.columns_by_qualified.get(
        (schema_name.lower(), table.lower(), column.lower()), ()
    )
    if not candidates:
        return None, None
    if len(candidates) == 1:
        return candidates[0], None
    return None, tuple(
        sorted(
            (item.qualified_name for item in candidates),
            key=_sort_key_text,
        )
    )


def select_schema_candidates(
    inventory: SchemaInventory,
    *,
    table_terms: Iterable[str] = (),
    column_terms: Iterable[str] = (),
    field_references: Iterable[FieldReference | str] = (),
    expand_all_columns: Iterable[str] = (),
) -> SchemaSelectionResult:
    """
    Match user terms against the inventory, deterministically.

    Matching tiers per term (first tier with any hit decides):
    table terms -- bare name: exact case-insensitive, then normalized
    (case/whitespace/hyphen-insensitive); ``schema.table``: exact
    qualified, then normalized qualified. Column terms -- bare name:
    exact, then normalized; ``table.column``: exact, then normalized;
    ``schema.table.column``: exact qualified only. ``FieldReference``
    items use exact qualified matching only.

    ``expand_all_columns`` terms are resolved with the same table-term
    rules; each resolved table contributes ALL of its columns from the
    inventory to the selection (only that table -- never related or
    merely referenced tables). Unknown terms are reported in
    ``unmatched_terms`` and ambiguous terms as ambiguous matches.

    A single hit selects that real table/column (canonical casing);
    multiple hits produce an :class:`AmbiguousMatch` and select nothing
    for that term; zero hits record the term as unmatched. Nothing is
    ever invented. Selecting a column also selects its owning table.
    Relevant relationships are those whose source and target tables are
    both selected (unresolved targets are excluded).
    """
    if not isinstance(inventory, SchemaInventory):
        raise SchemaSelectorError("A schema inventory is required")

    table_term_list = list(table_terms)
    column_term_list = list(column_terms)
    field_reference_list = list(field_references)
    expand_term_list = list(expand_all_columns)

    total_terms = (
        len(table_term_list)
        + len(column_term_list)
        + len(field_reference_list)
        + len(expand_term_list)
    )
    if total_terms > _MAX_SELECTION_TERMS:
        raise SchemaSelectorError(
            f"Too many selection terms (maximum {_MAX_SELECTION_TERMS})"
        )

    for term in (*table_term_list, *column_term_list, *expand_term_list):
        if not isinstance(term, str):
            raise SchemaSelectorError("Selection terms must be strings")

    indexes = _selection_indexes(inventory)

    selected_tables: dict[str, TableInfo] = {}
    selected_columns: dict[str, ColumnInfo] = {}
    unmatched_terms: list[str] = []
    ambiguous_matches: list[AmbiguousMatch] = []

    def add_table(table: TableInfo) -> None:
        selected_tables[table.qualified_name] = table

    def add_all_columns(table: TableInfo) -> None:
        """Select the table and every column it actually owns in the inventory."""
        add_table(table)
        for column in table.columns:
            selected_columns[column.qualified_name] = column

    def add_column(column: ColumnInfo) -> None:
        selected_columns[column.qualified_name] = column
        # The column came from this inventory, so its owner exists with
        # exactly this casing; match exactly rather than case-insensitively
        # (case-variant duplicate tables must stay distinct).
        for table in inventory.tables:
            if (
                table.schema_name == column.schema_name
                and table.name == column.table
            ):
                add_table(table)
                break

    for term in table_term_list:
        cleaned = term.strip()
        if not cleaned:
            continue
        selected, ambiguous = _resolve_table_term(cleaned, indexes)
        if selected is not None:
            add_table(selected)
        elif ambiguous is not None:
            ambiguous_matches.append(
                AmbiguousMatch(
                    term=cleaned, kind="table", candidates=ambiguous
                )
            )
        else:
            unmatched_terms.append(cleaned)

    for term in expand_term_list:
        cleaned = term.strip()
        if not cleaned:
            continue
        selected, ambiguous = _resolve_table_term(cleaned, indexes)
        if selected is not None:
            add_all_columns(selected)
        elif ambiguous is not None:
            ambiguous_matches.append(
                AmbiguousMatch(
                    term=cleaned, kind="table", candidates=ambiguous
                )
            )
        else:
            unmatched_terms.append(cleaned)

    for term in column_term_list:
        cleaned = term.strip()
        if not cleaned:
            continue
        selected, ambiguous = _resolve_column_term(cleaned, indexes)
        if selected is not None:
            add_column(selected)
        elif ambiguous is not None:
            ambiguous_matches.append(
                AmbiguousMatch(
                    term=cleaned, kind="column", candidates=ambiguous
                )
            )
        else:
            unmatched_terms.append(cleaned)

    for reference in field_reference_list:
        if isinstance(reference, FieldReference):
            parts = (
                reference.schema_name,
                reference.table,
                reference.column,
            )
            display_term = reference.qualified_name
        elif isinstance(reference, str):
            cleaned = reference.strip()
            if not cleaned:
                continue
            parts_list = _split_term(cleaned)
            if len(parts_list) != 3 or not all(parts_list):
                unmatched_terms.append(cleaned)
                continue
            parts = (parts_list[0], parts_list[1], parts_list[2])
            display_term = cleaned
        else:
            raise SchemaSelectorError(
                "Field references must be FieldReference values or strings"
            )

        selected, ambiguous = _resolve_field_parts(*parts, indexes)
        if selected is not None:
            add_column(selected)
        elif ambiguous is not None:
            ambiguous_matches.append(
                AmbiguousMatch(
                    term=display_term, kind="column", candidates=ambiguous
                )
            )
        else:
            unmatched_terms.append(display_term)

    selected_table_names = set(selected_tables)
    relevant_relationships = tuple(
        relationship
        for relationship in inventory.relationships
        if relationship.source_qualified_name in selected_table_names
        and relationship.target_qualified_name in selected_table_names
    )

    return SchemaSelectionResult(
        inventory_fingerprint=inventory.fingerprint,
        selected_tables=tuple(
            sorted(selected_table_names, key=_sort_key_text)
        ),
        selected_columns=tuple(
            _field_reference_for(column)
            for column in sorted(
                selected_columns.values(),
                key=lambda column: _sort_key_text(column.qualified_name),
            )
        ),
        relevant_relationships=relevant_relationships,
        unmatched_terms=tuple(
            sorted(set(unmatched_terms), key=_sort_key_text)
        ),
        ambiguous_matches=tuple(
            sorted(
                ambiguous_matches,
                key=lambda item: (_sort_key_text(item.term), item.kind),
            )
        ),
    )


def _table_key(schema_name: str, table_name: str) -> str:
    return f"{schema_name.strip().lower()}.{table_name.strip().lower()}"


def _qualified_table_key(term: str) -> str:
    parts = [part.strip() for part in term.split(".")]
    if len(parts) == 2 and all(parts):
        return _table_key(parts[0], parts[1])
    return term.strip().lower()


def _explicitly_projected_table_keys(
    understanding: QuestionUnderstanding,
) -> frozenset[str]:
    """
    Tables for which the user already requested explicit output columns.

    Only metric and group-by fields count as explicitly projected columns.
    Filter, date-range and sort columns narrow or order rows without asking
    to project a specific column, so they do not block select-all expansion.
    """
    keys: set[str] = set()
    for metric in understanding.metrics:
        if metric.field is not None:
            keys.add(_table_key(metric.field.schema_name, metric.field.table))
    for dimension in understanding.group_by:
        keys.add(
            _table_key(dimension.field.schema_name, dimension.field.table)
        )
    return frozenset(keys)


def select_for_question_understanding(
    inventory: SchemaInventory,
    understanding: QuestionUnderstanding,
) -> SchemaSelectionResult:
    """
    Validate every table/column the Step 1 understanding refers to.

    Collects ``referenced_tables`` plus the field references from metrics,
    group-by dimensions, filters, date range and ambiguity related fields,
    and any fully qualified (``schema.table.column``) sort targets.
    Sort targets naming a metric alias are resolved as metric aliases only
    (they do not add columns or tables to the selection). Any physical
    column reference that resolves against the inventory is included in the
    selection; unresolved references are reported in ``unmatched_terms``.

    For ready ``list`` requests, tables in ``select_all_columns`` expand to
    all of their inventory columns. Tables with explicitly requested output
    columns (metric or group-by fields) take priority and are not expanded,
    and tables that are only referenced/joined are never expanded
    automatically.

    The returned ``SchemaSelectionResult`` has its ``inventory_fingerprint``
    set to ``inventory.fingerprint``.  ``selection.is_complete`` is ``True``
    when there are no unmatched or ambiguous terms.
    """
    if not isinstance(understanding, QuestionUnderstanding):
        raise SchemaSelectorError("A QuestionUnderstanding is required")

    field_references: list[FieldReference | str] = []

    for metric in understanding.metrics:
        if metric.field is not None:
            field_references.append(metric.field)
    for dimension in understanding.group_by:
        field_references.append(dimension.field)
    for filter_condition in understanding.filters:
        field_references.append(filter_condition.field)
    if understanding.date_range is not None:
        field_references.append(understanding.date_range.field)
    for ambiguity in understanding.ambiguities:
        if ambiguity.related_field is not None:
            field_references.append(ambiguity.related_field)
    for sort_condition in understanding.sort:
        # Support fully-qualified schema.table.column sort targets.
        # Metric-alias targets (e.g. a bare metric name) are intentionally
        # not treated as physical columns -- they are ignored for selection
        # purposes so as not to add arbitrary columns.
        parts = _split_term(sort_condition.target)
        if len(parts) == 3 and all(parts):
            # schema.table.column form: try to resolve against inventory.
            field_references.append(sort_condition.target)
        # else: metric alias or unrecognised form -- ignore for selection

    expand_all_columns: tuple[str, ...] = ()
    if understanding.status == "ready" and understanding.intent == "list":
        explicit_tables = _explicitly_projected_table_keys(understanding)
        expand_all_columns = tuple(
            term
            for term in understanding.select_all_columns
            if _qualified_table_key(term) not in explicit_tables
        )

    return select_schema_candidates(
        inventory,
        table_terms=understanding.referenced_tables,
        field_references=field_references,
        expand_all_columns=expand_all_columns,
    )
