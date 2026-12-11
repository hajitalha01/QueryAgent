import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.db.base import Base


# JSONB on PostgreSQL; plain JSON is used by the SQLite test database.
SchemaMetadataJSON = JSON().with_variant(JSONB, "postgresql")


class DatabaseSchemaSnapshot(Base):
    """
    Last successfully discovered schema metadata for one customer connection.

    The customer's actual table rows are never stored here. Only structural
    metadata needed by future chatbot services is persisted.
    """

    __tablename__ = "database_schema_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )

    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("database_connections.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False
    )

    fingerprint: Mapped[str] = mapped_column(
        String(64),
        nullable=False
    )

    schema_version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False
    )

    metadata_json: Mapped[dict] = mapped_column(
        "metadata",
        SchemaMetadataJSON,
        nullable=False
    )

    last_introspected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    connection: Mapped["DatabaseConnection"] = relationship(
        back_populates="schema_snapshot"
    )
