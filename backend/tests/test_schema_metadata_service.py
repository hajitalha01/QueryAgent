import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.core.crypto import encrypt_secret
from app.models.company import Company
from app.models.database_connection import DatabaseConnection
from app.models.user import User
from app.services import schema_metadata_service as metadata_service
from app.services.schema_introspection_service import (
    SchemaIntrospectionError,
    fingerprint_schema,
)
from app.services.schema_metadata_service import (
    delete_schema_snapshot,
    get_schema_snapshot,
    refresh_schema,
)


def _make_connection(db_session):
    user = User(
        full_name="Owner User",
        email="schema-owner@example.com",
        password_hash="not-a-real-hash",
    )
    db_session.add(user)
    db_session.flush()

    company = Company(name="Schema Company", owner_user_id=user.id)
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
        password_encrypted=encrypt_secret("secret-password"),
        ssl_mode="verify-full",
    )
    db_session.add(connection)
    db_session.commit()
    db_session.refresh(connection)

    return user, company, connection


def _column(name, data_type="INTEGER", primary_key=False):
    return {
        "name": name,
        "data_type": data_type,
        "nullable": False,
        "default": None,
        "primary_key": primary_key,
        "ordinal_position": 1,
    }


def _table(name="customers", columns=None, indexes=None):
    return {
        "schema": "public",
        "name": name,
        "type": "table",
        "columns": columns or [_column("id", primary_key=True)],
        "primary_key": {"name": None, "columns": ["id"]},
        "foreign_keys": [],
        "indexes": indexes or [
            {
                "name": f"{name}_pkey",
                "columns": ["id"],
                "unique": True,
                "primary": True,
            }
        ],
    }


def _metadata(tables=None, relationships=None):
    return {
        "format_version": 1,
        "schemas": [
            {
                "name": "public",
                "tables": tables or [_table()],
            }
        ],
        "relationships": relationships or [],
    }


def _use_introspection(monkeypatch, metadata):
    monkeypatch.setattr(
        metadata_service,
        "introspect_connection",
        lambda connection: (metadata, fingerprint_schema(metadata)),
    )


def test_first_refresh_creates_snapshot(db_session, monkeypatch):
    _, company, connection = _make_connection(db_session)
    document = _metadata()
    _use_introspection(monkeypatch, document)

    result = refresh_schema(db_session, connection)

    assert result.status == "created"
    assert result.previous_fingerprint is None
    assert result.snapshot.company_id == company.id
    assert result.snapshot.connection_id == connection.id
    assert result.snapshot.schema_version == 1
    assert result.snapshot.fingerprint == fingerprint_schema(document)
    assert result.snapshot.last_introspected_at is not None
    assert result.summary["table_count"] == 1
    assert result.changes["tables_added"] == 1

    stored = get_schema_snapshot(db_session, connection.id)
    assert stored is not None
    assert stored.metadata_json == document


def test_unchanged_refresh_does_not_increment_version(db_session, monkeypatch):
    _, _, connection = _make_connection(db_session)
    document = _metadata()
    _use_introspection(monkeypatch, document)

    first = refresh_schema(db_session, connection)
    second = refresh_schema(db_session, connection)

    assert second.status == "unchanged"
    assert second.previous_fingerprint == first.snapshot.fingerprint
    assert second.snapshot.schema_version == 1
    assert all(value == 0 for value in second.changes.values())


def test_changed_refresh_increments_version_and_reports_changes(
    db_session,
    monkeypatch,
):
    _, _, connection = _make_connection(db_session)
    first_document = _metadata()
    _use_introspection(monkeypatch, first_document)
    first = refresh_schema(db_session, connection)
    first_fingerprint = first.snapshot.fingerprint

    second_document = _metadata(
        tables=[
            _table(),
            _table(
                name="orders",
                columns=[
                    _column("id", primary_key=True),
                    _column("customer_id", "INTEGER"),
                ],
                indexes=[
                    {
                        "name": "ix_orders_customer_id",
                        "columns": ["customer_id"],
                        "unique": False,
                        "primary": False,
                    }
                ],
            ),
        ],
        relationships=[
            {
                "name": "orders_customer_id_fkey",
                "source_schema": "public",
                "source_table": "orders",
                "source_columns": ["customer_id"],
                "target_schema": "public",
                "target_table": "customers",
                "target_columns": ["id"],
            }
        ],
    )
    _use_introspection(monkeypatch, second_document)

    second = refresh_schema(db_session, connection)

    assert second.status == "updated"
    assert second.previous_fingerprint == first_fingerprint
    assert second.snapshot.schema_version == 2
    assert second.snapshot.fingerprint == fingerprint_schema(second_document)
    assert second.changes["tables_added"] == 1
    assert second.changes["columns_added"] == 2
    assert second.changes["relationships_added"] == 1
    assert second.changes["indexes_added"] == 1


