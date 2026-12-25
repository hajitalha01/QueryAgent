"""
Phase A.1 tests: POST messages must stop after SQL generation/validation.

The endpoint is exercised end-to-end with a real in-memory test database for
conversation/message persistence, while intent understanding, schema loading,
SQL generation and validation are replaced with deterministic fakes. Any
attempt to authorize a customer connection or execute SQL fails the test.
"""

from pathlib import Path
import uuid

import pytest

from app.api.v1 import conversations as conversations_api
from app.model.config import LocalLLMConfig
from app.schemas.conversation import MESSAGE_CONTENT_MAX_LENGTH
from app.schemas.question_understanding import QuestionUnderstanding
from app.schemas.sql_generation import (
    GeneratedSql,
    SqlGenerationResult,
    SqlValidationDetail,
    SqlValidationResult,
)
from app.services.question_understanding_service import (
    QuestionUnderstandingResult,
)
from app.services.schema_selector_service import (
    ColumnInfo,
    SchemaInventory,
    SchemaSelectionResult,
    TableInfo,
)
from app.services.sql_generation_service import (
    SqlGenerationError,
    SqlGenerationPromptBudgetError,
)

from schema_fixtures import attach_verified_schema

COMPANIES = "/api/v1/companies/"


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
        fingerprint=("f" * 64),
        schema_version=1,
        last_introspected_at=None,
        schemas=("public",),
        tables=(table,),
        relationships=(),
    )


def _result_ready(*, include_inventory: bool = True):
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "ready",
            "intent": "list",
            "referenced_tables": ["public.customer"],
            "select_all_columns": ["public.customer"],
        }
    )
    selection = SchemaSelectionResult(
        inventory_fingerprint=("f" * 64),
        selected_tables=("public.customer",),
        selected_columns=(),
        relevant_relationships=(),
        unmatched_terms=(),
        ambiguous_matches=(),
    )
    return QuestionUnderstandingResult(
        understanding=understanding,
        selection=selection,
        inventory=_ready_inventory() if include_inventory else None,
    )


def _result_clarification(*, clarification_question="Which customer column do you mean?"):
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "clarification_required",
            "intent": "list",
            "ambiguities": [
                {
                    "kind": "ambiguous_column",
                    "question": "Which customer column do you mean?",
                    "blocking": True,
                }
            ],
        }
    )
    selection = SchemaSelectionResult(
        inventory_fingerprint=("f" * 64),
        selected_tables=(),
        selected_columns=(),
        relevant_relationships=(),
        unmatched_terms=(),
        ambiguous_matches=(),
    )
    return QuestionUnderstandingResult(
        understanding=understanding,
        selection=selection,
        clarification_question=clarification_question,
    )


def _result_unsupported(*, explanation=None):
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "unsupported",
            "intent": "unknown",
        }
    )
    selection = SchemaSelectionResult(
        inventory_fingerprint=("f" * 64),
        selected_tables=(),
        selected_columns=(),
        relevant_relationships=(),
        unmatched_terms=(),
        ambiguous_matches=(),
    )
    return QuestionUnderstandingResult(
        understanding=understanding,
        selection=selection,
        explanation=explanation,
    )


def _create_conversation(client, signup_and_login):
    signup_and_login(client)
    company = client.post(COMPANIES, json={"name": "Acme Traders"})
    assert company.status_code == 201, company.text
    company_id = company.json()["id"]

    conversation = client.post(
        f"{COMPANIES}{company_id}/conversations",
        json={"title": "NL to SQL"},
    )
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["id"]
    attach_verified_schema(conversation_id)
    return company_id, conversation_id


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


