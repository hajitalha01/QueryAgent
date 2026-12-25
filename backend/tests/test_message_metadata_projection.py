"""
SEC-04 tests: strict public message metadata projection and SQL/parameter
non-persistence. All model/SQL calls are deterministic fakes; no customer
database is connected to and no SQL is executed.
"""

from copy import deepcopy
from pathlib import Path
import json
import uuid

import pytest
from sqlalchemy import select

from app.api.v1 import conversations as conversations_api
from app.model.config import LocalLLMConfig
from app.models.conversation import Conversation as ConversationModel
from app.models.message import Message as MessageModel
from app.schemas.question_understanding import QuestionUnderstanding
from app.schemas.sql_generation import (
    GeneratedSql,
    SqlGenerationResult,
    SqlValidationDetail,
    SqlValidationResult,
)
from app.services import conversation_service
from app.services.conversation_service import (
    CLARIFICATION_STATE_METADATA_KEY,
)
from app.services.question_understanding_service import (
    QuestionUnderstandingResult,
)
from app.services.schema_selector_service import SchemaSelectionResult

from schema_fixtures import attach_verified_schema

API = "/api/v1"
COMPANIES = f"{API}/companies/"


def _ready_understanding_payload():
    return {
        "status": "ready",
        "intent": "list",
        "metrics": [
            {
                "name": "total spend",
                "aggregation": "sum",
                "field": {
                    "schema_name": "public",
                    "table": "orders",
                    "column": "amount",
                },
                "alias": "total_spend",
            }
        ],
        "filters": [
            {
                "field": {
                    "schema_name": "public",
                    "table": "customer",
                    "column": "name",
                },
                "operator": "eq",
                "value": "Ali",
                "raw_text": "customer Ali",
            }
        ],
        "ambiguities": [
            {
                "kind": "other",
                "question": "Any region?",
                "blocking": False,
                "options": [
                    {
                        "label": "All regions",
                        "value": None,
                    }
                ],
            }
        ],
        "referenced_tables": ["public.customer"],
        "assumptions": ["Assumed all orders."],
        "select_all_columns": ["public.customer"],
    }


def _result_ready():
    understanding = QuestionUnderstanding.model_validate(
        _ready_understanding_payload()
    )
    selection = SchemaSelectionResult(
        inventory_fingerprint=("e" * 64),
        selected_tables=("public.customer",),
        selected_columns=(),
        relevant_relationships=(),
        unmatched_terms=(),
        ambiguous_matches=(),
    )
    return QuestionUnderstandingResult(
        understanding=understanding,
        selection=selection,
        inventory=object(),
    )


