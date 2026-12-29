import logging
import threading
import uuid
from dataclasses import dataclass
from typing import Any, Iterator, Optional

import decimal as _decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_owned_company
from app.core.config import settings
from app.core.rate_limit import rate_limit_key
from app.db.session import get_db
from app.model.loader import (
    LocalLLMInferenceBusyError,
    local_llm_capacity_slot,
)
from app.models.company import Company
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User
from app.schemas.auth import MessageResponse as GenericMessageResponse
from app.schemas.conversation import (
    ConversationCreate,
    ConversationReanchorRequest,
    ConversationResponse,
    ConversationShareResponse,
    ConversationUpdate,
    MESSAGE_CONTENT_MAX_LENGTH,
    MessageCreate,
    MessageCreatedResponse,
    MessageResponse,
    QUERY_RESULT_MAX_BYTES,
    QueryResultResponse,
    SharedConversationResponse,
    SharedMessageResponse,
    _serialize_python_value,
)
from app.schemas.question_understanding import QuestionUnderstanding
from app.schemas.sql_generation import (
    ISSUES_MAX_COUNT,
    SqlGenerationResult,
    SqlValidationDetail,
    SqlValidationResult,
)
from app.services import conversation_service
from app.services.conversation_service import (
    ClarificationContextError,
    ConversationNotFoundError,
    ConversationSchemaConflictError,
    ConversationServiceError,
)
from app.services.question_understanding_service import (
    QuestionUnderstandingError,
    QuestionUnderstandingModelOutputError,
    QuestionUnderstandingUnavailableError,
    load_verified_question_inventory,
    understand_question,
)
from app.model.config import load_config
from app.services.sql_generation_service import (
    SqlGenerationError,
    generate_sql,
)
from app.services.sql_validation_service import validate_generation_result, validate_generated_sql
from app.services.customer_database_service import (
    CustomerDatabaseAccessError,
    CustomerDatabaseConnectionError,
    CustomerDatabaseQueryError,
    execute_read_only,
    get_authorized_database_connection,
)
from app.services.schema_selector_service import (
    SchemaConversationAnchorError,
    SchemaEmptyError,
    SchemaMetadataMalformedError,
    SchemaSelectorConnectionError,
    SchemaSelectorError,
    SchemaSnapshotIntegrityError,
    SchemaSnapshotNotFoundError,
)


_PUBLIC_TEXT_METADATA_KEYS = (
    "clarification_question",
    "explanation",
    "generation_error",
)
_PUBLIC_GENERATION_STATUSES = frozenset({"completed", "failed"})
_PUBLIC_VALIDATION_STATUSES = frozenset({"pending", "validated", "rejected"})


