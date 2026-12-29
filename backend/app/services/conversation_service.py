"""
Persistence service for chatbot conversations and their messages.

Every operation is scoped by the authenticated user and the company resolved
server-side; a conversation belonging to someone else is indistinguishable
from a missing one. The database connection associated with a conversation
must belong to the same user *and* the same company.

Raw messages are always retained in PostgreSQL. Functions here only prepare
a bounded recent window plus the stored summary as LLM context; actual LLM
summarization is a later module (bookkeeping helpers are provided for it).
Message contents and summaries are never logged.
"""

import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.conversation import Conversation
from app.models.database_connection import DatabaseConnection
from app.models.message import ROLE_ASSISTANT, ROLE_SYSTEM, ROLE_USER, Message
from app.schemas.conversation import MESSAGE_CONTENT_MAX_LENGTH, ConversationUpdate
from app.schemas.question_understanding import QuestionUnderstanding
from app.services.customer_database_service import (
    CustomerDatabaseAccessError,
    get_authorized_database_connection,
)
from app.services.schema_selector_service import (
    SchemaSelectorError,
    load_schema_inventory,
)

logger = logging.getLogger("queryagent.conversations")

PREVIOUS_UNDERSTANDING_METADATA_KEY = "question_understanding"
CLARIFICATION_STATE_METADATA_KEY = "_clarification_state"
CLARIFICATION_STATE_VERSION = 1
_MAX_CLARIFICATION_COMPLETED_PAIRS = 100
_MAX_CLARIFICATION_LEGACY_MESSAGES = 256
_MAX_PREVIOUS_UNDERSTANDING_SCAN = 256


class ConversationServiceError(Exception):
    """A safe, user-facing conversation persistence failure."""


class ConversationNotFoundError(ConversationServiceError):
    """The conversation (or connection) is missing or not accessible."""


class ClarificationContextError(ConversationServiceError):
    """Clarification history could not be reconstructed safely."""


class ConversationSchemaConflictError(ConversationServiceError):
    """The schema binding could not be changed under the expected state."""


@dataclass(frozen=True)
class ConversationContext:
    """Bounded LLM context: stored summary plus recent raw messages."""

    summary: str | None
    summary_up_to_message_id: uuid.UUID | None
    messages: list[Message]


@dataclass(frozen=True)
class ClarificationExchange:
    """One completed clarification question/answer pair from persisted rows."""

    question: str
    answer: str
    assistant_message_id: uuid.UUID
    user_message_id: uuid.UUID


@dataclass(frozen=True)
class ClarificationContext:
    """Reconstructed clarification chain, independent of bounded recent context."""

    active: bool
    current_user_message_id: uuid.UUID | None
    current_user_message_content: str | None
    original_user_message_id: uuid.UUID | None
    original_question: str | None
    completed_pairs: tuple[ClarificationExchange, ...]
    pending_assistant_message_id: uuid.UUID | None
    pending_question: str | None
    previous_understanding: QuestionUnderstanding | None
    chain_id: uuid.UUID | None


@dataclass(frozen=True)
class _StoredClarificationState:
    chain_id: uuid.UUID
    original_user_message_id: uuid.UUID
    completed_pairs: tuple[tuple[uuid.UUID, uuid.UUID], ...]


def _commit(db: Session, action: str) -> None:
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.info(
            "Conversation %s commit failed: %s", action, type(exc).__name__
        )
        raise ConversationServiceError(
            f"The conversation {action} could not be saved."
        ) from exc


def _refresh_after_commit(db: Session, instance: object, action: str) -> None:
    try:
        db.refresh(instance)
    except SQLAlchemyError:
        # The commit already succeeded; a refresh failure must not report
        # the change as unsaved (same pattern as schema refresh).
        logger.info("Conversation %s refresh failed after commit", action)


def _get_owned_conversation(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    conversation_id: uuid.UUID,
    lock: bool = False,
) -> Conversation:
    """Fetch a conversation only if it belongs to this user and company."""
    statement = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.user_id == user_id,
        Conversation.company_id == company_id,
    )
    if lock:
        statement = statement.with_for_update()

    conversation = db.scalar(statement)
    if conversation is None:
        raise ConversationNotFoundError("Conversation not found")

    return conversation


