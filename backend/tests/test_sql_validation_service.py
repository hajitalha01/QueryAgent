"""
Phase C2.1 focused tests for SQL validation critical fixes B1 and B3.

Pure unit tests: synthetic schema inventory and SQLGlot parsing only.
No PostgreSQL, no LLM, no network and no SQL execution.
"""

import logging
import uuid

import pytest
from pydantic import ValidationError
from psycopg import ProgrammingError
from psycopg._queries import _query2pg_nocache

from app.schemas.question_understanding import (
    FieldReference,
    QuestionUnderstanding,
)
from app.schemas.sql_generation import (
    GeneratedSql,
    SqlGenerationResult,
    SqlValidationResult,
    ValidatedSql,
)
from app.services import sql_validation_service
from app.services.schema_selector_service import (
    SchemaSelectionResult,
    build_schema_inventory_from_metadata,
)
from app.services.sql_validation_service import (
    SqlValidationError,
    validate_generated_sql,
    validate_generated_sql_structurally,
    validate_generation_result,
)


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
                            {
                                "name": "Name",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 6,
                            },
                            {
                                "name": "a--b",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 7,
                            },
                            {
                                "name": "a/*b",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 8,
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
                            {
                                "name": "name",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 5,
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
                    {
                        "schema": "public",
                        "name": "Customer",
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
                                "name": "Name",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 3,
                            },
                        ],
                        "primary_key": {
                            "name": "Customer_pkey",
                            "columns": ["customer_id"],
                        },
                        "foreign_keys": [],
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
        fingerprint="c2-1-validation-test-fingerprint",
        schema_version=1,
        last_introspected_at=None,
    )


@pytest.fixture
def selection(inventory):
    return SchemaSelectionResult(
        inventory_fingerprint=inventory.fingerprint,
        selected_tables=("public.customer", "public.orders"),
        selected_columns=(
            FieldReference(
                schema_name="public", table="customer", column="name"
            ),
            FieldReference(
                schema_name="public", table="customer", column="city"
            ),
            FieldReference(
                schema_name="public", table="orders", column="total"
            ),
        ),
        relevant_relationships=inventory.relationships,
        unmatched_terms=(),
        ambiguous_matches=(),
    )


@pytest.fixture
def case_selection(inventory):
    return SchemaSelectionResult(
        inventory_fingerprint=inventory.fingerprint,
        selected_tables=("public.customer", "public.Customer", "public.orders"),
        selected_columns=(
            FieldReference(
                schema_name="public", table="customer", column="name"
            ),
            FieldReference(
                schema_name="public", table="customer", column="Name"
            ),
            FieldReference(
                schema_name="public", table="customer", column="city"
            ),
            FieldReference(
                schema_name="public", table="customer", column="a--b"
            ),
            FieldReference(
                schema_name="public", table="customer", column="a/*b"
            ),
            FieldReference(
                schema_name="public", table="orders", column="name"
            ),
            FieldReference(
                schema_name="public", table="orders", column="total"
            ),
            FieldReference(
                schema_name="public", table="Customer", column="name"
            ),
            FieldReference(
                schema_name="public", table="Customer", column="Name"
            ),
        ),
        relevant_relationships=inventory.relationships,
        unmatched_terms=(),
        ambiguous_matches=(),
    )


def _validate(inventory, selection, sql, params=None):
    return validate_generated_sql_structurally(
        GeneratedSql(sql=sql, params=params or []), inventory, selection
    )


def _validate_unchecked(inventory, selection, sql, params):
    candidate = GeneratedSql.model_construct(sql=sql, params=params)
    return validate_generated_sql_structurally(candidate, inventory, selection)


def _issue_codes(result):
    return {issue.code for issue in result.validation.issues}


@pytest.mark.parametrize(
    "sql,params",
    [
        (
            "SELECT public.customer.name AS email, email "
            "FROM public.customer LIMIT %s",
            [10],
        ),
        (
            "SELECT 1 AS email, email FROM public.customer LIMIT %s",
            [10],
        ),
        (
            "SELECT public.customer.name AS email FROM public.customer "
            "WHERE email IS NOT NULL LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name AS email, COUNT(*) "
            "FROM public.customer GROUP BY public.customer.name "
            "HAVING email IS NOT NULL LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name AS email, public.orders.total "
            "FROM public.customer JOIN public.orders ON "
            "public.orders.customer_id = public.customer.customer_id "
            "AND email = 'x' LIMIT 10",
            [],
        ),
        (
            "SELECT DISTINCT ON (email) public.customer.name AS email "
            "FROM public.customer LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name AS email, COUNT(*) "
            "FROM public.customer GROUP BY email LIMIT 10",
            [],
        ),
    ],
)
def test_output_alias_cannot_authorize_unselected_physical_column(
    inventory, selection, sql, params
):
    result = _validate(inventory, selection, sql, params)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unknown_column" in _issue_codes(result)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT public.customer.name AS email FROM public.customer "
        "ORDER BY email LIMIT 10",
        "SELECT public.customer.name AS display_name FROM public.customer "
        "ORDER BY display_name LIMIT 10",
        "SELECT public.customer.city AS c, COUNT(*) FROM public.customer "
        "GROUP BY c LIMIT 10",
    ],
)
def test_output_alias_is_allowed_in_order_by_and_group_by(
    inventory, selection, sql
):
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT public.customer.name AS x, public.customer.city AS x "
        "FROM public.customer ORDER BY x LIMIT 10",
        "SELECT public.customer.name AS x, public.customer.city AS x "
        "FROM public.customer GROUP BY x LIMIT 10",
    ],
)
def test_duplicate_output_aliases_are_rejected_when_referenced(
    inventory, selection, sql
):
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "ambiguous_column" in _issue_codes(result)


@pytest.mark.parametrize(
    "locking_clause",
    [
        "FOR UPDATE",
        "FOR SHARE",
        "FOR UPDATE OF public.customer",
        "FOR UPDATE NOWAIT",
        "FOR UPDATE SKIP LOCKED",
        "FOR SHARE OF public.customer NOWAIT",
    ],
)
def test_supported_locking_clauses_are_rejected(
    inventory, selection, locking_clause
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"LIMIT 10 {locking_clause}"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unsupported_construct" in _issue_codes(result)


@pytest.mark.parametrize(
    "locking_clause",
    [
        "FOR NO KEY UPDATE",
        "FOR KEY SHARE",
        "FOR KEY SHARE SKIP LOCKED",
    ],
)
def test_parser_unsupported_locking_clauses_are_still_rejected(
    inventory, selection, locking_clause
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"LIMIT 10 {locking_clause}"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "parse_error" in _issue_codes(result)


def test_ordinary_select_without_locking_clause_remains_valid(
    inventory, selection
):
    result = _validate(
        inventory,
        selection,
        "SELECT public.customer.name FROM public.customer LIMIT 10",
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


# ---------------------------------------------------------------------------
# C2.2 B5: Psycopg placeholder compatibility
# ---------------------------------------------------------------------------


def test_psycopg_installed_placeholder_behavior_matches_validator_contract():
    """Confirm the installed Psycopg behavior our validator models (no DB)."""
    converted = _query2pg_nocache(
        b"SELECT public.customer.name WHERE public.customer.name = '%s'",
        "utf-8",
    )[0]
    assert converted == (
        b"SELECT public.customer.name WHERE public.customer.name = '$1'"
    )

    escaped = _query2pg_nocache(
        b"SELECT public.customer.name WHERE public.customer.name LIKE '%%'",
        "utf-8",
    )[0]
    assert escaped == (
        b"SELECT public.customer.name WHERE public.customer.name LIKE '%'"
    )

    with pytest.raises(ProgrammingError):
        _query2pg_nocache(
            b"SELECT public.customer.name WHERE public.customer.name LIKE '%'",
            "utf-8",
        )


@pytest.mark.parametrize(
    "sql,params",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = %s LIMIT 10",
            ["Alice"],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = %s AND public.customer.city = %s "
            "LIMIT %s",
            ["Alice", "Lahore", 10],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name IN (%s, %s) LIMIT 10",
            ["Alice", "Bob"],
        ),
    ],
)
def test_supported_positional_placeholders_validate(
    inventory, selection, sql, params
):
    result = _validate(inventory, selection, sql, params)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql,params",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = %s LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name FROM public.customer LIMIT 10",
            ["Alice"],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = %s LIMIT 10",
            ["Alice", "Bob"],
        ),
    ],
)
def test_placeholder_parameter_count_mismatch_is_rejected(
    inventory, selection, sql, params
):
    result = _validate(inventory, selection, sql, params)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "parameter_count_mismatch" in _issue_codes(result)