def _public_text(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value


def filter_sensitive_metadata(metadata_json: object) -> dict | None:
    """Project persisted message metadata onto the strict public allowlist.

    Builds fresh output containers, never mutates or shares mutable state with
    the input, omits unknown/internal/malformed fields, and returns None when
    no valid allowed field remains.
    """
    if not isinstance(metadata_json, dict):
        return None

    projected: dict[str, Any] = {}

    raw_understanding = metadata_json.get("question_understanding")
    if isinstance(raw_understanding, dict):
        try:
            understanding = QuestionUnderstanding.model_validate(
                raw_understanding
            )
        except ValidationError:
            pass
        else:
            projected["question_understanding"] = understanding.model_dump(
                mode="json"
            )

    for key in _PUBLIC_TEXT_METADATA_KEYS:
        value = _public_text(metadata_json.get(key))
        if value is not None:
            projected[key] = value

    generation_status = metadata_json.get("generation_status")
    if (
        isinstance(generation_status, str)
        and generation_status in _PUBLIC_GENERATION_STATUSES
    ):
        projected["generation_status"] = generation_status

    validation_status = metadata_json.get("validation_status")
    if (
        isinstance(validation_status, str)
        and validation_status in _PUBLIC_VALIDATION_STATUSES
    ):
        projected["validation_status"] = validation_status

    raw_issues = metadata_json.get("validation_issues")
    if isinstance(raw_issues, list):
        issues: list[dict[str, str]] = []
        for item in raw_issues[:ISSUES_MAX_COUNT]:
            if not isinstance(item, dict):
                continue
            try:
                detail = SqlValidationDetail.model_validate(item)
            except ValidationError:
                continue
            issues.append(detail.model_dump(mode="json"))
        if issues:
            projected["validation_issues"] = issues

    return projected or None


def _public_message_response(message: Message) -> MessageResponse:
    """Serialize a message row with metadata projected before validation."""
    return MessageResponse(
        id=message.id,
        conversation_id=message.conversation_id,
        role=message.role,
        content=message.content,
        token_count=message.token_count,
        metadata_json=filter_sensitive_metadata(message.metadata_json),
        created_at=message.created_at,
    )


router = APIRouter(
    prefix="/companies/{company_id}/conversations",
    tags=["Conversations"]
)

# Public read-only share-link endpoint. Access is authorized solely by the
# unguessable capability token, which is issued only to the conversation owner.
share_router = APIRouter(
    prefix="/shared/conversations",
    tags=["Shared Conversations"]
)

logger = logging.getLogger("queryagent.conversations")

# Phase A.1 (NL-to-SQL development): stop after SQL generation and existing
# validation. Keep SQL execution disabled at this endpoint until explicitly
# authorized; the execution service remains available for later phases.
_SQL_EXECUTION_ENABLED = False

_DEFAULT_UNSUPPORTED_EXPLANATION = (
    "I can't answer that question using the tables available "
    "in the selected database."
)
_DEFAULT_CLARIFICATION_QUESTION = (
    "Could you clarify what you would like to know from "
    "the selected database?"
)
_MISSING_INVENTORY_ERROR = (
    "The schema context is unavailable. Please try again."
)
_ASSISTANT_CONTENT_TRUNCATION_MARKER = "\n[...truncated]"


def _bound_assistant_content(content: str) -> str:
    """Bound generated assistant text to the persisted message limit."""
    if len(content) <= MESSAGE_CONTENT_MAX_LENGTH:
        return content
    return (
        content[
            : MESSAGE_CONTENT_MAX_LENGTH
            - len(_ASSISTANT_CONTENT_TRUNCATION_MARKER)
        ]
        + _ASSISTANT_CONTENT_TRUNCATION_MARKER
    )


def _ready_outcome_assistant_text(metadata: dict[str, Any]) -> str:
    """Build safe user-facing text from the effective generation/validation outcome."""
    generation_status = metadata.get("generation_status")
    generation_error = metadata.get("generation_error")
    validation_status = metadata.get("validation_status")
    validation_issues = metadata.get("validation_issues") or []

    if validation_status == "validated":
        return (
            "Understood - I have mapped your question to the selected "
            "database schema and it is ready for analysis."
        )

    if generation_status == "failed":
        safe_error = (
            generation_error.strip()
            if isinstance(generation_error, str)
            else ""
        )
        if safe_error:
            return (
                "I understood your question, but SQL generation failed: "
                f"{safe_error}"
            )
        return "I understood your question, but SQL generation failed."

    if validation_status == "rejected":
        first_issue_message = ""
        if validation_issues and isinstance(validation_issues[0], dict):
            issue_message = validation_issues[0].get("message")
            if isinstance(issue_message, str):
                first_issue_message = issue_message.strip()
        if first_issue_message:
            return (
                "I understood your question and generated SQL, but "
                "validation rejected the query: "
                f"{first_issue_message}"
            )
        return (
            "I understood your question and generated SQL, but validation "
            "rejected the query."
        )

    if validation_status == "pending":
        return (
            "I understood your question and generated SQL, but validation "
            "is pending."
        )

    return (
        "I understood your question, but no validated SQL query is ready "
        "for analysis."
    )


def _get_scoped_conversation(
    db: Session,
    *,
    company: Company,
    current_user: User,
    conversation_id: uuid.UUID,
) -> Conversation:
    """
    Obtain the conversation through the ownership-scoped service call.
    The same session/object is then reused for the service operation.
    """
    try:
        return conversation_service.get_conversation(
            db,
            user_id=current_user.id,
            company_id=company.id,
            conversation_id=conversation_id,
        )
    except ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        ) from exc


