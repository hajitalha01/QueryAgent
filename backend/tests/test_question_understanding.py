"""
Focused Phase A tests for reliable QuestionUnderstanding JSON extraction.

Pure unit tests: synthetic schema inventory and fake local model only --
no PostgreSQL, no customer database, no real LLM and no SQL execution.
"""

import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.model.config import LocalLLMConfig
from app.schemas.question_understanding import QuestionUnderstanding
from app.services import question_understanding_service as service
from app.services.conversation_service import ConversationContext
from app.services.question_understanding_service import (
    QuestionUnderstandingModelOutputError,
    QuestionUnderstandingPromptBudgetError,
    _build_prompt_messages,
    _parse_understanding,
    _reconcile,
    _serialize_previous_understanding,
    understand_question,
)
from app.services.schema_selector_service import (
    build_schema_inventory_from_metadata,
    select_for_question_understanding,
)

CUSTOMER_COLUMNS = ["customer_id", "name", "email", "city", "created_at"]
PRODUCT_COLUMNS = ["product_id", "name", "sku", "price"]
ORDER_COLUMNS = ["order_id", "customer_id", "total", "created_at"]


def _columns(*specs):
    return [
        {
            "name": name,
            "data_type": data_type,
            "nullable": False,
            "primary_key": primary_key,
            "ordinal_position": index,
        }
        for index, (name, data_type, primary_key) in enumerate(specs, start=1)
    ]


def _metadata():
    return {
        "format_version": 1,
        "schemas": [
            {
                "name": "public",
                "tables": [
                    {
                        "schema": "public",
                        "name": "customer",
                        "type": "table",
                        "columns": _columns(
                            ("customer_id", "INTEGER", True),
                            ("name", "TEXT", False),
                            ("email", "TEXT", False),
                            ("city", "TEXT", False),
                            ("created_at", "TIMESTAMPTZ", False),
                        ),
                        "primary_key": {
                            "name": "customer_pkey",
                            "columns": ["customer_id"],
                        },
                        "foreign_keys": [],
                    },
                    {
                        "schema": "public",
                        "name": "product",
                        "type": "table",
                        "columns": _columns(
                            ("product_id", "INTEGER", True),
                            ("name", "TEXT", False),
                            ("sku", "TEXT", False),
                            ("price", "NUMERIC", False),
                        ),
                        "primary_key": {
                            "name": "product_pkey",
                            "columns": ["product_id"],
                        },
                        "foreign_keys": [],
                    },
                    {
                        "schema": "public",
                        "name": "orders",
                        "type": "table",
                        "columns": _columns(
                            ("order_id", "INTEGER", True),
                            ("customer_id", "INTEGER", False),
                            ("total", "NUMERIC", False),
                            ("created_at", "TIMESTAMPTZ", False),
                        ),
                        "primary_key": {
                            "name": "orders_pkey",
                            "columns": ["order_id"],
                        },
                        "foreign_keys": [
                            {
                                "name": "orders_customer_id_fkey",
                                "constrained_columns": ["customer_id"],
                                "referred_schema": "public",
                                "referred_table": "customer",
                                "referred_columns": ["customer_id"],
                            }
                        ],
                    },
                ],
            }
        ],
        "relationships": [
            {
                "name": "orders_customer_id_fkey",
                "source_schema": "public",
                "source_table": "orders",
                "source_columns": ["customer_id"],
                "target_schema": "public",
                "target_table": "customer",
                "target_columns": ["customer_id"],
            }
        ],
    }


@pytest.fixture
def inventory():
    return build_schema_inventory_from_metadata(
        _metadata(),
        connection_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        fingerprint=("b" * 64),
        schema_version=1,
        last_introspected_at=None,
    )


def _columns_for(selection, table):
    return sorted(
        reference.column
        for reference in selection.selected_columns
        if reference.table == table
    )


def _payload(**overrides):
    data = {"status": "ready", "intent": "list"}
    data.update(overrides)
    return data


class FakeModel:
    def __init__(self, payload):
        self.payload = payload
        self.kwargs_seen = None
        self.calls = 0

    def invoke(self, messages, **kwargs):
        self.calls += 1
        self.kwargs_seen = kwargs
        if isinstance(self.payload, str):
            return SimpleNamespace(content=self.payload)
        return SimpleNamespace(content=json.dumps(self.payload))


