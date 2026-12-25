"""
Focused Phase B1 tests for LLM schema selection and safe schema budgeting.

Pure unit tests: synthetic schema inventories and fake models only -- no
PostgreSQL, no customer database and no SQL execution.
"""

import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.model.config import LocalLLMConfig
from app.services import question_understanding_service as service
from app.services.conversation_service import ConversationContext
from app.services.question_understanding_service import (
    QuestionUnderstandingModelOutputError,
    QuestionUnderstandingPromptBudgetError,
    understand_question,
)
from app.services.schema_selector_service import (
    SchemaMetadataMalformedError,
    build_schema_inventory_from_metadata,
)

CUSTOMER_COLUMNS = ["customer_id", "name", "email", "city", "created_at"]
PRODUCT_COLUMNS = ["product_id", "name", "sku", "price"]
ORDER_COLUMNS = ["order_id", "customer_id", "total", "created_at"]

SCHEMA_MARKER = "DATABASE SCHEMA (only source of truth):"
CATALOG_MARKER = "DATABASE SCHEMA CATALOG (complete compact catalog):"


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


def _metadata(
    *,
    extra_tables: int = 0,
    extra_columns: int = 8,
    include_case_ambiguous_column: bool = False,
):
    customer_columns = _columns(
        ("customer_id", "INTEGER", True),
        ("name", "TEXT", False),
        ("email", "TEXT", False),
        ("city", "TEXT", False),
        ("created_at", "TIMESTAMPTZ", False),
    )
    if include_case_ambiguous_column:
        customer_columns.append(
            {
                "name": "Name",
                "data_type": "TEXT",
                "nullable": True,
                "primary_key": False,
                "ordinal_position": len(customer_columns) + 1,
            }
        )

    tables = [
        {
            "schema": "public",
            "name": "customer",
            "type": "table",
            "columns": customer_columns,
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
    ]
    for index in range(extra_tables):
        name = f"extra_{index:03d}"
        specs = [
            (
                f"col_{column_index}",
                "INTEGER" if column_index == 0 else "TEXT",
                column_index == 0,
            )
            for column_index in range(extra_columns)
        ]
        tables.append(
            {
                "schema": "public",
                "name": name,
                "type": "table",
                "columns": _columns(*specs),
                "primary_key": {
                    "name": f"{name}_pkey",
                    "columns": ["col_0"],
                },
                "foreign_keys": [],
            }
        )

    return {
        "format_version": 1,
        "schemas": [{"name": "public", "tables": tables}],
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


def _inventory(*, extra_tables=0, include_case_ambiguous_column=False):
    return build_schema_inventory_from_metadata(
        _metadata(
            extra_tables=extra_tables,
            include_case_ambiguous_column=include_case_ambiguous_column,
        ),
        connection_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        fingerprint=("a" * 64),
        schema_version=7,
        last_introspected_at=None,
    )


class SequenceFakeModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.kwargs_seen = []

    def invoke(self, messages, **kwargs):
        self.calls.append(messages)
        self.kwargs_seen.append(kwargs)
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        response = self.responses[index]
        if isinstance(response, str):
            content = response
        else:
            content = json.dumps(response)
        return SimpleNamespace(content=content)


def _run_understanding(
    monkeypatch,
    inventory,
    responses,
    *,
    question="Show the requested data",
    context_window=4096,
):
    fake_model = SequenceFakeModel(responses)
    state = {"inventory_loads": 0, "model_creations": 0}
    config = LocalLLMConfig(
        model_path=Path("dummy.gguf"), context_window=context_window
    )

    def load_inventory(*args, **kwargs):
        state["inventory_loads"] += 1
        return inventory

    def load_model(*args, **kwargs):
        state["model_creations"] += 1
        return fake_model

    monkeypatch.setattr(
        service,
        "get_conversation",
        lambda *args, **kwargs: SimpleNamespace(
            database_connection_id=uuid.uuid4(),
            schema_fingerprint=inventory.fingerprint,
        ),
    )
    monkeypatch.setattr(service, "load_schema_inventory", load_inventory)
    monkeypatch.setattr(
        service,
        "get_context_window",
        lambda *args, **kwargs: ConversationContext(
            summary=None,
            summary_up_to_message_id=None,
            messages=[],
        ),
    )
    monkeypatch.setattr(service, "load_config", lambda: config)
    monkeypatch.setattr(service, "get_chat_model", load_model)

    result = understand_question(
        object(),
        user_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        question=question,
    )
    return result, fake_model, state


def _human_text(messages):
    message = messages[-1]
    if isinstance(message, dict):
        return message["content"]
    return message.content


def _json_section(messages, marker):
    human = _human_text(messages)
    start = human.index(marker) + len(marker)
    remainder = human[start:].lstrip("\n")
    end = remainder.find("\n\n")
    if end != -1:
        remainder = remainder[:end]
    return json.loads(remainder)


def _ready_show_all_customers():
    return {
        "status": "ready",
        "intent": "list",
        "referenced_tables": ["public.customer"],
        "select_all_columns": ["public.customer"],
    }


def _ready_explicit_customer_columns():
    return {
        "status": "ready",
        "intent": "list",
        "referenced_tables": ["public.customer"],
        "metrics": [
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
    }


def test_complete_schema_json_is_supplied_when_it_fits(monkeypatch):
    inventory = _inventory()
    result, fake_model, state = _run_understanding(
        monkeypatch,
        inventory,
        [_ready_show_all_customers()],
        question="Show all customers",
    )

    assert result.status == "ready"
    assert len(fake_model.calls) == 1
    assert state["inventory_loads"] == 1

    schema_document = _json_section(fake_model.calls[0], SCHEMA_MARKER)
    assert schema_document["fingerprint"] == inventory.fingerprint
    assert schema_document["schema_version"] == 7
    tables = {
        table["name"]: table
        for schema_entry in schema_document["schemas"]
        for table in schema_entry["tables"]
    }
    assert set(tables) == {"customer", "product", "orders"}
    assert [column["name"] for column in tables["customer"]["columns"]] == (
        CUSTOMER_COLUMNS
    )
    assert [column["name"] for column in tables["orders"]["columns"]] == (
        ORDER_COLUMNS
    )


def test_schema_json_contains_exact_canonical_names_types_keys_and_relations(
    monkeypatch,
):
    inventory = _inventory()
    result, fake_model, _ = _run_understanding(
        monkeypatch,
        inventory,
        [_ready_show_all_customers()],
        question="Show all customers",
    )

    assert result.status == "ready"
    schema_document = _json_section(fake_model.calls[0], SCHEMA_MARKER)
    tables = {
        table["name"]: table
        for schema_entry in schema_document["schemas"]
        for table in schema_entry["tables"]
    }
    customer = tables["customer"]
    orders = tables["orders"]

    assert customer["schema"] == "public"
    assert customer["name"] == "customer"
    assert customer["type"] == "table"
    assert customer["primary_key"] == {
        "name": "customer_pkey",
        "columns": ["customer_id"],
    }
    columns_by_name = {
        column["name"]: column for column in customer["columns"]
    }
    assert columns_by_name["customer_id"]["data_type"] == "INTEGER"
    assert columns_by_name["customer_id"]["primary_key"] is True
    assert columns_by_name["created_at"]["data_type"] == "TIMESTAMPTZ"
    assert orders["foreign_keys"] == [
        {
            "name": "orders_customer_id_fkey",
            "constrained_columns": ["customer_id"],
            "referred_schema": "public",
            "referred_table": "customer",
            "referred_columns": ["customer_id"],
        }
    ]
    assert schema_document["relationships"] == [
        {
            "name": "orders_customer_id_fkey",
            "source_schema": "public",
            "source_table": "orders",
            "source_columns": ["customer_id"],
            "target_schema": "public",
            "target_table": "customer",
            "target_columns": ["customer_id"],
        }
    ]


def test_oversized_schema_uses_two_stage_llm_selection_with_same_snapshot(
    monkeypatch,
):
    inventory = _inventory(extra_tables=25)
    stage1_payload = {
        "tables": ["public.customer", "public.orders"],
        "columns": ["public.customer.name", "public.orders.total"],
    }
    stage2_payload = {
        "status": "ready",
        "intent": "list",
        "referenced_tables": ["public.customer", "public.orders"],
        "metrics": [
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
                "name": "total",
                "aggregation": "none",
                "field": {
                    "schema_name": "public",
                    "table": "orders",
                    "column": "total",
                },
            },
        ],
    }

    result, fake_model, state = _run_understanding(
        monkeypatch,
        inventory,
        [stage1_payload, stage2_payload],
        question="Show customer names and order totals",
    )

    assert result.status == "ready"
    assert len(fake_model.calls) == 2
    assert state["inventory_loads"] == 1
    assert state["model_creations"] == 1
    assert fake_model.kwargs_seen == [{}, {}]

    stage1_human = _human_text(fake_model.calls[0])
    stage2_human = _human_text(fake_model.calls[1])
    catalog = _json_section(fake_model.calls[0], CATALOG_MARKER)
    detailed = _json_section(fake_model.calls[1], SCHEMA_MARKER)

    assert catalog["fingerprint"] == inventory.fingerprint
    assert detailed["fingerprint"] == inventory.fingerprint
    assert catalog["schema_version"] == 7
    assert detailed["schema_version"] == 7
    assert "public.extra_000" in stage1_human
    assert "col_7" in stage1_human
    assert "public.extra_000" not in stage2_human

    detailed_tables = {
        table["name"]: table
        for schema_entry in detailed["schemas"]
        for table in schema_entry["tables"]
    }
    assert set(detailed_tables) == {"customer", "orders"}
    assert [column["name"] for column in detailed_tables["customer"]["columns"]] == (
        CUSTOMER_COLUMNS
    )
    assert [column["name"] for column in detailed_tables["orders"]["columns"]] == (
        ORDER_COLUMNS
    )
    assert detailed["relationships"] == [
        {
            "name": "orders_customer_id_fkey",
            "source_schema": "public",
            "source_table": "orders",
            "source_columns": ["customer_id"],
            "target_schema": "public",
            "target_table": "customer",
            "target_columns": ["customer_id"],
        }
    ]
    assert result.understanding.referenced_tables == [
        "public.customer",
        "public.orders",
    ]


def test_small_context_window_can_complete_two_stage_multi_table_selection(
    monkeypatch,
):
    inventory = _inventory()
    stage1_payload = {
        "tables": ["public.customer", "public.orders"],
        "columns": ["public.customer.name", "public.orders.total"],
    }
    stage2_payload = {
        "status": "ready",
        "intent": "list",
        "referenced_tables": ["public.customer", "public.orders"],
        "metrics": [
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
                "name": "total",
                "aggregation": "none",
                "field": {
                    "schema_name": "public",
                    "table": "orders",
                    "column": "total",
                },
            },
        ],
    }

    result, fake_model, state = _run_understanding(
        monkeypatch,
        inventory,
        [stage1_payload, stage2_payload],
        question="Show customer names and order totals",
        context_window=2048,
    )

    assert result.status == "ready"
    assert len(fake_model.calls) == 2
    assert state["inventory_loads"] == 1
    detailed = _json_section(fake_model.calls[1], SCHEMA_MARKER)
    assert detailed["fingerprint"] == inventory.fingerprint
    assert {
        table["name"]
        for schema_entry in detailed["schemas"]
        for table in schema_entry["tables"]
    } == {"customer", "orders"}


def test_stage2_receives_selected_table_owning_stage1_columns(monkeypatch):
    inventory = _inventory(extra_tables=25)
    stage1_payload = {
        "tables": [],
        "columns": ["public.customer.name", "public.orders.total"],
    }

    result, fake_model, _ = _run_understanding(
        monkeypatch,
        inventory,
        [stage1_payload, _ready_explicit_customer_columns()],
        question="Show customer names and order totals",
    )

    assert result.status == "ready"
    detailed = _json_section(fake_model.calls[1], SCHEMA_MARKER)
    detailed_tables = {
        table["name"]
        for schema_entry in detailed["schemas"]
        for table in schema_entry["tables"]
    }
    assert detailed_tables == {"customer", "orders"}
    assert detailed["fingerprint"] == inventory.fingerprint


@pytest.mark.parametrize(
    "stage1_payload",
    [
        {"tables": ["public.invented_table"], "columns": []},
        {"tables": ["public.customer"], "columns": ["public.customer.invented"]},
    ],
)
def test_stage1_hallucinated_table_or_column_names_are_rejected(
    monkeypatch, stage1_payload
):
    inventory = _inventory(extra_tables=25)
    fake_model = SequenceFakeModel(
        [stage1_payload, _ready_show_all_customers()]
    )
    config = LocalLLMConfig(
        model_path=Path("dummy.gguf"), context_window=4096
    )
    monkeypatch.setattr(
        service,
        "get_conversation",
        lambda *args, **kwargs: SimpleNamespace(
            database_connection_id=uuid.uuid4(),
            schema_fingerprint=inventory.fingerprint,
        ),
    )
    monkeypatch.setattr(
        service, "load_schema_inventory", lambda *args, **kwargs: inventory
    )
    monkeypatch.setattr(
        service,
        "get_context_window",
        lambda *args, **kwargs: ConversationContext(
            summary=None, summary_up_to_message_id=None, messages=[]
        ),
    )
    monkeypatch.setattr(service, "load_config", lambda: config)
    monkeypatch.setattr(service, "get_chat_model", lambda cfg: fake_model)

    with pytest.raises(QuestionUnderstandingModelOutputError):
        understand_question(
            object(),
            user_id=uuid.uuid4(),
            company_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            question="Show customer names",
        )

    assert len(fake_model.calls) == 1


def test_missing_projection_does_not_trigger_automatic_select_all(monkeypatch):
    inventory = _inventory()
    result, _, _ = _run_understanding(
        monkeypatch,
        inventory,
        [
            {
                "status": "ready",
                "intent": "list",
                "referenced_tables": ["PUBLIC.CUSTOMER"],
            }
        ],
        question="Show all customers",
    )

    assert result.status == "clarification_required"
    assert result.understanding.select_all_columns == []
    assert result.selection.selected_columns == ()
    assert result.clarification_question is not None
    assert "Which columns should be returned" in result.clarification_question


def test_explicit_column_request_retains_priority_over_select_all(monkeypatch):
    inventory = _inventory()
    payload = _ready_explicit_customer_columns()
    payload["select_all_columns"] = ["public.customer"]
    result, _, _ = _run_understanding(
        monkeypatch,
        inventory,
        [payload],
        question="Show customer names and emails",
    )

    assert result.status == "ready"
    assert result.understanding.select_all_columns == []
    assert {
        reference.column for reference in result.selection.selected_columns
    } == {"name", "email"}
    assert "customer_id" not in {
        reference.column for reference in result.selection.selected_columns
    }


def test_unrelated_foreign_key_tables_are_not_automatically_included(
    monkeypatch,
):
    inventory = _inventory()
    result, _, _ = _run_understanding(
        monkeypatch,
        inventory,
        [
            {
                "status": "ready",
                "intent": "list",
                "referenced_tables": ["public.orders"],
                "select_all_columns": ["public.orders"],
            }
        ],
        question="Show all orders",
    )

    assert result.status == "ready"
    assert set(result.selection.selected_tables) == {"public.orders"}
    assert {
        reference.table for reference in result.selection.selected_columns
    } == {"orders"}


def test_ambiguous_column_reference_triggers_clarification(monkeypatch):
    inventory = _inventory(include_case_ambiguous_column=True)
    result, _, _ = _run_understanding(
        monkeypatch,
        inventory,
        [
            {
                "status": "ready",
                "intent": "list",
                "referenced_tables": ["public.customer"],
                "metrics": [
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
            }
        ],
        question="Show customer names",
    )

    assert result.status == "clarification_required"
    assert result.clarification_question is not None
    assert any(
        ambiguity.kind == "ambiguous_column"
        and ambiguity.blocking
        and any(
            option.value in {"public.customer.name", "public.customer.Name"}
            for option in ambiguity.options
        )
        for ambiguity in result.understanding.ambiguities
    )


def test_stage2_oversized_selected_schema_returns_controlled_error(
    monkeypatch,
):
    inventory = _inventory(extra_tables=25)
    stage1_payload = {
        "tables": [table.qualified_name for table in inventory.tables],
        "columns": [],
    }
    fake_model = SequenceFakeModel([stage1_payload, _ready_show_all_customers()])
    config = LocalLLMConfig(
        model_path=Path("dummy.gguf"), context_window=4096
    )
    monkeypatch.setattr(
        service,
        "get_conversation",
        lambda *args, **kwargs: SimpleNamespace(
            database_connection_id=uuid.uuid4(),
            schema_fingerprint=inventory.fingerprint,
        ),
    )
    monkeypatch.setattr(
        service, "load_schema_inventory", lambda *args, **kwargs: inventory
    )
    monkeypatch.setattr(
        service,
        "get_context_window",
        lambda *args, **kwargs: ConversationContext(
            summary=None, summary_up_to_message_id=None, messages=[]
        ),
    )
    monkeypatch.setattr(service, "load_config", lambda: config)
    monkeypatch.setattr(service, "get_chat_model", lambda cfg: fake_model)

    with pytest.raises(QuestionUnderstandingPromptBudgetError):
        understand_question(
            object(),
            user_id=uuid.uuid4(),
            company_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            question="Show every table",
        )

    assert len(fake_model.calls) == 1


def test_oversized_catalog_returns_controlled_error_without_model_call(
    monkeypatch,
):
    inventory = _inventory(extra_tables=120)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("model must not be invoked")

    config = LocalLLMConfig(
        model_path=Path("dummy.gguf"), context_window=4096
    )
    monkeypatch.setattr(
        service,
        "get_conversation",
        lambda *args, **kwargs: SimpleNamespace(
            database_connection_id=uuid.uuid4(),
            schema_fingerprint=inventory.fingerprint,
        ),
    )
    monkeypatch.setattr(
        service, "load_schema_inventory", lambda *args, **kwargs: inventory
    )
    monkeypatch.setattr(
        service,
        "get_context_window",
        lambda *args, **kwargs: ConversationContext(
            summary=None, summary_up_to_message_id=None, messages=[]
        ),
    )
    monkeypatch.setattr(service, "load_config", lambda: config)
    monkeypatch.setattr(service, "get_chat_model", fail_if_called)

    with pytest.raises(QuestionUnderstandingPromptBudgetError):
        understand_question(
            object(),
            user_id=uuid.uuid4(),
            company_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            question="Show every table",
        )


def test_malformed_schema_metadata_raises_controlled_error():
    malformed = {
        "format_version": 1,
        "schemas": "not-a-list",
        "relationships": [],
    }

    with pytest.raises(SchemaMetadataMalformedError):
        build_schema_inventory_from_metadata(
            malformed,
            connection_id=uuid.uuid4(),
            company_id=uuid.uuid4(),
            fingerprint="malformed",
            schema_version=1,
            last_introspected_at=None,
        )
