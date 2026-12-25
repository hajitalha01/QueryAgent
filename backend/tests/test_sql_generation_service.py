"""
Focused tests for Phase C1: SQL generation pipeline.

Pure unit tests with synthetic schema inventory and fake local models --
no PostgreSQL, no real GGUF model, no network, and no SQL execution.
"""

import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.api.v1 import conversations as conversations_api
from app.model import loader as model_loader
from app.model.config import LocalLLMConfig
from app.model.loader import LocalLLMUnavailableError
from app.schemas.question_understanding import QuestionUnderstanding
from app.schemas.sql_generation import (
    GeneratedSql,
    SqlGenerationResult,
    SqlValidationResult,
)
from app.services import question_understanding_service as understanding_service
from app.services import schema_selector_service
from app.services import sql_generation_service as generation_service
from app.services.conversation_service import (
    ClarificationContext,
    ClarificationExchange,
    ConversationContext,
)
from app.services.question_understanding_service import (
    QuestionUnderstandingResult,
    understand_question,
)
from app.services.schema_selector_service import (
    build_schema_inventory_from_metadata,
    select_for_question_understanding,
)
from app.services.sql_generation_service import (
    SchemaSelectionMismatchError,
    SqlGenerationError,
    SqlGenerationPromptBudgetError,
    _build_prompt_messages,
    _compact_understanding_json,
    _grammar_for_model,
    _render_selected_schema,
    generate_sql,
)
from app.services.sql_validation_service import _allowed_columns_by_table

from schema_fixtures import attach_verified_schema

COMPANIES = "/api/v1/companies/"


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
                        "columns": [
                            {
                                "name": "customer_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": True,
                                "ordinal_position": 1,
                            },
                            {
                                "name": "name",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 2,
                            },
                            {
                                "name": "email",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 3,
                            },
                            {
                                "name": "city",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 4,
                            },
                            {
                                "name": "created_at",
                                "data_type": "TIMESTAMPTZ",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 5,
                            },
                        ],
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
                        "columns": [
                            {
                                "name": "product_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": True,
                                "ordinal_position": 1,
                            },
                            {
                                "name": "name",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 2,
                            },
                            {
                                "name": "sku",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 3,
                            },
                            {
                                "name": "price",
                                "data_type": "NUMERIC",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 4,
                            },
                        ],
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
                        "columns": [
                            {
                                "name": "order_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": True,
                                "ordinal_position": 1,
                            },
                            {
                                "name": "customer_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 2,
                            },
                            {
                                "name": "total",
                                "data_type": "NUMERIC",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 3,
                            },
                            {
                                "name": "created_at",
                                "data_type": "TIMESTAMPTZ",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 4,
                            },
                        ],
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
        fingerprint=("c" * 64),
        schema_version=7,
        last_introspected_at=None,
    )


def _config(context_window: int = 4096) -> LocalLLMConfig:
    return LocalLLMConfig(
        model_path=Path("dummy.gguf"), context_window=context_window
    )


def _list_understanding(**overrides) -> QuestionUnderstanding:
    data = {
        "status": "ready",
        "intent": "list",
        "referenced_tables": ["public.customer"],
        "select_all_columns": ["public.customer"],
    }
    data.update(overrides)
    return QuestionUnderstanding.model_validate(data)


def _join_understanding() -> QuestionUnderstanding:
    return QuestionUnderstanding.model_validate(
        {
            "status": "ready",
            "intent": "aggregate",
            "metrics": [
                {
                    "name": "total sales",
                    "aggregation": "sum",
                    "field": {
                        "schema_name": "public",
                        "table": "orders",
                        "column": "total",
                    },
                    "alias": "total_sales",
                }
            ],
            "group_by": [
                {
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "name",
                    },
                    "alias": "customer_name",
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
                "start": "2025-01-01",
                "end": "2025-12-31",
                "granularity": "month",
            },
            "sort": [{"target": "total_sales", "direction": "desc"}],
            "limit": 10,
            "referenced_tables": ["public.customer", "public.orders"],
            "assumptions": ["Revenue is measured by orders.total."],
            "confidence": 0.9,
        }
    )