def _run_understanding(monkeypatch, inventory, payload, *, previous=None):
    connection_id = uuid.uuid4()
    fake_model = FakeModel(payload)
    config = LocalLLMConfig(model_path=Path("dummy.gguf"), context_window=4096)

    monkeypatch.setattr(
        service,
        "get_conversation",
        lambda *args, **kwargs: SimpleNamespace(
            database_connection_id=connection_id,
            schema_fingerprint=inventory.fingerprint,
        ),
    )
    monkeypatch.setattr(
        service,
        "load_schema_inventory",
        lambda *args, **kwargs: inventory,
    )
    monkeypatch.setattr(
        service,
        "get_context_window",
        lambda *args, **kwargs: ConversationContext(
            summary=None,
            summary_up_to_message_id=None,
            messages=list(previous or []),
        ),
    )
    monkeypatch.setattr(service, "load_config", lambda: config)
    monkeypatch.setattr(service, "get_chat_model", lambda cfg: fake_model)

    result = understand_question(
        object(),
        user_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        question="Show the data",
    )
    return result, fake_model


def test_parse_complete_ready_intent_json():
    payload = {
        "status": "ready",
        "intent": "aggregate",
        "metrics": [
            {
                "name": "total revenue",
                "aggregation": "sum",
                "field": {
                    "schema_name": "public",
                    "table": "orders",
                    "column": "total",
                },
                "alias": "total_revenue",
            }
        ],
        "group_by": [
            {
                "field": {
                    "schema_name": "public",
                    "table": "orders",
                    "column": "created_at",
                }
            }
        ],
        "filters": [
            {
                "field": {
                    "schema_name": "public",
                    "table": "customer",
                    "column": "city",
                },
                "operator": "eq",
                "value": "Lahore",
                "raw_text": "in Lahore",
            }
        ],
        "date_range": {
            "field": {
                "schema_name": "public",
                "table": "orders",
                "column": "created_at",
            },
            "relative_text": "last month",
        },
        "sort": [{"target": "total_revenue", "direction": "desc"}],
        "limit": 10,
        "referenced_tables": ["public.customer", "public.orders"],
        "select_all_columns": [],
        "assumptions": ["revenue means orders.total"],
        "ambiguities": [],
        "confidence": 0.9,
    }

    parsed = _parse_understanding(json.dumps(payload))

    assert parsed.status == "ready"
    assert parsed.intent == "aggregate"
    assert parsed.metrics[0].field.qualified_name == "public.orders.total"
    assert parsed.filters[0].value == "Lahore"
    assert parsed.date_range.relative_text == "last month"
    assert parsed.limit == 10
    assert parsed.referenced_tables == ["public.customer", "public.orders"]
    assert parsed.select_all_columns == []


def test_parse_accepts_complete_fenced_json_object():
    parsed = _parse_understanding(
        '```json\n{"status":"ready","intent":"list"}\n```'
    )
    assert parsed.status == "ready"
    assert parsed.intent == "list"


@pytest.mark.parametrize(
    "bad_output",
    [
        "",
        "not json",
        '{"status": "ready", "intent": "list"',
        '{"status": "ready", "intent": "list"}}',
        '{"status":"ready"}{"status":"ready"}',
        '["ready", "list"]',
        '{"status": "ready", "intent": "list"} trailing text',
        '{"status": "ready", "confidence": NaN}',
        '```json\n{"status": "ready"}\n',
        '{"status": "ready", "intent": "list", "limit": "ten"}',
        '{"status": "clarification_required", "intent": "list"}',
    ],
)
def test_parse_rejects_incomplete_malformed_or_invalid_intent(bad_output):
    with pytest.raises(QuestionUnderstandingModelOutputError) as exc:
        _parse_understanding(bad_output)
    assert "rephrasing" in str(exc.value)