def _validate_connection(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    connection_id: uuid.UUID,
) -> DatabaseConnection:
    """
    Return the connection only if it belongs to this user AND this company.

    ``get_authorized_database_connection`` proves user ownership only, so the
    company match is enforced explicitly here. Any mismatch is reported as
    not found.
    """
    try:
        connection = get_authorized_database_connection(db, connection_id, user_id)
    except CustomerDatabaseAccessError as exc:
        raise ConversationNotFoundError("Database connection not found") from exc

    if connection.company_id != company_id:
        raise ConversationNotFoundError("Database connection not found")

    return connection


def _verified_fingerprint_for(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    connection: DatabaseConnection | None,
) -> str | None:
    """Return the current snapshot's verified fingerprint, never an unverified one."""
    if connection is None:
        return None

    try:
        inventory = load_schema_inventory(
            db,
            user_id=user_id,
            company_id=company_id,
            connection_id=connection.id,
        )
    except SchemaSelectorError:
        # Missing, empty, malformed, or inconsistent snapshots cannot be bound.
        return None
    return inventory.fingerprint


def invalidate_schema_anchors_for_connection(
    db: Session,
    *,
    company_id: uuid.UUID,
    connection_id: uuid.UUID,
) -> None:
    """Clear anchors for this company's conversations using this connection."""
    db.execute(
        update(Conversation)
        .where(
            Conversation.company_id == company_id,
            Conversation.database_connection_id == connection_id,
        )
        .values(schema_fingerprint=None)
    )


def create_conversation(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    title: str | None = None,
    database_connection_id: uuid.UUID | None = None,
) -> Conversation:
    connection = None
    if database_connection_id is not None:
        connection = _validate_connection(
            db,
            user_id=user_id,
            company_id=company_id,
            connection_id=database_connection_id,
        )

    conversation = Conversation(
        user_id=user_id,
        company_id=company_id,
        database_connection_id=connection.id if connection is not None else None,
        schema_fingerprint=_verified_fingerprint_for(
            db,
            user_id=user_id,
            company_id=company_id,
            connection=connection,
        ),
    )
    if title is not None:
        conversation.title = title

    db.add(conversation)
    _commit(db, "creation")
    _refresh_after_commit(db, conversation, "creation")
    return conversation


def list_conversations(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    limit: int = 50,
    offset: int = 0,
) -> list[Conversation]:
    page_size = max(1, min(limit, settings.CHAT_LIST_MAX_LIMIT))
    page_offset = max(0, offset)

    return list(
        db.scalars(
            select(Conversation)
            .where(
                Conversation.user_id == user_id,
                Conversation.company_id == company_id,
            )
            .order_by(
                Conversation.pinned.desc(),
                Conversation.updated_at.desc(),
                Conversation.id.desc(),
            )
            .limit(page_size)
            .offset(page_offset)
        ).all()
    )


def get_conversation(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    conversation_id: uuid.UUID,
) -> Conversation:
    return _get_owned_conversation(
        db,
        user_id=user_id,
        company_id=company_id,
        conversation_id=conversation_id,
    )


