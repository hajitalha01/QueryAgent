import json
import math
import uuid
import decimal
from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.schemas.question_understanding import UnderstandingStatus
from app.schemas.sql_generation import SqlValidationDetail

# Titles mirror the model column (String(255) on conversations.title).
TITLE_MAX_LENGTH = 255
# Chat messages are capped well below any LLM context concern while staying
# generous for normal questions; enforced again server-side when sending.
MESSAGE_CONTENT_MAX_LENGTH = 8000

# Maximum serialized query-result payload size (bytes).
QUERY_RESULT_MAX_BYTES = 1_000_000  # 1 MB


class QueryResultSerializationError(ValueError):
    """Raised when a query result value cannot be safely serialized."""


def _serialize_python_value(
    value: object, _active_ids: set[int] | None = None
) -> object:
    """
    Convert a supported Python value to a JSON-compatible type.

    Supported values:
    - bool, int, finite float, str, None -> preserve JSON scalar types
    - decimal.Decimal (finite) -> exact string representation
    - datetime.datetime / datetime.date / datetime.time -> ISO 8601 string
    - uuid.UUID -> str(uuid)
    - datetime.timedelta -> {"total_seconds": float}
    - bytes -> lowercase hex string
    - list/tuple -> recursively serialized JSON list
    - dict with string keys -> recursively serialized JSON object

    Non-finite floats/Decimals and every unknown Python type fail closed
    by raising `QueryResultSerializationError`. Nested values use this
    same function, so nested validation is identical to top-level
    validation.
    """
    if _active_ids is None:
        _active_ids = set()

    # boolean must be checked before int, since bool is a subclass of int
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise QueryResultSerializationError(
                "Non-finite floating-point values are not supported."
            )
        return value
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, decimal.Decimal):
        if not value.is_finite():
            raise QueryResultSerializationError(
                "Non-finite decimal values are not supported."
            )
        # Exact string representation; never convert financial values to float.
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return {"total_seconds": value.total_seconds()}
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, (list, tuple, dict)):
        object_id = id(value)
        if object_id in _active_ids:
            raise QueryResultSerializationError(
                "Cyclic values are not supported."
            )
        _active_ids.add(object_id)
        try:
            if isinstance(value, dict):
                serialized_dict: dict[str, object] = {}
                for key, item in value.items():
                    if not isinstance(key, str):
                        raise QueryResultSerializationError(
                            "Dictionary keys must be strings."
                        )
                    serialized_dict[key] = _serialize_python_value(
                        item, _active_ids
                    )
                return serialized_dict
            return [
                _serialize_python_value(item, _active_ids) for item in value
            ]
        finally:
            _active_ids.remove(object_id)

    raise QueryResultSerializationError(
        "Unsupported value type for JSON serialization."
    )


def _serialized_json_byte_length(value: object) -> int:
    """Return the exact UTF-8 JSON byte size of an already-safe value."""
    try:
        serialized = json.dumps(value, allow_nan=False)
    except (TypeError, ValueError, OverflowError) as exc:
        raise QueryResultSerializationError(
            "Value is not valid JSON-serializable data."
        ) from exc
    return len(serialized.encode("utf-8"))


def _validate_serialized_payload_size(
    payload: object, max_bytes: int = QUERY_RESULT_MAX_BYTES
) -> int:
    """Return serialized byte size or fail closed if it exceeds max_bytes."""
    total = _serialized_json_byte_length(payload)
    if total > max_bytes:
        raise QueryResultSerializationError(
            "Serialized query result exceeds the maximum allowed payload size."
        )
    return total


def _serialize_row(
    row: tuple | list, max_bytes: int = QUERY_RESULT_MAX_BYTES
) -> list[Any]:
    """
    Serialize a single row with the same recursive validation as scalars.

    Raises `QueryResultSerializationError` on unsupported/non-finite
    values or if the serialized row exceeds `max_bytes`. Never replaces
    or truncates serialized values.
    """
    serialized = [_serialize_python_value(item) for item in row]
    _validate_serialized_payload_size(serialized, max_bytes)
    return serialized


def _serialize_query_result_columns(
    columns: list[str], max_bytes: int = QUERY_RESULT_MAX_BYTES
) -> tuple[list[str], int]:
    """
    Validate/serialize column names and their exact JSON byte size.

    Raises instead of silently dropping columns when the serialized
    column list exceeds `max_bytes`.
    """
    serialized: list[str] = []
    for col in columns:
        if not isinstance(col, str):
            raise QueryResultSerializationError(
                "Column names must be strings."
            )
        serialized.append(col)
    bytes_used = _validate_serialized_payload_size(serialized, max_bytes)
    return serialized, bytes_used