class FakeModel:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def invoke(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        if self.error is not None:
            raise self.error
        return self.response


class StrictFakeModel:
    """Fake model with no **kwargs -- proves fake-model compatibility."""

    def __init__(self, response):
        self.response = response
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        return self.response


def _sql_response(
    sql="SELECT public.customer.name FROM public.customer LIMIT %s",
    params=(10,),
):
    return json.dumps({"sql": sql, "params": list(params)})


def _content(message):
    return message["content"] if isinstance(message, dict) else message.content


def _system_text(messages):
    return _content(messages[0])


def _human_text(messages):
    return _content(messages[-1])


def _understanding_section(human: str) -> str:
    return human.split("QUESTION UNDERSTANDING:\n", 1)[1].split(
        "\n\nSELECTED SCHEMA:", 1
    )[0]


def _schema_section(human: str) -> str:
    return human.split("SELECTED SCHEMA:\n", 1)[1].split(
        "\n\nReturn only the JSON object now.", 1
    )[0]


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


# ---------------------------------------------------------------------------
# 1-7. Complete context, dialect, fingerprint/version, no slicing/truncation
# ---------------------------------------------------------------------------


def test_prompt_contains_original_question_and_current_message(inventory):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    original = "Show all customers located in Lahore."
    current = "Use the city column for location."
    history = (("Which column do you mean by location?", current),)

    messages = _build_prompt_messages(
        _config(),
        current,
        understanding,
        inventory,
        selection,
        original_question=original,
        clarification_history=history,
    )
    human = _human_text(messages)

    assert f"ORIGINAL QUESTION:\n{original}" in human
    assert f"CURRENT USER MESSAGE:\n{current}" in human

    original_section = human.split("ORIGINAL QUESTION:\n", 1)[1].split(
        "\n\n", 1
    )[0]
    assert original_section == original
    assert current not in original_section


def test_current_user_message_section_omitted_when_same_as_original(
    inventory,
):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    question = "Show all customers."

    messages = _build_prompt_messages(
        _config(), question, understanding, inventory, selection
    )
    human = _human_text(messages)

    assert f"ORIGINAL QUESTION:\n{question}" in human
    assert "CURRENT USER MESSAGE:" not in human


def test_prompt_contains_complete_clarification_history_without_truncation(
    inventory,
):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    long_question = "Which customer column should represent the customer? " + (
        "q" * 1500
    )
    long_answer = "Use the customer name column. " + ("a" * 1500)
    history = (
        ("Which period should the report cover?", "This year."),
        (long_question, long_answer),
        ("Which metric should be used?", "total spending."),
    )

    messages = _build_prompt_messages(
        _config(context_window=20000),
        "Show all customers.",
        understanding,
        inventory,
        selection,
        original_question="Show all customers.",
        clarification_history=history,
    )
    human = _human_text(messages)

    assert "PRIOR CLARIFICATION HISTORY:" in human
    for question, answer in history:
        assert question in human
        assert answer in human
    assert "[...truncated]" not in human
    assert "more omitted" not in human


def test_prompt_contains_complete_understanding_json(inventory):
    understanding = _join_understanding()
    selection = select_for_question_understanding(inventory, understanding)

    messages = _build_prompt_messages(
        _config(context_window=20000),
        "Total sales per customer in Lahore by month for 2025",
        understanding,
        inventory,
        selection,
    )
    human = _human_text(messages)

    expected = json.dumps(
        understanding.model_dump(mode="json"),
        separators=(",", ":"),
        ensure_ascii=True,
    )
    assert expected in human
    section = _understanding_section(human)
    assert json.loads(section) == understanding.model_dump(mode="json")
    assert "assumptions" in json.loads(section)


def test_prompt_contains_complete_selected_schema_matching_validator(
    inventory,
):
    understanding = _join_understanding()
    selection = select_for_question_understanding(inventory, understanding)

    messages = _build_prompt_messages(
        _config(context_window=20000),
        "Total sales per customer in Lahore by month for 2025",
        understanding,
        inventory,
        selection,
    )
    human = _human_text(messages)
    schema_section = _schema_section(human)

    assert "public.customer [table]" in schema_section
    assert "public.orders [table]" in schema_section
    assert "public.product" not in human

    assert "name:TEXT" in schema_section
    assert "city:TEXT" in schema_section
    assert "total:NUMERIC" in schema_section
    assert "created_at:TIMESTAMPTZ" in schema_section
    assert "pk(customer_id)" in schema_section
    assert "pk(order_id)" in schema_section
    assert (
        "public.orders.customer_id -> public.customer.customer_id"
        in schema_section
    )
    assert "customer_id:INTEGER!" in schema_section
    assert "order_id:INTEGER!" in schema_section
    assert (
        "customer_id->public.customer.customer_id" in schema_section
    )

    # Every column the deterministic validator allows must be rendered.
    allowed = _allowed_columns_by_table(inventory, selection)
    assert allowed
    for table_columns in allowed.values():
        for actual_column in table_columns.values():
            assert f"{actual_column}:" in schema_section

    assert "[more schema omitted]" not in schema_section
    assert "[...truncated]" not in schema_section


def _schema_table_block(schema_section, qualified_name):
    lines = schema_section.splitlines()
    start = next(
        index
        for index, line in enumerate(lines)
        if line.startswith(f"{qualified_name} [")
    )
    block = []
    for line in lines[start:]:
        if block and (
            line.startswith("public.") or line.startswith("Allowed relationships")
        ):
            break
        block.append(line)
    return block


def test_selected_schema_separates_projectable_and_join_only_columns(
    inventory,
):
    understanding = _join_understanding()
    selection = select_for_question_understanding(inventory, understanding)

    schema_section = _render_selected_schema(inventory, selection)

    customer_block = _schema_table_block(
        schema_section, "public.customer"
    )
    customer_projectable = next(
        line for line in customer_block if "projectable columns:" in line
    )
    customer_join_only = next(
        line for line in customer_block if "join-only PK/FK columns" in line
    )
    assert "name:TEXT" in customer_projectable
    assert "city:TEXT" in customer_projectable
    assert "customer_id:" not in customer_projectable
    assert "customer_id:INTEGER!" in customer_join_only
    assert "name:TEXT" not in customer_join_only

    orders_block = _schema_table_block(schema_section, "public.orders")
    orders_projectable = next(
        line for line in orders_block if "projectable columns:" in line
    )
    orders_join_only = next(
        line for line in orders_block if "join-only PK/FK columns" in line
    )
    assert "total:NUMERIC" in orders_projectable
    assert "created_at:TIMESTAMPTZ" in orders_projectable
    assert "customer_id:" not in orders_projectable
    assert "order_id:" not in orders_projectable
    assert "order_id:INTEGER!" in orders_join_only
    assert "customer_id:INTEGER" in orders_join_only
    assert "total:NUMERIC" not in orders_join_only

    legend = schema_section.splitlines()[0]
    assert (
        "JOIN-ONLY PK/FK columns are allowed ONLY in approved JOIN ON "
        "conditions" in legend
    )
    assert (
        "must NEVER appear in SELECT, WHERE, GROUP BY, ORDER BY, HAVING"
        in legend
    )


def test_sql_generation_prompt_restricts_join_only_columns(inventory):
    understanding = _join_understanding()
    selection = select_for_question_understanding(inventory, understanding)

    messages = _build_prompt_messages(
        _config(context_window=20000),
        "Total sales per customer in Lahore",
        understanding,
        inventory,
        selection,
    )
    system = _system_text(messages)
    schema_section = _schema_section(_human_text(messages))

    assert (
        'Columns listed under "projectable columns" may be used in SELECT, '
        "WHERE, GROUP BY, ORDER BY, HAVING"
        in system
    )
    assert (
        'Columns listed under "join-only columns" are join-only PK/FK '
        "columns: they are allowed ONLY in approved JOIN ON conditions"
        in system
    )
    assert (
        "must NEVER appear in SELECT, WHERE, GROUP BY, ORDER BY, HAVING, "
        "or any other ordinary query clause"
        in system
    )
    assert (
        "Use join-only columns ONLY in these approved JOIN ON conditions, "
        "never in ordinary query clauses."
        in system
    )
    assert "join-only PK/FK columns (approved JOIN ON conditions ONLY;" in (
        schema_section
    )
    assert (
        "forbidden in SELECT, WHERE, GROUP BY, ORDER BY, HAVING, or any "
        "other ordinary query clause"
        in schema_section
    )


def test_selected_join_key_columns_are_prompted_as_projectable(inventory):
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "ready",
            "intent": "list",
            "metrics": [
                {
                    "name": "customer id",
                    "aggregation": "none",
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "customer_id",
                    },
                },
                {
                    "name": "order customer id",
                    "aggregation": "none",
                    "field": {
                        "schema_name": "public",
                        "table": "orders",
                        "column": "customer_id",
                    },
                },
                {
                    "name": "order total",
                    "aggregation": "none",
                    "field": {
                        "schema_name": "public",
                        "table": "orders",
                        "column": "total",
                    },
                },
            ],
            "referenced_tables": ["public.customer", "public.orders"],
        }
    )
    selection = select_for_question_understanding(inventory, understanding)

    schema_section = _render_selected_schema(inventory, selection)

    customer_block = _schema_table_block(
        schema_section, "public.customer"
    )
    customer_projectable = next(
        line for line in customer_block if "projectable columns:" in line
    )
    customer_join_only = next(
        line for line in customer_block if "join-only PK/FK columns" in line
    )
    assert "customer_id:INTEGER!" in customer_projectable
    assert "customer_id:" not in customer_join_only

    orders_block = _schema_table_block(schema_section, "public.orders")
    orders_projectable = next(
        line for line in orders_block if "projectable columns:" in line
    )
    orders_join_only = next(
        line for line in orders_block if "join-only PK/FK columns" in line
    )
    assert "customer_id:INTEGER" in orders_projectable
    assert "total:NUMERIC" in orders_projectable
    assert "order_id:INTEGER!" in orders_join_only
    assert "customer_id:" not in orders_join_only


