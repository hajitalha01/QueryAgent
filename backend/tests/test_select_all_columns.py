"""
Focused regression tests for explicit select-all-columns support (Phase 4).

Pure unit tests: synthetic schema inventory only -- no PostgreSQL, no LLM,
no network and no filesystem database.
"""

import json
import uuid

import pytest
from pydantic import ValidationError

from app.schemas.question_understanding import QuestionUnderstanding
from app.schemas.sql_generation import GeneratedSql
from app.services.question_understanding_service import (
    _INSTRUCTIONS as UNDERSTANDING_INSTRUCTIONS,
    _parse_understanding,
    _reconcile,
)
from app.services.schema_selector_service import (
    build_schema_inventory_from_metadata,
    select_for_question_understanding,
)
from app.services.sql_generation_service import (
    _INSTRUCTIONS as SQL_GENERATION_INSTRUCTIONS,
    _render_selected_schema,
)
from app.services.sql_validation_service import validate_generated_sql_structurally

CUSTOMER_COLUMNS = ["customer_id", "name", "email", "city", "created_at"]
PRODUCT_COLUMNS = ["product_id", "name", "sku", "price"]
ORDER_COLUMNS = ["order_id", "customer_id", "total", "created_at"]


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
        fingerprint="select-all-test-fingerprint",
        schema_version=1,
        last_introspected_at=None,
    )


def _understanding(**overrides):
    data = {"status": "ready", "intent": "list"}
    data.update(overrides)
    return QuestionUnderstanding.model_validate(data)


def _selected_columns_for(selection, table):
    return sorted(
        reference.column
        for reference in selection.selected_columns
        if reference.table == table
    )


def test_select_all_columns_defaults_to_empty():
    understanding = QuestionUnderstanding(status="ready", intent="list")
    assert understanding.select_all_columns == []


@pytest.mark.parametrize(
    "bad_value",
    [
        ["customer"],
        ["public.customer.id"],
        ["public."],
        [".customer"],
    ],
)
def test_select_all_columns_requires_fully_qualified_table(bad_value):
    with pytest.raises(ValidationError):
        QuestionUnderstanding.model_validate(
            {
                "status": "ready",
                "intent": "list",
                "select_all_columns": bad_value,
            }
        )