def test_validated_sql_candidate_is_not_executed(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )

    candidate = GeneratedSql(
        sql=(
            "SELECT public.customer.name FROM public.customer "
            "LIMIT %s"
        ),
        params=[10],
    )
    generated_result = SqlGenerationResult(candidate=candidate)
    validated_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(status="validated"),
    )
    calls = {"generate": 0, "validate": 0}

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_ready(),
    )
    monkeypatch.setattr(
        "app.services.schema_selector_service.load_schema_inventory",
        lambda *args, **kwargs: pytest.fail(
            "schema snapshot must not be reloaded"
        ),
    )
    monkeypatch.setattr(
        conversations_api,
        "load_config",
        lambda: LocalLLMConfig(model_path=Path("dummy.gguf")),
    )

    def fake_generate_sql(*args, **kwargs):
        calls["generate"] += 1
        return generated_result

    def fake_validate_generation_result(*args, **kwargs):
        calls["validate"] += 1
        return validated_result

    def forbidden_execute(*args, **kwargs):
        raise AssertionError("execute_read_only must not be called")

    def forbidden_connection(*args, **kwargs):
        raise AssertionError(
            "get_authorized_database_connection must not be called"
        )

    monkeypatch.setattr(
        conversations_api, "generate_sql", fake_generate_sql
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        fake_validate_generation_result,
    )
    monkeypatch.setattr(
        conversations_api, "execute_read_only", forbidden_execute
    )
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden_connection,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert calls == {"generate": 1, "validate": 1}
    assert body["understanding_status"] == "ready"
    assert body["validation_status"] == "validated"
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    assert body["assistant_message"]["metadata_json"] is not None
    assert (
        body["assistant_message"]["metadata_json"]["validation_status"]
        == "validated"
    )
    expected_ready_text = (
        "Understood - I have mapped your question to the selected "
        "database schema and it is ready for analysis."
    )
    assert body["generation_status"] == "completed"
    assert body["generation_error"] is None
    assert body["clarification_question"] is None
    assert body["explanation"] is None
    assert body["assistant_message"]["content"] == expected_ready_text
    messages = _get_messages(client, company_id, conversation_id)
    assert len(messages) == 2
    assert [message["role"] for message in messages] == [
        "user",
        "assistant",
    ]
    persisted_assistant = messages[1]
    assert persisted_assistant["content"] == expected_ready_text
    assert (
        persisted_assistant["metadata_json"]
        == body["assistant_message"]["metadata_json"]
    )
    assert "validated_sql" not in str(messages)
    assert "validated_params" not in str(messages)


def test_rejected_sql_candidate_returns_structured_validation_issues(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )

    candidate = GeneratedSql(
        sql="SELECT * FROM public.customer LIMIT %s",
        params=[10],
    )
    generated_result = SqlGenerationResult(candidate=candidate)
    rejected_issue = SqlValidationDetail(
        code="select_star",
        message=(
            "SELECT * is not allowed; name the required columns explicitly."
        ),
    )
    rejected_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(
            status="rejected", issues=[rejected_issue]
        ),
    )
    calls = {"generate": 0, "validate": 0}

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_ready(),
    )
    monkeypatch.setattr(
        "app.services.schema_selector_service.load_schema_inventory",
        lambda *args, **kwargs: pytest.fail(
            "schema snapshot must not be reloaded"
        ),
    )
    monkeypatch.setattr(
        conversations_api,
        "load_config",
        lambda: LocalLLMConfig(model_path=Path("dummy.gguf")),
    )

    def fake_generate_sql(*args, **kwargs):
        calls["generate"] += 1
        return generated_result

    def fake_validate_generation_result(*args, **kwargs):
        calls["validate"] += 1
        return rejected_result

    def forbidden_execute(*args, **kwargs):
        raise AssertionError("execute_read_only must not be called")

    def forbidden_connection(*args, **kwargs):
        raise AssertionError(
            "get_authorized_database_connection must not be called"
        )

    monkeypatch.setattr(
        conversations_api, "generate_sql", fake_generate_sql
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        fake_validate_generation_result,
    )
    monkeypatch.setattr(
        conversations_api, "execute_read_only", forbidden_execute
    )
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden_connection,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert calls == {"generate": 1, "validate": 1}
    assert body["validation_status"] == "rejected"
    assert body["validation_issues"] == [
        {"code": "select_star", "message": rejected_issue.message}
    ]
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    assert (
        body["assistant_message"]["metadata_json"]["validation_status"]
        == "rejected"
    )
    assert (
        body["assistant_message"]["metadata_json"]["validation_issues"]
        == [{"code": "select_star", "message": rejected_issue.message}]
    )
    content = body["assistant_message"]["content"]
    assert "validation rejected" in content.lower()
    assert rejected_issue.message in content
    assert "ready for analysis" not in content.lower()