def test_prompt_contains_dialect_fingerprint_and_version(inventory):
    understanding = _join_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    messages = _build_prompt_messages(
        _config(context_window=20000),
        "Total sales per customer",
        understanding,
        inventory,
        selection,
    )
    human = _human_text(messages)
    system = _system_text(messages)

    assert "PostgreSQL" in system
    assert "DIALECT:\nPostgreSQL" in human
    assert f"SCHEMA FINGERPRINT: {inventory.fingerprint}" in human
    assert f"SCHEMA VERSION: {inventory.schema_version}" in human


def test_understanding_json_is_not_sliced_when_it_fits(inventory):
    long_raw_text = "filter fragment " + ("z" * 480)
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "ready",
            "intent": "list",
            "referenced_tables": ["public.customer"],
            "select_all_columns": ["public.customer"],
            "filters": [
                {
                    "field": {
                        "schema_name": "public",
                        "table": "customer",
                        "column": "city",
                    },
                    "operator": "eq",
                    "value": "Lahore",
                    "raw_text": long_raw_text,
                }
            ],
        }
    )
    selection = select_for_question_understanding(inventory, understanding)

    messages = _build_prompt_messages(
        _config(context_window=20000),
        "Customers in Lahore",
        understanding,
        inventory,
        selection,
    )
    human = _human_text(messages)
    section = _understanding_section(human)

    assert long_raw_text in section
    assert json.loads(section) == understanding.model_dump(mode="json")
    assert "[...truncated]" not in human