def update_conversation(
    db: Session,
    conversation: Conversation,
    data: ConversationUpdate,
) -> Conversation:
    """
    Apply a partial update to a conversation already scoped by the caller
    (see ``get_conversation``). Explicit ``title=None`` is rejected by the
    schema and re-checked here; explicit ``database_connection_id=None``
    clears the association.
    """
    fields = data.model_fields_set

    # Pin/unpin alone must not change updated_at, otherwise pinned chats
    # would reorder relative to each other just because they were toggled.
    pin_only = (
        "pinned" in fields
        and data.pinned is not None
        and "title" not in fields
        and "database_connection_id" not in fields
    )
    if pin_only:
        db.execute(
            update(Conversation)
            .where(
                Conversation.id == conversation.id,
                Conversation.user_id == conversation.user_id,
                Conversation.company_id == conversation.company_id,
            )
            .values(
                pinned=data.pinned,
                updated_at=Conversation.updated_at,
            )
        )
        _commit(db, "update")
        _refresh_after_commit(db, conversation, "update")
        return conversation

    if "title" in fields and data.title is not None:
        conversation.title = data.title

    if "pinned" in fields and data.pinned is not None:
        conversation.pinned = data.pinned

    if "database_connection_id" in fields:
        if data.database_connection_id is None:
            conversation.database_connection_id = None
            conversation.schema_fingerprint = None
        else:
            connection = _validate_connection(
                db,
                user_id=conversation.user_id,
                company_id=conversation.company_id,
                connection_id=data.database_connection_id,
            )
            if conversation.database_connection_id != connection.id:
                conversation.database_connection_id = connection.id
                conversation.schema_fingerprint = _verified_fingerprint_for(
                    db,
                    user_id=conversation.user_id,
                    company_id=conversation.company_id,
                    connection=connection,
                )
            # Re-sending the same connection id preserves the existing anchor.

    _commit(db, "update")
    _refresh_after_commit(db, conversation, "update")
    return conversation


def create_share_link(db: Session, conversation: Conversation) -> str:
    """Return the conversation's share token, creating one if needed.

    The token is an unguessable capability issued only to an authenticated
    owner through the conversation-scoped endpoint. Sharing does not change
    the conversation's updated_at ordering.
    """
    if conversation.share_token:
        return conversation.share_token

    token = ""
    for _ in range(5):
        candidate = secrets.token_urlsafe(32)
        exists = db.scalar(
            select(Conversation.id).where(
                Conversation.share_token == candidate
            )
        )
        if exists is None:
            token = candidate
            break
    if not token:
        raise ConversationServiceError("The conversation share link could not be created.")

    db.execute(
        update(Conversation)
        .where(
            Conversation.id == conversation.id,
            Conversation.user_id == conversation.user_id,
            Conversation.company_id == conversation.company_id,
        )
        .values(
            share_token=token,
            shared_at=datetime.now(timezone.utc),
            updated_at=Conversation.updated_at,
        )
    )
    _commit(db, "share")
    _refresh_after_commit(db, conversation, "share")
    return token


def get_shared_conversation(
    db: Session, token: str
) -> tuple[Conversation, list[Message]]:
    """Resolve a public share token to read-only conversation content."""
    if not token:
        raise ConversationNotFoundError("Shared conversation not found")

    conversation = db.scalar(
        select(Conversation).where(Conversation.share_token == token)
    )
    if conversation is None:
        raise ConversationNotFoundError("Shared conversation not found")

    messages = list(
        db.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.role.in_([ROLE_USER, ROLE_ASSISTANT]),
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
        ).all()
    )
    return conversation, messages


def reanchor_conversation(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    conversation_id: uuid.UUID,
    expected_schema_fingerprint: str | None = None,
) -> Conversation:
    """
    Explicitly bind a conversation to its current verified schema snapshot.

    The client never supplies the fingerprint to adopt. An existing non-null
    anchor requires the caller's expected value under a row lock; a null
    anchor is confirmed by the explicit request itself. Only the anchor is
    changed.
    """
    conversation = _get_owned_conversation(
        db,
        user_id=user_id,
        company_id=company_id,
        conversation_id=conversation_id,
        lock=True,
    )
    if conversation.database_connection_id is None:
        raise ConversationSchemaConflictError(
            "No database connection is selected for this conversation."
        )

    current_anchor = conversation.schema_fingerprint
    if current_anchor is None:
        if expected_schema_fingerprint is not None:
            raise ConversationSchemaConflictError(
                "The conversation schema binding changed. Reload the "
                "conversation and try again."
            )
    elif expected_schema_fingerprint != current_anchor:
        raise ConversationSchemaConflictError(
            "The conversation schema binding changed. Reload the "
            "conversation and try again."
        )

    inventory = load_schema_inventory(
        db,
        user_id=user_id,
        company_id=company_id,
        connection_id=conversation.database_connection_id,
    )
    conversation.schema_fingerprint = inventory.fingerprint
    _commit(db, "schema re-anchor")
    _refresh_after_commit(db, conversation, "schema re-anchor")
    return conversation