def _check_payload_size(
    rows: list[list[Any]], max_bytes: int = QUERY_RESULT_MAX_BYTES
) -> tuple[bool, int]:
    """
    Serialize rows recursively and check exact JSON size against max_bytes.

    Returns (exceeded, exact_serialized_bytes). Invalid nested values
    raise `QueryResultSerializationError` rather than being coerced.
    """
    serialized_rows: list[list[Any]] = []
    for row in rows:
        if not isinstance(row, (list, tuple)):
            raise QueryResultSerializationError(
                "Query result rows must be lists or tuples."
            )
        serialized_rows.append([_serialize_python_value(item) for item in row])
    total = _serialized_json_byte_length(serialized_rows)
    return total > max_bytes, total


def _serialize_query_result_payload(
    columns: list[str] | tuple[str, ...],
    rows: list[list[Any]] | tuple[tuple[Any, ...], ...],
    *,
    row_count: int | None = None,
    truncated: bool = False,
    max_bytes: int = QUERY_RESULT_MAX_BYTES,
) -> dict[str, Any]:
    """
    Build and exact-size-validate the final serialized query-result payload.

    All nested values use `_serialize_python_value`; no silent coercion or
    truncation is performed. Raises `QueryResultSerializationError` for
    invalid values or when the final JSON payload exceeds `max_bytes`.
    """
    serialized_columns: list[str] = []
    for col in columns:
        if not isinstance(col, str):
            raise QueryResultSerializationError(
                "Column names must be strings."
            )
        serialized_columns.append(col)

    serialized_rows: list[list[Any]] = []
    for row in rows:
        if not isinstance(row, (list, tuple)):
            raise QueryResultSerializationError(
                "Query result rows must be lists or tuples."
            )
        serialized_rows.append([_serialize_python_value(item) for item in row])

    if row_count is None:
        row_count = len(serialized_rows)
    if (
        not isinstance(row_count, int)
        or isinstance(row_count, bool)
        or row_count < 0
    ):
        raise QueryResultSerializationError(
            "Query result row_count must be a non-negative integer."
        )
    if not isinstance(truncated, bool):
        raise QueryResultSerializationError(
            "Query result truncated flag must be a boolean."
        )

    payload: dict[str, Any] = {
        "columns": serialized_columns,
        "rows": serialized_rows,
        "row_count": row_count,
        "truncated": truncated,
    }
    _validate_serialized_payload_size(payload, max_bytes)
    return payload


def _clean_title(value: str | None) -> str | None:
    if value is None:
        return None

    value = value.strip()

    if "\x00" in value:
        raise ValueError("Invalid characters")

    if not value:
        raise ValueError("Title must not be empty")

    return value