def test_schema_rendering_raises_instead_of_truncating(inventory):
    understanding = _join_understanding()
    selection = select_for_question_understanding(inventory, understanding)

    with pytest.raises(SqlGenerationPromptBudgetError):
        _render_selected_schema(inventory, selection, budget=10)


def test_compact_understanding_omits_only_safe_defaults_and_advisory():
    understanding = _list_understanding(confidence=0.9)

    compact = json.loads(_compact_understanding_json(understanding))

    assert compact["status"] == "ready"
    assert compact["intent"] == "list"
    assert compact["referenced_tables"] == ["public.customer"]
    assert compact["select_all_columns"] == ["public.customer"]
    assert "confidence" not in compact
    assert "metrics" not in compact
    assert "filters" not in compact
    assert "ambiguities" not in compact


# ---------------------------------------------------------------------------
# 8. Prompt budget overflow is controlled and precedes model invocation
# ---------------------------------------------------------------------------


def test_prompt_budget_overflow_raises_before_model_invocation(
    inventory, monkeypatch
):
    understanding = _join_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    history = (
        ("Which period should the report cover?", "This year. " + "a" * 1500),
        ("Which city should be used?", "Lahore. " + "b" * 1500),
    )
    calls = {"model": 0}

    def forbidden_get_chat_model(config):
        calls["model"] += 1
        raise AssertionError(
            "model must not be loaded when the prompt exceeds budget"
        )

    monkeypatch.setattr(
        generation_service, "get_chat_model", forbidden_get_chat_model
    )

    with pytest.raises(SqlGenerationPromptBudgetError) as exc_info:
        generate_sql(
            "Total sales per customer by month",
            understanding,
            inventory,
            selection,
            config=_config(context_window=512),
            original_question="Show total sales per customer.",
            clarification_history=history,
        )

    assert calls["model"] == 0
    message = str(exc_info.value)
    assert "does not fit" in message
    assert "This year." not in message


