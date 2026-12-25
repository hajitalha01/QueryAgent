"""
Deterministic SEC-05a endpoint tests: chat rate limiting, turn guard, shared
LLM capacity admission, failure release, clarification compatibility, and
execution-disabled safety.

All LLM calls are replaced with deterministic fakes. No customer database is
connected to and no SQL is executed.
"""

from pathlib import Path
import threading
import uuid

import pytest

from app.api.v1 import conversations as conversations_api
from app.core.config import settings
from app.core.rate_limit import limiter
from app.model.config import LocalLLMConfig
from app.model.loader import (
    local_llm_capacity_slot,
    reset_inference_gate,
)
from app.schemas.question_understanding import QuestionUnderstanding
from app.schemas.sql_generation import (
    GeneratedSql,
    SqlGenerationResult,
    SqlValidationResult,
)
from app.services.conversation_service import (
    CLARIFICATION_STATE_METADATA_KEY,
)
from app.services.question_understanding_service import (
    QuestionUnderstandingResult,
    QuestionUnderstandingUnavailableError,
)
from app.services.schema_selector_service import (
    ColumnInfo,
    SchemaInventory,
    SchemaSelectionResult,
    TableInfo,
)
from app.services.sql_generation_service import SqlGenerationError

from schema_fixtures import attach_verified_schema

API = "/api/v1"
AUTH = f"{API}/auth"
COMPANIES = f"{API}/companies/"
PASSWORD = "Password123"
BUSY_MESSAGE = "The local model is busy. Please try again shortly."
RATE_LIMIT_DETAIL = "Too many requests. Please try again later."
TURN_IN_PROGRESS_DETAIL = (
    "A response is already being generated for this conversation."
)


@pytest.fixture(autouse=True)
def _execution_stays_disabled(monkeypatch):
    assert conversations_api._SQL_EXECUTION_ENABLED is False

    def forbidden(*args, **kwargs):
        raise AssertionError("SQL execution path must not be reached")

    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )


def _start_thread(target):
    outcome = {}

    def runner():
        try:
            outcome["value"] = target()
        except BaseException as exc:  # noqa: BLE001 - test captures worker error
            outcome["error"] = exc

    thread = threading.Thread(target=runner)
    thread.start()
    return thread, outcome


def _join(thread):
    thread.join(timeout=8)
    assert not thread.is_alive(), "worker thread did not finish (possible deadlock)"


def _ready_inventory():
    table = TableInfo(
        schema_name="public",
        name="customer",
        table_type="table",
        columns=(
            ColumnInfo(
                schema_name="public",
                table="customer",
                name="name",
                data_type="text",
                nullable=True,
                primary_key=False,
                ordinal_position=1,
            ),
        ),
        primary_key_name=None,
        primary_key_columns=(),
        foreign_keys=(),
    )
    return SchemaInventory(
        connection_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        fingerprint="e" * 64,
        schema_version=1,
        last_introspected_at=None,
        schemas=("public",),
        tables=(table,),
        relationships=(),
    )


def _ready_result():
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "ready",
            "intent": "list",
            "referenced_tables": ["public.customer"],
            "select_all_columns": ["public.customer"],
        }
    )
    inventory = _ready_inventory()
    selection = SchemaSelectionResult(
        inventory_fingerprint=inventory.fingerprint,
        selected_tables=("public.customer",),
        selected_columns=(),
        relevant_relationships=(),
        unmatched_terms=(),
        ambiguous_matches=(),
    )
    return QuestionUnderstandingResult(
        understanding=understanding,
        selection=selection,
        inventory=inventory,
    )


def _clarification_result(
    *, question="Which customer column do you mean?", state=None
):
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "clarification_required",
            "intent": "list",
            "ambiguities": [
                {
                    "kind": "ambiguous_column",
                    "question": question,
                    "blocking": True,
                }
            ],
        }
    )
    selection = SchemaSelectionResult(
        inventory_fingerprint="e" * 64,
        selected_tables=(),
        selected_columns=(),
        relevant_relationships=(),
        unmatched_terms=(),
        ambiguous_matches=(),
    )
    return QuestionUnderstandingResult(
        understanding=understanding,
        selection=selection,
        clarification_question=question,
        clarification_state=state,
    )


def _patch_load_config(monkeypatch):
    monkeypatch.setattr(
        conversations_api,
        "load_config",
        lambda: LocalLLMConfig(model_path=Path("dummy.gguf")),
    )