@pytest.mark.parametrize(
    "sql,params",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = '%s' LIMIT 10",
            ["Alice"],
        ),
        (
            'SELECT public.customer."%s" FROM public.customer LIMIT 10',
            [],
        ),
        (
            "SELECT public.customer.name FROM public.customer -- %s\n"
            "LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name FROM public.customer /* %s */ "
            "LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = $$%s$$ LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = $tag$%s$tag$ LIMIT 10",
            [],
        ),
    ],
)
def test_percent_s_inside_literals_identifiers_comments_and_dollar_quotes_is_rejected(
    inventory, selection, sql, params
):
    result = _validate(inventory, selection, sql, params)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unsupported_placeholder" in _issue_codes(result)


@pytest.mark.parametrize(
    "sql",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name LIKE '%' LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.customer_id % 2 = 0 LIMIT 10"
        ),
    ],
)
def test_raw_percent_characters_are_rejected(inventory, selection, sql):
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unsupported_placeholder" in _issue_codes(result)


@pytest.mark.parametrize(
    "sql",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name LIKE '%%' LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE LENGTH(public.customer.name) %% 2 = 0 LIMIT 10"
        ),
    ],
)
def test_escaped_percent_percent_is_accepted(inventory, selection, sql):
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql,params",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = %b LIMIT 10",
            ["Alice"],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = %t LIMIT 10",
            ["Alice"],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = $1 LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = ? LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = :name LIMIT 10",
            [],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = %(name)s LIMIT 10",
            [],
        ),
    ],
)
def test_unsupported_placeholder_forms_are_rejected(
    inventory, selection, sql, params
):
    result = _validate(inventory, selection, sql, params)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unsupported_placeholder" in _issue_codes(result)


def test_lexical_vs_ast_placeholder_count_disagreement_is_rejected(
    inventory, selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name = %s AND public.customer.city = ? "
        "LIMIT 10"
    )
    result = _validate(inventory, selection, sql, ["Alice"])

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unsupported_placeholder" in _issue_codes(result)


# ---------------------------------------------------------------------------
# C2.2 B6: scalar-only parameter enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "params",
    [
        [["Alice"]],
        [[["Alice"]]],
        [{"name": "Alice"}],
        [object()],
    ],
)
def test_generated_sql_contract_rejects_non_scalar_parameters(params):
    with pytest.raises(ValidationError):
        GeneratedSql(
            sql=(
                "SELECT public.customer.name FROM public.customer "
                "WHERE public.customer.name = %s LIMIT 10"
            ),
            params=params,
        )


@pytest.mark.parametrize(
    "params",
    [
        [["Alice"]],
        [[["Alice"]]],
        [{"name": "Alice"}],
        [object()],
        [float("nan")],
        ["x" * 8001],
    ],
)
def test_validator_rejects_non_scalar_parameters_when_schema_bypassed(
    inventory, selection, params
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name = %s LIMIT 10"
    )
    result = _validate_unchecked(inventory, selection, sql, params)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "invalid_parameter" in _issue_codes(result)


@pytest.mark.parametrize("params", [["Alice"], [42], [1.5], [True], [None]])
def test_supported_scalar_parameter_types_are_preserved(
    inventory, selection, params
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name = %s LIMIT 10"
    )
    result = _validate(inventory, selection, sql, params)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_integer_limit_and_offset_placeholders_are_accepted(
    inventory, selection
):
    result = _validate(
        inventory,
        selection,
        "SELECT public.customer.name FROM public.customer "
        "LIMIT %s OFFSET %s",
        [10, 0],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql,params",
    [
        (
            "SELECT public.customer.name FROM public.customer LIMIT %s",
            [True],
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "LIMIT 10 OFFSET %s",
            [False],
        ),
    ],
)
def test_boolean_limit_or_offset_parameters_are_rejected(
    inventory, selection, sql, params
):
    result = _validate(inventory, selection, sql, params)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "limit_too_large" in _issue_codes(result)


# ---------------------------------------------------------------------------
# C2.2 B10: PostgreSQL identifier case semantics
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT public.customer.name FROM public.customer LIMIT 10",
        "SELECT public.customer.NAME FROM public.customer LIMIT 10",
        'SELECT public.customer."name" FROM public.customer LIMIT 10',
        'SELECT public.customer."Name" FROM public.customer LIMIT 10',
        'SELECT "public"."customer"."Name" FROM public.customer LIMIT 10',
    ],
)
def test_postgresql_column_case_semantics_validate(
    inventory, case_selection, sql
):
    result = _validate(inventory, case_selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_wrong_case_quoted_column_is_rejected(inventory, case_selection):
    result = _validate(
        inventory,
        case_selection,
        'SELECT public.customer."NAME" FROM public.customer LIMIT 10',
    )

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unknown_column" in _issue_codes(result)


def test_wrong_case_quoted_column_is_not_authorized_when_only_lowercase_selected(
    inventory, selection
):
    result = _validate(
        inventory,
        selection,
        'SELECT public.customer."Name" FROM public.customer LIMIT 10',
    )

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unknown_column" in _issue_codes(result)


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT public."Customer".name FROM public."Customer" LIMIT 10',
        'SELECT public."Customer"."Name" FROM public."Customer" LIMIT 10',
        "SELECT public.Customer.name FROM public.Customer LIMIT 10",
    ],
)
def test_postgresql_table_case_semantics_validate(
    inventory, case_selection, sql
):
    result = _validate(inventory, case_selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT public."CUSTOMER".name FROM public.customer LIMIT 10',
        'SELECT public.Customer.name FROM public."Customer" LIMIT 10',
    ],
)
def test_wrong_case_quoted_table_references_are_rejected(
    inventory, case_selection, sql
):
    result = _validate(inventory, case_selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert _issue_codes(result) & {"unknown_table", "unknown_column"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT c.name FROM public.customer AS c LIMIT 10",
        'SELECT "c".name FROM public.customer AS c LIMIT 10',
        'SELECT "C".name FROM public.customer AS "C" LIMIT 10',
        "SELECT C.name FROM public.customer AS C LIMIT 10",
    ],
)
def test_case_sensitive_table_aliases_validate(
    inventory, case_selection, sql
):
    result = _validate(inventory, case_selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT C.name FROM public.customer AS "C" LIMIT 10',
        'SELECT "C".name FROM public.customer AS c LIMIT 10',
        'SELECT "c".name FROM public.customer AS "C" LIMIT 10',
    ],
)
def test_wrong_case_table_alias_references_are_rejected(
    inventory, case_selection, sql
):
    result = _validate(inventory, case_selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unknown_table_alias" in _issue_codes(result)


def test_case_sensitive_output_alias_reference_in_order_by(
    inventory, case_selection
):
    valid = _validate(
        inventory,
        case_selection,
        'SELECT public.customer.name AS "Display" FROM public.customer '
        'ORDER BY "Display" LIMIT 10',
    )
    invalid = _validate(
        inventory,
        case_selection,
        'SELECT public.customer.name AS "Display" FROM public.customer '
        "ORDER BY Display LIMIT 10",
    )

    assert valid.validation.status == "validated"
    assert valid.validated_sql is None
    assert valid.validation.validation_mode == "structural_only"
    assert valid.validation.is_execution_eligible is False
    assert invalid.validation.status == "rejected"
    assert invalid.validated_sql is None
    assert "unknown_column" in _issue_codes(invalid)


def test_ambiguous_unqualified_column_is_rejected(inventory, selection):
    sql = (
        "SELECT name FROM public.customer JOIN public.orders ON "
        "public.orders.customer_id = public.customer.customer_id LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "ambiguous_column" in _issue_codes(result)


# ---------------------------------------------------------------------------
# C2.2 B11: comments and NATURAL JOIN via lexical/AST analysis
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        (
            "SELECT public.customer.name FROM public.customer -- comment\n"
            "LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer /* comment */ "
            "LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "/* outer /* nested */ end */ LIMIT 10"
        ),
    ],
)
def test_actual_sql_comments_are_rejected(inventory, selection, sql):
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unsupported_construct" in _issue_codes(result)