def test_oversized_understanding_raises_budget_error_without_slicing(
    inventory, monkeypatch
):
    filters = [
        {
            "field": {
                "schema_name": "public",
                "table": "customer",
                "column": "city",
            },
            "operator": "eq",
            "value": f"value-{index}",
            "raw_text": ("r" * 500),
        }
        for index in range(20)
    ]
    understanding = QuestionUnderstanding.model_validate(
        {
            "status": "ready",
            "intent": "list",
            "referenced_tables": ["public.customer"],
            "select_all_columns": ["public.customer"],
            "filters": filters,
        }
    )
    selection = select_for_question_understanding(inventory, understanding)
    calls = {"model": 0}

    def forbidden_get_chat_model(config):
        calls["model"] += 1
        raise AssertionError("model must not be loaded on budget overflow")

    monkeypatch.setattr(
        generation_service, "get_chat_model", forbidden_get_chat_model
    )

    with pytest.raises(SqlGenerationPromptBudgetError):
        generate_sql(
            "Customers matching these filters",
            understanding,
            inventory,
            selection,
            config=_config(context_window=4096),
        )
    assert calls["model"] == 0


# ---------------------------------------------------------------------------
# 9-10. Grammar-constrained invocation and fake-model compatibility
# ---------------------------------------------------------------------------


def test_grammar_constrained_invocation_when_supported(inventory, monkeypatch):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    grammar = object()
    monkeypatch.setattr(
        generation_service, "_grammar_for_model", lambda model: grammar
    )
    fake = FakeModel(_sql_response())
    monkeypatch.setattr(
        generation_service, "get_chat_model", lambda config: fake
    )

    result = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=_config(),
    )

    assert result.candidate is not None
    assert result.validation.status == "pending"
    assert len(fake.calls) == 1
    _messages, kwargs = fake.calls[0]
    assert kwargs == {"grammar": grammar}


def test_fake_model_without_grammar_kwarg_is_supported(inventory, monkeypatch):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    fake = StrictFakeModel(_sql_response())
    monkeypatch.setattr(
        generation_service, "get_chat_model", lambda config: fake
    )

    result = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=_config(),
    )

    assert result.candidate is not None
    assert result.candidate.sql == (
        "SELECT public.customer.name FROM public.customer LIMIT %s"
    )
    assert result.candidate.params == [10]
    assert result.validation.status == "pending"
    assert len(fake.calls) == 1


def test_grammar_for_model_requires_real_chatllamacpp(monkeypatch):
    class ChatLlamaCpp:
        pass

    # Plain fake class: module is not langchain_community.
    assert _grammar_for_model(ChatLlamaCpp()) is None


def test_grammar_for_model_uses_compiled_sql_grammar_for_real_stack(
    monkeypatch,
):
    class ChatLlamaCpp:
        pass

    ChatLlamaCpp.__name__ = "ChatLlamaCpp"
    ChatLlamaCpp.__module__ = "langchain_community.chat_models.llama_cpp"
    sentinel = object()
    monkeypatch.setattr(
        generation_service, "_compiled_sql_grammar", lambda: sentinel
    )

    assert _grammar_for_model(ChatLlamaCpp()) is sentinel


