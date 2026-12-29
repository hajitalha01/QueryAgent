import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.message import Message


class Conversation(Base):
    """
    One chatbot conversation, owned by a user within one company.

    Optionally associated with one customer database connection. Deleting
    that connection sets ``database_connection_id`` to NULL (the
    conversation and its messages survive); deleting the conversation
    cascades to its messages.
    """

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )

    # Ownership scoping: every query is filtered by user and company.
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False
    )

    # Optional association with a customer database connection. SET NULL so
    # deleting the connection never deletes the conversation.
    database_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("database_connections.id", ondelete="SET NULL"),
        index=True,
        nullable=True
    )

    title: Mapped[str] = mapped_column(
        String(255),
        default="New conversation",
        nullable=False
    )

    # Pinned conversations appear at the top of the user's recent chats.
    pinned: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False
    )

    # Capability token for a read-only public share link. The token is only
    # returned by the owner-scoped share endpoint, never in list responses.
    share_token: Mapped[str | None] = mapped_column(
        String(64),
        unique=True,
        index=True,
        nullable=True
    )

    shared_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    # Rolling summary of the messages up to summary_up_to_message_id.
    # Raw messages are always retained; this is derived context only.
    summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    summary_up_to_message_id: Mapped[uuid.UUID | None] = mapped_column(
        nullable=True
    )

    summary_message_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    message_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    last_message_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    # Schema fingerprint of the associated connection at association/last
    # use, so later phases can detect schema refreshes. Reserved for now.
    schema_fingerprint: Mapped[str | None] = mapped_column(
        String(64),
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

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by=lambda: (Message.created_at, Message.id)
    )
