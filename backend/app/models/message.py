import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.database_schema_snapshot import SchemaMetadataJSON


# Allowed application-level roles (validated in the API/service layer,
# following the codebase convention of plain String columns).
ROLE_USER = "user"
ROLE_ASSISTANT = "assistant"
ROLE_SYSTEM = "system"


class Message(Base):
    """
    One immutable message inside a conversation.

    Messages are never updated or deleted individually; they disappear
    only when their conversation is deleted. ``metadata`` (stored under
    that column name via the ``metadata_json`` attribute, mirroring
    ``DatabaseSchemaSnapshot``) is reserved for later phases.
    """

    __tablename__ = "messages"

    __table_args__ = (
        Index(
            "ix_messages_conversation_id_created_at_id",
            "conversation_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False
    )

    token_count: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True
    )

    metadata_json: Mapped[dict | None] = mapped_column(
        "metadata",
        SchemaMetadataJSON,
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    conversation: Mapped["Conversation"] = relationship(
        back_populates="messages"
    )