def _post_message(client, company_id, conversation_id, content):
    return client.post(
        f"{COMPANIES}{company_id}/conversations/{conversation_id}/messages",
        json={"content": content},
    )


def _get_messages(client, company_id, conversation_id):
    response = client.get(
        f"{COMPANIES}{company_id}/conversations/{conversation_id}/messages"
    )
    assert response.status_code == 200, response.text
    return response.json()


def _create_conversation(client, company_id, title):
    response = client.post(
        f"{COMPANIES}{company_id}/conversations",
        json={"title": title},
    )
    assert response.status_code == 201, response.text
    conversation_id = response.json()["id"]
    attach_verified_schema(conversation_id)
    return conversation_id


def _create_user_company_conversation(
    client, signup_and_login, *, email, company_name, title="Chat"
):
    signup_and_login(client, email=email)
    company = client.post(COMPANIES, json={"name": company_name})
    assert company.status_code == 201, company.text
    company_id = company.json()["id"]
    conversation_id = _create_conversation(client, company_id, title)
    return company_id, conversation_id


def _login_client(make_client, email):
    client = make_client()
    response = client.post(
        f"{AUTH}/login",
        json={"email": email, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return client


def test_chat_rate_limit_returns_429_with_retry_after_and_no_extra_messages(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="limit@example.com",
        company_name="Limit Co",
    )
    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _clarification_result(),
    )
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_LIMIT", 1)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_WINDOW_SECONDS", 60)
    limiter.reset()

    first = _post_message(client, company_id, conversation_id, "First question")
    assert first.status_code == 201, first.text
    assert len(_get_messages(client, company_id, conversation_id)) == 2

    second = _post_message(
        client, company_id, conversation_id, "Second question"
    )
    assert second.status_code == 429, second.text
    assert second.json()["detail"] == RATE_LIMIT_DETAIL
    retry_after = second.headers.get("Retry-After")
    assert retry_after is not None
    assert int(retry_after) >= 1
    assert len(_get_messages(client, company_id, conversation_id)) == 2


def test_chat_rate_limit_is_per_authenticated_user(
    make_client, signup_and_login, monkeypatch
):
    first_client = make_client()
    second_client = make_client()
    first_company, first_conversation = _create_user_company_conversation(
        first_client,
        signup_and_login,
        email="user1@example.com",
        company_name="User One Co",
    )
    second_company, second_conversation = _create_user_company_conversation(
        second_client,
        signup_and_login,
        email="user2@example.com",
        company_name="User Two Co",
    )

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _clarification_result(),
    )
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_LIMIT", 1)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_WINDOW_SECONDS", 60)
    limiter.reset()

    assert _post_message(
        first_client, first_company, first_conversation, "User one first"
    ).status_code == 201
    assert _post_message(
        first_client, first_company, first_conversation, "User one second"
    ).status_code == 429

    assert _post_message(
        second_client, second_company, second_conversation, "User two first"
    ).status_code == 201


def test_chat_rate_limit_respects_disabled_setting(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="disabled@example.com",
        company_name="Disabled Limit Co",
    )
    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _clarification_result(),
    )
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_LIMIT", 1)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_WINDOW_SECONDS", 60)
    limiter.reset()

    for content in ("First", "Second", "Third"):
        response = _post_message(
            client, company_id, conversation_id, content
        )
        assert response.status_code == 201, response.text


def test_authenticated_missing_conversation_consumes_quota_without_writes(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="quota@example.com",
        company_name="Quota Co",
    )
    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _clarification_result(),
    )
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_LIMIT", 1)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_WINDOW_SECONDS", 60)
    limiter.reset()

    missing = _post_message(
        client, company_id, uuid.uuid4(), "Missing conversation"
    )
    assert missing.status_code == 404, missing.text

    blocked = _post_message(
        client, company_id, conversation_id, "Should be rate limited"
    )
    assert blocked.status_code == 429, blocked.text
    assert blocked.json()["detail"] == RATE_LIMIT_DETAIL
    assert _get_messages(client, company_id, conversation_id) == []