def delete_conversation(db: Session, conversation: Conversation) -> None:
    """Delete a conversation; its messages cascade with it."""
    db.delete(conversation)
    _commit(db, "deletion")


def _append_message(
    db: Session,
    conversation: Conversation,
    *,
    role: str,
    content: str,
    token_count: int | None = None,
    metadata_json: dict | None = None,
) -> Message:
    cleaned = content.strip()
    if not cleaned:
        raise ValueError("Message content must not be empty")
    if "\x00" in cleaned:
        raise ValueError("Invalid characters")
    if len(cleaned) > MESSAGE_CONTENT_MAX_LENGTH:
        raise ValueError("Message content is too long")

    # Re-fetch scoped + row-locked so counter updates are serialized with
    # concurrent appends; insertion and counter updates commit together.
    locked = _get_owned_conversation(
        db,
        user_id=conversation.user_id,
        company_id=conversation.company_id,
        conversation_id=conversation.id,
        lock=True,
    )

    message = Message(
        conversation_id=locked.id,
        role=role,
        content=cleaned,
        token_count=token_count,
        metadata_json=metadata_json,
    )
    db.add(message)

    try:
        db.flush()

        locked.message_count += 1
        locked.last_message_at = message.created_at
    except SQLAlchemyError as exc:
        db.rollback()
        logger.info(
            "Conversation message insertion failed: %s", type(exc).__name__
        )
        raise ConversationServiceError(
            "The message could not be saved."
        ) from exc

    _commit(db, "message")
    _refresh_after_commit(db, message, "message")
    return message


def append_user_message(
    db: Session, conversation: Conversation, content: str
) -> Message:
    """Append a client message. The role is always assigned here."""
    return _append_message(db, conversation, role=ROLE_USER, content=content)


def append_assistant_message(
    db: Session,
    conversation: Conversation,
    content: str,
    *,
    token_count: int | None = None,
    metadata_json: dict | None = None,
) -> Message:
    """
    Append a server-generated reply. Internal/later-step use only: roles
    are never accepted from client requests.
    """
    return _append_message(
        db,
        conversation,
        role=ROLE_ASSISTANT,
        content=content,
        token_count=token_count,
        metadata_json=metadata_json,
    )


def _after_position(
    created_at_a: datetime, id_a: uuid.UUID
) -> object:
    """SQLAlchemy clause for rows strictly after a (created_at, id) position."""
    return or_(
        Message.created_at > created_at_a,
        (Message.created_at == created_at_a) & (Message.id > id_a),
    )


def _before_position(
    created_at_a: datetime, id_a: uuid.UUID
) -> object:
    """SQLAlchemy clause for rows strictly before a (created_at, id) position."""
    return or_(
        Message.created_at < created_at_a,
        (Message.created_at == created_at_a) & (Message.id < id_a),
    )


def list_messages(
    db: Session,
    *,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    conversation_id: uuid.UUID,
    limit: int = 50,
    before_id: uuid.UUID | None = None,
) -> list[Message]:
    """
    Client-facing history page in chronological order. Internal system
    messages are never included. ``before_id`` pages to older messages.
    """
    conversation = _get_owned_conversation(
        db,
        user_id=user_id,
        company_id=company_id,
        conversation_id=conversation_id,
    )

    page_size = max(1, min(limit, settings.CHAT_MESSAGE_MAX_LIMIT))

    statement = (
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.role != ROLE_SYSTEM,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(page_size)
    )

    if before_id is not None:
        anchor = db.scalar(
            select(Message).where(
                Message.id == before_id,
                Message.conversation_id == conversation.id,
            )
        )
        if anchor is None:
            raise ConversationNotFoundError("Message not found")
        statement = statement.where(
            _before_position(anchor.created_at, anchor.id)
        )

    rows = list(db.scalars(statement).all())
    rows.reverse()
    return rows