@pytest.mark.parametrize(
    "sql",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = 'a--b' LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = 'a/*b' LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name = 'NATURAL JOIN' LIMIT 10"
        ),
    ],
)
def test_comment_like_and_natural_join_text_in_string_literals_is_allowed(
    inventory, selection, sql
):
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT public.customer."a--b" FROM public.customer LIMIT 10',
        'SELECT public.customer."a/*b" FROM public.customer LIMIT 10',
    ],
)
def test_quoted_identifiers_with_comment_like_text_are_allowed(
    inventory, case_selection, sql
):
    result = _validate(inventory, case_selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "join_clause",
    [
        "NATURAL JOIN",
        "NATURAL INNER JOIN",
        "NATURAL LEFT JOIN",
        "NATURAL LEFT OUTER JOIN",
        "NATURAL RIGHT JOIN",
        "NATURAL RIGHT OUTER JOIN",
        "NATURAL FULL JOIN",
        "NATURAL FULL OUTER JOIN",
    ],
)
def test_natural_join_variants_are_rejected(inventory, selection, join_clause):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"{join_clause} public.orders LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "unsupported_construct" in _issue_codes(result)


@pytest.mark.parametrize(
    "join_clause,expected_code",
    [
        ("CROSS JOIN public.orders", "cross_join"),
        ("JOIN public.orders", "cartesian_join"),
        ("JOIN public.orders USING (customer_id)", "unsupported_construct"),
        (
            "JOIN public.orders ON public.orders.order_id = "
            "public.customer.customer_id",
            "unapproved_join",
        ),
    ],
)
def test_existing_join_restrictions_remain_enforced(
    inventory, selection, join_clause, expected_code
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"{join_clause} LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert expected_code in _issue_codes(result)


def test_comma_join_remains_rejected(inventory, selection):
    result = _validate(
        inventory,
        selection,
        "SELECT public.customer.name FROM public.customer, public.orders "
        "LIMIT 10",
    )

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "cartesian_join" in _issue_codes(result)


@pytest.mark.parametrize("join_keyword", ["JOIN", "LEFT JOIN"])
def test_approved_inner_and_left_join_remain_valid(
    inventory, selection, join_keyword
):
    sql = (
        "SELECT public.customer.name, public.orders.total "
        "FROM public.customer "
        f"{join_keyword} public.orders ON "
        "public.orders.customer_id = public.customer.customer_id LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


# ---------------------------------------------------------------------------
# C2.2 B12: controlled parser exception handling
# ---------------------------------------------------------------------------


def test_normal_sqlglot_parse_error_is_controlled(inventory, selection):
    result = _validate(
        inventory,
        selection,
        "SELECT public.customer.name FROM public.customer WHERE LIMIT 10",
    )

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "parse_error" in _issue_codes(result)
    assert result.error_message is None
    assert all("SELECT" not in issue.message for issue in result.validation.issues)


@pytest.mark.parametrize(
    "exception_factory",
    [
        lambda: RecursionError("secret recursion detail SELECT public.customer"),
        lambda: RuntimeError("secret runtime detail SELECT public.customer"),
        lambda: Exception("secret generic detail SELECT public.customer"),
    ],
)
def test_unexpected_parser_exceptions_are_controlled_rejections(
    monkeypatch, caplog, inventory, selection, exception_factory
):
    def failing_parse(*args, **kwargs):
        raise exception_factory()

    monkeypatch.setattr(sql_validation_service.sqlglot, "parse", failing_parse)

    with caplog.at_level(logging.INFO, logger=sql_validation_service.logger.name):
        result = _validate(
            inventory,
            selection,
            "SELECT public.customer.name FROM public.customer LIMIT 10",
        )

    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert "parse_error" in _issue_codes(result)
    assert result.error_message is None
    for issue in result.validation.issues:
        assert "secret" not in issue.message
        assert "SELECT public.customer" not in issue.message
    for record in caplog.records:
        message = record.getMessage()
        assert "secret" not in message
        assert "SELECT public.customer" not in message


# ---------------------------------------------------------------------------
# C2.3 B4: safe CTE validation
# ---------------------------------------------------------------------------


def _assert_rejected(result, expected_code=None):
    assert result.validation.status == "rejected"
    assert result.validated_sql is None
    assert result.validation.issues
    assert all(
        issue.code and issue.message for issue in result.validation.issues
    )
    if expected_code is not None:
        assert expected_code in _issue_codes(result)


@pytest.fixture
def selected_key_selection(inventory):
    return SchemaSelectionResult(
        inventory_fingerprint=inventory.fingerprint,
        selected_tables=("public.customer", "public.orders"),
        selected_columns=(
            FieldReference(
                schema_name="public", table="customer", column="customer_id"
            ),
            FieldReference(
                schema_name="public", table="customer", column="name"
            ),
            FieldReference(
                schema_name="public", table="customer", column="city"
            ),
            FieldReference(
                schema_name="public", table="orders", column="order_id"
            ),
            FieldReference(
                schema_name="public", table="orders", column="customer_id"
            ),
            FieldReference(
                schema_name="public", table="orders", column="total"
            ),
        ),
        relevant_relationships=inventory.relationships,
        unmatched_terms=(),
        ambiguous_matches=(),
    )


def _composite_metadata():
    return {
        "format_version": 1,
        "schemas": [
            {
                "name": "public",
                "tables": [
                    {
                        "schema": "public",
                        "name": "parent",
                        "type": "table",
                        "columns": [
                            {
                                "name": "tenant_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": True,
                                "ordinal_position": 1,
                            },
                            {
                                "name": "parent_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": True,
                                "ordinal_position": 2,
                            },
                            {
                                "name": "label",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 3,
                            },
                        ],
                        "primary_key": {
                            "name": "parent_pkey",
                            "columns": ["tenant_id", "parent_id"],
                        },
                        "foreign_keys": [],
                    },
                    {
                        "schema": "public",
                        "name": "child",
                        "type": "table",
                        "columns": [
                            {
                                "name": "child_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": True,
                                "ordinal_position": 1,
                            },
                            {
                                "name": "tenant_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 2,
                            },
                            {
                                "name": "parent_id",
                                "data_type": "INTEGER",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 3,
                            },
                            {
                                "name": "label",
                                "data_type": "TEXT",
                                "nullable": False,
                                "primary_key": False,
                                "ordinal_position": 4,
                            },
                        ],
                        "primary_key": {
                            "name": "child_pkey",
                            "columns": ["child_id"],
                        },
                        "foreign_keys": [
                            {
                                "name": "child_parent_fkey",
                                "constrained_columns": [
                                    "tenant_id",
                                    "parent_id",
                                ],
                                "referred_schema": "public",
                                "referred_table": "parent",
                                "referred_columns": [
                                    "tenant_id",
                                    "parent_id",
                                ],
                            }
                        ],
                    },
                ],
            }
        ],
        "relationships": [
            {
                "name": "child_parent_fkey",
                "source_schema": "public",
                "source_table": "child",
                "source_columns": ["tenant_id", "parent_id"],
                "target_schema": "public",
                "target_table": "parent",
                "target_columns": ["tenant_id", "parent_id"],
            }
        ],
    }


@pytest.fixture
def composite_inventory():
    return build_schema_inventory_from_metadata(
        _composite_metadata(),
        connection_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        fingerprint="c2-3-composite-validation-fingerprint",
        schema_version=1,
        last_introspected_at=None,
    )


@pytest.fixture
def composite_selection(composite_inventory):
    return SchemaSelectionResult(
        inventory_fingerprint=composite_inventory.fingerprint,
        selected_tables=("public.parent", "public.child"),
        selected_columns=(
            FieldReference(
                schema_name="public", table="parent", column="label"
            ),
            FieldReference(
                schema_name="public", table="child", column="label"
            ),
        ),
        relevant_relationships=composite_inventory.relationships,
        unmatched_terms=(),
        ambiguous_matches=(),
    )


def test_simple_read_only_cte_validates(inventory, selection):
    sql = (
        "WITH order_totals AS ("
        "SELECT public.orders.total FROM public.orders LIMIT 10"
        ") SELECT order_totals.total FROM order_totals LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_multiple_independent_ctes_validate(inventory, selection):
    sql = (
        "WITH customer_names AS ("
        "SELECT public.customer.name FROM public.customer LIMIT 10"
        "), order_totals AS ("
        "SELECT public.orders.total FROM public.orders LIMIT 10"
        ") SELECT customer_names.name FROM customer_names LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_chained_cte_referencing_prior_cte_validates(inventory, selection):
    sql = (
        "WITH customer_names AS ("
        "SELECT public.customer.name FROM public.customer LIMIT 10"
        "), renamed AS ("
        "SELECT customer_names.name FROM customer_names LIMIT 10"
        ") SELECT renamed.name FROM renamed LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_cte_body_with_qualified_physical_table_validates(
    inventory, selection
):
    sql = (
        "WITH c AS ("
        "SELECT public.customer.name AS customer_name "
        "FROM public.customer LIMIT 10"
        ") SELECT c.customer_name FROM c LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql,expected_code",
    [
        (
            "WITH c AS (SELECT public.\"Customer\".name "
            "FROM public.\"Customer\" LIMIT 10) "
            "SELECT c.name FROM c LIMIT 10",
            "table_not_selected",
        ),
        (
            "WITH c AS (SELECT public.product.name "
            "FROM public.product LIMIT 10) "
            "SELECT c.name FROM c LIMIT 10",
            "unknown_table",
        ),
    ],
)
def test_cte_with_unauthorized_table_is_rejected(
    inventory, selection, sql, expected_code
):
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, expected_code)


def test_cte_with_unauthorized_column_is_rejected(inventory, selection):
    sql = (
        "WITH c AS ("
        "SELECT public.customer.email FROM public.customer LIMIT 10"
        ") SELECT c.email FROM c LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unknown_column")


def test_main_select_referencing_cte_validates(inventory, selection):
    sql = (
        "WITH c AS (SELECT public.customer.name, public.customer.city "
        "FROM public.customer LIMIT 10) "
        "SELECT c.name, c.city FROM c WHERE c.city = 'Lahore' LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_cte_output_alias_does_not_authorize_unknown_output(
    inventory, selection
):
    valid_sql = (
        "WITH c AS ("
        "SELECT public.customer.name AS display_name "
        "FROM public.customer LIMIT 10"
        ") SELECT c.display_name FROM c LIMIT 10"
    )
    valid = _validate(inventory, selection, valid_sql)
    assert valid.validation.status == "validated"
    assert valid.validated_sql is None
    assert valid.validation.validation_mode == "structural_only"
    assert valid.validation.is_execution_eligible is False

    invalid_sql = (
        "WITH c AS ("
        "SELECT public.customer.name AS display_name "
        "FROM public.customer LIMIT 10"
        ") SELECT c.email FROM c LIMIT 10"
    )
    invalid = _validate(inventory, selection, invalid_sql)
    _assert_rejected(invalid, "unknown_column")


def test_cte_column_alias_list_with_matching_count_validates(
    inventory, selection
):
    sql = (
        "WITH c(display_name, town) AS ("
        "SELECT public.customer.name, public.customer.city "
        "FROM public.customer LIMIT 10"
        ") SELECT c.display_name, c.town FROM c LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_cte_column_alias_list_with_wrong_count_is_rejected(
    inventory, selection
):
    sql = (
        "WITH c(display_name) AS ("
        "SELECT public.customer.name, public.customer.city "
        "FROM public.customer LIMIT 10"
        ") SELECT c.display_name FROM c LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unsupported_construct")


@pytest.mark.parametrize(
    "sql",
    [
        (
            "WITH c(display_name, display_name) AS ("
            "SELECT public.customer.name, public.customer.city "
            "FROM public.customer LIMIT 10"
            ") SELECT c.display_name FROM c LIMIT 10"
        ),
        (
            "WITH c AS ("
            "SELECT public.customer.name, public.customer.name "
            "FROM public.customer LIMIT 10"
            ") SELECT c.name FROM c LIMIT 10"
        ),
    ],
)
def test_duplicate_cte_output_columns_are_rejected(
    inventory, selection, sql
):
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "ambiguous_column")


def test_ambiguous_cte_output_reference_is_rejected(
    inventory, case_selection
):
    sql = (
        "WITH a AS (SELECT public.customer.name "
        "FROM public.customer LIMIT 10), "
        "b AS (SELECT public.orders.name FROM public.orders LIMIT 10) "
        "SELECT name FROM a JOIN b ON a.name = b.name LIMIT 10"
    )
    result = _validate(inventory, case_selection, sql)

    _assert_rejected(result, "ambiguous_column")


@pytest.mark.parametrize(
    "cte_body",
    [
        "INSERT INTO public.customer (name) VALUES ('x') "
        "RETURNING customer_id",
        "UPDATE public.customer SET name = 'x' "
        "WHERE customer_id = 1 RETURNING customer_id",
        "DELETE FROM public.customer WHERE customer_id = 1 "
        "RETURNING customer_id",
        "MERGE INTO public.customer USING public.orders "
        "ON public.customer.customer_id = public.orders.customer_id "
        "WHEN MATCHED THEN UPDATE SET name = 'x' RETURNING customer_id",
    ],
)
def test_data_modifying_cte_bodies_are_rejected(
    inventory, selection, cte_body
):
    sql = (
        f"WITH changed AS ({cte_body}) "
        "SELECT public.customer.name FROM public.customer LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unsupported_construct")


def test_cte_select_into_is_rejected(inventory, selection):
    sql = (
        "WITH x AS (SELECT public.customer.name INTO temp_x "
        "FROM public.customer LIMIT 10) "
        "SELECT x.name FROM x LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "select_into")


def test_cte_locking_clause_is_rejected(inventory, selection):
    sql = (
        "WITH x AS (SELECT public.customer.name FROM public.customer "
        "LIMIT 10 FOR UPDATE) SELECT x.name FROM x LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unsupported_construct")


def test_cte_with_unapproved_join_in_body_is_rejected(inventory, selection):
    sql = (
        "WITH x AS (SELECT public.customer.name FROM public.customer "
        "JOIN public.orders ON public.orders.total = public.customer.name "
        "LIMIT 10) SELECT x.name FROM x LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unapproved_join")


def test_cte_join_with_approved_lineage_validates(
    inventory, selected_key_selection
):
    sql = (
        "WITH c AS (SELECT public.customer.customer_id, "
        "public.customer.name FROM public.customer LIMIT 10) "
        "SELECT c.name, public.orders.total FROM c "
        "JOIN public.orders ON public.orders.customer_id = c.customer_id "
        "LIMIT 10"
    )
    result = _validate(inventory, selected_key_selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_cte_join_cannot_bypass_fk_relationship_rules(inventory, selection):
    sql = (
        "WITH c AS (SELECT public.customer.name "
        "FROM public.customer LIMIT 10) "
        "SELECT c.name, public.orders.total FROM c "
        "JOIN public.orders ON public.orders.total = c.name LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unapproved_join")


def test_recursive_cte_is_rejected(inventory, selection):
    sql = (
        "WITH RECURSIVE x AS (SELECT public.customer.name "
        "FROM public.customer LIMIT 10) "
        "SELECT x.name FROM x LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unsupported_construct")


def test_forward_cte_reference_is_rejected(inventory, selection):
    sql = (
        "WITH a AS (SELECT b.name FROM b LIMIT 10), "
        "b AS (SELECT public.customer.name FROM public.customer LIMIT 10) "
        "SELECT a.name FROM a LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unsupported_construct")


def test_nested_cte_is_rejected(inventory, selection):
    sql = (
        "WITH outer_cte AS (WITH inner_cte AS ("
        "SELECT public.customer.name FROM public.customer LIMIT 10"
        ") SELECT inner_cte.name FROM inner_cte LIMIT 10"
        ") SELECT outer_cte.name FROM outer_cte LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unsupported_construct")


def test_ordinary_select_without_cte_remains_valid(inventory, selection):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.city = 'Lahore' LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_parenthesized_cte_body_validates(inventory, selection):
    sql = (
        "WITH c AS ((SELECT public.customer.name "
        "FROM public.customer LIMIT 10)) "
        "SELECT c.name FROM c LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_cte_body_with_approved_join_validates(inventory, selection):
    sql = (
        "WITH c AS (SELECT public.customer.name, public.orders.total "
        "FROM public.customer JOIN public.orders "
        "ON public.orders.customer_id = public.customer.customer_id LIMIT 10) "
        "SELECT c.name, c.total FROM c LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


# ---------------------------------------------------------------------------
# C2.3 B13: PostgreSQL dialect compatibility
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "TABLESAMPLE BERNOULLI (10) LIMIT 10"
        ),
        (
            "SELECT public.orders.total FROM public.orders "
            "PIVOT (SUM(total) FOR customer_id IN (1, 2)) LIMIT 10"
        ),
        (
            "SELECT public.orders.total FROM public.orders "
            "UNPIVOT (total FOR customer_id IN (order_id, total)) LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM ONLY public.customer LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer LIMIT 5,2"
        ),
        (
            "SELECT public.customer.name FROM public.customer LIMIT 5, 2"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "QUALIFY 1 = 1 LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "GROUP BY ALL LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "GROUP BY public.customer.name WITH ROLLUP LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "ORDER BY ALL LIMIT 10"
        ),
    ],
)
def test_non_postgresql_constructs_are_rejected(inventory, selection, sql):
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unsupported_construct")


@pytest.mark.parametrize(
    "limit_clause",
    [
        "LIMIT 10 OFFSET 5",
        "OFFSET 5 LIMIT 10",
    ],
)
def test_standard_postgresql_limit_offset_orders_validate(
    inventory, selection, limit_clause
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"{limit_clause}"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_standard_postgresql_cte_syntax_validates(inventory, selection):
    sql = (
        "WITH c AS (SELECT public.customer.name FROM public.customer "
        "LIMIT 10) SELECT c.name FROM c LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


# ---------------------------------------------------------------------------
# C2.3 B14: PostgreSQL regex operator policy
# ---------------------------------------------------------------------------


def test_postgresql_regex_tilde_operator_validates(inventory, selection):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name ~ '^A' LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_postgresql_regex_tilde_star_operator_validates(
    inventory, selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name ~* '^a' LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_postgresql_regex_parameterized_operator_validates(
    inventory, selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name ~ %s LIMIT 10"
    )
    result = _validate(inventory, selection, sql, params=["^A"])

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_postgresql_regex_on_authorized_columns_validates(
    inventory, selection
):
    sql = (
        "SELECT public.customer.name, public.customer.city "
        "FROM public.customer WHERE public.customer.name ~ '^A' "
        "AND public.customer.city ~* 'lahore' LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_postgresql_regex_on_unauthorized_column_is_rejected(
    inventory, selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.email ~ '^A' LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unknown_column")


def test_postgresql_regex_combined_with_approved_predicate_validates(
    inventory, selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name ~ '^A' "
        "AND public.customer.city = 'Lahore' LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql",
    [
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name REGEXP '^A' LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE public.customer.name RLIKE '^A' LIMIT 10"
        ),
        (
            "SELECT public.customer.name FROM public.customer "
            "WHERE REGEXP_LIKE(public.customer.name, '^A') LIMIT 10"
        ),
    ],
)
def test_non_postgresql_regex_syntax_remains_rejected(
    inventory, selection, sql
):
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unsupported_construct")


# ---------------------------------------------------------------------------
# C2.3 B15: projection authorization vs join-only key authorization
# ---------------------------------------------------------------------------


def test_selected_ordinary_columns_remain_projectable(inventory, selection):
    sql = (
        "SELECT public.customer.name, public.customer.city, "
        "public.orders.total FROM public.customer JOIN public.orders "
        "ON public.orders.customer_id = public.customer.customer_id LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_selected_pk_and_fk_columns_remain_projectable(
    inventory, selected_key_selection
):
    sql = (
        "SELECT public.customer.customer_id, public.customer.name, "
        "public.orders.customer_id, public.orders.total "
        "FROM public.customer JOIN public.orders "
        "ON public.orders.customer_id = public.customer.customer_id LIMIT 10"
    )
    result = _validate(inventory, selected_key_selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "sql",
    [
        (
            "SELECT public.customer.customer_id "
            "FROM public.customer LIMIT 10"
        ),
        (
            "SELECT public.orders.customer_id "
            "FROM public.orders LIMIT 10"
        ),
    ],
)
def test_unselected_pk_and_fk_columns_cannot_be_projected(
    inventory, selection, sql
):
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unknown_column")


@pytest.mark.parametrize("join_keyword", ["JOIN", "LEFT JOIN"])
def test_unselected_join_keys_are_allowed_in_approved_join_on(
    inventory, selection, join_keyword
):
    sql = (
        "SELECT public.customer.name, public.orders.total "
        "FROM public.customer "
        f"{join_keyword} public.orders ON "
        "public.orders.customer_id = public.customer.customer_id LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


@pytest.mark.parametrize(
    "column",
    [
        "public.orders.customer_id",
        "public.customer.customer_id",
    ],
)
def test_unselected_join_key_in_where_is_rejected(
    inventory, selection, column
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "JOIN public.orders ON "
        "public.orders.customer_id = public.customer.customer_id "
        f"WHERE {column} = 1 LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unknown_column")


def test_unselected_join_key_in_having_is_rejected(inventory, selection):
    sql = (
        "SELECT public.customer.name, COUNT(*) FROM public.customer "
        "JOIN public.orders ON "
        "public.orders.customer_id = public.customer.customer_id "
        "GROUP BY public.customer.name "
        "HAVING public.orders.customer_id > 0 LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unknown_column")


@pytest.mark.parametrize(
    "projection",
    [
        "public.orders.customer_id",
        "COALESCE(public.orders.customer_id, 0)",
        "public.customer.customer_id + 1",
    ],
)
def test_unselected_join_key_in_other_select_expression_is_rejected(
    inventory, selection, projection
):
    sql = (
        f"SELECT public.customer.name, {projection} "
        "FROM public.customer JOIN public.orders "
        "ON public.orders.customer_id = public.customer.customer_id LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unknown_column")


def test_complete_composite_fk_join_remains_valid(
    composite_inventory, composite_selection
):
    sql = (
        "SELECT public.parent.label, public.child.label "
        "FROM public.parent JOIN public.child ON "
        "public.child.tenant_id = public.parent.tenant_id AND "
        "public.child.parent_id = public.parent.parent_id LIMIT 10"
    )
    result = _validate(composite_inventory, composite_selection, sql)

    assert result.validation.status == "validated"
    assert result.validated_sql is None
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False


def test_incomplete_composite_fk_join_remains_rejected(
    composite_inventory, composite_selection
):
    sql = (
        "SELECT public.parent.label, public.child.label "
        "FROM public.parent JOIN public.child ON "
        "public.child.tenant_id = public.parent.tenant_id LIMIT 10"
    )
    result = _validate(composite_inventory, composite_selection, sql)

    _assert_rejected(result, "unapproved_join")


def test_unapproved_join_on_selected_columns_remains_rejected(
    inventory, selection
):
    sql = (
        "SELECT public.customer.name, public.orders.total "
        "FROM public.customer JOIN public.orders "
        "ON public.orders.total = public.customer.name LIMIT 10"
    )
    result = _validate(inventory, selection, sql)

    _assert_rejected(result, "unapproved_join")

# ---------------------------------------------------------------------------
# C2.4 B7/B8: deterministic intent validation and data-value parameterization
# ---------------------------------------------------------------------------


@pytest.fixture
def intent_selection(inventory):
    """Selection containing every column used by the C2.4 synthetic fixtures."""
    columns = {
        "customer": (
            "customer_id",
            "name",
            "email",
            "city",
            "created_at",
            "Name",
            "a--b",
            "a/*b",
        ),
        "orders": (
            "order_id",
            "customer_id",
            "total",
            "created_at",
            "name",
        ),
    }
    return SchemaSelectionResult(
        inventory_fingerprint=inventory.fingerprint,
        selected_tables=("public.customer", "public.orders"),
        selected_columns=tuple(
            FieldReference(
                schema_name="public", table=table, column=column
            )
            for table, table_columns in columns.items()
            for column in table_columns
        ),
        relevant_relationships=inventory.relationships,
        unmatched_terms=(),
        ambiguous_matches=(),
    )


def _field(table, column):
    return {
        "schema_name": "public",
        "table": table,
        "column": column,
    }


def _list_intent(**overrides):
    data = {
        "status": "ready",
        "intent": "list",
        "referenced_tables": ["public.customer"],
        "metrics": [
            {
                "name": "name",
                "aggregation": "none",
                "field": _field("customer", "name"),
            }
        ],
    }
    data.update(overrides)
    return QuestionUnderstanding.model_validate(data)


def _sum_total_intent(**overrides):
    data = {
        "status": "ready",
        "intent": "aggregate",
        "referenced_tables": ["public.orders"],
        "metrics": [
            {
                "name": "total_spending",
                "alias": "total_spending",
                "aggregation": "sum",
                "field": _field("orders", "total"),
            }
        ],
        "group_by": [
            {
                "name": "customer_id",
                "field": _field("orders", "customer_id"),
            }
        ],
        "sort": [{"target": "total_spending", "direction": "desc"}],
        "limit": 5,
    }
    data.update(overrides)
    return QuestionUnderstanding.model_validate(data)


def _validate_intent(inventory, selection, sql, understanding, params=None):
    return validate_generated_sql(
        GeneratedSql(
            sql=sql,
            params=[] if params is None else params,
        ),
        inventory,
        selection,
        understanding,
    )


def test_intent_correct_simple_projection_validates(
    inventory, intent_selection
):
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT public.customer.name FROM public.customer LIMIT %s",
        _list_intent(limit=10),
        [10],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None
    assert result.validated_sql.sql.endswith("LIMIT %s")
    assert result.validated_sql.params == [10]


def test_intent_missing_requested_column_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        metrics=[
            {
                "name": "name",
                "aggregation": "none",
                "field": _field("customer", "name"),
            },
            {
                "name": "email",
                "aggregation": "none",
                "field": _field("customer", "email"),
            },
        ],
        limit=10,
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT public.customer.name FROM public.customer LIMIT 10",
        understanding,
    )

    _assert_rejected(result, "missing_requested_column")


def test_intent_unrequested_column_is_rejected(inventory, intent_selection):
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT public.customer.name, public.customer.city "
        "FROM public.customer LIMIT 10",
        _list_intent(limit=10),
    )

    _assert_rejected(result, "unrequested_projection_column")


def test_intent_missing_required_table_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        referenced_tables=["public.customer", "public.orders"],
        limit=10,
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT public.customer.name FROM public.customer LIMIT 10",
        understanding,
    )

    _assert_rejected(result, "missing_required_table")


def test_intent_unrelated_table_usage_is_rejected(
    inventory, intent_selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "JOIN public.orders ON "
        "public.orders.customer_id = public.customer.customer_id LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _list_intent(limit=10),
    )

    _assert_rejected(result, "unexpected_table")


def test_intent_missing_filter_is_rejected(inventory, intent_selection):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT public.customer.name FROM public.customer LIMIT 10",
        understanding,
    )

    _assert_rejected(result, "missing_requested_filter")


def test_intent_incorrect_filter_operator_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.city != %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Lahore"],
    )

    _assert_rejected(result, "intent_filter_operator_mismatch")


def test_intent_incorrect_bound_filter_value_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.city = %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Karachi"],
    )

    _assert_rejected(result, "intent_filter_value_mismatch")


def test_intent_invented_restrictive_filter_is_rejected(
    inventory, intent_selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.city = %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _list_intent(limit=10),
        ["Lahore"],
    )

    _assert_rejected(result, "unexpected_filter")


def test_intent_missing_aggregation_is_rejected(inventory, intent_selection):
    understanding = _sum_total_intent(sort=[], limit=5)
    sql = (
        "SELECT public.orders.customer_id FROM public.orders "
        "GROUP BY public.orders.customer_id LIMIT 5"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    _assert_rejected(result, "missing_requested_aggregation")


def test_intent_incorrect_aggregation_is_rejected(
    inventory, intent_selection
):
    understanding = _sum_total_intent(sort=[], limit=5)
    sql = (
        "SELECT public.orders.customer_id, "
        "AVG(public.orders.total) AS total_spending "
        "FROM public.orders "
        "GROUP BY public.orders.customer_id LIMIT 5"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    _assert_rejected(result, "intent_aggregation_mismatch")


def test_intent_missing_group_by_is_rejected(inventory, intent_selection):
    sql = (
        "SELECT public.orders.customer_id, "
        "SUM(public.orders.total) AS total_spending "
        "FROM public.orders "
        "ORDER BY total_spending DESC LIMIT 5"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _sum_total_intent(limit=5),
    )

    _assert_rejected(result, "missing_group_by")


def test_intent_incorrect_group_by_is_rejected(inventory, intent_selection):
    sql = (
        "SELECT public.orders.customer_id, "
        "SUM(public.orders.total) AS total_spending "
        "FROM public.orders "
        "GROUP BY public.orders.order_id "
        "ORDER BY total_spending DESC LIMIT 5"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _sum_total_intent(limit=5),
    )

    _assert_rejected(result, "intent_group_by_mismatch")


def test_intent_missing_order_by_is_rejected(inventory, intent_selection):
    sql = (
        "SELECT public.orders.customer_id, "
        "SUM(public.orders.total) AS total_spending "
        "FROM public.orders "
        "GROUP BY public.orders.customer_id LIMIT 5"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _sum_total_intent(limit=5),
    )

    _assert_rejected(result, "missing_requested_sort")


def test_intent_incorrect_sort_direction_is_rejected(
    inventory, intent_selection
):
    sql = (
        "SELECT public.orders.customer_id, "
        "SUM(public.orders.total) AS total_spending "
        "FROM public.orders "
        "GROUP BY public.orders.customer_id "
        "ORDER BY total_spending ASC LIMIT 5"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _sum_total_intent(limit=5),
    )

    _assert_rejected(result, "intent_sort_direction_mismatch")


def test_intent_incorrect_explicit_limit_is_rejected(
    inventory, intent_selection
):
    sql = (
        "SELECT public.orders.customer_id, "
        "SUM(public.orders.total) AS total_spending "
        "FROM public.orders "
        "GROUP BY public.orders.customer_id "
        "ORDER BY total_spending DESC LIMIT %s"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _sum_total_intent(limit=5),
        [10],
    )

    _assert_rejected(result, "intent_limit_mismatch")


def test_intent_missing_date_boundary_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        date_range={
            "field": _field("customer", "created_at"),
            "start": "2024-01-01",
            "end": "2024-01-31",
        },
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.created_at <= %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["2024-01-31"],
    )

    _assert_rejected(result, "missing_requested_date_range")


def test_intent_incorrect_date_parameter_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        date_range={
            "field": _field("customer", "created_at"),
            "start": "2024-01-01",
            "end": "2024-01-31",
        },
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.created_at >= %s "
        "AND public.customer.created_at <= %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["2024-01-02", "2024-01-31"],
    )

    _assert_rejected(result, "intent_date_range_value_mismatch")


def test_intent_incomplete_select_all_columns_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        metrics=[],
        select_all_columns=["public.customer"],
        limit=10,
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT public.customer.name, public.customer.email "
        "FROM public.customer LIMIT 10",
        understanding,
    )

    _assert_rejected(result, "incomplete_select_all_projection")