# ---------------------------------------------------------------------------
# 11-14. Strict JSON parsing: malformed, multiple, extra keys, empty SQL
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        "SELECT public.customer.name FROM public.customer LIMIT 10",
        "",
        '{"sql": "SELECT 1 LIMIT 1", "params": []',
        'Here is the SQL: {"sql": "SELECT 1 LIMIT 1", "params": []}',
        '{"sql": "SELECT 1 LIMIT 1", "params": []} trailing prose',
        (
            '{"sql": "SELECT 1 LIMIT 1", "params": []}'
            '{"sql": "SELECT 2 LIMIT 1", "params": []}'
        ),
        '{"sql": "SELECT 1 LIMIT 1", "params": [], "explanation": "extra"}',
        '{"sql": "   ", "params": []}',
        '{"params": []}',
        "[]",
        '{"sql": "SELECT 1 LIMIT 1", "params": [NaN]}',
    ],
)
def test_invalid_model_outputs_are_rejected_safely(
    inventory, monkeypatch, response
):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    fake = FakeModel(response)
    monkeypatch.setattr(
        generation_service, "get_chat_model", lambda config: fake
    )

    result = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=_config(),
    )

    assert result.candidate is None
    assert result.validated_sql is None
    assert result.validation.status == "pending"
    assert result.error_message == (
        "The local model returned output that does not match the "
        "expected format. Please try again."
    )
    if response:
        assert response not in (result.error_message or "")


def test_single_fenced_json_object_is_accepted(inventory, monkeypatch):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    fenced = "```json\n" + _sql_response() + "\n```"
    fake = StrictFakeModel(fenced)
    monkeypatch.setattr(
        generation_service, "get_chat_model", lambda config: fake
    )

    result = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=_config(),
    )

    assert result.candidate is not None
    assert result.candidate.params == [10]


# ---------------------------------------------------------------------------
# 15. Model unavailable, inference failure, invalid config
# ---------------------------------------------------------------------------


def test_model_unavailable_returns_safe_failure(inventory, monkeypatch):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    message = (
        "Local LLM model path 'missing.gguf' does not exist. Place a .gguf "
        "file in backend/model/ or set LOCAL_LLM_MODEL_PATH."
    )

    def unavailable(config):
        raise LocalLLMUnavailableError(message)

    monkeypatch.setattr(generation_service, "get_chat_model", unavailable)

    result = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=_config(),
    )

    assert result.candidate is None
    assert result.validated_sql is None
    assert result.error_message == message
    assert result.validation.status == "pending"


def test_inference_failure_returns_safe_failure_without_raw_error(
    inventory, monkeypatch
):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    fake = FakeModel(error=RuntimeError("raw secret prompt dump"))
    monkeypatch.setattr(
        generation_service, "get_chat_model", lambda config: fake
    )

    result = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=_config(),
    )

    assert result.candidate is None
    assert result.error_message == (
        "The local model could not generate a response. Please try again."
    )
    assert "raw secret" not in result.error_message
    assert "prompt" not in result.error_message


def test_invalid_config_returns_safe_failure(inventory, monkeypatch):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)

    def bad_config():
        raise ValueError("bad config secret")

    monkeypatch.setattr(generation_service, "load_config", bad_config)

    result = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=None,
    )

    assert result.candidate is None
    assert result.error_message == (
        "The local model is not configured correctly."
    )
    assert "secret" not in result.error_message


# ---------------------------------------------------------------------------
# 16. Cached model reuse
# ---------------------------------------------------------------------------


def test_generate_sql_uses_cached_loader_with_same_config(
    inventory, monkeypatch
):
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    config = _config()
    fake = FakeModel(_sql_response())
    seen = []

    def fake_get_chat_model(received_config):
        seen.append(received_config)
        return fake

    monkeypatch.setattr(
        generation_service, "get_chat_model", fake_get_chat_model
    )

    first = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=config,
    )
    second = generate_sql(
        "Show all customers",
        understanding,
        inventory,
        selection,
        config=config,
    )

    assert first.candidate is not None
    assert second.candidate is not None
    assert seen == [config, config]
    assert len(fake.calls) == 2