def get_recent_messages(
    db: Session,
    conversation: Conversation,
    *,
    max_messages: int | None = None,
    max_chars: int | None = None,
) -> list[Message]:
    """
    Internal bounded recent window for LLM context (all roles, including
    system), newest-biased and returned chronologically. Both the count
    and character budgets are respected; the single newest message is
    always included even if it alone exceeds the character budget.
    """
    message_budget = (
        settings.CHAT_CONTEXT_MAX_MESSAGES
        if max_messages is None
        else max(1, max_messages)
    )
    char_budget = (
        settings.CHAT_CONTEXT_MAX_CHARS if max_chars is None else max(1, max_chars)
    )

    rows = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(message_budget)
        ).all()
    )

    selected: list[Message] = []
    total_chars = 0
    for message in rows:
        if selected and total_chars + len(message.content) > char_budget:
            break
        selected.append(message)
        total_chars += len(message.content)

    selected.reverse()
    return selected


def get_context_window(
    db: Session, conversation: Conversation
) -> ConversationContext:
    """
    Summary plus bounded recent messages after the summary pointer. The
    full history is never loaded or returned by default.
    """
    recent = get_recent_messages(db, conversation)

    if conversation.summary_up_to_message_id is not None:
        pointer = db.scalar(
            select(Message).where(
                Message.id == conversation.summary_up_to_message_id,
                Message.conversation_id == conversation.id,
            )
        )
        if pointer is not None:
            recent = [
                message
                for message in recent
                if (message.created_at, message.id) > (pointer.created_at, pointer.id)
            ]

    return ConversationContext(
        summary=conversation.summary,
        summary_up_to_message_id=conversation.summary_up_to_message_id,
        messages=recent,
    )


def unsummarized_count(conversation: Conversation) -> int:
    return max(0, conversation.message_count - conversation.summary_message_count)


def summary_needed(conversation: Conversation) -> bool:
    return unsummarized_count(conversation) > settings.CHAT_SUMMARY_TRIGGER_MESSAGES


def get_summary_candidate(
    db: Session, conversation: Conversation
) -> list[Message]:
    """
    Oldest not-yet-summarized client-visible messages (one trigger-sized
    chunk) for a future summarizer. Raw messages are never modified.
    """
    statement = (
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.role != ROLE_SYSTEM,
        )
        .order_by(Message.created_at.asc(), Message.id.asc())
        .limit(settings.CHAT_SUMMARY_TRIGGER_MESSAGES)
    )

    if conversation.summary_up_to_message_id is not None:
        pointer = db.scalar(
            select(Message).where(
                Message.id == conversation.summary_up_to_message_id,
                Message.conversation_id == conversation.id,
            )
        )
        if pointer is not None:
            statement = statement.where(
                _after_position(pointer.created_at, pointer.id)
            )

    return list(db.scalars(statement).all())