def test_rejected_auth_and_ownership_do_not_consume_chat_quota(
    make_client, client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="quota2@example.com",
        company_name="Quota Two Co",
    )
    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _clarification_result(),
    )
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_LIMIT", 1)
    monkeypatch.setattr(settings, "CHAT_MESSAGE_RATE_WINDOW_SECONDS", 60)
    limiter.reset()

    unauthenticated_client = make_client()
    unauthenticated = _post_message(
        unauthenticated_client, company_id, conversation_id, "No cookie"
    )
    assert unauthenticated.status_code == 401, unauthenticated.text

    unowned = _post_message(
        client, uuid.uuid4(), conversation_id, "Unowned company"
    )
    assert unowned.status_code == 404, unowned.text

    allowed = _post_message(
        client, company_id, conversation_id, "Allowed first request"
    )
    assert allowed.status_code == 201, allowed.text


def test_capacity_busy_returns_503_before_any_message_is_persisted(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="busy@example.com",
        company_name="Busy Co",
    )
    monkeypatch.setattr(
        settings,
        "LOCAL_LLM_INFERENCE_ACQUIRE_TIMEOUT_SECONDS",
        0.05,
    )
    reset_inference_gate()
    calls = {"understand": 0}

    def fake_understand(*args, **kwargs):
        calls["understand"] += 1
        return _clarification_result()

    monkeypatch.setattr(
        conversations_api, "understand_question", fake_understand
    )

    with local_llm_capacity_slot():
        busy = _post_message(
            client, company_id, conversation_id, "Blocked by capacity"
        )

    assert busy.status_code == 503, busy.text
    assert busy.json()["detail"] == BUSY_MESSAGE
    assert busy.headers.get("Retry-After") == "1"
    assert calls["understand"] == 0
    assert _get_messages(client, company_id, conversation_id) == []

    retry = _post_message(
        client, company_id, conversation_id, "After capacity release"
    )
    assert retry.status_code == 201, retry.text
    assert len(_get_messages(client, company_id, conversation_id)) == 2


def test_overlapping_same_conversation_returns_409_without_second_message(
    client, make_client, signup_and_login, monkeypatch
):
    email = "overlap@example.com"
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email=email,
        company_name="Overlap Co",
    )
    other_client = _login_client(make_client, email)
    entered = threading.Event()
    release = threading.Event()
    calls = {"count": 0}
    calls_lock = threading.Lock()

    def fake_understand(*args, **kwargs):
        with calls_lock:
            calls["count"] += 1
            call_number = calls["count"]
        if call_number == 1:
            entered.set()
            assert release.wait(timeout=5), "first request was not released"
        return _clarification_result()

    monkeypatch.setattr(
        conversations_api, "understand_question", fake_understand
    )

    first_thread, first_outcome = _start_thread(
        lambda: _post_message(
            client, company_id, conversation_id, "First user message"
        )
    )
    assert entered.wait(timeout=5)

    overlapping = _post_message(
        other_client, company_id, conversation_id, "Second overlapping message"
    )
    assert overlapping.status_code == 409, overlapping.text
    assert overlapping.json()["detail"] == TURN_IN_PROGRESS_DETAIL
    assert calls["count"] == 1

    during = _get_messages(other_client, company_id, conversation_id)
    assert [message["role"] for message in during] == ["user"]
    assert during[0]["content"] == "First user message"

    release.set()
    _join(first_thread)
    assert "error" not in first_outcome
    first_response = first_outcome["value"]
    assert first_response.status_code == 201, first_response.text

    after = _get_messages(other_client, company_id, conversation_id)
    assert [message["role"] for message in after] == ["user", "assistant"]
    assert calls["count"] == 1

    next_turn = _post_message(
        other_client, company_id, conversation_id, "Next sequential message"
    )
    assert next_turn.status_code == 201, next_turn.text
    final_messages = _get_messages(other_client, company_id, conversation_id)
    assert [message["role"] for message in final_messages] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_different_conversations_have_independent_turn_guards(
    client, make_client, signup_and_login, monkeypatch
):
    email = "independent@example.com"
    company_id, conversation_one = _create_user_company_conversation(
        client,
        signup_and_login,
        email=email,
        company_name="Independent Co",
    )
    conversation_two = _create_conversation(
        client, company_id, "Second conversation"
    )
    other_client = _login_client(make_client, email)
    first_uuid = uuid.UUID(conversation_one)

    monkeypatch.setattr(settings, "LOCAL_LLM_MAX_CONCURRENCY", 2)
    monkeypatch.setattr(
        settings,
        "LOCAL_LLM_INFERENCE_ACQUIRE_TIMEOUT_SECONDS",
        0.05,
    )
    reset_inference_gate()

    entered = threading.Event()
    release = threading.Event()

    def fake_understand(*args, **kwargs):
        if kwargs.get("conversation_id") == first_uuid:
            entered.set()
            assert release.wait(timeout=5), "first conversation was not released"
        return _clarification_result()

    monkeypatch.setattr(
        conversations_api, "understand_question", fake_understand
    )

    first_thread, first_outcome = _start_thread(
        lambda: _post_message(
            client, company_id, conversation_one, "Blocked conversation"
        )
    )
    assert entered.wait(timeout=5)

    independent = _post_message(
        other_client,
        company_id,
        conversation_two,
        "Independent conversation",
    )
    assert independent.status_code == 201, independent.text
    assert len(
        _get_messages(other_client, company_id, conversation_two)
    ) == 2

    release.set()
    _join(first_thread)
    assert "error" not in first_outcome
    first_response = first_outcome["value"]
    assert first_response.status_code == 201, first_response.text
    assert len(
        _get_messages(other_client, company_id, conversation_one)
    ) == 2