def test_show_all_customers_list_populates_and_expands_select_all(
    monkeypatch, inventory
):
    result, _ = _run_understanding(
        monkeypatch,
        inventory,
        _payload(
            referenced_tables=["PUBLIC.CUSTOMER"],
            select_all_columns=["PUBLIC.CUSTOMER"],
        ),
    )

    assert result.status == "ready"
    assert result.understanding.referenced_tables == ["public.customer"]
    assert result.understanding.select_all_columns == ["public.customer"]
    assert result.selection.is_complete
    assert _columns_for(result.selection, "customer") == sorted(
        CUSTOMER_COLUMNS
    )
    assert {ref.table for ref in result.selection.selected_columns} == {
        "customer"
    }


def test_show_all_customers_missing_projection_requires_clarification(
    monkeypatch, inventory
):
    result, _ = _run_understanding(
        monkeypatch,
        inventory,
        _payload(referenced_tables=["PUBLIC.CUSTOMER"]),
    )

    assert result.status == "clarification_required"
    assert result.understanding.referenced_tables == ["public.customer"]
    assert result.understanding.select_all_columns == []
    assert result.selection.selected_columns == ()
    assert result.clarification_question is not None
    assert "Which columns should be returned" in result.clarification_question


def test_explicit_requested_columns_take_priority_over_select_all(
    monkeypatch, inventory
):
    result, _ = _run_understanding(
        monkeypatch,
        inventory,
        _payload(
            referenced_tables=["public.customer"],
            select_all_columns=["public.customer"],
            metrics=[
                {
                    "name": "name",
                    "aggregation": "none",
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "name",
                    },
                },
                {
                    "name": "email",
                    "aggregation": "none",
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "email",
                    },
                },
            ],
        ),
    )

    assert result.status == "ready"
    assert result.understanding.select_all_columns == []
    assert _columns_for(result.selection, "customer") == ["email", "name"]
    assert result.selection.is_complete


def test_count_request_does_not_expand_select_all(monkeypatch, inventory):
    result, _ = _run_understanding(
        monkeypatch,
        inventory,
        _payload(
            intent="count",
            referenced_tables=["public.customer"],
            select_all_columns=["public.customer"],
            metrics=[
                {
                    "name": "customer_count",
                    "aggregation": "count",
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "customer_id",
                    },
                }
            ],
        ),
    )

    assert result.status == "ready"
    assert result.understanding.intent == "count"
    assert result.understanding.select_all_columns == []
    assert _columns_for(result.selection, "customer") == ["customer_id"]
    assert result.selection.is_complete


def test_unknown_table_reference_forces_clarification(monkeypatch, inventory):
    result, _ = _run_understanding(
        monkeypatch,
        inventory,
        _payload(
            referenced_tables=["public.missing_table"],
            select_all_columns=["public.missing_table"],
        ),
    )

    assert result.status == "clarification_required"
    assert "public.missing_table" in result.selection.unmatched_terms
    assert not result.selection.is_complete
    assert any(
        "public.missing_table" in item.question
        for item in result.understanding.ambiguities
        if item.blocking
    )
    assert result.clarification_question is not None
    assert "public.missing_table" in result.clarification_question


def test_schema_references_are_canonicalized_from_inventory(
    monkeypatch, inventory
):
    result, _ = _run_understanding(
        monkeypatch,
        inventory,
        _payload(
            intent="count",
            referenced_tables=["PUBLIC.CUSTOMER", "public.orders"],
            metrics=[
                {
                    "name": "order_count",
                    "aggregation": "count",
                    "field": {
                        "schema_name": "PUBLIC",
                        "table": "ORDERS",
                        "column": "ORDER_ID",
                    },
                }
            ],
            filters=[
                {
                    "field": {
                        "schema_name": "Public",
                        "table": "Customer",
                        "column": "CITY",
                    },
                    "operator": "eq",
                    "value": "Lahore",
                }
            ],
        ),
    )

    final = result.understanding
    assert result.status == "ready"
    assert final.referenced_tables == ["public.customer", "public.orders"]
    assert final.metrics[0].field.qualified_name == "public.orders.order_id"
    assert final.filters[0].field.qualified_name == "public.customer.city"
    assert final.select_all_columns == []
    assert result.selection.is_complete