def test_show_all_customers_expands_all_customer_columns(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer"],
        select_all_columns=["public.customer"],
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert selection.selected_tables == ("public.customer",)
    assert _selected_columns_for(selection, "customer") == sorted(
        CUSTOMER_COLUMNS
    )
    assert {ref.table for ref in selection.selected_columns} == {"customer"}
    assert selection.is_complete


def test_show_all_products_expands_all_product_columns(inventory):
    understanding = _understanding(
        referenced_tables=["public.product"],
        select_all_columns=["public.product"],
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert _selected_columns_for(selection, "product") == sorted(
        PRODUCT_COLUMNS
    )
    assert selection.is_complete


def test_explicit_columns_take_priority_over_select_all_columns(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer"],
        # Even if the untrusted model erroneously populates both, explicit
        # requested output columns win and prevent all-column expansion.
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
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert _selected_columns_for(selection, "customer") == ["email", "name"]
    assert selection.is_complete


def test_explicit_columns_without_select_all_columns(inventory):
    understanding = _understanding(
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
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert _selected_columns_for(selection, "customer") == ["email", "name"]
    assert selection.is_complete


def test_count_intent_does_not_expand_even_when_field_is_set(inventory):
    understanding = _understanding(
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
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert _selected_columns_for(selection, "customer") == ["customer_id"]
    assert selection.is_complete


def test_filter_does_not_block_select_all_expansion(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer"],
        select_all_columns=["public.customer"],
        filters=[
            {
                "field": {
                    "schema_name": "public",
                    "table": "customer",
                    "column": "city",
                },
                "operator": "eq",
                "value": "Lahore",
            }
        ],
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert _selected_columns_for(selection, "customer") == sorted(
        CUSTOMER_COLUMNS
    )
    assert "city" in _selected_columns_for(selection, "customer")
    assert selection.is_complete


def test_sort_and_limit_do_not_block_select_all_expansion(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer"],
        select_all_columns=["public.customer"],
        sort=[{"target": "public.customer.created_at", "direction": "desc"}],
        limit=10,
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert _selected_columns_for(selection, "customer") == sorted(
        CUSTOMER_COLUMNS
    )
    assert selection.is_complete


def test_select_all_columns_does_not_expand_connected_tables(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer", "public.orders"],
        # Only customer is genuinely requested as whole rows; orders is only
        # referenced/connected and must not be auto-expanded.
        select_all_columns=["public.customer"],
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert _selected_columns_for(selection, "customer") == sorted(
        CUSTOMER_COLUMNS
    )
    assert _selected_columns_for(selection, "orders") == []
    assert {ref.table for ref in selection.selected_columns} == {"customer"}
    assert "public.orders" in selection.selected_tables
    assert len(selection.relevant_relationships) == 1
    assert selection.is_complete


def test_select_all_columns_expands_multiple_genuinely_requested_tables(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer", "public.orders"],
        select_all_columns=["public.customer", "public.orders"],
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert _selected_columns_for(selection, "customer") == sorted(
        CUSTOMER_COLUMNS
    )
    assert _selected_columns_for(selection, "orders") == sorted(ORDER_COLUMNS)
    assert {ref.table for ref in selection.selected_columns} == {
        "customer",
        "orders",
    }
    assert selection.is_complete


def test_unknown_select_all_table_is_flagged(inventory):
    understanding = _understanding(
        select_all_columns=["public.missing_table"],
    )
    selection = select_for_question_understanding(inventory, understanding)

    assert "public.missing_table" in selection.unmatched_terms
    assert not selection.is_complete


def test_parse_understanding_parses_select_all_columns():
    payload = json.dumps(
        {
            "status": "ready",
            "intent": "list",
            "referenced_tables": ["public.customer"],
            "select_all_columns": ["public.customer"],
        }
    )
    parsed = _parse_understanding(payload)

    assert parsed.select_all_columns == ["public.customer"]


def test_reconcile_canonicalizes_select_all_columns(inventory):
    understanding = _understanding(
        referenced_tables=["PUBLIC.CUSTOMER"],
        select_all_columns=["PUBLIC.CUSTOMER"],
    )
    selection = select_for_question_understanding(inventory, understanding)
    reconciled = _reconcile(inventory, understanding, selection)

    assert reconciled.referenced_tables == ["public.customer"]
    assert reconciled.select_all_columns == ["public.customer"]


def test_validation_still_rejects_select_star_when_all_columns_selected(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer"],
        select_all_columns=["public.customer"],
    )
    selection = select_for_question_understanding(inventory, understanding)

    result = validate_generated_sql_structurally(
        GeneratedSql(sql="SELECT * FROM public.customer LIMIT %s", params=[10]),
        inventory,
        selection,
    )

    assert result.validation.status == "rejected"
    assert "select_star" in {issue.code for issue in result.validation.issues}
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"


def test_validation_accepts_explicit_columns_when_all_selected(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer"],
        select_all_columns=["public.customer"],
    )
    selection = select_for_question_understanding(inventory, understanding)

    sql = (
        "SELECT public.customer.customer_id, public.customer.name, "
        "public.customer.email, public.customer.city, "
        "public.customer.created_at FROM public.customer LIMIT %s"
    )
    result = validate_generated_sql_structurally(
        GeneratedSql(sql=sql, params=[100]), inventory, selection
    )

    assert result.validation.status == "validated"
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False
    assert result.validated_sql is None


def test_generation_prompt_lists_all_selected_columns(inventory):
    understanding = _understanding(
        referenced_tables=["public.customer"],
        select_all_columns=["public.customer"],
    )
    selection = select_for_question_understanding(inventory, understanding)

    rendered = _render_selected_schema(inventory, selection, budget=10000)

    for column in CUSTOMER_COLUMNS:
        assert column in rendered
    assert "select_all_columns" in SQL_GENERATION_INSTRUCTIONS
    assert "never SELECT *" in SQL_GENERATION_INSTRUCTIONS


def test_understanding_instructions_cover_select_all_columns():
    assert '"select_all_columns"' in UNDERSTANDING_INSTRUCTIONS
    assert "select_all_columns" in UNDERSTANDING_INSTRUCTIONS
    assert "whole rows" in UNDERSTANDING_INSTRUCTIONS