def test_loader_reuses_cached_model_for_equal_config(monkeypatch):
    import langchain_community.chat_models as chat_models

    created = []

    class FakeChatLlamaCpp:
        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr(chat_models, "ChatLlamaCpp", FakeChatLlamaCpp)
    monkeypatch.setattr(
        model_loader, "resolve_model_path", lambda config: Path("dummy.gguf")
    )
    model_loader.reset_chat_model()
    try:
        first = model_loader.get_chat_model(
            LocalLLMConfig(model_path=Path("dummy.gguf"))
        )
        second = model_loader.get_chat_model(
            LocalLLMConfig(model_path=Path("dummy.gguf"))
        )
        assert first is second
        assert len(created) == 1
    finally:
        model_loader.reset_chat_model()


# ---------------------------------------------------------------------------
# 17. Same inventory snapshot reused across understanding/generation/validation
# ---------------------------------------------------------------------------


def test_understand_question_returns_shared_inventory_and_clarification_context(
    inventory, monkeypatch
):
    user_id = uuid.uuid4()
    company_id = uuid.uuid4()
    conversation_id = uuid.uuid4()
    current_message_id = uuid.uuid4()
    original_question = "Show all customers in Lahore."
    current_message = "Use the city column."
    loads = {"count": 0}

    def fake_load_inventory(*args, **kwargs):
        loads["count"] += 1
        return inventory

    fake_conversation = SimpleNamespace(
        database_connection_id=inventory.connection_id,
        schema_fingerprint=inventory.fingerprint,
    )
    previous = QuestionUnderstanding.model_validate(
        {
            "status": "clarification_required",
            "intent": "list",
            "ambiguities": [
                {
                    "kind": "ambiguous_column",
                    "question": "Which column do you mean?",
                    "blocking": True,
                }
            ],
        }
    )
    clarification_context = ClarificationContext(
        active=True,
        current_user_message_id=current_message_id,
        current_user_message_content=current_message,
        original_user_message_id=uuid.uuid4(),
        original_question=original_question,
        completed_pairs=(
            ClarificationExchange(
                question="Which period should the report cover?",
                answer="This year.",
                assistant_message_id=uuid.uuid4(),
                user_message_id=uuid.uuid4(),
            ),
        ),
        pending_assistant_message_id=uuid.uuid4(),
        pending_question="Which column do you mean by location?",
        previous_understanding=previous,
        chain_id=uuid.uuid4(),
    )
    understanding_json = json.dumps(
        {
            "status": "ready",
            "intent": "list",
            "referenced_tables": ["public.customer"],
            "select_all_columns": ["public.customer"],
            "clarification_transition": "continue",
        }
    )
    fake_model = StrictFakeModel(understanding_json)

    monkeypatch.setattr(
        understanding_service,
        "get_conversation",
        lambda *args, **kwargs: fake_conversation,
    )
    monkeypatch.setattr(
        understanding_service, "load_schema_inventory", fake_load_inventory
    )
    monkeypatch.setattr(
        understanding_service,
        "get_context_window",
        lambda db, conversation: ConversationContext(
            summary=None, summary_up_to_message_id=None, messages=[]
        ),
    )
    monkeypatch.setattr(
        understanding_service,
        "reconstruct_clarification_context",
        lambda *args, **kwargs: clarification_context,
    )
    monkeypatch.setattr(
        understanding_service, "load_config", lambda: _config()
    )
    monkeypatch.setattr(
        understanding_service,
        "get_chat_model",
        lambda config: fake_model,
    )

    result = understand_question(
        None,
        user_id=user_id,
        company_id=company_id,
        conversation_id=conversation_id,
        question=current_message,
        current_user_message_id=current_message_id,
    )

    assert loads["count"] == 1
    assert result.inventory is inventory
    assert result.original_question == original_question
    assert result.clarification_history == (
        ("Which period should the report cover?", "This year."),
        ("Which column do you mean by location?", current_message),
    )
    assert result.status == "ready"
    assert result.selection.inventory_fingerprint == inventory.fingerprint