def test_parser_validation_exception_is_reported_as_rejected_not_pending(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )

    candidate = GeneratedSql(
        sql="SELECT * FROM public.customer LIMIT %s",
        params=[10],
    )
    generated_result = SqlGenerationResult(candidate=candidate)

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_ready(),
    )
    monkeypatch.setattr(
        "app.services.schema_selector_service.load_schema_inventory",
        lambda *args, **kwargs: pytest.fail(
            "schema snapshot must not be reloaded"
        ),
    )
    monkeypatch.setattr(
        conversations_api,
        "load_config",
        lambda: LocalLLMConfig(model_path=Path("dummy.gguf")),
    )
    monkeypatch.setattr(
        conversations_api, "generate_sql", lambda *args, **kwargs: generated_result
    )

    def failing_validate_generation_result(*args, **kwargs):
        raise RuntimeError(
            "secret parser detail SELECT * FROM public.customer"
        )

    def forbidden_execute(*args, **kwargs):
        raise AssertionError("execute_read_only must not be called")

    def forbidden_connection(*args, **kwargs):
        raise AssertionError(
            "get_authorized_database_connection must not be called"
        )

    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        failing_validate_generation_result,
    )
    monkeypatch.setattr(
        conversations_api, "execute_read_only", forbidden_execute
    )
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden_connection,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["validation_status"] == "rejected"
    assert body["validation_issues"] == [
        {
            "code": "parse_error",
            "message": "The generated SQL could not be parsed.",
        }
    ]
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    assert "secret parser detail" not in response.text
    assert "SELECT * FROM public.customer" not in response.text
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    assert (
        body["assistant_message"]["metadata_json"]["validation_status"]
        == "rejected"
    )
    content = body["assistant_message"]["content"]
    assert "validation rejected" in content.lower()
    assert "could not be parsed" in content.lower()
    assert "ready for analysis" not in content.lower()


