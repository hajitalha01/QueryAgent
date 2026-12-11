import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class DatabaseConnection(Base):
    """
    A customer's PostgreSQL database, linked to one company.

    This is NOT the QueryAgent application database. The password is stored
    encrypted (Fernet) in ``password_encrypted`` and is never returned by the API.
    """

    __tablename__ = "database_connections"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )

    # One connection per company
    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False
    )

    db_type: Mapped[str] = mapped_column(
        String(30),
        default="postgresql",
        nullable=False
    )

    host: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    port: Mapped[int] = mapped_column(
        Integer,
        default=5432,
        nullable=False
    )

    database_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    username: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    password_encrypted: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    ssl_mode: Mapped[str] = mapped_column(
        String(20),
        default="verify-full",
        nullable=False
    )

    last_tested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    last_test_ok: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True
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

    schema_snapshot: Mapped["DatabaseSchemaSnapshot | None"] = relationship(
        back_populates="connection",
        uselist=False,
        cascade="all, delete-orphan"
    )