def test_intent_complete_select_all_columns_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        metrics=[],
        select_all_columns=["public.customer"],
        limit=10,
    )
    sql = (
        "SELECT public.customer.customer_id, public.customer.name, "
        "public.customer.email, public.customer.city, "
        "public.customer.created_at, public.customer.\"Name\", "
        "public.customer.\"a--b\", public.customer.\"a/*b\" "
        "FROM public.customer LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


def test_intent_valid_cte_with_physical_lineage_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    sql = (
        "WITH c AS (SELECT public.customer.name, public.customer.city "
        "FROM public.customer LIMIT 100) "
        "SELECT c.name FROM c WHERE c.city = %s LIMIT %s"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Lahore", 10],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


@pytest.mark.parametrize(
    "understanding,expected_code",
    [
        (_list_intent(intent="unknown"), "unsupported_intent"),
        (
            QuestionUnderstanding.model_validate(
                {
                    "status": "clarification_required",
                    "intent": "list",
                    "ambiguities": [
                        {
                            "kind": "ambiguous_column",
                            "question": "Which customer column?",
                            "blocking": True,
                        }
                    ],
                }
            ),
            "intent_not_ready",
        ),
        (
            _list_intent(
                date_range={
                    "field": _field("customer", "created_at"),
                    "relative_text": "recently",
                },
                limit=10,
            ),
            "unverifiable_intent",
        ),
    ],
)
def test_intent_ambiguous_or_unsupported_is_rejected(
    inventory, intent_selection, understanding, expected_code
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.created_at >= "
        "NOW() - INTERVAL '30 days' LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    _assert_rejected(result, expected_code)


def test_intent_missing_projection_requirements_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(metrics=[], limit=10)
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT public.customer.name FROM public.customer LIMIT 10",
        understanding,
    )

    _assert_rejected(result, "unsupported_intent")


# ---------------------------------------------------------------------------
# C2.4 B8: data-value parameterization policy and narrow structural exceptions
# ---------------------------------------------------------------------------


def test_b8_parameterized_string_filter_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.city = %s LIMIT %s"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Lahore", 10],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None
    assert result.validated_sql.sql == sql
    assert "Lahore" not in result.validated_sql.sql
    assert result.validated_sql.params == ["Lahore", 10]


def test_b8_hardcoded_string_filter_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.city = 'Lahore' LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    _assert_rejected(result, "unparameterized_value")


def test_b8_parameterized_numeric_filter_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        referenced_tables=["public.orders"],
        metrics=[
            {
                "name": "total",
                "aggregation": "none",
                "field": _field("orders", "total"),
            }
        ],
        filters=[
            {
                "field": _field("orders", "total"),
                "operator": "gt",
                "value": 100,
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.orders.total FROM public.orders "
        "WHERE public.orders.total > %s LIMIT %s"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding, [100, 10]
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None
    assert result.validated_sql.params == [100, 10]


def test_b8_hardcoded_numeric_data_value_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        referenced_tables=["public.orders"],
        metrics=[
            {
                "name": "total",
                "aggregation": "none",
                "field": _field("orders", "total"),
            }
        ],
        filters=[
            {
                "field": _field("orders", "total"),
                "operator": "gt",
                "value": 100,
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.orders.total FROM public.orders "
        "WHERE public.orders.total > 100 LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    _assert_rejected(result, "unparameterized_value")


def _date_range_understanding():
    return _list_intent(
        date_range={
            "field": _field("customer", "created_at"),
            "start": "2024-01-01",
            "end": "2024-01-31",
        },
        limit=10,
    )


def test_b8_parameterized_date_boundary_validates(
    inventory, intent_selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.created_at >= %s "
        "AND public.customer.created_at <= %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _date_range_understanding(),
        ["2024-01-01", "2024-01-31"],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None
    assert result.validated_sql.params == ["2024-01-01", "2024-01-31"]


def test_b8_hardcoded_date_boundary_is_rejected(
    inventory, intent_selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.created_at >= DATE '2024-01-01' "
        "AND public.customer.created_at <= %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _date_range_understanding(),
        ["2024-01-31"],
    )

    _assert_rejected(result, "unparameterized_value")


def test_b8_safe_date_truncation_unit_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        metrics=[
            {
                "name": "created_at",
                "aggregation": "none",
                "field": _field("customer", "created_at"),
            }
        ],
        date_range={
            "field": _field("customer", "created_at"),
            "granularity": "month",
        },
        limit=10,
    )
    sql = (
        "SELECT date_trunc('month', public.customer.created_at) AS month "
        "FROM public.customer LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


def test_b8_safe_supported_interval_syntax_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        date_range={
            "field": _field("customer", "created_at"),
            "relative_text": "last 30 days",
        },
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.created_at >= "
        "NOW() - INTERVAL '30 days' LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


def test_b8_structural_integer_limit_validates(
    inventory, intent_selection
):
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT public.customer.name FROM public.customer LIMIT 10",
        _list_intent(limit=10),
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


def test_b8_existing_count_aggregation_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        metrics=[
            {
                "name": "total_count",
                "alias": "total_count",
                "aggregation": "count",
                "field": None,
            }
        ],
        limit=10,
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        "SELECT COUNT(*) AS total_count FROM public.customer LIMIT %s",
        understanding,
        [10],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


def test_b8_parameterized_regex_filter_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "name"),
                "operator": "regex",
                "value": "^A",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name ~ %s LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding, ["^A"]
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


def test_b8_parameterized_iregex_filter_validates(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "name"),
                "operator": "iregex",
                "value": "^a",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name ~* %s LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding, ["^a"]
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


@pytest.mark.parametrize(
    "operator,sql_operator",
    [
        ("like", "~"),
        ("like", "~*"),
        ("ilike", "~"),
        ("ilike", "~*"),
    ],
)
def test_b8_like_intent_cannot_be_satisfied_by_regex_sql(
    inventory,
    intent_selection,
    operator,
    sql_operator,
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "name"),
                "operator": operator,
                "value": "^a",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"WHERE public.customer.name {sql_operator} %s LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding, ["^a"]
    )

    _assert_rejected(result, "intent_filter_operator_mismatch")


@pytest.mark.parametrize(
    "operator,sql_operator,expected_valid",
    [
        ("like", "LIKE", True),
        ("ilike", "ILIKE", True),
        ("like", "ILIKE", False),
        ("ilike", "LIKE", False),
    ],
)
def test_b8_like_and_ilike_are_distinct_operators(
    inventory,
    intent_selection,
    operator,
    sql_operator,
    expected_valid,
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "name"),
                "operator": operator,
                "value": "^a%",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"WHERE public.customer.name {sql_operator} %s LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding, ["^a%"]
    )

    if expected_valid:
        assert result.validation.status == "validated"
        assert result.validated_sql is not None
    else:
        _assert_rejected(result, "intent_filter_operator_mismatch")


def test_b8_hardcoded_regex_filter_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "name"),
                "operator": "regex",
                "value": "^A",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.name ~ '^A' LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding
    )

    _assert_rejected(result, "unparameterized_value")


def test_b8_cte_parameterization_validates(inventory, intent_selection):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    sql = (
        "WITH c AS (SELECT public.customer.name, public.customer.city "
        "FROM public.customer WHERE public.customer.city = %s "
        "LIMIT 100) SELECT c.name FROM c LIMIT %s"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Lahore", 10],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None
    assert result.validated_sql.params == ["Lahore", 10]


def test_b8_placeholder_protections_remain_intact(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.city = %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Lahore", "extra"],
    )

    _assert_rejected(result, "parameter_count_mismatch")


# ---------------------------------------------------------------------------
# C3.1 SEC-01: fail-closed predicate analysis
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "predicate,params,expected_code",
    [
        (
            "NOT (public.customer.city = %s)",
            ["Lahore"],
            "unsupported_predicate",
        ),
        (
            "public.customer.city NOT IN (%s, %s)",
            ["Lahore", "Karachi"],
            "unsupported_predicate",
        ),
        (
            "public.customer.city = ANY(%s)",
            ["Lahore"],
            "unsupported_predicate",
        ),
        (
            "public.customer.city = ALL(%s)",
            ["Lahore"],
            "unapproved_function",
        ),
        (
            "public.customer.city = SOME(%s)",
            ["Lahore"],
            "unapproved_function",
        ),
        ("public.customer.name IS TRUE", [], "unsupported_predicate"),
        ("public.customer.name IS FALSE", [], "unsupported_predicate"),
        (
            "public.customer.name NOT LIKE %s",
            ["A%"],
            "unsupported_predicate",
        ),
        (
            "public.customer.name NOT ILIKE %s",
            ["a%"],
            "unsupported_predicate",
        ),
        (
            "lower(public.customer.name) = %s",
            ["a"],
            "unsupported_predicate",
        ),
        (
            "public.customer.name = lower(%s)",
            ["a"],
            "unsupported_predicate",
        ),
        (
            "COALESCE(public.customer.name, %s) = %s",
            ["x", "a"],
            "unsupported_predicate",
        ),
        ("TRUE", [], "unsupported_predicate"),
        ("public.customer.name", [], "unsupported_predicate"),
        (
            "public.customer.city IS DISTINCT FROM %s",
            ["Lahore"],
            "unsupported_predicate",
        ),
        (
            "public.customer.city = %s OR TRUE",
            ["Lahore"],
            "unsupported_predicate",
        ),
        (
            "NOT (public.customer.city IS NOT NULL)",
            [],
            "unsupported_predicate",
        ),
    ],
)
def test_unsupported_predicates_are_rejected_fail_closed(
    inventory, intent_selection, predicate, params, expected_code
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"WHERE {predicate} LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _list_intent(limit=10),
        params,
    )

    _assert_rejected(result, expected_code)
    assert result.validation.validation_mode == "execution_eligible"


def test_unsupported_predicate_rejected_when_no_filters_requested(
    inventory, intent_selection
):
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE lower(public.customer.name) = %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _list_intent(limit=10),
        ["a"],
    )

    _assert_rejected(result, "unsupported_predicate")