def test_clarification_required_does_not_generate_or_execute_sql(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_clarification(),
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("SQL generation/validation/execution is forbidden")

    monkeypatch.setattr(conversations_api, "generate_sql", forbidden)
    monkeypatch.setattr(
        conversations_api, "validate_generation_result", forbidden
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show customer details"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["understanding_status"] == "clarification_required"
    assert body["clarification_question"] == (
        "Which customer column do you mean?"
    )
    assert body["validation_status"] is None
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    expected_question = "Which customer column do you mean?"
    assert body["assistant_message"]["content"] == expected_question
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["clarification_question"] == expected_question
    messages = _get_messages(client, company_id, conversation_id)
    assert len(messages) == 2
    assert messages[1]["content"] == expected_question
    assert (
        messages[1]["metadata_json"]["clarification_question"]
        == expected_question
    )


# ---------------------------------------------------------------------------
# C2.4 B9: distinct generation, validation, pending and clarification states
# ---------------------------------------------------------------------------


def _patch_understanding_and_generation_env(monkeypatch):
    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_ready(),
    )
    monkeypatch.setattr(
        "app.services.schema_selector_service.load_schema_inventory",
        lambda *args, **kwargs: pytest.fail(
            "schema snapshot must not be reloaded"
        ),
    )
    monkeypatch.setattr(
        conversations_api,
        "load_config",
        lambda: LocalLLMConfig(model_path=Path("dummy.gguf")),
    )


def test_generation_without_candidate_is_distinct_failed_state(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    calls = {"validate": 0}
    _patch_understanding_and_generation_env(monkeypatch)

    monkeypatch.setattr(
        conversations_api,
        "generate_sql",
        lambda *args, **kwargs: SqlGenerationResult(
            candidate=None,
            error_message="The local model is unavailable.",
        ),
    )

    def fake_validate(*args, **kwargs):
        calls["validate"] += 1
        return SqlGenerationResult(candidate=None)

    def forbidden(*args, **kwargs):
        raise AssertionError("execution must remain disabled")

    monkeypatch.setattr(
        conversations_api, "validate_generation_result", fake_validate
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert calls["validate"] == 0
    assert body["generation_status"] == "failed"
    assert body["generation_error"] == "The local model is unavailable."
    assert body["validation_status"] is None
    assert body["validation_issues"] is None
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["generation_status"] == "failed"
    assert metadata["generation_error"] == "The local model is unavailable."
    assert "validation_status" not in metadata
    assert "validated_sql" not in metadata
    assert "validated_params" not in metadata
    content = body["assistant_message"]["content"]
    assert "generation failed" in content.lower()
    assert "The local model is unavailable." in content
    assert "ready for analysis" not in content.lower()
    assert conversations_api._SQL_EXECUTION_ENABLED is False


def test_generation_controlled_exception_is_safe_failed_state(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    calls = {"validate": 0}
    _patch_understanding_and_generation_env(monkeypatch)

    def failing_generate(*args, **kwargs):
        raise SqlGenerationError("The local model is unavailable.")

    def fake_validate(*args, **kwargs):
        calls["validate"] += 1
        return SqlGenerationResult(candidate=None)

    def forbidden(*args, **kwargs):
        raise AssertionError("execution must remain disabled")

    monkeypatch.setattr(
        conversations_api, "generate_sql", failing_generate
    )
    monkeypatch.setattr(
        conversations_api, "validate_generation_result", fake_validate
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert calls["validate"] == 0
    assert body["generation_status"] == "failed"
    assert body["generation_error"] == "The local model is unavailable."
    assert body["validation_status"] is None
    assert body["execution_status"] == "not_executed"
    assert body["query_result"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["generation_status"] == "failed"
    assert metadata["generation_error"] == "The local model is unavailable."
    assert "validation_status" not in metadata
    content = body["assistant_message"]["content"]
    assert "generation failed" in content.lower()
    assert "The local model is unavailable." in content
    assert "ready for analysis" not in content.lower()
    assert conversations_api._SQL_EXECUTION_ENABLED is False


def test_validation_generic_unexpected_exception_is_sanitized(
    client, signup_and_login, monkeypatch, caplog
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT %s",
        params=[10],
    )
    _patch_understanding_and_generation_env(monkeypatch)
    monkeypatch.setattr(
        conversations_api,
        "generate_sql",
        lambda *args, **kwargs: SqlGenerationResult(candidate=candidate),
    )

    def failing_validate(*args, **kwargs):
        raise KeyError("internal-secret-key")

    def forbidden(*args, **kwargs):
        raise AssertionError("execution must remain disabled")

    monkeypatch.setattr(
        conversations_api, "validate_generation_result", failing_validate
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    with caplog.at_level("INFO", logger="queryagent.conversations"):
        response = _post_message(
            client, company_id, conversation_id, "Show all customers"
        )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["generation_status"] == "completed"
    assert body["generation_error"] is None
    assert body["validation_status"] == "rejected"
    assert body["validation_issues"] == [
        {
            "code": "parse_error",
            "message": "The generated SQL could not be parsed.",
        }
    ]
    assert body["execution_status"] == "not_executed"
    assert body["query_result"] is None
    assert "internal-secret-key" not in response.text
    assert "internal-secret-key" not in caplog.text
    assert "KeyError" in caplog.text
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["generation_status"] == "completed"
    assert metadata["validation_status"] == "rejected"
    assert "validated_sql" not in metadata
    assert "validated_params" not in metadata
    content = body["assistant_message"]["content"]
    assert "validation rejected" in content.lower()
    assert "could not be parsed" in content.lower()
    assert "ready for analysis" not in content.lower()
    assert conversations_api._SQL_EXECUTION_ENABLED is False


def test_validation_pending_state_is_preserved_without_execution(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT %s",
        params=[10],
    )
    pending_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(status="pending"),
    )
    _patch_understanding_and_generation_env(monkeypatch)
    monkeypatch.setattr(
        conversations_api,
        "generate_sql",
        lambda *args, **kwargs: SqlGenerationResult(candidate=candidate),
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        lambda *args, **kwargs: pending_result,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("execution must remain disabled")

    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["generation_status"] == "completed"
    assert body["validation_status"] == "pending"
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["validation_status"] == "pending"
    assert "validated_sql" not in metadata
    assert "validated_params" not in metadata
    content = body["assistant_message"]["content"]
    assert "validation is pending" in content.lower()
    assert "ready for analysis" not in content.lower()
    assert conversations_api._SQL_EXECUTION_ENABLED is False


def test_endpoint_forwards_exact_understanding_to_validation(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    ready_result = _result_ready()
    expected_understanding = ready_result.understanding
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT %s",
        params=[10],
    )
    captured = {}
    calls = {"validate": 0}

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: ready_result,
    )
    monkeypatch.setattr(
        "app.services.schema_selector_service.load_schema_inventory",
        lambda *args, **kwargs: pytest.fail(
            "schema snapshot must not be reloaded"
        ),
    )
    monkeypatch.setattr(
        conversations_api,
        "load_config",
        lambda: LocalLLMConfig(model_path=Path("dummy.gguf")),
    )
    monkeypatch.setattr(
        conversations_api,
        "generate_sql",
        lambda *args, **kwargs: SqlGenerationResult(candidate=candidate),
    )

    def fake_validate(
        generated_result, inventory, selection, *, understanding
    ):
        calls["validate"] += 1
        captured["understanding"] = understanding
        captured["inventory"] = inventory
        captured["selection"] = selection
        return SqlGenerationResult(
            candidate=generated_result.candidate,
            validation=SqlValidationResult(status="validated"),
        )

    def forbidden(*args, **kwargs):
        raise AssertionError("execution must remain disabled")

    monkeypatch.setattr(
        conversations_api, "validate_generation_result", fake_validate
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    assert calls["validate"] == 1
    assert captured["understanding"] is expected_understanding
    assert (
        captured["understanding"].model_dump()
        == expected_understanding.model_dump()
    )
    assert captured["inventory"] is ready_result.inventory
    assert captured["selection"] is ready_result.selection
    assert response.json()["execution_status"] == "not_executed"


def test_structural_only_result_cannot_become_validated_at_endpoint(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT %s",
        params=[10],
    )
    structural_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(
            status="validated", validation_mode="structural_only"
        ),
    )
    _patch_understanding_and_generation_env(monkeypatch)
    monkeypatch.setattr(
        conversations_api,
        "generate_sql",
        lambda *args, **kwargs: SqlGenerationResult(candidate=candidate),
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        lambda *args, **kwargs: structural_result,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("execution must remain disabled")

    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["validation_status"] == "rejected"
    assert body["execution_status"] == "not_executed"
    assert body["query_result"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["validation_status"] == "rejected"
    assert "validated_sql" not in metadata
    assert "validated_params" not in metadata
    content = body["assistant_message"]["content"]
    assert "validation rejected" in content.lower()
    assert "ready for analysis" not in content.lower()
    assert conversations_api._SQL_EXECUTION_ENABLED is False


def test_prompt_budget_failure_returns_201_and_persists_safe_failure(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    _patch_understanding_and_generation_env(monkeypatch)
    budget_message = (
        "The SQL generation prompt exceeds the configured local model "
        "context window."
    )
    calls = {"generate": 0, "validate": 0}

    def failing_generate(*args, **kwargs):
        calls["generate"] += 1
        raise SqlGenerationPromptBudgetError(budget_message)

    def tracking_validate(*args, **kwargs):
        calls["validate"] += 1
        return SqlGenerationResult(candidate=None)

    def forbidden(*args, **kwargs):
        raise AssertionError("execution path must remain disabled")

    monkeypatch.setattr(
        conversations_api, "generate_sql", failing_generate
    )
    monkeypatch.setattr(
        conversations_api, "validate_generation_result", tracking_validate
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert calls == {"generate": 1, "validate": 0}
    assert body["generation_status"] == "failed"
    assert body["generation_error"] == budget_message
    assert body["validation_status"] is None
    assert body["validation_issues"] is None
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    assert body["clarification_question"] is None
    assert body["explanation"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    assert "generated_sql" not in response.text
    assert "SELECT " not in response.text
    assert "_clarification_state" not in response.text

    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["generation_status"] == "failed"
    assert metadata["generation_error"] == budget_message
    assert "validation_status" not in metadata
    assert "validation_issues" not in metadata
    assert "validated_sql" not in metadata
    assert "validated_params" not in metadata
    assert "generated_sql" not in metadata
    assert "_clarification_state" not in metadata

    content = body["assistant_message"]["content"]
    assert "generation failed" in content.lower()
    assert budget_message in content
    assert "ready for analysis" not in content.lower()

    messages = _get_messages(client, company_id, conversation_id)
    assert len(messages) == 2
    assert [message["role"] for message in messages] == [
        "user",
        "assistant",
    ]
    assert messages[0]["id"] == body["id"]
    persisted_assistant = messages[1]
    assert persisted_assistant["id"] == body["assistant_message"]["id"]
    assert persisted_assistant["content"] == content
    assert persisted_assistant["metadata_json"] == metadata
    assert "ready for analysis" not in persisted_assistant["content"].lower()
    assert "validated_sql" not in str(messages)
    assert "validated_params" not in str(messages)
    assert "SELECT " not in str(messages)
    assert "_clarification_state" not in str(messages)
    assert conversations_api._SQL_EXECUTION_ENABLED is False


def test_missing_shared_inventory_fails_closed_without_reload_or_generation(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    calls = {"load": 0, "generate": 0, "validate": 0}

    def forbidden_load(*args, **kwargs):
        calls["load"] += 1
        pytest.fail("load_schema_inventory must not be called")

    def forbidden_generate(*args, **kwargs):
        calls["generate"] += 1
        pytest.fail("generate_sql must not be called")

    def forbidden_validate(*args, **kwargs):
        calls["validate"] += 1
        pytest.fail("validation must not be called")

    def forbidden(*args, **kwargs):
        raise AssertionError("execution path must remain disabled")

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_ready(include_inventory=False),
    )
    monkeypatch.setattr(
        "app.services.schema_selector_service.load_schema_inventory",
        forbidden_load,
    )
    monkeypatch.setattr(
        conversations_api, "load_config", forbidden_generate
    )
    monkeypatch.setattr(
        conversations_api, "generate_sql", forbidden_generate
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        forbidden_validate,
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    assert calls == {"load": 0, "generate": 0, "validate": 0}
    body = response.json()
    assert body["understanding_status"] == "ready"
    assert body["generation_status"] == "failed"
    assert body["generation_error"] == (
        "The schema context is unavailable. Please try again."
    )
    assert body["validation_status"] is None
    assert body["validation_issues"] is None
    assert body["execution_status"] == "not_executed"
    assert body["execution_error"] is None
    assert body["query_result"] is None
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    assert "SELECT " not in response.text

    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["generation_status"] == "failed"
    assert metadata["generation_error"] == (
        "The schema context is unavailable. Please try again."
    )
    assert "validation_status" not in metadata
    assert "validation_issues" not in metadata
    assert "validated_sql" not in metadata
    assert "validated_params" not in metadata
    content = body["assistant_message"]["content"]
    assert "generation failed" in content.lower()
    assert "ready for analysis" not in content.lower()

    messages = _get_messages(client, company_id, conversation_id)
    assert len(messages) == 2
    assert [message["role"] for message in messages] == [
        "user",
        "assistant",
    ]
    assert messages[1]["content"] == content
    assert messages[1]["metadata_json"] == metadata
    assert conversations_api._SQL_EXECUTION_ENABLED is False


@pytest.mark.parametrize(
    "provided_explanation, expected_explanation",
    [
        (
            "I cannot answer questions about payroll from this schema.",
            "I cannot answer questions about payroll from this schema.",
        ),
        (
            None,
            "I can't answer that question using the tables available "
            "in the selected database.",
        ),
    ],
)
def test_unsupported_explanation_is_effective_and_consistent(
    client,
    signup_and_login,
    monkeypatch,
    provided_explanation,
    expected_explanation,
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("SQL path must not be reached for unsupported")

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_unsupported(
            explanation=provided_explanation
        ),
    )
    monkeypatch.setattr(
        "app.services.schema_selector_service.load_schema_inventory",
        forbidden,
    )
    monkeypatch.setattr(conversations_api, "load_config", forbidden)
    monkeypatch.setattr(conversations_api, "generate_sql", forbidden)
    monkeypatch.setattr(
        conversations_api, "validate_generation_result", forbidden
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Predict tomorrow's weather"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["understanding_status"] == "unsupported"
    assert body["clarification_question"] is None
    assert body["explanation"] == expected_explanation
    assert body["generation_status"] is None
    assert body["validation_status"] is None
    assert body["execution_status"] == "not_executed"
    assert body["assistant_message"]["content"] == expected_explanation
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["explanation"] == expected_explanation
    assert "clarification_question" not in metadata
    assert "generation_status" not in metadata
    assert "validation_status" not in metadata

    messages = _get_messages(client, company_id, conversation_id)
    assert len(messages) == 2
    persisted_assistant = messages[1]
    assert persisted_assistant["content"] == expected_explanation
    assert (
        persisted_assistant["metadata_json"]["explanation"]
        == expected_explanation
    )
    assert "clarification_question" not in persisted_assistant["metadata_json"]
    assert "validated_sql" not in str(messages)
    assert "validated_params" not in str(messages)


def test_clarification_fallback_question_is_used_and_persisted(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("SQL path must not be reached for clarification")

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_clarification(
            clarification_question=None
        ),
    )
    monkeypatch.setattr(conversations_api, "generate_sql", forbidden)
    monkeypatch.setattr(
        conversations_api, "validate_generation_result", forbidden
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show customer details"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    expected_question = "Which customer column do you mean?"
    assert body["understanding_status"] == "clarification_required"
    assert body["clarification_question"] == expected_question
    assert body["explanation"] is None
    assert body["assistant_message"]["content"] == expected_question
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["clarification_question"] == expected_question
    assert "explanation" not in metadata

    messages = _get_messages(client, company_id, conversation_id)
    assert len(messages) == 2
    assert messages[1]["content"] == expected_question
    assert (
        messages[1]["metadata_json"]["clarification_question"]
        == expected_question
    )


def test_long_validation_issues_are_preserved_with_bounded_content(
    client, signup_and_login, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT %s",
        params=[10],
    )
    issues = [
        SqlValidationDetail(
            code="constraint_violation",
            message=f"Constraint issue {index}: " + ("x" * 400),
        )
        for index in range(50)
    ]
    rejected_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(status="rejected", issues=issues),
    )
    expected_issues = [
        {"code": issue.code, "message": issue.message} for issue in issues
    ]
    _patch_understanding_and_generation_env(monkeypatch)
    monkeypatch.setattr(
        conversations_api,
        "generate_sql",
        lambda *args, **kwargs: SqlGenerationResult(candidate=candidate),
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        lambda *args, **kwargs: rejected_result,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("execution path must remain disabled")

    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["validation_status"] == "rejected"
    assert body["validation_issues"] == expected_issues
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata["validation_status"] == "rejected"
    assert metadata["validation_issues"] == expected_issues
    content = body["assistant_message"]["content"]
    assert len(content) <= MESSAGE_CONTENT_MAX_LENGTH
    assert "validation rejected" in content.lower()
    assert issues[0].message in content
    assert "ready for analysis" not in content.lower()
    assert "validated_sql" not in metadata
    assert "validated_params" not in metadata

    messages = _get_messages(client, company_id, conversation_id)
    assert len(messages) == 2
    persisted_assistant = messages[1]
    assert persisted_assistant["content"] == content
    assert persisted_assistant["metadata_json"] == metadata
    assert persisted_assistant["metadata_json"]["validation_issues"] == (
        expected_issues
    )
    assert "validated_sql" not in str(messages)
    assert "validated_params" not in str(messages)
    assert conversations_api._SQL_EXECUTION_ENABLED is False