def _clean_content(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Invalid characters")

    # Trim first, so whitespace-only input is rejected instead of saved empty.
    value = value.strip()

    if not value:
        raise ValueError("Message content must not be empty")

    return value


class ConversationCreate(BaseModel):
    """
    Create a conversation in a company. Ownership fields (user_id,
    company_id) are never accepted from the client; they come from the
    authenticated server context.
    """

    title: str | None = Field(default=None, max_length=TITLE_MAX_LENGTH)
    database_connection_id: uuid.UUID | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        return _clean_title(value)


class ConversationUpdate(BaseModel):
    """
    Partial update: only fields present in the payload are applied
    (the service layer checks ``model_fields_set``; an explicit null
    database_connection_id clears the association).
    """

    title: str | None = Field(default=None, max_length=TITLE_MAX_LENGTH)
    database_connection_id: uuid.UUID | None = None
    pinned: bool | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        return _clean_title(value)

    @model_validator(mode="after")
    def reject_explicit_null_title(self) -> "ConversationUpdate":
        # An omitted title means "leave unchanged"; an explicit null would
        # otherwise be applied by a fields_set service loop and violate the
        # NOT NULL title column. (database_connection_id=None stays valid:
        # it deliberately clears the association.)
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("Title must not be null; omit it to leave it unchanged")

        return self


class ConversationReanchorRequest(BaseModel):
    """Explicit confirmation for binding to the current verified schema.

    ``expected_schema_fingerprint`` is the anchor the client observed. It is
    required when the conversation already has a non-null anchor, and is
    never used as the fingerprint to adopt.
    """

    expected_schema_fingerprint: str | None = None


class ConversationResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    database_connection_id: uuid.UUID | None = None
    schema_fingerprint: str | None = None
    title: str
    pinned: bool = False
    summary: str | None = None
    message_count: int
    last_message_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConversationShareResponse(BaseModel):
    """Owner-scoped response containing the capability token for a share link."""

    token: str


class SharedMessageResponse(BaseModel):
    """Public, read-only message view (no metadata or ownership fields)."""

    id: uuid.UUID
    role: str
    content: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SharedConversationResponse(BaseModel):
    """Public, read-only view of a shared conversation."""

    title: str
    messages: list[SharedMessageResponse]


class MessageCreate(BaseModel):
    """
    Client-supplied message text only. The role is assigned by the
    backend ("user" for incoming messages); clients cannot submit a
    role, token_count, or metadata.
    """

    content: str = Field(min_length=1, max_length=MESSAGE_CONTENT_MAX_LENGTH)

    @field_validator("content")
    @classmethod
    def clean_content(cls, value: str) -> str:
        return _clean_content(value)


class MessageResponse(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    token_count: int | None = None
    metadata_json: dict | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class QueryResultResponse(BaseModel):
    """
    Bounded read-only query result returned to an authorized user.

    Columns and rows are serialized per type-specific rules. The
    ``truncated`` flag indicates whether the query produced more rows
    than were serialized; if so, ``row_count`` reflects the number
    actually returned, not the total.

    Every nested row value is validated through `_serialize_python_value`
    and the final serialized payload must fit within
    `QUERY_RESULT_MAX_BYTES`; invalid values or oversize payloads fail
    validation rather than being coerced or truncated.
    """

    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool

    @field_validator("rows")
    @classmethod
    def serialize_rows(cls, rows: list[list[Any]]) -> list[list[Any]]:
        serialized_rows: list[list[Any]] = []
        for row in rows:
            if not isinstance(row, (list, tuple)):
                raise ValueError("Query result rows must be lists or tuples.")
            serialized_rows.append(
                [_serialize_python_value(item) for item in row]
            )
        return serialized_rows

    @model_validator(mode="after")
    def validate_serialized_payload_size(self) -> "QueryResultResponse":
        payload = {
            "columns": self.columns,
            "rows": self.rows,
            "row_count": self.row_count,
            "truncated": self.truncated,
        }
        _validate_serialized_payload_size(payload, QUERY_RESULT_MAX_BYTES)
        return self


class MessageCreatedResponse(MessageResponse):
    """
    Response of submitting a user message (Phase 4B Step 4).

    The inherited flat fields remain the persisted *user* message,
    exactly as the endpoint returned before this integration, so
    existing clients keep working. The assistant reply produced by
    question understanding is additive: ``assistant_message`` (whose
    ``metadata_json`` carries the structured understanding under the
    ``question_understanding`` key) plus the outcome fields.
    ``understanding_status`` is "ready", "clarification_required" or
    "unsupported"; ``clarification_question`` is set only for
    clarification_required and ``explanation`` only for unsupported.

    Phase 5 fields (optional; present only when SQL generation has been
    attempted):

    - ``generation_status``: "completed" when a SQL candidate was
      produced, or "failed" when generation returned no candidate or
      failed safely.
    - ``generation_error``: safe, user-appropriate message when
      generation failed; never raw model output or exception details.
    - ``validation_status``: "pending", "validated", or "rejected".
    - ``validation_issues``: zero or more safe structured issue objects
      (``code`` and ``message``) from the deterministic SQL validator.

    Phase 6 fields (optional; present only when SQL execution has
    been attempted after successful validation):
    
    - ``execution_status``: "success", "execution_failed",
      "connection_failed", "result_too_large", or "not_executed".
    - ``execution_error``: optional safe error code or message if
      execution did not succeed.
    - ``query_result``: structured query result when
      ``execution_status == "success"``.
    """

    assistant_message: MessageResponse | None = None
    understanding_status: UnderstandingStatus | None = None
    clarification_question: str | None = None
    explanation: str | None = None
    generation_status: str | None = None
    generation_error: str | None = None
    validation_status: str | None = None
    validation_issues: list[SqlValidationDetail] | None = None
    execution_status: str | None = None
    execution_error: str | None = None
    query_result: QueryResultResponse | None = None