def test_failed_introspection_preserves_previous_snapshot(
    db_session,
    monkeypatch,
):
    _, _, connection = _make_connection(db_session)
    document = _metadata()
    _use_introspection(monkeypatch, document)
    first = refresh_schema(db_session, connection)
    original_fingerprint = first.snapshot.fingerprint
    original_version = first.snapshot.schema_version

    def fail(connection):
        raise SchemaIntrospectionError("Schema could not be inspected.")

    monkeypatch.setattr(metadata_service, "introspect_connection", fail)

    with pytest.raises(SchemaIntrospectionError):
        refresh_schema(db_session, connection)

    db_session.expire_all()
    stored = get_schema_snapshot(db_session, connection.id)
    assert stored is not None
    assert stored.fingerprint == original_fingerprint
    assert stored.schema_version == original_version


def test_commit_failure_rolls_back_and_preserves_snapshot(
    db_session,
    monkeypatch,
):
    _, _, connection = _make_connection(db_session)
    document = _metadata()
    _use_introspection(monkeypatch, document)
    first = refresh_schema(db_session, connection)

    changed_document = _metadata(
        tables=[_table(), _table(name="orders")]
    )
    _use_introspection(monkeypatch, changed_document)

    original_version = first.snapshot.schema_version
    original_commit = db_session.commit
    original_rollback = db_session.rollback
    rollback_called = False

    def fail_commit():
        raise SQLAlchemyError("simulated commit failure")

    def tracking_rollback():
        nonlocal rollback_called
        rollback_called = True
        original_rollback()

    monkeypatch.setattr(db_session, "commit", fail_commit)
    monkeypatch.setattr(db_session, "rollback", tracking_rollback)

    with pytest.raises(metadata_service.SchemaRefreshError):
        refresh_schema(db_session, connection)

    assert rollback_called is True

    monkeypatch.setattr(db_session, "commit", original_commit)
    db_session.expire_all()
    stored = get_schema_snapshot(db_session, connection.id)
    assert stored is not None
    assert stored.schema_version == original_version


def test_delete_schema_snapshot(db_session, monkeypatch):
    _, _, connection = _make_connection(db_session)
    _use_introspection(monkeypatch, _metadata())
    refresh_schema(db_session, connection)

    delete_schema_snapshot(db_session, connection.id)
    db_session.commit()

    assert get_schema_snapshot(db_session, connection.id) is None


def test_deleting_connection_cascades_snapshot(db_session, monkeypatch):
    _, _, connection = _make_connection(db_session)
    _use_introspection(monkeypatch, _metadata())
    refresh_schema(db_session, connection)
    connection_id = connection.id

    db_session.delete(connection)
    db_session.commit()

    assert get_schema_snapshot(db_session, connection_id) is None


def test_introspection_engine_is_always_disposed(monkeypatch):
    class FakeEngine:
        disposed = False

        def dispose(self):
            self.disposed = True

    engine = FakeEngine()
    document = _metadata()

    monkeypatch.setattr(
        metadata_service,
        "build_metadata_engine",
        lambda connection: engine,
    )
    monkeypatch.setattr(
        metadata_service,
        "inspect_database",
        lambda value: document,
    )

    metadata, fingerprint = metadata_service.introspect_connection(object())

    assert metadata == document
    assert fingerprint == fingerprint_schema(document)
    assert engine.disposed is True


def test_introspection_engine_is_disposed_after_failure(monkeypatch):
    class FakeEngine:
        disposed = False

        def dispose(self):
            self.disposed = True

    engine = FakeEngine()

    monkeypatch.setattr(
        metadata_service,
        "build_metadata_engine",
        lambda connection: engine,
    )

    def fail(value):
        raise SchemaIntrospectionError("inspection failed")

    monkeypatch.setattr(metadata_service, "inspect_database", fail)

    with pytest.raises(SchemaIntrospectionError):
        metadata_service.introspect_connection(object())

    assert engine.disposed is True