def _map_service_error(exc: ConversationServiceError) -> HTTPException:
    # Messages on ConversationServiceError are safe by design (they never
    # contain raw database details, contents, or credentials).
    if isinstance(exc, ConversationSchemaConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=str(exc),
    )


def _map_understanding_error(exc: Exception) -> HTTPException | None:
    """Map schema/understanding failures to safe controlled responses."""
    if isinstance(exc, ConversationNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
    if isinstance(exc, ClarificationContextError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    if isinstance(exc, SchemaSelectorConnectionError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Database connection not found",
        )
    if isinstance(exc, SchemaMetadataMalformedError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The saved schema metadata is invalid. Refresh the database "
                "schema and try again."
            ),
        )
    if isinstance(
        exc,
        (
            SchemaSnapshotIntegrityError,
            SchemaConversationAnchorError,
            SchemaSnapshotNotFoundError,
            SchemaEmptyError,
        ),
    ):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    if isinstance(exc, SchemaSelectorError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    if isinstance(exc, QuestionUnderstandingUnavailableError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    if isinstance(exc, QuestionUnderstandingModelOutputError):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )
    if isinstance(exc, QuestionUnderstandingError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    return None


_ACTIVE_CONVERSATION_TURNS_LOCK = threading.Lock()
_ACTIVE_CONVERSATION_TURNS: set[uuid.UUID] = set()


def reset_conversation_turn_guard() -> None:
    """Clear active conversation turns (tests only; call when idle)."""
    with _ACTIVE_CONVERSATION_TURNS_LOCK:
        _ACTIVE_CONVERSATION_TURNS.clear()


def _try_acquire_conversation_turn(conversation_id: uuid.UUID) -> bool:
    with _ACTIVE_CONVERSATION_TURNS_LOCK:
        if conversation_id in _ACTIVE_CONVERSATION_TURNS:
            return False
        _ACTIVE_CONVERSATION_TURNS.add(conversation_id)
        return True


def _release_conversation_turn(conversation_id: uuid.UUID) -> None:
    with _ACTIVE_CONVERSATION_TURNS_LOCK:
        _ACTIVE_CONVERSATION_TURNS.discard(conversation_id)


def _get_owned_conversation_for_turn(
    conversation_id: uuid.UUID,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Iterator[Conversation]:
    """
    Apply the per-user rate limit, scoped ownership lookup, and non-blocking
    conversation turn guard before the endpoint body appends any message.

    The guard is released after the response is built or on any exception.
    """
    rate_limit_key(
        "chat-message",
        str(current_user.id),
        settings.CHAT_MESSAGE_RATE_LIMIT,
        settings.CHAT_MESSAGE_RATE_WINDOW_SECONDS,
    )
    conversation = _get_scoped_conversation(
        db,
        company=company,
        current_user=current_user,
        conversation_id=conversation_id,
    )
    if not _try_acquire_conversation_turn(conversation.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A response is already being generated for this conversation."
            ),
        )
    try:
        yield conversation
    finally:
        _release_conversation_turn(conversation.id)


@dataclass
class _InferencePhaseResult:
    user_message: Any
    understanding_result: Any
    inventory: Any | None
    generated_sql_result: SqlGenerationResult | None
    generation_status: str | None
    generation_error: str | None


def _run_inference_phase(
    db: Session,
    *,
    conversation: Conversation,
    company: Company,
    current_user: User,
    payload: MessageCreate,
) -> _InferencePhaseResult:
    """Verify schema binding, append the user message, understand, and generate."""
    # Enforce the verified schema binding before persisting the user turn so
    # a rejected drift turn leaves no unanswered message behind. The same
    # verified inventory is reused by understanding without a second load.
    try:
        verified_inventory = load_verified_question_inventory(
            db,
            user_id=current_user.id,
            company_id=company.id,
            conversation=conversation,
        )
    except (
        ClarificationContextError,
        SchemaSelectorConnectionError,
        SchemaSnapshotNotFoundError,
        SchemaEmptyError,
        SchemaMetadataMalformedError,
        SchemaSnapshotIntegrityError,
        SchemaConversationAnchorError,
        SchemaSelectorError,
        QuestionUnderstandingUnavailableError,
        QuestionUnderstandingModelOutputError,
        QuestionUnderstandingError,
    ) as exc:
        mapped = _map_understanding_error(exc)
        if mapped is None:
            raise
        raise mapped from exc

    try:
        # Only MessageCreate.content reaches the service; the role is
        # assigned server-side as "user". This append commits on its own
        # (existing convention), so the submitted question is preserved
        # even if question understanding below fails.
        user_message = conversation_service.append_user_message(
            db, conversation, payload.content
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ConversationServiceError as exc:
        raise _map_service_error(exc) from exc

    # The connection used for understanding comes from the conversation
    # itself (validated server-side), never from the request payload.
    # No assistant message is saved unless understanding succeeds, so a
    # failure cannot overwrite the previous structured understanding.
    try:
        result = understand_question(
            db,
            user_id=current_user.id,
            company_id=company.id,
            conversation_id=conversation.id,
            question=payload.content,
            current_user_message_id=user_message.id,
            inventory=verified_inventory,
        )
    except (
        ConversationNotFoundError,
        ClarificationContextError,
        SchemaSelectorConnectionError,
        SchemaSnapshotNotFoundError,
        SchemaEmptyError,
        SchemaMetadataMalformedError,
        SchemaSnapshotIntegrityError,
        SchemaConversationAnchorError,
        SchemaSelectorError,
        QuestionUnderstandingUnavailableError,
        QuestionUnderstandingModelOutputError,
        QuestionUnderstandingError,
        ConversationServiceError,
    ) as exc:
        mapped = _map_understanding_error(exc)
        if mapped is not None:
            raise mapped from exc
        raise _map_service_error(exc) from exc

    understanding = result.understanding
    selection = result.selection
    inventory = result.inventory
    generated_sql_result: SqlGenerationResult | None = None
    generation_status: str | None = None
    generation_error: str | None = None

    if understanding.status == "ready" and selection.is_complete:
        # Reuse the exact SchemaInventory snapshot loaded during question
        # understanding so generation and validation see the same
        # fingerprint/version without a second snapshot load. Fail closed
        # when the shared inventory is missing rather than reloading it.
        if inventory is None:
            logger.info(
                "Shared schema inventory missing for ready understanding; "
                "failing SQL generation closed."
            )
            generation_status = "failed"
            generation_error = _MISSING_INVENTORY_ERROR
        else:
            try:
                llm_config = load_config()
            except ValueError:
                llm_config = None

            # Generate SQL candidate
            try:
                generated_sql_result = generate_sql(
                    question=payload.content,
                    understanding=understanding,
                    inventory=inventory,
                    selection=selection,
                    config=llm_config,
                    original_question=result.original_question,
                    clarification_history=result.clarification_history,
                )
            except SqlGenerationError as exc:
                logger.info("SQL generation failed: %s", type(exc).__name__)
                generated_sql_result = None
                generation_status = "failed"
                generation_error = str(exc).strip() or "SQL generation failed."
            except Exception as exc:
                logger.info(
                    "SQL generation failed unexpectedly: %s",
                    type(exc).__name__,
                )
                generated_sql_result = None
                generation_status = "failed"
                generation_error = "SQL generation failed unexpectedly."
            else:
                if (
                    generated_sql_result is None
                    or generated_sql_result.candidate is None
                ):
                    generation_status = "failed"
                    if (
                        generated_sql_result is not None
                        and generated_sql_result.error_message
                    ):
                        generation_error = generated_sql_result.error_message
                    else:
                        generation_error = (
                            "SQL generation did not produce a candidate."
                        )
                else:
                    generation_status = "completed"
                    generation_error = None

    return _InferencePhaseResult(
        user_message=user_message,
        understanding_result=result,
        inventory=inventory,
        generated_sql_result=generated_sql_result,
        generation_status=generation_status,
        generation_error=generation_error,
    )


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED
)
def create_conversation(
    payload: ConversationCreate,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return conversation_service.create_conversation(
            db,
            user_id=current_user.id,
            company_id=company.id,
            title=payload.title,
            database_connection_id=payload.database_connection_id,
        )
    except ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Database connection not found",
        ) from exc
    except ConversationServiceError as exc:
        raise _map_service_error(exc) from exc


@router.get("", response_model=list[ConversationResponse])
def list_conversations(
    limit: int = Query(default=50, ge=1),
    offset: int = Query(default=0, ge=0),
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # The service clamps limit to settings.CHAT_LIST_MAX_LIMIT.
    return conversation_service.list_conversations(
        db,
        user_id=current_user.id,
        company_id=company.id,
        limit=limit,
        offset=offset,
    )


@router.get("/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: uuid.UUID,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _get_scoped_conversation(
        db,
        company=company,
        current_user=current_user,
        conversation_id=conversation_id,
    )


@router.patch("/{conversation_id}", response_model=ConversationResponse)
def update_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationUpdate,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _get_scoped_conversation(
        db,
        company=company,
        current_user=current_user,
        conversation_id=conversation_id,
    )

    try:
        return conversation_service.update_conversation(db, conversation, payload)
    except ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Database connection not found",
        ) from exc
    except ConversationServiceError as exc:
        raise _map_service_error(exc) from exc


@router.post(
    "/{conversation_id}/share",
    response_model=ConversationShareResponse,
)
def share_conversation(
    conversation_id: uuid.UUID,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _get_scoped_conversation(
        db,
        company=company,
        current_user=current_user,
        conversation_id=conversation_id,
    )
    try:
        token = conversation_service.create_share_link(db, conversation)
    except ConversationServiceError as exc:
        raise _map_service_error(exc) from exc
    return ConversationShareResponse(token=token)


@share_router.get("/{token}", response_model=SharedConversationResponse)
def get_shared_conversation(
    token: str,
    db: Session = Depends(get_db),
):
    try:
        conversation, messages = conversation_service.get_shared_conversation(
            db, token
        )
    except ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shared conversation not found",
        ) from exc

    return SharedConversationResponse(
        title=conversation.title,
        messages=[
            SharedMessageResponse.model_validate(message)
            for message in messages
        ],
    )


@router.post(
    "/{conversation_id}/schema/reanchor",
    response_model=ConversationResponse,
)
def reanchor_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationReanchorRequest,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Explicitly bind the conversation to its current verified schema."""
    try:
        return conversation_service.reanchor_conversation(
            db,
            user_id=current_user.id,
            company_id=company.id,
            conversation_id=conversation_id,
            expected_schema_fingerprint=(
                payload.expected_schema_fingerprint
            ),
        )
    except (
        ConversationNotFoundError,
        SchemaSelectorConnectionError,
        SchemaSnapshotNotFoundError,
        SchemaEmptyError,
        SchemaMetadataMalformedError,
        SchemaSnapshotIntegrityError,
        SchemaConversationAnchorError,
        SchemaSelectorError,
    ) as exc:
        mapped = _map_understanding_error(exc)
        if mapped is None:
            raise
        raise mapped from exc
    except ConversationServiceError as exc:
        raise _map_service_error(exc) from exc


@router.delete("/{conversation_id}", response_model=GenericMessageResponse)
def delete_conversation(
    conversation_id: uuid.UUID,
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _get_scoped_conversation(
        db,
        company=company,
        current_user=current_user,
        conversation_id=conversation_id,
    )

    try:
        conversation_service.delete_conversation(db, conversation)
    except ConversationServiceError as exc:
        raise _map_service_error(exc) from exc

    return GenericMessageResponse(message="Conversation deleted")


@router.get(
    "/{conversation_id}/messages",
    response_model=list[MessageResponse]
)
def list_messages(
    conversation_id: uuid.UUID,
    limit: int = Query(default=50, ge=1),
    before_id: uuid.UUID | None = Query(default=None),
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Scoped retrieval first (404 for foreign conversations), then the
    # service's client-facing history (system messages excluded, clamped
    # to settings.CHAT_MESSAGE_MAX_LIMIT, chronological order).
    _get_scoped_conversation(
        db,
        company=company,
        current_user=current_user,
        conversation_id=conversation_id,
    )

    try:
        rows = conversation_service.list_messages(
            db,
            user_id=current_user.id,
            company_id=company.id,
            conversation_id=conversation_id,
            limit=limit,
            before_id=before_id,
        )
        # Project each message's metadata before response serialization so
        # malformed legacy metadata cannot fail validation or leak fields.
        return [_public_message_response(row) for row in rows]
    except ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Message not found",
        ) from exc
    except ConversationServiceError as exc:
        raise _map_service_error(exc) from exc


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageCreatedResponse,
    status_code=status.HTTP_201_CREATED
)
def save_user_message(
    conversation_id: uuid.UUID,
    payload: MessageCreate,
    conversation: Conversation = Depends(_get_owned_conversation_for_turn),
    company: Company = Depends(get_owned_company),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        with local_llm_capacity_slot():
            phase = _run_inference_phase(
                db,
                conversation=conversation,
                company=company,
                current_user=current_user,
                payload=payload,
            )
    except LocalLLMInferenceBusyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
            headers={"Retry-After": "1"},
        ) from exc

    user_message = phase.user_message
    result = phase.understanding_result
    understanding = result.understanding
    selection = result.selection
    inventory = phase.inventory
    generated_sql_result = phase.generated_sql_result
    generation_status = phase.generation_status
    generation_error = phase.generation_error

    # Phase 5: validation runs after the shared LLM capacity slot is released.
    validated_result: SqlGenerationResult | None = None
    if understanding.status == "ready" and selection.is_complete:
        if (
            inventory is not None
            and generated_sql_result is not None
            and generated_sql_result.candidate is not None
        ):
            try:
                validated_result = validate_generation_result(
                    generated_sql_result,
                    inventory,
                    selection,
                    understanding=understanding,
                )
            except Exception as exc:
                # A parser/validator failure must never become a pending
                # result or expose raw exception details. Surface it as a
                # controlled rejected validation outcome instead.
                logger.info(
                    "SQL validation failed unexpectedly: %s",
                    type(exc).__name__,
                )
                validated_result = SqlGenerationResult(
                    candidate=generated_sql_result.candidate,
                    validation=SqlValidationResult(
                        status="rejected",
                        issues=[
                            SqlValidationDetail(
                                code="parse_error",
                                message="The generated SQL could not be parsed.",
                            )
                        ],
                    ),
                )
            if validated_result is None:
                validated_result = SqlGenerationResult(
                    candidate=generated_sql_result.candidate,
                    validation=SqlValidationResult(
                        status="rejected",
                        issues=[
                            SqlValidationDetail(
                                code="parse_error",
                                message="The generated SQL could not be parsed.",
                            )
                        ],
                    ),
                )
        else:
            validated_result = None

    clarification_question = result.clarification_question
    explanation = result.explanation
    if understanding.status == "clarification_required":
        if not clarification_question:
            clarification_question = (
                understanding.ambiguities[0].question
                if understanding.ambiguities
                else _DEFAULT_CLARIFICATION_QUESTION
            )
    elif understanding.status == "unsupported":
        if not explanation:
            explanation = _DEFAULT_UNSUPPORTED_EXPLANATION

    try:
        # Build metadata_json with question understanding and Phase 5 status
        metadata_base: dict[str, Any] = {
            "question_understanding": understanding.model_dump(
                mode="json"
            )
        }
        if result.clarification_state is not None:
            metadata_base[
                conversation_service.CLARIFICATION_STATE_METADATA_KEY
            ] = result.clarification_state
        if (
            understanding.status == "clarification_required"
            and clarification_question is not None
        ):
            metadata_base["clarification_question"] = clarification_question
        if understanding.status == "unsupported" and explanation is not None:
            metadata_base["explanation"] = explanation
        if generation_status is not None:
            metadata_base["generation_status"] = generation_status
        if generation_error is not None:
            metadata_base["generation_error"] = generation_error

        # Determine validation status and persist metadata with explicit, mutually exclusive handling:
        if validated_result is not None:
            if (
                validated_result.validation.is_validated
                and validated_result.validated_sql
            ):
                # Case 1: Validated - deterministic validator confirmed success
                metadata_base["validation_status"] = "validated"
                if validated_result.validation.issues:
                    metadata_base["validation_issues"] = [
                        {"code": i.code, "message": i.message}
                        for i in validated_result.validation.issues
                    ]
                # Validated SQL and parameters stay in the in-memory result only.
            elif validated_result.validation.status == "pending":
                # Case 2: Pending - a genuine not-yet-completed validation
                metadata_base["validation_status"] = "pending"
                if validated_result.validation.issues:
                    metadata_base["validation_issues"] = [
                        {"code": i.code, "message": i.message}
                        for i in validated_result.validation.issues
                    ]
                # Do NOT store validated SQL or parameters
            else:
                # Case 3: Rejected - deterministic validator did not confirm success
                metadata_base["validation_status"] = "rejected"
                if validated_result.validation.issues:
                    metadata_base["validation_issues"] = [
                        {"code": i.code, "message": i.message}
                        for i in validated_result.validation.issues
                    ]
                # Do NOT store validated_sql or validated_params
        elif (
            generated_sql_result is not None
            and generated_sql_result.candidate is not None
        ):
            # A candidate exists but validation produced no conclusive result.
            # Fail closed as rejected rather than misleadingly pending.
            metadata_base["validation_status"] = "rejected"
            metadata_base["validation_issues"] = [
                {
                    "code": "parse_error",
                    "message": "The generated SQL could not be parsed.",
                }
            ]
        else:
            # Case 4: Generation failed, was not attempted (clarification /
            # incomplete selection) - do NOT misleadingly report "pending".
            metadata_base.pop("validation_status", None)

        # Derive user-facing assistant text from the effective outcome.
        if understanding.status == "ready" and selection.is_complete:
            assistant_text = _ready_outcome_assistant_text(metadata_base)
        elif understanding.status == "ready":
            assistant_text = (
                "I have identified some unresolved schema references. "
                "Please clarify which tables and columns you want to use, "
                "or submit a simpler question."
            )
        elif understanding.status == "clarification_required":
            assistant_text = (
                clarification_question
                or _DEFAULT_CLARIFICATION_QUESTION
            )
        else:  # unsupported
            assistant_text = explanation or _DEFAULT_UNSUPPORTED_EXPLANATION

        assistant_message = conversation_service.append_assistant_message(
            db,
            conversation,
            _bound_assistant_content(assistant_text),
            metadata_json=metadata_base,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ConversationServiceError as exc:
        raise _map_service_error(exc) from exc

    user_data = _public_message_response(user_message).model_dump()
    assistant = _public_message_response(assistant_message)
    # Read validation status and issues from persisted metadata (already projected).
    # This ensures the public POST response is consistent with metadata_json,
    # regardless of whether validated_result is available.
    metadata = assistant.metadata_json or {}
    generation_status = metadata.get("generation_status")
    generation_error = metadata.get("generation_error")
    validation_status = metadata.get("validation_status")
    validation_issues = metadata.get("validation_issues")
    if "clarification_question" in metadata:
        clarification_question = metadata.get("clarification_question")
    if "explanation" in metadata:
        explanation = metadata.get("explanation")

    # --- Phase 6: Read-only SQL execution (disabled during Phase A.1) ---
    # Execute only when execution is explicitly enabled AND we have a fully
    # validated SQL result in memory. With execution disabled, the response
    # always reports execution_status="not_executed" without connecting to or
    # querying the customer database.
    query_result = None
    execution_error = None
    execution_status = "not_executed"

    if (
        _SQL_EXECUTION_ENABLED
        and validated_result is not None
        and validated_result.validation.is_validated
        and validated_result.validated_sql
    ):
        # Authorization: verify the conversation's database connection belongs to the user.
        try:
            conn = get_authorized_database_connection(
                db,
                conversation.database_connection_id,
                current_user.id,
            )
        except CustomerDatabaseAccessError:
            # Authorization failure â€” access denied; do not execute.
            execution_status = "access_denied"
            execution_error = "Your account does not have permission to access this database."
        except CustomerDatabaseConnectionError:
            # Connection failure â€” do not execute.
            execution_status = "connection_failed"
            execution_error = "The database connection could not be established."
        except Exception as exc:
            # Other authorization or unexpected errors.
            execution_status = "execution_failed"
            execution_error = "A database authorization error occurred."
        else:
            # Execute read-only with the validated SQL and its parameters.
            # The validated_result object is the sole source of SQL and params;
            # never read from ORM metadata for immediate execution.
            try:
                qr = execute_read_only(
                    conn,
                    sql=validated_result.validated_sql.sql,
                    params=validated_result.validated_sql.params,
                    max_rows=1000,
                )
                # Serialize query results using the authoritative serializer from schemas.
                serialized_rows: list[list[Any]] = []
                for row in qr.rows:
                    serialized_rows.append(
                        [_serialize_python_value(item) for item in row]
                    )

                # Build the complete JSON payload and enforce 1 MB limit.
                import json as _json
                payload: dict[str, Any] = {
                    "columns": qr.columns,
                    "rows": serialized_rows,
                    "row_count": qr.row_count,
                    "truncated": qr.truncated,
                }
                payload_bytes = len(_json.dumps(payload).encode("utf-8"))

                # Track whether the original result had any rows.
                had_rows_originally = qr.row_count > 0

                # If the complete payload exceeds the limit, remove complete rows
                # until the payload fits.  Never partially serialize a row.
                while serialized_rows and payload_bytes > QUERY_RESULT_MAX_BYTES:
                    serialized_rows.pop()
                    payload_bytes = len(
                        _json.dumps(
                            {
                                "columns": qr.columns,
                                "rows": serialized_rows,
                                "row_count": len(serialized_rows),
                                "truncated": True,
                            }
                        ).encode("utf-8")
                    )

                if not serialized_rows:
                    # No rows left after truncation.
                    if had_rows_originally:
                        # At least one row existed originally but all were removed
                        # to fit the payload â†’ result_too_large.
                        execution_status = "result_too_large"
                        execution_error = "Query result exceeds 1 MB limit; refine your query."
                        query_result = None
                    else:
                        # Naturally empty database result (row_count was 0) with
                        # no truncation occurred.  Return success with an empty
                        # result and truncated=False.
                        execution_status = "success"
                        query_result = QueryResultResponse(
                            columns=qr.columns,
                            rows=[],
                            row_count=0,
                            truncated=False,
                        )
                elif had_rows_originally and len(serialized_rows) < qr.row_count:
                    # Some rows were removed and some remain.  The truncated flag
                    # reflects that fewer rows were returned than the database
                    # originally produced.
                    execution_status = "success"
                    query_result = QueryResultResponse(
                        columns=qr.columns,
                        rows=serialized_rows,
                        row_count=len(serialized_rows),
                        truncated=True,
                    )
                elif not serialized_rows:
                    # This branch is now unreachable because the `if not serialized_rows`
                    # above handles it, but kept for safety.
                    execution_status = "success"
                    query_result = QueryResultResponse(
                        columns=qr.columns,
                        rows=[],
                        row_count=0,
                        truncated=True,
                    )
                else:
                    execution_status = "success"
                    query_result = QueryResultResponse(
                        columns=qr.columns,
                        rows=serialized_rows,
                        row_count=len(serialized_rows),
                        truncated=qr.truncated or len(serialized_rows) < qr.row_count,
                    )
            except CustomerDatabaseQueryError as exc:
                # Query execution failed.
                execution_status = "execution_failed"
                execution_error = "The database rejected the read-only query."
            except CustomerDatabaseConnectionError:
                # Connection dropped during execution.
                execution_status = "connection_failed"
                execution_error = "The database connection was lost during query execution."
            except Exception as exc:
                # Unexpected error â€” generic safe message.
                execution_status = "execution_failed"
                execution_error = "A database error occurred during query execution."
    else:
        execution_status = "not_executed"
        execution_error = None
        query_result = None

    return MessageCreatedResponse(
        **user_data,
        assistant_message=assistant,
        understanding_status=understanding.status,
        clarification_question=clarification_question,
        explanation=explanation,
        generation_status=generation_status,
        generation_error=generation_error,
        validation_status=validation_status,
        validation_issues=validation_issues,
        execution_status=execution_status,
        execution_error=execution_error,
        query_result=query_result,
    )