def test_endpoint_reuses_understanding_inventory_and_forwards_context(
    client, signup_and_login, inventory, monkeypatch
):
    company_id, conversation_id = _create_conversation(
        client, signup_and_login
    )
    understanding = _list_understanding()
    selection = select_for_question_understanding(inventory, understanding)
    original = "Show all customers in Lahore."
    history = (("Which column do you mean by location?", original),)
    result = QuestionUnderstandingResult(
        understanding=understanding,
        selection=selection,
        inventory=inventory,
        original_question=original,
        clarification_history=history,
    )

    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT %s",
        params=[10],
    )
    generated_result = SqlGenerationResult(candidate=candidate)
    validated_result = SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(status="validated"),
    )
    captured = {}

    monkeypatch.setattr(
        conversations_api,
        "understand_question",
        lambda *args, **kwargs: result,
    )
    monkeypatch.setattr(
        conversations_api, "load_config", lambda: _config()
    )

    def fake_generate_sql(**kwargs):
        captured["generate"] = kwargs
        return generated_result

    def fake_validate(
        result_arg, inventory_arg, selection_arg, understanding=None
    ):
        captured["validate"] = (
            result_arg,
            inventory_arg,
            selection_arg,
            understanding,
        )
        return validated_result

    def forbidden(*args, **kwargs):
        raise AssertionError(
            "schema reload, customer connection, or SQL execution is forbidden"
        )

    monkeypatch.setattr(conversations_api, "generate_sql", fake_generate_sql)
    monkeypatch.setattr(
        conversations_api, "validate_generation_result", fake_validate
    )
    monkeypatch.setattr(
        schema_selector_service, "load_schema_inventory", forbidden
    )
    monkeypatch.setattr(conversations_api, "execute_read_only", forbidden)
    monkeypatch.setattr(
        conversations_api, "get_authorized_database_connection", forbidden
    )

    response = client.post(
        f"{COMPANIES}{company_id}/conversations/{conversation_id}/messages",
        json={"content": original},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["validation_status"] == "validated"
    assert body["execution_status"] == "not_executed"
    assert body["query_result"] is None
    assert conversations_api._SQL_EXECUTION_ENABLED is False

    assert captured["generate"]["inventory"] is inventory
    assert captured["generate"]["selection"] is selection
    assert captured["generate"]["original_question"] == original
    assert captured["generate"]["clarification_history"] == history
    assert captured["validate"][0] is generated_result
    assert captured["validate"][1] is inventory
    assert captured["validate"][2] is selection
    assert captured["validate"][3] is understanding


# ---------------------------------------------------------------------------
# Preconditions and SQL execution remains disabled
# ---------------------------------------------------------------------------


def test_precondition_failures_are_rejected(inventory):
    selection = select_for_question_understanding(
        inventory, _list_understanding()
    )
    ready = _list_understanding()
    clarification = QuestionUnderstanding.model_validate(
        {
            "status": "clarification_required",
            "intent": "list",
            "ambiguities": [
                {
                    "kind": "ambiguous_column",
                    "question": "Which column?",
                    "blocking": True,
                }
            ],
        }
    )
    incomplete_selection = schema_selector_service.SchemaSelectionResult(
        inventory_fingerprint=inventory.fingerprint,
        selected_tables=selection.selected_tables,
        selected_columns=selection.selected_columns,
        relevant_relationships=selection.relevant_relationships,
        unmatched_terms=("ghost",),
        ambiguous_matches=(),
    )
    mismatched_selection = schema_selector_service.SchemaSelectionResult(
        inventory_fingerprint="different-fingerprint",
        selected_tables=selection.selected_tables,
        selected_columns=selection.selected_columns,
        relevant_relationships=selection.relevant_relationships,
        unmatched_terms=(),
        ambiguous_matches=(),
    )

    with pytest.raises(SqlGenerationError):
        generate_sql(
            "Show all customers",
            clarification,
            inventory,
            selection,
            config=_config(),
        )
    with pytest.raises(SqlGenerationError):
        generate_sql(
            "Show all customers",
            ready,
            inventory,
            incomplete_selection,
            config=_config(),
        )
    with pytest.raises(SchemaSelectionMismatchError):
        generate_sql(
            "Show all customers",
            ready,
            inventory,
            mismatched_selection,
            config=_config(),
        )


def test_sql_execution_remains_disabled():
    assert conversations_api._SQL_EXECUTION_ENABLED is False