def record_summary(
    db: Session,
    conversation: Conversation,
    *,
    summary_text: str,
    up_to_message: Message,
    summarized_count: int,
) -> Conversation:
    """
    Store a summary produced by a future summarization module and advance
    the pointer monotonically. The covered-message count is verified with a
    database COUNT up to the pointer (see below); ``summarized_count`` must
    match it or the operation is rejected. This function never deletes or
    alters raw messages.
    """
    if up_to_message.conversation_id != conversation.id:
        raise ConversationNotFoundError("Message not found")

    locked = _get_owned_conversation(
        db,
        user_id=conversation.user_id,
        company_id=conversation.company_id,
        conversation_id=conversation.id,
        lock=True,
    )

    # Re-fetch the pointer row inside the locked transaction and verify the
    # covered-message count with a database COUNT up to and including the
    # pointer position. The caller-supplied count is never trusted as the
    # source of truth: a mismatch rejects the operation.
    pointer = db.scalar(
        select(Message).where(
            Message.id == up_to_message.id,
            Message.conversation_id == locked.id,
        )
    )
    if pointer is None:
        raise ConversationNotFoundError("Message not found")

    actual_count = int(
        db.scalar(
            select(func.count())
            .select_from(Message)
            .where(
                Message.conversation_id == locked.id,
                or_(
                    Message.created_at < pointer.created_at,
                    (Message.created_at == pointer.created_at)
                    & (Message.id <= pointer.id),
                ),
            )
        )
        or 0
    )

    if summarized_count != actual_count:
        raise ConversationServiceError(
            "Summary count does not match the summary pointer"
        )

    if actual_count < locked.summary_message_count:
        raise ConversationServiceError("Summary pointer must not move backwards")

    if actual_count > locked.message_count:
        raise ConversationServiceError(
            "Summary count exceeds the conversation message count"
        )

    cleaned = summary_text.strip()[: settings.CHAT_SUMMARY_MAX_CHARS]
    locked.summary = cleaned or None
    locked.summary_up_to_message_id = pointer.id
    locked.summary_message_count = actual_count

    _commit(db, "summary")
    _refresh_after_commit(db, locked, "summary")
    return locked


def _clarification_failure() -> ClarificationContextError:
    return ClarificationContextError(
        "The conversation's clarification history could not be reconstructed "
        "safely. Please start a new conversation or restate your question."
    )


def _parse_state_uuid(value: Any) -> uuid.UUID:
    if not isinstance(value, str):
        raise _clarification_failure()
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise _clarification_failure()
    if str(parsed) != value.lower():
        raise _clarification_failure()
    return parsed


def _parse_clarification_state(raw: Any) -> _StoredClarificationState:
    if not isinstance(raw, dict):
        raise _clarification_failure()
    if set(raw) != {
        "version",
        "chain_id",
        "original_user_message_id",
        "completed_pairs",
    }:
        raise _clarification_failure()
    version = raw.get("version")
    if type(version) is not int or version != CLARIFICATION_STATE_VERSION:
        raise _clarification_failure()

    chain_id = _parse_state_uuid(raw.get("chain_id"))
    original_id = _parse_state_uuid(raw.get("original_user_message_id"))
    raw_pairs = raw.get("completed_pairs")
    if not isinstance(raw_pairs, list):
        raise _clarification_failure()
    if len(raw_pairs) > _MAX_CLARIFICATION_COMPLETED_PAIRS:
        raise _clarification_failure()

    seen = {original_id}
    pairs: list[tuple[uuid.UUID, uuid.UUID]] = []
    for item in raw_pairs:
        if not isinstance(item, dict):
            raise _clarification_failure()
        if set(item) != {"assistant_message_id", "user_message_id"}:
            raise _clarification_failure()
        assistant_id = _parse_state_uuid(item.get("assistant_message_id"))
        user_id = _parse_state_uuid(item.get("user_message_id"))
        if assistant_id == user_id:
            raise _clarification_failure()
        if assistant_id in seen or user_id in seen:
            raise _clarification_failure()
        seen.add(assistant_id)
        seen.add(user_id)
        pairs.append((assistant_id, user_id))

    return _StoredClarificationState(
        chain_id=chain_id,
        original_user_message_id=original_id,
        completed_pairs=tuple(pairs),
    )


def _stored_understanding(
    message: Message,
) -> QuestionUnderstanding | None:
    metadata = message.metadata_json
    if not isinstance(metadata, dict):
        return None
    if PREVIOUS_UNDERSTANDING_METADATA_KEY not in metadata:
        return None
    raw = metadata.get(PREVIOUS_UNDERSTANDING_METADATA_KEY)
    if not isinstance(raw, dict):
        raise _clarification_failure()
    try:
        return QuestionUnderstanding.model_validate(raw)
    except ValidationError:
        raise _clarification_failure()


def _message_text(message: Message) -> str:
    content = getattr(message, "content", None)
    if not isinstance(content, str) or not content.strip():
        raise _clarification_failure()
    return content


def _message_position(message: Message) -> tuple[datetime, uuid.UUID]:
    return (message.created_at, message.id)