def test_turn_guard_and_capacity_release_after_understanding_failure(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="failure@example.com",
        company_name="Failure Co",
    )
    monkeypatch.setattr(
        settings,
        "LOCAL_LLM_INFERENCE_ACQUIRE_TIMEOUT_SECONDS",
        0.05,
    )
    reset_inference_gate()
    calls = {"count": 0}

    def fake_understand(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise QuestionUnderstandingUnavailableError(
                "The local model is unavailable."
            )
        return _clarification_result()

    monkeypatch.setattr(
        conversations_api, "understand_question", fake_understand
    )

    failed = _post_message(
        client, company_id, conversation_id, "Will fail understanding"
    )
    assert failed.status_code == 503, failed.text
    assert failed.json()["detail"] == "The local model is unavailable."

    # Existing post-append failure behavior: the user message remains.
    after_failure = _get_messages(client, company_id, conversation_id)
    assert [message["role"] for message in after_failure] == ["user"]

    retry = _post_message(
        client, company_id, conversation_id, "Retry after failure"
    )
    assert retry.status_code == 201, retry.text
    after_retry = _get_messages(client, company_id, conversation_id)
    assert [message["role"] for message in after_retry] == [
        "user",
        "user",
        "assistant",
    ]


def test_turn_guard_and_capacity_release_after_generation_failure(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="genfail@example.com",
        company_name="Generation Failure Co",
    )
    _patch_load_config(monkeypatch)
    monkeypatch.setattr(
        settings,
        "LOCAL_LLM_INFERENCE_ACQUIRE_TIMEOUT_SECONDS",
        0.05,
    )
    reset_inference_gate()
    understanding_calls = {"count": 0}
    validation_calls = {"count": 0}

    def fake_understand(*args, **kwargs):
        understanding_calls["count"] += 1
        if understanding_calls["count"] == 1:
            return _ready_result()
        return _clarification_result()

    def fake_generate(*args, **kwargs):
        raise SqlGenerationError("SQL generation failed safely.")

    def fake_validate(*args, **kwargs):
        validation_calls["count"] += 1
        raise AssertionError("validation must not run without a candidate")

    monkeypatch.setattr(
        conversations_api, "understand_question", fake_understand
    )
    monkeypatch.setattr(conversations_api, "generate_sql", fake_generate)
    monkeypatch.setattr(
        conversations_api, "validate_generation_result", fake_validate
    )

    failed_generation = _post_message(
        client, company_id, conversation_id, "Generate failure"
    )
    assert failed_generation.status_code == 201, failed_generation.text
    body = failed_generation.json()
    assert body["generation_status"] == "failed"
    assert body["generation_error"] == "SQL generation failed safely."
    assert body["execution_status"] == "not_executed"
    assert validation_calls["count"] == 0

    retry = _post_message(
        client, company_id, conversation_id, "After generation failure"
    )
    assert retry.status_code == 201, retry.text
    messages = _get_messages(client, company_id, conversation_id)
    assert [message["role"] for message in messages] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_validation_runs_after_capacity_release_and_failure_releases_locks(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="valfail@example.com",
        company_name="Validation Failure Co",
    )
    _patch_load_config(monkeypatch)
    monkeypatch.setattr(
        settings,
        "LOCAL_LLM_INFERENCE_ACQUIRE_TIMEOUT_SECONDS",
        0.05,
    )
    reset_inference_gate()

    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT %s",
        params=[10],
    )
    generated_result = SqlGenerationResult(candidate=candidate)
    understanding_calls = {"count": 0}
    probe_outcome = {}

    def fake_understand(*args, **kwargs):
        understanding_calls["count"] += 1
        if understanding_calls["count"] == 1:
            return _ready_result()
        return _clarification_result()

    def fake_generate(*args, **kwargs):
        return generated_result

    def fake_validate(*args, **kwargs):
        # Validation must execute after the route released its capacity slot.
        def probe():
            try:
                with local_llm_capacity_slot():
                    probe_outcome["acquired"] = True
            except BaseException as exc:  # noqa: BLE001
                probe_outcome["error"] = exc

        probe_thread = threading.Thread(target=probe)
        probe_thread.start()
        probe_thread.join(timeout=5)
        assert not probe_thread.is_alive()
        raise RuntimeError("validator exploded")

    monkeypatch.setattr(
        conversations_api, "understand_question", fake_understand
    )
    monkeypatch.setattr(conversations_api, "generate_sql", fake_generate)
    monkeypatch.setattr(
        conversations_api, "validate_generation_result", fake_validate
    )

    response = _post_message(
        client, company_id, conversation_id, "Validation failure"
    )
    assert response.status_code == 201, response.text
    assert probe_outcome == {"acquired": True}
    body = response.json()
    assert body["validation_status"] == "rejected"
    assert body["validation_issues"] == [
        {
            "code": "parse_error",
            "message": "The generated SQL could not be parsed.",
        }
    ]
    assert body["execution_status"] == "not_executed"
    assert "validator exploded" not in response.text

    retry = _post_message(
        client, company_id, conversation_id, "After validation failure"
    )
    assert retry.status_code == 201, retry.text
    messages = _get_messages(client, company_id, conversation_id)
    assert [message["role"] for message in messages] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_sequential_clarification_rounds_remain_unchanged(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="clarify@example.com",
        company_name="Clarify Co",
    )
    calls = {"count": 0}

    def fake_understand(*args, **kwargs):
        calls["count"] += 1
        state = {
            "version": 1,
            "chain_id": str(uuid.uuid4()),
            "original_user_message_id": str(uuid.uuid4()),
            "completed_pairs": [],
        }
        return _clarification_result(
            question=f"Clarification round {calls['count']}",
            state=state,
        )

    monkeypatch.setattr(
        conversations_api, "understand_question", fake_understand
    )

    first = _post_message(
        client, company_id, conversation_id, "First clarification turn"
    )
    assert first.status_code == 201, first.text
    second = _post_message(
        client, company_id, conversation_id, "Second clarification turn"
    )
    assert second.status_code == 201, second.text
    assert calls["count"] == 2

    for response in (first, second):
        body = response.json()
        assert body["understanding_status"] == "clarification_required"
        metadata = body["assistant_message"]["metadata_json"]
        assert metadata is not None
        assert "question_understanding" in metadata
        assert CLARIFICATION_STATE_METADATA_KEY not in metadata
        assert CLARIFICATION_STATE_METADATA_KEY not in response.text

    messages = _get_messages(client, company_id, conversation_id)
    assert [message["role"] for message in messages] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert messages[1]["content"] == "Clarification round 1"
    assert messages[3]["content"] == "Clarification round 2"
    assert CLARIFICATION_STATE_METADATA_KEY not in str(messages)


def test_sql_execution_remains_disabled_for_message_paths(
    client, signup_and_login, monkeypatch
):
    assert conversations_api._SQL_EXECUTION_ENABLED is False
    company_id, conversation_id = _create_user_company_conversation(
        client,
        signup_and_login,
        email="safety@example.com",
        company_name="Safety Co",
    )
    _patch_load_config(monkeypatch)
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT %s",
        params=[10],
    )
    generated_result = SqlGenerationResult(candidate=candidate)
    validated_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(status="validated"),
    )

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _ready_result(),
    )
    monkeypatch.setattr(
        conversations_api,
        "generate_sql",
        lambda *args, **kwargs: generated_result,
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        lambda *args, **kwargs: validated_result,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customer names"
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["validation_status"] == "validated"
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    assert len(_get_messages(client, company_id, conversation_id)) == 2