def test_reconcile_keeps_existing_ambiguity_behavior(inventory):
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "clarification_required",
            "intent": "list",
            "referenced_tables": ["public.customer"],
            "ambiguities": [
                {
                    "kind": "ambiguous_column",
                    "question": "Which name column did you mean?",
                    "options": [
                        {
                            "label": "public.customer",
                            "value": "public.customer",
                        },
                        {
                            "label": "invented",
                            "value": "public.missing.name",
                        },
                    ],
                }
            ],
        }
    )
    selection = select_for_question_understanding(inventory, understanding)
    reconciled = _reconcile(inventory, understanding, selection)

    assert reconciled.status == "clarification_required"
    assert reconciled.ambiguities[0].question == (
        "Which name column did you mean?"
    )
    assert [option.value for option in reconciled.ambiguities[0].options] == [
        "public.customer"
    ]


def test_previous_understanding_json_is_never_truncated_mid_object():
    previous = QuestionUnderstanding.model_validate(
        _payload(
            referenced_tables=["public.customer"],
            assumptions=["x" * 200 for _ in range(20)],
            confidence=0.8,
        )
    )
    full = json.dumps(
        previous.model_dump(mode="json"),
        separators=(",", ":"),
    )
    assert len(full) > 500

    rendered = _serialize_previous_understanding(previous, 500)

    assert "[...truncated]" not in rendered
    assert len(rendered) <= 500
    parsed = json.loads(rendered)
    assert parsed["status"] == "ready"
    assert parsed["intent"] == "list"
    assert parsed["referenced_tables"] == ["public.customer"]
    assert "assumptions" not in parsed
    assert "confidence" not in parsed


def test_previous_understanding_too_large_for_required_fields_errors():
    previous = QuestionUnderstanding.model_validate(
        _payload(
            referenced_tables=["public.customer"],
            filters=[
                {
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "city",
                    },
                    "operator": "eq",
                    "value": f"city-{index}-" + ("z" * 150),
                    "raw_text": "long filter " * 20,
                }
                for index in range(10)
            ],
        )
    )

    with pytest.raises(QuestionUnderstandingPromptBudgetError):
        _serialize_previous_understanding(previous, 500)


def test_prompt_bounds_previous_understanding_without_partial_json(inventory):
    previous = QuestionUnderstanding.model_validate(
        _payload(
            referenced_tables=["public.customer"],
            metrics=[
                {
                    "name": "name",
                    "aggregation": "none",
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "name",
                    },
                }
            ],
            assumptions=["large assumption " * 50 for _ in range(20)],
        )
    )
    context = ConversationContext(
        summary=None,
        summary_up_to_message_id=None,
        messages=[],
    )
    config = LocalLLMConfig(model_path=Path("dummy.gguf"), context_window=4096)

    messages = _build_prompt_messages(
        config, inventory, context, previous, "Show customer names"
    )
    human = messages[1].content

    marker = "PREVIOUS UNDERSTANDING:\n"
    start = human.index(marker) + len(marker)
    end = human.index("\n\nCLARIFICATION STATUS:", start)
    previous_text = human[start:end]

    assert "[...truncated]" not in previous_text
    parsed = json.loads(previous_text)
    assert parsed["status"] == "ready"
    assert parsed["intent"] == "list"
    assert parsed["metrics"][0]["field"]["column"] == "name"


def test_prompt_rejects_required_previous_understanding_that_cannot_fit(
    inventory,
):
    previous = QuestionUnderstanding.model_validate(
        _payload(
            referenced_tables=["public.customer"],
            filters=[
                {
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "city",
                    },
                    "operator": "eq",
                    "value": "x" * 500,
                }
                for _ in range(20)
            ],
        )
    )
    context = ConversationContext(
        summary=None,
        summary_up_to_message_id=None,
        messages=[],
    )
    config = LocalLLMConfig(model_path=Path("dummy.gguf"), context_window=4096)

    with pytest.raises(QuestionUnderstandingPromptBudgetError):
        _build_prompt_messages(
            config, inventory, context, previous, "Show all customers"
        )


def test_fake_model_invocation_does_not_receive_incompatible_grammar_kwarg(
    monkeypatch, inventory
):
    result, fake_model = _run_understanding(
        monkeypatch,
        inventory,
        _payload(
            referenced_tables=["public.customer"],
            select_all_columns=["public.customer"],
        ),
    )

    assert result.status == "ready"
    assert fake_model.calls == 1
    assert fake_model.kwargs_seen == {}