def _load_scoped_messages(
    db: Session,
    conversation_id: uuid.UUID,
    message_ids: set[uuid.UUID],
) -> dict[uuid.UUID, Message]:
    if not message_ids:
        return {}
    rows = list(
        db.scalars(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.id.in_(list(message_ids)),
            )
        ).all()
    )
    by_id = {row.id: row for row in rows}
    if set(by_id) != message_ids:
        raise _clarification_failure()
    return by_id


def _reconstruct_state_chain(
    db: Session,
    conversation_id: uuid.UUID,
    current: Message,
    pending: Message,
    pending_understanding: QuestionUnderstanding,
    state: _StoredClarificationState,
) -> ClarificationContext:
    referenced_ids: set[uuid.UUID] = {state.original_user_message_id}
    for assistant_id, user_id in state.completed_pairs:
        referenced_ids.add(assistant_id)
        referenced_ids.add(user_id)
    if pending.id in referenced_ids or current.id in referenced_ids:
        raise _clarification_failure()

    loaded = _load_scoped_messages(db, conversation_id, referenced_ids)
    original = loaded[state.original_user_message_id]
    if original.role != ROLE_USER:
        raise _clarification_failure()
    original_text = _message_text(original)

    pair_exchanges: list[ClarificationExchange] = []
    last_position = _message_position(original)
    for index, (assistant_id, user_id) in enumerate(state.completed_pairs):
        assistant = loaded[assistant_id]
        answer = loaded[user_id]
        if assistant.role != ROLE_ASSISTANT or answer.role != ROLE_USER:
            raise _clarification_failure()
        assistant_understanding = _stored_understanding(assistant)
        if (
            assistant_understanding is None
            or assistant_understanding.status != "clarification_required"
        ):
            raise _clarification_failure()

        assistant_position = _message_position(assistant)
        answer_position = _message_position(answer)
        if not (last_position < assistant_position < answer_position):
            raise _clarification_failure()
        last_position = answer_position

        metadata = assistant.metadata_json
        if not isinstance(metadata, dict):
            raise _clarification_failure()
        if CLARIFICATION_STATE_METADATA_KEY in metadata:
            referenced_state = _parse_clarification_state(
                metadata[CLARIFICATION_STATE_METADATA_KEY]
            )
            if referenced_state.chain_id != state.chain_id:
                raise _clarification_failure()
            if referenced_state.original_user_message_id != state.original_user_message_id:
                raise _clarification_failure()
            if referenced_state.completed_pairs != state.completed_pairs[:index]:
                raise _clarification_failure()

        pair_exchanges.append(
            ClarificationExchange(
                question=_message_text(assistant),
                answer=_message_text(answer),
                assistant_message_id=assistant.id,
                user_message_id=answer.id,
            )
        )

    if not (
        last_position
        < _message_position(pending)
        < _message_position(current)
    ):
        raise _clarification_failure()

    return ClarificationContext(
        active=True,
        current_user_message_id=current.id,
        current_user_message_content=_message_text(current),
        original_user_message_id=original.id,
        original_question=original_text,
        completed_pairs=tuple(pair_exchanges),
        pending_assistant_message_id=pending.id,
        pending_question=_message_text(pending),
        previous_understanding=pending_understanding,
        chain_id=state.chain_id,
    )