def test_hidden_unsupported_predicate_alongside_requested_filter_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "WHERE public.customer.city = %s "
        "AND lower(public.customer.name) = %s LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Lahore", "a"],
    )

    _assert_rejected(result, "unsupported_predicate")
    codes = _issue_codes(result)
    assert "missing_requested_filter" not in codes
    assert "unexpected_filter" not in codes


@pytest.mark.parametrize(
    "having_predicate,params",
    [
        ("lower(public.customer.name) = %s", ["a"]),
        ("COUNT(*) > %s", [1]),
        ("public.customer.name NOT LIKE %s", ["A%"]),
        ("public.customer.name IS TRUE", []),
    ],
)
def test_unsupported_having_predicates_are_rejected(
    inventory, intent_selection, having_predicate, params
):
    understanding = _list_intent(
        group_by=[{"name": "name", "field": _field("customer", "name")}],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        "GROUP BY public.customer.name "
        f"HAVING {having_predicate} LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding, params
    )

    _assert_rejected(result, "unsupported_predicate")


def test_nested_boolean_tree_hidden_unsupported_predicate_is_rejected(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            },
            {
                "field": _field("customer", "name"),
                "operator": "like",
                "value": "A%",
            },
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer WHERE "
        "(public.customer.city = %s AND public.customer.name LIKE %s) "
        "OR (public.customer.city = %s "
        "AND lower(public.customer.name) = %s) LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Lahore", "A%", "Lahore", "a"],
    )

    _assert_rejected(result, "unsupported_predicate")
    assert "unexpected_filter" not in _issue_codes(result)


