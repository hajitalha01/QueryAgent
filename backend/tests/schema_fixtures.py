"""
COR-05 test helpers: attach a verified schema snapshot and anchor to a
conversation inside the throw-away SQLite application test database.

These helpers never connect to a customer database and never execute SQL.
"""

from copy import deepcopy
from datetime import datetime, timezone
import uuid

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.conversation import Conversation
from app.models.database_connection import DatabaseConnection
from app.models.database_schema_snapshot import DatabaseSchemaSnapshot
from app.services.schema_introspection_service import fingerprint_schema


def default_schema_metadata():
    return {
        "format_version": 1,
        "schemas": [
            {
                "name": "public",
                "tables": [
                    {
                        "schema": "public",
                        "name": "customer",
                        "type": "table",
                        "columns": [
                            {
                                "name": "customer_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": True,
                                "ordinal_position": 1,
                            },
                            {
                                "name": "name",
                                "data_type": "TEXT",
                                "nullable": True,
                                "primary_key": False,
                                "ordinal_position": 2,
                            },
                            {
                                "name": "email",
                                "data_type": "TEXT",
                                "nullable": True,
                                "primary_key": False,
                                "ordinal_position": 3,
                            },
                            {
                                "name": "city",
                                "data_type": "TEXT",
                                "nullable": True,
                                "primary_key": False,
                                "ordinal_position": 4,
                            },
                        ],
                        "primary_key": {
                            "name": "customer_pkey",
                            "columns": ["customer_id"],
                        },
                        "foreign_keys": [],
                    }
                ],
            }
        ],
        "relationships": [],
    }


def attach_verified_schema(conversation_id, *, metadata=None):
    """Create/reuse a connection + snapshot and bind the conversation anchor."""
    document = deepcopy(metadata) if metadata is not None else default_schema_metadata()
    fingerprint = fingerprint_schema(document)
    session = SessionLocal()
    try:
        conversation = session.get(
            Conversation, uuid.UUID(str(conversation_id))
        )
        assert conversation is not None, "conversation fixture must exist"

        connection = session.scalar(
            select(DatabaseConnection).where(
                DatabaseConnection.company_id == conversation.company_id
            )
        )
        if connection is None:
            connection = DatabaseConnection(
                company_id=conversation.company_id,
                name="Fixture database",
                db_type="postgresql",
                host="fixture.example.com",
                port=5432,
                database_name="fixture_db",
                username="fixture_reader",
                password_encrypted="fixture-encrypted-password",
                ssl_mode="require",
            )
            session.add(connection)
            session.flush()

        snapshot = session.scalar(
            select(DatabaseSchemaSnapshot).where(
                DatabaseSchemaSnapshot.connection_id == connection.id
            )
        )
        now = datetime.now(timezone.utc)
        if snapshot is None:
            snapshot = DatabaseSchemaSnapshot(
                connection_id=connection.id,
                company_id=conversation.company_id,
                fingerprint=fingerprint,
                schema_version=1,
                metadata_json=document,
                last_introspected_at=now,
            )
            session.add(snapshot)
        else:
            snapshot.fingerprint = fingerprint
            snapshot.metadata_json = document
            snapshot.last_introspected_at = now

        conversation.database_connection_id = connection.id
        conversation.schema_fingerprint = fingerprint
        session.commit()
        return {
            "connection_id": connection.id,
            "company_id": conversation.company_id,
            "fingerprint": fingerprint,
            "metadata": document,
        }
    finally:
        session.close()
