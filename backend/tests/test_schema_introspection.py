import json

import pytest
from sqlalchemy import (
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    text,
)

from app.core.config import settings
from app.services import schema_introspection_service as introspection
from app.services.schema_introspection_service import (
    SchemaIntrospectionError,
    fingerprint_schema,
    inspect_database,
    summarize_schema,
)


def _sample_engine():
    engine = create_engine("sqlite://")
    metadata = MetaData()

    parents = Table(
        "parents",
        metadata,
        Column("tenant_id", Integer, primary_key=True),
        Column("parent_id", Integer, primary_key=True),
        Column("name", String(40), nullable=False),
    )
    children = Table(
        "children",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("tenant_id", Integer),
        Column("parent_id", Integer),
        Column("note", String(100)),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["parents.tenant_id", "parents.parent_id"],
        ),
    )
    Index("ix_children_parent", children.c.tenant_id, children.c.parent_id)

    metadata.create_all(engine)

    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE VIEW child_view AS "
                "SELECT id, note FROM children"
            )
        )
        connection.execute(
            text(
                "INSERT INTO parents (tenant_id, parent_id, name) "
                "VALUES (1, 2, 'do-not-store-this-row')"
            )
        )

    return engine


def test_introspects_tables_views_columns_keys_indexes_and_relationships():
    engine = _sample_engine()

    metadata = inspect_database(engine)
    summary = summarize_schema(metadata)

    assert metadata["format_version"] == 1
    assert [schema["name"] for schema in metadata["schemas"]] == ["main"]

    tables = {
        table["name"]: table
        for table in metadata["schemas"][0]["tables"]
    }
    assert set(tables) == {"children", "child_view", "parents"}

    children = tables["children"]
    assert children["type"] == "table"
    assert children["primary_key"] == {
        "name": None,
        "columns": ["id"],
    }
    assert [column["name"] for column in children["columns"]] == [
        "id",
        "tenant_id",
        "parent_id",
        "note",
    ]
    assert children["columns"][0]["primary_key"] is True
    assert children["columns"][0]["nullable"] is False
    assert children["columns"][3]["ordinal_position"] == 4

    assert children["foreign_keys"] == [
        {
            "name": None,
            "constrained_columns": ["tenant_id", "parent_id"],
            "referred_schema": "main",
            "referred_table": "parents",
            "referred_columns": ["tenant_id", "parent_id"],
        }
    ]
    assert any(
        index["name"] == "ix_children_parent"
        and index["columns"] == ["tenant_id", "parent_id"]
        and index["unique"] is False
        for index in children["indexes"]
    )
    assert any(
        index["primary"] is True
        and index["columns"] == ["id"]
        for index in children["indexes"]
    )

    parents = tables["parents"]
    assert parents["primary_key"]["columns"] == ["tenant_id", "parent_id"]

    assert tables["child_view"]["type"] == "view"
    assert [column["name"] for column in tables["child_view"]["columns"]] == [
        "id",
        "note",
    ]

    assert metadata["relationships"] == [
        {
            "name": None,
            "source_schema": "main",
            "source_table": "children",
            "source_columns": ["tenant_id", "parent_id"],
            "target_schema": "main",
            "target_table": "parents",
            "target_columns": ["tenant_id", "parent_id"],
        }
    ]

    assert summary == {
        "schema_names": ["main"],
        "table_count": 2,
        "view_count": 1,
        "column_count": 9,
        "relationship_count": 1,
        "index_count": 3,
    }

    serialized = json.dumps(metadata)
    assert "do-not-store-this-row" not in serialized


def test_empty_database_is_safe():
    engine = create_engine("sqlite://")

    metadata = inspect_database(engine)

    assert metadata["schemas"] == [{"name": "main", "tables": []}]
    assert metadata["relationships"] == []
    assert summarize_schema(metadata)["table_count"] == 0


def test_multiple_schemas_and_allowlist():
    engine = create_engine("sqlite://")

    with engine.begin() as connection:
        connection.execute(text("ATTACH DATABASE ':memory:' AS reporting"))
        connection.execute(
            text("CREATE TABLE reporting.daily_sales (id INTEGER PRIMARY KEY)")
        )
        connection.execute(text("CREATE TABLE main.customers (id INTEGER PRIMARY KEY)"))

    all_metadata = inspect_database(engine)
    assert [schema["name"] for schema in all_metadata["schemas"]] == [
        "main",
        "reporting",
    ]

    settings.DB_SCHEMA_ALLOWLIST = "reporting"
    try:
        limited = inspect_database(engine)
    finally:
        settings.DB_SCHEMA_ALLOWLIST = ""

    assert [schema["name"] for schema in limited["schemas"]] == ["reporting"]
    assert limited["schemas"][0]["tables"][0]["name"] == "daily_sales"


def test_system_schemas_are_excluded(monkeypatch):
    class FakeInspector:
        def get_schema_names(self):
            return [
                "pg_catalog",
                "information_schema",
                "pg_toast",
                "pg_temp_3",
                "public",
            ]

        def get_table_names(self, schema):
            return []

        def get_view_names(self, schema):
            return []

    monkeypatch.setattr(introspection, "inspect", lambda engine: FakeInspector())

    metadata = inspect_database(object())

    assert [schema["name"] for schema in metadata["schemas"]] == ["public"]


def test_unsupported_type_is_handled_and_fingerprint_is_stable(monkeypatch):
    class FakeInspector:
        def get_schema_names(self):
            return ["public"]

        def get_table_names(self, schema):
            return ["odd_table"]

        def get_view_names(self, schema):
            return []

        def get_columns(self, table_name, schema):
            return [
                {
                    "name": "payload",
                    "type": object(),
                    "nullable": True,
                    "default": None,
                }
            ]

        def get_pk_constraint(self, table_name, schema):
            return {"name": None, "constrained_columns": []}

        def get_foreign_keys(self, table_name, schema):
            return []

        def get_indexes(self, table_name, schema):
            return []

    monkeypatch.setattr(introspection, "inspect", lambda engine: FakeInspector())

    first = inspect_database(object())
    second = inspect_database(object())

    assert first["schemas"][0]["tables"][0]["columns"][0]["data_type"] == "object"
    assert fingerprint_schema(first) == fingerprint_schema(second)


def test_fingerprint_changes_when_schema_changes(monkeypatch):
    engine = _sample_engine()

    before = inspect_database(engine)
    first_fingerprint = fingerprint_schema(before)
    assert first_fingerprint == fingerprint_schema(inspect_database(engine))

    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE children ADD COLUMN extra TEXT"))

    after = inspect_database(engine)
    assert fingerprint_schema(after) != first_fingerprint


def test_table_and_column_limits_are_enforced(monkeypatch):
    engine = create_engine("sqlite://")

    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE one (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE two (id INTEGER PRIMARY KEY)"))

    monkeypatch.setattr(settings, "DB_SCHEMA_MAX_TABLES", 1)
    with pytest.raises(SchemaIntrospectionError):
        inspect_database(engine)

    monkeypatch.setattr(settings, "DB_SCHEMA_MAX_TABLES", 1000)
    monkeypatch.setattr(settings, "DB_SCHEMA_MAX_COLUMNS", 1)
    with pytest.raises(SchemaIntrospectionError):
        inspect_database(engine)