def test_nested_supported_boolean_tree_traverses_all_leaves(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "eq",
                "value": "Lahore",
            },
            {
                "field": _field("customer", "name"),
                "operator": "like",
                "value": "A%",
            },
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer WHERE "
        "(public.customer.city = %s AND public.customer.name LIKE %s) "
        "OR (public.customer.city = %s "
        "AND public.customer.name LIKE %s) LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["Lahore", "A%", "Lahore", "A%"],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


def test_unsupported_predicate_in_cte_body_is_rejected(
    inventory, intent_selection
):
    sql = (
        "WITH c AS (SELECT public.customer.name FROM public.customer "
        "WHERE lower(public.customer.name) = %s LIMIT 100) "
        "SELECT c.name FROM c LIMIT %s"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        _list_intent(limit=10),
        ["a", 10],
    )

    _assert_rejected(result, "unsupported_predicate")


def test_supported_predicate_forms_and_bound_ordinal_mapping_validate(
    inventory, intent_selection
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", "city"),
                "operator": "in",
                "value": ["Lahore", "Karachi"],
            },
            {
                "field": _field("customer", "created_at"),
                "operator": "between",
                "value": ["2024-01-01", "2024-01-31"],
            },
            {
                "field": _field("customer", "email"),
                "operator": "is_null",
                "value": None,
            },
            {
                "field": _field("customer", "name"),
                "operator": "is_not_null",
                "value": None,
            },
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer WHERE "
        "public.customer.email IS NULL "
        "AND public.customer.created_at BETWEEN %s AND %s "
        "AND public.customer.city IN (%s, %s) "
        "AND public.customer.name IS NOT NULL LIMIT 10"
    )
    result = _validate_intent(
        inventory,
        intent_selection,
        sql,
        understanding,
        ["2024-01-01", "2024-01-31", "Lahore", "Karachi"],
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None
    assert result.validated_sql.params == [
        "2024-01-01",
        "2024-01-31",
        "Lahore",
        "Karachi",
    ]


@pytest.mark.parametrize(
    "field_name,operator,sql_operator,value,params",
    [
        ("city", "eq", "=", "Lahore", ["Lahore"]),
        ("city", "neq", "!=", "Lahore", ["Lahore"]),
        ("customer_id", "gt", ">", 1, [1]),
        ("customer_id", "gte", ">=", 1, [1]),
        ("customer_id", "lt", "<", 1, [1]),
        ("customer_id", "lte", "<=", 1, [1]),
    ],
)
def test_supported_comparison_operators_validate(
    inventory,
    intent_selection,
    field_name,
    operator,
    sql_operator,
    value,
    params,
):
    understanding = _list_intent(
        filters=[
            {
                "field": _field("customer", field_name),
                "operator": operator,
                "value": value,
            }
        ],
        limit=10,
    )
    sql = (
        "SELECT public.customer.name FROM public.customer "
        f"WHERE public.customer.{field_name} {sql_operator} %s LIMIT 10"
    )
    result = _validate_intent(
        inventory, intent_selection, sql, understanding, params
    )

    assert result.validation.status == "validated"
    assert result.validated_sql is not None


# ---------------------------------------------------------------------------
# C3.1 SEC-03: execution-eligible vs structural-only validation API
# ---------------------------------------------------------------------------


def test_execution_eligible_validation_requires_understanding(
    inventory, selection
):
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT 10"
    )

    with pytest.raises(SqlValidationError):
        validate_generated_sql(candidate, inventory, selection)
    with pytest.raises(SqlValidationError):
        validate_generated_sql(candidate, inventory, selection, None)
    with pytest.raises(SqlValidationError):
        validate_generated_sql(
            candidate, inventory, selection, {"status": "ready"}
        )