def _reconstruct_legacy_chain(
    db: Session,
    conversation_id: uuid.UUID,
    current: Message,
    pending: Message,
    pending_understanding: QuestionUnderstanding,
) -> ClarificationContext:
    rows = list(
        db.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.role != ROLE_SYSTEM,
                _before_position(pending.created_at, pending.id),
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(_MAX_CLARIFICATION_LEGACY_MESSAGES + 1)
        ).all()
    )

    pairs_reversed: list[ClarificationExchange] = []
    index = 0
    while True:
        if index >= _MAX_CLARIFICATION_LEGACY_MESSAGES or index >= len(rows):
            raise _clarification_failure()
        answer = rows[index]
        index += 1
        if answer.role != ROLE_USER:
            raise _clarification_failure()
        answer_text = _message_text(answer)

        if index >= len(rows):
            original = answer
            break

        previous = rows[index]
        if previous.role == ROLE_ASSISTANT:
            previous_understanding = _stored_understanding(previous)
            if (
                previous_understanding is not None
                and previous_understanding.status == "clarification_required"
            ):
                if index + 1 >= _MAX_CLARIFICATION_LEGACY_MESSAGES:
                    raise _clarification_failure()
                index += 1
                pairs_reversed.append(
                    ClarificationExchange(
                        question=_message_text(previous),
                        answer=answer_text,
                        assistant_message_id=previous.id,
                        user_message_id=answer.id,
                    )
                )
                continue
            original = answer
            break
        if previous.role == ROLE_USER:
            original = answer
            break
        raise _clarification_failure()

    if not (
        _message_position(original)
        < _message_position(pending)
        < _message_position(current)
    ):
        raise _clarification_failure()

    original_text = _message_text(original)
    return ClarificationContext(
        active=True,
        current_user_message_id=current.id,
        current_user_message_content=_message_text(current),
        original_user_message_id=original.id,
        original_question=original_text,
        completed_pairs=tuple(reversed(pairs_reversed)),
        pending_assistant_message_id=pending.id,
        pending_question=_message_text(pending),
        previous_understanding=pending_understanding,
        chain_id=None,
    )


def _find_previous_understanding(
    db: Session,
    conversation_id: uuid.UUID,
    current: Message,
) -> QuestionUnderstanding | None:
    rows = list(
        db.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.role == ROLE_ASSISTANT,
                _before_position(current.created_at, current.id),
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(_MAX_PREVIOUS_UNDERSTANDING_SCAN + 1)
        ).all()
    )
    for index, row in enumerate(rows):
        if index >= _MAX_PREVIOUS_UNDERSTANDING_SCAN:
            raise _clarification_failure()
        understanding = _stored_understanding(row)
        if understanding is not None:
            return understanding
    return None


def reconstruct_clarification_context(
    db: Session,
    conversation: Conversation,
    *,
    current_user_message_id: uuid.UUID,
) -> ClarificationContext:
    """
    Reconstruct a pending clarification chain from immutable messages.

    This never consults the recent-message window, character caps, summary
    pointer, or rolling summary. Any missing, cross-conversation, malformed,
    or out-of-order reference raises ClarificationContextError instead of
    guessing or truncating history.
    """
    current = db.scalar(
        select(Message).where(
            Message.id == current_user_message_id,
            Message.conversation_id == conversation.id,
        )
    )
    if current is None or current.role != ROLE_USER:
        raise _clarification_failure()
    current_text = _message_text(current)

    pending = db.scalar(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.role == ROLE_ASSISTANT,
            _before_position(current.created_at, current.id),
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
    )

    pending_understanding: QuestionUnderstanding | None = None
    if pending is not None:
        pending_understanding = _stored_understanding(pending)

    if (
        pending is not None
        and pending_understanding is not None
        and pending_understanding.status == "clarification_required"
    ):
        metadata = pending.metadata_json
        if not isinstance(metadata, dict):
            raise _clarification_failure()
        if CLARIFICATION_STATE_METADATA_KEY in metadata:
            state = _parse_clarification_state(
                metadata[CLARIFICATION_STATE_METADATA_KEY]
            )
            return _reconstruct_state_chain(
                db,
                conversation.id,
                current,
                pending,
                pending_understanding,
                state,
            )
        return _reconstruct_legacy_chain(
            db,
            conversation.id,
            current,
            pending,
            pending_understanding,
        )

    previous = _find_previous_understanding(
        db, conversation.id, current
    )
    return ClarificationContext(
        active=False,
        current_user_message_id=current.id,
        current_user_message_content=current_text,
        original_user_message_id=None,
        original_question=None,
        completed_pairs=(),
        pending_assistant_message_id=None,
        pending_question=None,
        previous_understanding=previous,
        chain_id=None,
    )