def _result_unsupported(explanation="Unsupported test explanation."):
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "unsupported",
            "intent": "unknown",
        }
    )
    selection = SchemaSelectionResult(
        inventory_fingerprint=("e" * 64),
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


def _result_clarification(question, state):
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
        inventory_fingerprint=("e" * 64),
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


def _create_conversation(client, signup_and_login):
    signup_and_login(client)
    company = client.post(COMPANIES, json={"name": "Acme Traders"})
    assert company.status_code == 201, company.text
    company_id = company.json()["id"]

    conversation = client.post(
        f"{COMPANIES}{company_id}/conversations",
        json={"title": "SEC-04 metadata"},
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


def _seed_assistant_message(
    db_session, conversation_id, content, metadata_json
):
    conversation = db_session.get(
        ConversationModel, uuid.UUID(conversation_id)
    )
    assert conversation is not None
    row = conversation_service.append_assistant_message(
        db_session,
        conversation,
        content,
        metadata_json=metadata_json,
    )
    return row.id


def _raw_metadata(db_session, message_id):
    db_session.expire_all()
    row = db_session.scalar(
        select(MessageModel).where(
            MessageModel.id == uuid.UUID(str(message_id))
        )
    )
    assert row is not None
    return row.metadata_json


def _forbid_execution(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("SQL execution path must not be reached")

    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api,
        "get_authorized_database_connection",
        forbidden,
    )


def test_validated_message_does_not_persist_sql_or_params(
    client, signup_and_login, db_session, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    assert conversations_api._SQL_EXECUTION_ENABLED is False

    secret_sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name = %s LIMIT %s"
    )
    secret_params = ["SECRET_PARAM_7f3a", 42]
    candidate = GeneratedSql(sql=secret_sql, params=secret_params)
    generated_result = SqlGenerationResult(candidate=candidate)
    validated_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(status="validated"),
    )

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_ready(),
    )
    monkeypatch.setattr(
        conversations_api,
        "load_config",
        lambda: LocalLLMConfig(model_path=Path("dummy.gguf")),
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
    _forbid_execution(monkeypatch)

    response = _post_message(
        client, company_id, conversation_id, "Show customer names"
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["validation_status"] == "validated"
    assert body["execution_status"] == "not_executed"
    assert body["query_result"] is None
    assert "SQL_EXECUTION" not in response.text

    metadata = body["assistant_message"]["metadata_json"]
    assert metadata is not None
    assert "validated_sql" not in metadata
    assert "validated_params" not in metadata
    assert "generated_sql" not in metadata
    assert "validated_sql" not in response.text
    assert "validated_params" not in response.text
    assert secret_sql not in response.text
    assert "SECRET_PARAM_7f3a" not in response.text

    raw_metadata = _raw_metadata(
        db_session, body["assistant_message"]["id"]
    )
    assert isinstance(raw_metadata, dict)
    assert raw_metadata["validation_status"] == "validated"
    assert "validated_sql" not in raw_metadata
    assert "validated_params" not in raw_metadata
    assert "generated_sql" not in raw_metadata
    raw_text = json.dumps(raw_metadata)
    assert secret_sql not in raw_text
    assert "SECRET_PARAM_7f3a" not in raw_text
    assert "validated_sql" not in raw_text
    assert "validated_params" not in raw_text

    messages = _get_messages(client, company_id, conversation_id)
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["metadata_json"] == metadata
    assert conversations_api._SQL_EXECUTION_ENABLED is False


def test_post_projects_unknown_fields_and_derives_flat_outcomes(
    client, signup_and_login, db_session, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    candidate = GeneratedSql(
        sql="SELECT * FROM public.customer LIMIT %s", params=[5]
    )
    generated_result = SqlGenerationResult(candidate=candidate)
    rejected_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(
            status="rejected",
            issues=[
                SqlValidationDetail(
                    code="select_star",
                    message="SELECT * is not allowed.",
                )
            ],
        ),
    )

    original_append = conversation_service.append_assistant_message
    captured = {}

    def injecting_append(
        db,
        conversation,
        content,
        *,
        token_count=None,
        metadata_json=None,
    ):
        patched = deepcopy(metadata_json) if metadata_json is not None else {}
        patched["unknown_top_level"] = "TOP_LEVEL_SECRET"
        patched["validated_sql"] = "SELECT SQL_SECRET"
        patched["validated_params"] = ["PARAM_SECRET"]
        patched[CLARIFICATION_STATE_METADATA_KEY] = {
            "chain_id": "LEAKED_CHAIN"
        }
        if "validation_issues" in patched:
            patched["validation_issues"][0]["extra_issue_key"] = (
                "ISSUE_SECRET"
            )
            patched["validation_issues"].append(
                {"code": "second_valid", "message": "Second valid issue."}
            )
            patched["validation_issues"].append(
                {"code": "bad code", "message": "Invalid code."}
            )
        captured["raw_before"] = deepcopy(patched)
        return original_append(
            db,
            conversation,
            content,
            token_count=token_count,
            metadata_json=patched,
        )

    monkeypatch.setattr(
        conversation_service, "append_assistant_message", injecting_append
    )
    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: _result_ready(),
    )
    monkeypatch.setattr(
        conversations_api,
        "load_config",
        lambda: LocalLLMConfig(model_path=Path("dummy.gguf")),
    )
    monkeypatch.setattr(
        conversations_api,
        "generate_sql",
        lambda *args, **kwargs: generated_result,
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_generation_result",
        lambda *args, **kwargs: rejected_result,
    )
    _forbid_execution(monkeypatch)

    response = _post_message(
        client, company_id, conversation_id, "Show all customers"
    )
    assert response.status_code == 201, response.text
    body = response.json()
    expected_issues = [
        {"code": "select_star", "message": "SELECT * is not allowed."},
        {"code": "second_valid", "message": "Second valid issue."},
    ]
    assert body["validation_status"] == "rejected"
    assert body["validation_issues"] == expected_issues

    metadata = body["assistant_message"]["metadata_json"]
    assert metadata is not None
    assert metadata["validation_status"] == "rejected"
    assert metadata["validation_issues"] == expected_issues
    for forbidden_key in (
        "unknown_top_level",
        "validated_sql",
        "validated_params",
        CLARIFICATION_STATE_METADATA_KEY,
        "generated_sql",
    ):
        assert forbidden_key not in metadata
    for marker in (
        "TOP_LEVEL_SECRET",
        "SQL_SECRET",
        "PARAM_SECRET",
        "LEAKED_CHAIN",
        "ISSUE_SECRET",
    ):
        assert marker not in response.text

    raw_metadata = _raw_metadata(
        db_session, body["assistant_message"]["id"]
    )
    assert raw_metadata["unknown_top_level"] == "TOP_LEVEL_SECRET"
    assert raw_metadata["validated_sql"] == "SELECT SQL_SECRET"
    assert raw_metadata == captured["raw_before"]

    messages = _get_messages(client, company_id, conversation_id)
    assistant = next(m for m in messages if m["role"] == "assistant")
    assert assistant["metadata_json"] == metadata
    assert _raw_metadata(
        db_session, body["assistant_message"]["id"]
    ) == captured["raw_before"]


def test_direct_projection_strips_unknown_and_nested_fields():
    raw = {
        "question_understanding": _ready_understanding_payload(),
        "clarification_question": "Which column?",
        "explanation": "Unsupported explanation.",
        "generation_status": "failed",
        "generation_error": "Safe error.",
        "validation_status": "rejected",
        "validation_issues": [
            {
                "code": "select_star",
                "message": "No star.",
                "extra": "ISSUE_SECRET",
                "nested": {"secret": "NESTED_ISSUE_SECRET"},
            },
            "not-a-dict",
            {"code": "Bad Code", "message": "Invalid code."},
            {"code": "ok_code", "message": " "},
        ],
        "generated_sql": "SELECT GENERATED_SECRET",
        "validated_sql": "SELECT VALIDATED_SECRET",
        "validated_params": ["PARAM_SECRET"],
        CLARIFICATION_STATE_METADATA_KEY: {
            "chain_id": "STATE_SECRET"
        },
        "unknown_top_level": {"secret": "TOP_SECRET"},
    }
    raw["question_understanding"]["extra_top"] = "UNDERSTANDING_SECRET"
    raw["question_understanding"][
        CLARIFICATION_STATE_METADATA_KEY
    ] = {"chain_id": "NESTED_STATE_SECRET"}
    raw["question_understanding"]["metrics"][0]["extra_metric"] = (
        "METRIC_SECRET"
    )
    raw["question_understanding"]["metrics"][0]["field"][
        "extra_field"
    ] = "FIELD_SECRET"
    raw["question_understanding"]["filters"][0][
        "nested_filter"
    ] = {"secret": "FILTER_SECRET"}
    raw["question_understanding"]["ambiguities"][0]["options"][0][
        "extra_option"
    ] = "OPTION_SECRET"

    projected = conversations_api.filter_sensitive_metadata(raw)

    assert projected is not None
    assert set(projected) == {
        "question_understanding",
        "clarification_question",
        "explanation",
        "generation_status",
        "generation_error",
        "validation_status",
        "validation_issues",
    }
    assert projected["question_understanding"]["status"] == "ready"
    assert "extra_top" not in projected["question_understanding"]
    assert CLARIFICATION_STATE_METADATA_KEY not in (
        projected["question_understanding"]
    )
    assert "extra_metric" not in (
        projected["question_understanding"]["metrics"][0]
    )
    assert "extra_field" not in (
        projected["question_understanding"]["metrics"][0]["field"]
    )
    assert "nested_filter" not in (
        projected["question_understanding"]["filters"][0]
    )
    assert "extra_option" not in (
        projected["question_understanding"]["ambiguities"][0]["options"][0]
    )
    assert projected["validation_issues"] == [
        {"code": "select_star", "message": "No star."}
    ]
    assert projected["clarification_question"] == "Which column?"
    assert projected["explanation"] == "Unsupported explanation."
    assert projected["generation_status"] == "failed"
    assert projected["generation_error"] == "Safe error."
    assert projected["validation_status"] == "rejected"

    serialized = json.dumps(projected)
    for marker in (
        "GENERATED_SECRET",
        "VALIDATED_SECRET",
        "PARAM_SECRET",
        "STATE_SECRET",
        "TOP_SECRET",
        "UNDERSTANDING_SECRET",
        "NESTED_STATE_SECRET",
        "METRIC_SECRET",
        "FIELD_SECRET",
        "FILTER_SECRET",
        "OPTION_SECRET",
        "ISSUE_SECRET",
        "NESTED_ISSUE_SECRET",
    ):
        assert marker not in serialized


def test_projection_caps_validation_issues_and_keeps_only_code_message():
    raw_issues = [
        {
            "code": f"issue_{index}",
            "message": f"Issue message {index}",
            "extra": "SECRET",
            "nested": {"secret": "SECRET"},
        }
        for index in range(60)
    ]
    projected = conversations_api.filter_sensitive_metadata(
        {"validation_issues": raw_issues}
    )
    assert projected is not None
    assert len(projected["validation_issues"]) == 50
    assert projected["validation_issues"] == [
        {
            "code": f"issue_{index}",
            "message": f"Issue message {index}",
        }
        for index in range(50)
    ]
    for item in projected["validation_issues"]:
        assert set(item) == {"code", "message"}


@pytest.mark.parametrize(
    "raw",
    [
        None,
        {},
        [],
        ["not", "a", "dict"],
        "metadata string",
        123,
        True,
        {"unknown_only": "SECRET"},
        {"generated_sql": "SELECT SECRET"},
        {"validated_sql": "SELECT SECRET", "validated_params": ["SECRET"]},
        {CLARIFICATION_STATE_METADATA_KEY: {"chain_id": "SECRET"}},
        {"question_understanding": "not-a-dict"},
        {"question_understanding": {"status": "not-a-status"}},
        {"validation_issues": "not-a-list"},
        {
            "validation_issues": [
                "not-a-dict",
                {"code": "bad code", "message": "Invalid code."},
                {"code": "valid_code", "message": " "},
            ]
        },
        {"clarification_question": 1},
        {"explanation": ["not", "a", "string"]},
        {"generation_error": {"secret": "x"}},
        {"clarification_question": "   "},
        {"generation_status": "unknown", "validation_status": "complete"},
        {
            "generation_status": 1,
            "validation_status": ["validated"],
            "clarification_question": None,
        },
    ],
)
def test_projection_returns_none_for_empty_or_invalid_metadata(raw):
    assert conversations_api.filter_sensitive_metadata(raw) is None


def test_projection_does_not_mutate_or_share_mutable_nested_state():
    raw = {
        "question_understanding": _ready_understanding_payload(),
        "clarification_question": "Which column?",
        "validation_issues": [
            {"code": "select_star", "message": "No star."},
            {"code": "other", "message": "Other issue."},
        ],
        "generated_sql": "SELECT SECRET",
        "unknown_top": {"secret": "TOP_SECRET"},
    }
    snapshot = deepcopy(raw)

    projected = conversations_api.filter_sensitive_metadata(raw)
    assert projected is not None
    assert raw == snapshot

    assert projected["question_understanding"] is not raw[
        "question_understanding"
    ]
    assert projected["question_understanding"]["metrics"] is not raw[
        "question_understanding"
    ]["metrics"]
    assert projected["question_understanding"]["metrics"][0] is not raw[
        "question_understanding"
    ]["metrics"][0]
    assert projected["question_understanding"]["filters"][0] is not raw[
        "question_understanding"
    ]["filters"][0]
    assert projected["validation_issues"] is not raw["validation_issues"]
    assert projected["validation_issues"][0] is not raw[
        "validation_issues"
    ][0]

    projected["question_understanding"]["metrics"].append(
        {"name": "injected"}
    )
    projected["question_understanding"]["filters"][0]["value"] = "changed"
    projected["validation_issues"].append(
        {"code": "injected", "message": "Injected."}
    )
    projected["validation_issues"][0]["code"] = "changed"
    assert raw == snapshot


def test_get_legacy_metadata_projection_and_malformed_shapes(
    client, signup_and_login, db_session
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    legacy_mixed = {
        "question_understanding": _ready_understanding_payload(),
        "clarification_question": "Which customer column?",
        "explanation": "Unsupported legacy explanation.",
        "generation_status": "failed",
        "generation_error": "Safe legacy error.",
        "validation_status": "rejected",
        "validation_issues": [
            {
                "code": "select_star",
                "message": "No star.",
                "extra_issue": "ISSUE_SECRET",
            }
        ],
        "generated_sql": "SELECT GENERATED_SECRET",
        "validated_sql": "SELECT VALIDATED_SECRET",
        "validated_params": ["PARAM_SECRET"],
        CLARIFICATION_STATE_METADATA_KEY: {"chain_id": "STATE_SECRET"},
        "unknown_top": "TOP_SECRET",
    }
    legacy_mixed["question_understanding"]["unknown_nested"] = (
        "NESTED_UNDERSTANDING_SECRET"
    )
    legacy_mixed["question_understanding"][
        CLARIFICATION_STATE_METADATA_KEY
    ] = {"chain_id": "NESTED_STATE_SECRET"}

    seeded = [
        ("mixed", legacy_mixed),
        ("empty-object", {}),
        ("unknown-only", {"unknown_secret": "ONLY_SECRET"}),
        ("invalid-fields-only", {
            "generation_status": "bogus",
            "validation_issues": "bad",
        }),
        ("list-shape", ["LIST_SECRET", {"nested": "LEAK"}]),
        ("string-shape", "STRING_SECRET"),
        ("int-shape", 123),
    ]
    ids_by_content = {}
    for content, metadata in seeded:
        message_id = _seed_assistant_message(
            db_session, conversation_id, content, metadata
        )
        ids_by_content[content] = message_id

    response = client.get(
        f"{COMPANIES}{company_id}/conversations/{conversation_id}/messages"
    )
    assert response.status_code == 200, response.text
    by_content = {item["content"]: item for item in response.json()}
    assert len(by_content) == len(seeded)

    projected_mixed = by_content["mixed"]["metadata_json"]
    assert projected_mixed is not None
    assert set(projected_mixed) == {
        "question_understanding",
        "clarification_question",
        "explanation",
        "generation_status",
        "generation_error",
        "validation_status",
        "validation_issues",
    }
    assert projected_mixed["validation_issues"] == [
        {"code": "select_star", "message": "No star."}
    ]
    assert projected_mixed["question_understanding"]["status"] == "ready"
    assert "unknown_nested" not in projected_mixed[
        "question_understanding"
    ]
    assert CLARIFICATION_STATE_METADATA_KEY not in projected_mixed
    assert CLARIFICATION_STATE_METADATA_KEY not in (
        projected_mixed["question_understanding"]
    )

    for content in (
        "empty-object",
        "unknown-only",
        "invalid-fields-only",
        "list-shape",
        "string-shape",
        "int-shape",
    ):
        assert by_content[content]["metadata_json"] is None

    for marker in (
        "ISSUE_SECRET",
        "GENERATED_SECRET",
        "VALIDATED_SECRET",
        "PARAM_SECRET",
        "STATE_SECRET",
        "TOP_SECRET",
        "NESTED_UNDERSTANDING_SECRET",
        "NESTED_STATE_SECRET",
        "ONLY_SECRET",
        "LIST_SECRET",
        "STRING_SECRET",
    ):
        assert marker not in response.text

    for content, metadata in seeded:
        raw_after = _raw_metadata(db_session, ids_by_content[content])
        if metadata is None:
            assert raw_after is None
        else:
            assert raw_after == metadata


def test_clarification_state_remains_internal_and_is_never_public(
    client, signup_and_login, db_session, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    captured = {}

    def fake_understand(db, **kwargs):
        state = {
            "version": 1,
            "chain_id": str(uuid.uuid4()),
            "original_user_message_id": str(
                kwargs["current_user_message_id"]
            ),
            "completed_pairs": [],
        }
        captured["state"] = state
        return _result_clarification(
            "Which customer column do you mean?", state
        )

    monkeypatch.setattr(
        conversations_api, "understand_question", fake_understand
    )
    _forbid_execution(monkeypatch)

    response = _post_message(
        client, company_id, conversation_id, "Show customer details"
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["understanding_status"] == "clarification_required"
    assert body["execution_status"] == "not_executed"
    metadata = body["assistant_message"]["metadata_json"]
    assert metadata is not None
    assert metadata["clarification_question"] == (
        "Which customer column do you mean?"
    )
    assert CLARIFICATION_STATE_METADATA_KEY not in metadata
    assert CLARIFICATION_STATE_METADATA_KEY not in response.text
    assert captured["state"]["chain_id"] not in response.text
    assert captured["state"]["original_user_message_id"] not in json.dumps(
        metadata
    )

    assistant_id = body["assistant_message"]["id"]
    raw_metadata = _raw_metadata(db_session, assistant_id)
    assert raw_metadata[CLARIFICATION_STATE_METADATA_KEY] == captured[
        "state"
    ]
    raw_snapshot = deepcopy(raw_metadata)

    messages = _get_messages(client, company_id, conversation_id)
    assistant = next(m for m in messages if m["role"] == "assistant")
    assert assistant["metadata_json"] == metadata
    assert CLARIFICATION_STATE_METADATA_KEY not in json.dumps(messages)

    db_session.expire_all()
    conversation = db_session.get(
        ConversationModel, uuid.UUID(conversation_id)
    )
    assert conversation is not None
    follow_up = conversation_service.append_user_message(
        db_session, conversation, "Only customer name."
    )
    context = conversation_service.reconstruct_clarification_context(
        db_session,
        conversation,
        current_user_message_id=follow_up.id,
    )
    assert context.active is True
    assert context.chain_id == uuid.UUID(captured["state"]["chain_id"])
    assert context.pending_assistant_message_id == uuid.UUID(assistant_id)
    assert context.previous_understanding is not None
    assert (
        context.previous_understanding.status
        == "clarification_required"
    )

    messages_after = _get_messages(client, company_id, conversation_id)
    assert CLARIFICATION_STATE_METADATA_KEY not in json.dumps(
        messages_after
    )
    assert captured["state"]["chain_id"] not in json.dumps(messages_after)
    assert _raw_metadata(db_session, assistant_id) == raw_snapshot
    assert conversations_api._SQL_EXECUTION_ENABLED is False