def test_validate_generation_result_cannot_downgrade_to_structural_only(
    inventory, selection
):
    generated = SqlGenerationResult(
        candidate=GeneratedSql(
            sql="SELECT public.customer.name FROM public.customer LIMIT 10"
        )
    )

    with pytest.raises(SqlValidationError):
        validate_generation_result(generated, inventory, selection)
    with pytest.raises(SqlValidationError):
        validate_generation_result(generated, inventory, selection, None)


def test_structural_only_validation_is_explicitly_non_executable(
    inventory, selection
):
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT 10"
    )
    result = validate_generated_sql_structurally(
        candidate, inventory, selection
    )

    assert result.validation.status == "validated"
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False
    assert result.validated_sql is None
    with pytest.raises(ValidationError):
        ValidatedSql(validated=candidate, validation=result.validation)


def test_structural_only_rejection_is_marked_non_executable(
    inventory, selection
):
    result = validate_generated_sql_structurally(
        GeneratedSql(sql="SELECT * FROM public.customer LIMIT 10"),
        inventory,
        selection,
    )

    assert result.validation.status == "rejected"
    assert result.validation.validation_mode == "structural_only"
    assert result.validation.is_execution_eligible is False
    assert result.validated_sql is None


def test_structural_only_result_cannot_pass_execution_gate_condition(
    inventory, selection
):
    candidate = GeneratedSql(
        sql="SELECT public.customer.name FROM public.customer LIMIT 10"
    )
    result = validate_generated_sql_structurally(
        candidate, inventory, selection
    )

    execution_gate_condition = (
        result.validation.is_validated
        and result.validated_sql is not None
    )
    assert execution_gate_condition is False


def test_execution_eligible_validation_result_is_validated_sql(
    inventory, intent_selection
):
    understanding = _list_intent(limit=10)
    generated = SqlGenerationResult(
        candidate=GeneratedSql(
            sql="SELECT public.customer.name FROM public.customer LIMIT 10"
        )
    )
    result = validate_generation_result(
        generated, inventory, intent_selection, understanding
    )

    assert result.validation.status == "validated"
    assert result.validation.validation_mode == "execution_eligible"
    assert result.validation.is_execution_eligible is True
    assert result.validated_sql is not None
    assert result.validated_sql.sql == generated.candidate.sql
