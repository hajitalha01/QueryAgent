"""
Deterministic SQL syntax and schema validation (Phase 5, Step 4).

Parses a `GeneratedSql` candidate with sqlglot (PostgreSQL dialect)
and checks it structurally against the supplied `SchemaInventory`
and `SchemaSelectionResult`. Nothing is executed and no customer
database connection is opened. Parameter values are never
interpolated into SQL text -- placeholders are only counted, so the
parameterized SQL reaches Phase 6 exactly as generated.

Only a fully validated candidate becomes consumable: this service
returns a `SqlGenerationResult` whose `validated_sql` property
yields a `ValidatedSql` exclusively when every check passes;
otherwise the result is "rejected" with safe issue codes/messages
(identifiers only -- never parameter values, SQL text dumps, or raw
exception details).

Two validation modes are separated at runtime:

- `validate_generated_sql` / `validate_generation_result`: require a
  `QuestionUnderstanding`, run structural + intent + parameterization
  checks, and are the only way to obtain an execution-eligible
  `ValidatedSql`.
- `validate_generated_sql_structurally`: structural checks only, for
  explicit structural callers/tests; its results are marked
  `validation_mode="structural_only"`, never yield `ValidatedSql`, and
  cannot be converted into one.

Pattern operators are distinct: SQL LIKE/ILIKE map only to `like` /
`ilike` understanding operators, while PostgreSQL ~/~* map only to
`regex` / `iregex`.
"""

import logging
import math
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp, expressions
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from app.schemas.question_understanding import QuestionUnderstanding
from app.schemas.sql_generation import (
    GeneratedSql,
    PARAM_STRING_MAX_LENGTH,
    SqlGenerationResult,
    SqlValidationDetail,
    SqlValidationResult,
)
from app.services.schema_selector_service import (
    SchemaInventory,
    SchemaSelectionResult,
)

logger = logging.getLogger("queryagent.sqlvalidation")

_MAX_ISSUES = 50
_MAX_LIMIT_VALUE = 1000

# Phase 5 Step 5A: conservative function allowlist. Only explicitly
# named, pure PostgreSQL analytics functions (aggregate/scalar) are
# permitted; where sqlglot's PostgreSQL dialect maps a PostgreSQL
# function onto a differently-named expression class (e.g.
# DATE_TRUNC -> TimestampTrunc, TO_CHAR -> TimeToStr, STRING_AGG ->
# GroupConcat, NOW -> CurrentTimestamp), the sqlglot canonical name
# is listed alongside the PostgreSQL name so both representations
# are matched by _function_names(). Everything else is rejected by
# default. No allowed function performs I/O, reads server files or
# configuration, manipulates large objects/sequences, changes
# session/server state, or reaches another server.
_ALLOWED_FUNCTIONS = frozenset(
    {
        # Aggregates
        "sum",
        "count",
        "avg",
        "min",
        "max",
        "bool_and",
        "logical_and",  # sqlglot class name for BOOL_AND
        "bool_or",
        "logical_or",  # sqlglot class name for BOOL_OR
        "string_agg",
        "group_concat",  # sqlglot class name for STRING_AGG
        "array_agg",
        "stddev",
        "stddev_pop",
        "stddev_samp",
        "variance",
        "var_pop",
        "var_samp",
        "percentile_cont",
        "percentile_disc",
        # Math and conditional scalars
        "abs",
        "ceil",
        "ceiling",
        "floor",
        "round",
        "trunc",
        "mod",
        "power",
        "pow",
        "sqrt",
        "cbrt",
        "exp",
        "ln",
        "log",
        "sign",
        "gcd",
        "lcm",
        "greatest",
        "least",
        "coalesce",
        "nullif",
        # Text scalars
        "lower",
        "upper",
        "initcap",
        "length",
        "char_length",
        "character_length",
        "octet_length",
        "trim",
        "btrim",
        "ltrim",
        "rtrim",
        "substring",
        "substr",
        "left",
        "right",
        "replace",
        "concat",
        "concat_ws",
        "split_part",
        "starts_with",
        "position",
        "strpos",
        "str_position",  # sqlglot class name for POSITION/STRPOS
        # Date/time scalars
        "date_trunc",
        "timestamp_trunc",  # sqlglot PostgreSQL mapping for DATE_TRUNC
        "extract",
        "date_part",
        "age",
        "date",
        "time",
        "timestamp",
        "now",
        "current_date",
        "current_time",
        "current_timestamp",
        "make_date",
        "make_time",
        "time_from_parts",  # sqlglot PostgreSQL mapping for MAKE_TIME
        "make_timestamp",
        "timestamp_from_parts",  # sqlglot PostgreSQL mapping for MAKE_TIMESTAMP
        # Conversion/formatting (CAST and :: both parse to Cast)
        "cast",
        "try_cast",
        "to_char",
        "time_to_str",  # sqlglot PostgreSQL mapping for TO_CHAR
        "to_number",
        "to_date",
        "str_to_date",  # sqlglot PostgreSQL mapping for TO_DATE
        "to_timestamp",
        "str_to_time",  # sqlglot PostgreSQL mapping for TO_TIMESTAMP(text, ...)
        "unix_to_time",  # sqlglot PostgreSQL mapping for TO_TIMESTAMP(double)
        # Structural / operator constructs (not free-standing calls):
        # CASE expression, COLLATE operator, ARRAY[...] constructor
        # and the pure JSON/array operator classes.
        "case",
        "collate",
        "array",
        "array_cat",
        "array_length",
        "array_size",
        "cardinality",
        "string_to_array",
        "array_to_string",
        "json_extract",
        "json_extract_scalar",
        "jsonb_extract",
        "jsonb_extract_scalar",
        "jsonb_contains",
        "jsonb_exists",
        "array_contains_all",
        "array_overlaps",
    }
)

# Explicitly dangerous PostgreSQL capabilities, rejected with the
# "dangerous_function" code (kept distinct from merely unapproved
# functions). The allowlist above already rejects everything not
# listed there; this set preserves a stable, specific signal for
# known-dangerous names and covers name families by prefix.
_DANGEROUS_FUNCTIONS = frozenset(
    {
        # Sleep / denial-of-service timers
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "sleep",
        # dblink family (remainder covered by prefix below)
        "dblink",
        "dblink_exec",
        # Server-side file access
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_ls_logdir",
        "pg_ls_waldir",
        "pg_ls_tmpdir",
        "pg_stat_file",
        "pg_logdir_ls",
        # Large-object manipulation (remainder covered by "lo_" prefix)
        "lo_export",
        "lo_import",
        # Configuration access/mutation and RNG state
        "set_config",
        "current_setting",
        "setseed",
        # Backend / server administration and replication
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_create_restore_point",
        "pg_switch_wal",
        "pg_start_backup",
        "pg_stop_backup",
        "pg_promote",
        "pg_create_physical_replication_slot",
        "pg_drop_replication_slot",
        "pg_replication_slot_advance",
        # Session side effects and sequence state
        "pg_notify",
        "nextval",
        "setval",
        "currval",
    }
)

# "pg_advisory_*" covers the advisory-lock family (session/transaction
# locks with shared/try/unlock variants).
_DANGEROUS_FUNCTION_PREFIXES = ("dblink", "lo_", "pg_advisory_")


class SqlValidationError(Exception):
    """A safe validation precondition failure (programmer/stale-state error)."""


@dataclass(frozen=True)
class _Binding:
    """One aliasable FROM/JOIN entry within a single SELECT scope."""

    alias: str  # PostgreSQL-normalized alias (unquoted folded, quoted exact)
    kind: str  # "table" (real inventory table) or "cte"
    qualified_name: str  # canonical schema.table for tables; CTE name for CTEs
    columns: dict[str, str] = field(default_factory=dict)  # ordinary/projection allowed
    physical_columns: frozenset[str] = field(default_factory=frozenset)  # all physical names
    join_columns: dict[str, str] = field(default_factory=dict)  # selected + join-only keys
    lineage: dict[str, tuple[str, str]] = field(default_factory=dict)  # CTE output -> physical column
    explicit_alias: bool = False  # True when AS alias declared (hides physical name)


@dataclass(frozen=True)
class _CteScopeEntry:
    columns: tuple[str, ...]
    lineage: dict[str, tuple[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class _ProjectionOutput:
    name: str | None
    lineage: tuple[str, str] | None = None


@dataclass(frozen=True)
class _ValidationContext:
    inventory: SchemaInventory
    selection: SchemaSelectionResult
    selected_table_names: frozenset[str]  # canonical qualified names
    allowed_join_pairs: frozenset[tuple[tuple[str, str], tuple[str, str]]]
    allowed_join_groups: tuple[frozenset[tuple[tuple[str, str], tuple[str, str]]], ...]
    join_columns_by_table: dict[str, dict[str, str]] = field(default_factory=dict)
    declared_cte_names: frozenset[str] = frozenset()


def _issue(code: str, message: str) -> SqlValidationDetail:
    return SqlValidationDetail(code=code, message=message)


def _text_arg(node: Any, key: str) -> str:
    value = node.args.get(key) if hasattr(node, "args") else None
    if value is None:
        return ""
    if isinstance(value, expressions.Expression):
        return value.name or ""
    return str(value)


def _identifier_text(node: Any) -> str:
    """
    PostgreSQL identifier normalization from SQLGlot AST metadata.

    Unquoted identifiers fold to lowercase; quoted identifiers preserve
    their exact spelling. Never applies universal case folding to quoted
    identifiers.
    """
    if node is None:
        return ""
    if isinstance(node, exp.Identifier):
        raw = node.name or ""
        return raw if node.args.get("quoted") else raw.lower()
    if isinstance(node, exp.TableAlias):
        return _identifier_text(node.this)
    if isinstance(node, expressions.Expression):
        inner = node.args.get("this") if hasattr(node, "args") else None
        if isinstance(inner, exp.Identifier):
            return _identifier_text(inner)
        raw = getattr(node, "name", "") or ""
        return raw.lower()
    if isinstance(node, str):
        return node.lower()
    return ""


def _table_name(table: Any) -> str:
    return _identifier_text(table.args.get("this"))


def _table_schema(table: Any) -> str:
    return _identifier_text(table.args.get("db"))


def _raw_alias(node: Any) -> str:
    alias = node.args.get("alias") if hasattr(node, "args") else None
    if alias is None:
        return ""
    if isinstance(alias, expressions.Expression):
        return _identifier_text(alias)
    if isinstance(alias, str):
        return alias.lower()
    return ""


def _column_parts(column: Any) -> tuple[str, str, str]:
    name = _identifier_text(column.args.get("this"))
    qualifier = _identifier_text(column.args.get("table"))
    schema_name = _identifier_text(column.args.get("db"))
    return name, qualifier, schema_name


def _find_inventory_table_exact(
    inventory: SchemaInventory, schema_name: str, table_name: str
) -> Any:
    """Exact canonical table lookup after PostgreSQL identifier normalization."""
    matches = [
        table
        for table in inventory.tables
        if table.schema_name == schema_name and table.name == table_name
    ]
    return matches[0] if len(matches) == 1 else None


def _function_names(node: Any) -> frozenset[str]:
    """
    All lower-case names this function node may be known by.

    Consistent across sqlglot representations: `Anonymous` (and
    `AnonymousAggFunc`) nodes carry the raw written name in `this`
    (its `sql_names()` is only "anonymous"), while known function
    classes expose every `sql_names()` entry -- the canonical name
    plus aliases such as CEILING for Ceil or BOOL_AND for
    LogicalAnd. Matching any of these against the allowlist keeps
    class-mapped and anonymous spellings of the same PostgreSQL
    function equivalent, and fails closed (unknown -> rejected)
    when no name can be determined.
    """
    if isinstance(node, exp.Anonymous) or type(node).__name__ == "AnonymousAggFunc":
        try:
            raw = node.name or ""
        except Exception:  # defensive: name lookup must never crash validation
            raw = ""
        return frozenset({raw.lower()}) if raw else frozenset()
    names: set[str] = set()
    sql_names = getattr(node, "sql_names", None)
    if callable(sql_names):
        try:
            names = {str(name).lower() for name in (sql_names() or []) if name}
        except Exception:  # defensive: name lookup must never crash validation
            names = set()
    if not names:
        names = {type(node).__name__.lower()}
    return frozenset(names)


def _is_qualified_function(node: Any, parent: Any) -> bool:
    """
    True when the call is schema/catalog-qualified in any form.

    In sqlglot 25.34.1 the PostgreSQL parser turns
    `qualifier.function(args)` -- including catalog.schema.function
    and quoted qualifiers -- into `Dot(this=qualifier,
    expression=<Func>)` with an *anonymous* node for the function,
    so the unqualified name alone must never be trusted. The
    `db`/`catalog` arg check covers representations that carry
    qualification on the function node itself.
    """
    if isinstance(parent, exp.Dot) and parent.args.get("expression") is node:
        return True
    if node.args.get("db") or node.args.get("catalog"):
        return True
    if isinstance(node, exp.Anonymous):
        this = node.args.get("this")
        if isinstance(this, exp.Dot):
            return True
        if isinstance(this, exp.Column) and (
            this.args.get("table") or this.args.get("db") or this.args.get("catalog")
        ):
            return True
    return False


def _validate_function(
    node: Any, parent: Any, issues: list[SqlValidationDetail]
) -> None:
    """
    Apply the Step 5A allowlist policy to one function node.

    Fail-closed order: the structural `If` nodes sqlglot builds for
    WHEN clauses of a CASE expression are not function calls and
    pass; explicitly dangerous names (including dblink/lo_/
    pg_advisory_ families) are rejected as `dangerous_function`;
    any schema-qualified call is rejected; otherwise the call
    passes only when one of its names is allowlisted.
    """
    if isinstance(node, exp.If) and isinstance(parent, exp.Case):
        return
    names = _function_names(node)
    if names & _DANGEROUS_FUNCTIONS or any(
        name.startswith(prefix)
        for name in names
        for prefix in _DANGEROUS_FUNCTION_PREFIXES
    ):
        issues.append(
            _issue(
                "dangerous_function",
                "That function is not allowed in generated queries.",
            )
        )
        return
    if _is_qualified_function(node, parent):
        issues.append(
            _issue(
                "unapproved_function",
                "Schema-qualified function calls are not allowed.",
            )
        )
        return
    if not (names & _ALLOWED_FUNCTIONS):
        issues.append(
            _issue(
                "unapproved_function",
                "That function is not allowed in generated queries.",
            )
        )


def _walk_level(root: Any) -> tuple[list[tuple[Any, Any]], bool]:
    """
    Breadth-first walk of one SELECT level.

    Does not descend into nested selects/CTEs/subqueries (reported via
    the second return value). Returns (node,parent) pairs in document
    order.
    """
    visited: list[tuple[Any, Any]] = []
    nested_found = False
    queue: deque[tuple[Any, Any]] = deque([(root, None)])

    while queue:
        node, parent = queue.popleft()
        visited.append((node, parent))

        if node is not root and isinstance(
            node, (exp.Select, exp.Subquery, exp.CTE, exp.With)
        ):
            nested_found = True
            continue

        # A SELECT's own WITH clause is validated separately so its CTE
        # bodies are not mistaken for nested subqueries.
        for key, value in node.args.items():
            if isinstance(node, exp.Select) and key == "with":
                continue
            if isinstance(value, expressions.Expression):
                queue.append((value, node))
            elif isinstance(value, (list, tuple)):
                for item in value:
                    if isinstance(item, expressions.Expression):
                        queue.append((item, node))
            elif isinstance(value, dict):
                for item in value.values():
                    if isinstance(item, expressions.Expression):
                        queue.append((item, node))

    return visited, nested_found


def _allowed_columns_by_table(
    inventory: SchemaInventory,
    selection: SchemaSelectionResult,
) -> dict[str, dict[str, str]]:
    """
    Canonical qualified table -> {normalized column -> actual column}.

    Ordinary/projection authorization is limited to columns explicitly
    selected by the schema selector. Primary-key and relationship-key
    columns that are only needed to evaluate approved JOIN ON
    conditions are kept in a separate join-only map and never become
    projectable or usable in WHERE/HAVING/SELECT expressions merely
    because they are join keys. Names are matched exactly after
    PostgreSQL identifier normalization so distinct quoted columns such
    as name and "Name" never collapse.
    """
    selected_columns: dict[tuple[str, str], set[str]] = {}
    for reference in selection.selected_columns:
        key = (reference.schema_name, reference.table)
        selected_columns.setdefault(key, set()).add(reference.column)

    allowed: dict[str, dict[str, str]] = {}
    for table_name in selection.selected_tables:
        parts = table_name.split(".")
        if len(parts) != 2:
            continue
        table = _find_inventory_table_exact(inventory, parts[0], parts[1])
        if table is None:
            continue
        key = (table.schema_name, table.name)
        actual = {column.name: column.name for column in table.columns}
        wanted = selected_columns.get(key, set())
        allowed[f"{key[0]}.{key[1]}"] = {
            name: actual[name] for name in wanted if name in actual
        }

    return allowed


def _join_columns_by_table(
    inventory: SchemaInventory,
    selection: SchemaSelectionResult,
    allowed_columns: dict[str, dict[str, str]],
) -> dict[str, dict[str, str]]:
    """
    Columns resolvable inside approved JOIN ON conditions only.

    This is the union of ordinary selected columns, relationship
    source/target key columns, and selected-table primary-key columns
    (all intersected with real inventory columns). It is consulted only
    by JOIN ON validation and the JOIN-ON-aware column walk.
    """
    relationship_columns: dict[tuple[str, str], set[str]] = {}
    for relationship in selection.relevant_relationships:
        source_parts = relationship.source_qualified_name.split(".")
        if len(source_parts) == 2:
            key = (source_parts[0], source_parts[1])
            relationship_columns.setdefault(key, set()).update(
                relationship.source_columns
            )
        if relationship.target_qualified_name:
            target_parts = relationship.target_qualified_name.split(".")
            if len(target_parts) == 2:
                key = (target_parts[0], target_parts[1])
                relationship_columns.setdefault(key, set()).update(
                    relationship.target_columns
                )

    join_allowed: dict[str, dict[str, str]] = {}
    for table_name in selection.selected_tables:
        parts = table_name.split(".")
        if len(parts) != 2:
            continue
        table = _find_inventory_table_exact(inventory, parts[0], parts[1])
        if table is None:
            continue
        key = (table.schema_name, table.name)
        qualified = f"{key[0]}.{key[1]}"
        actual = {column.name: column.name for column in table.columns}
        wanted = set(allowed_columns.get(qualified, {}).keys())
        wanted.update(relationship_columns.get(key, set()))
        wanted.update(table.primary_key_columns)
        join_allowed[qualified] = {
            name: actual[name] for name in wanted if name in actual
        }

    return join_allowed


def _allowed_join_pairs(
    selection: SchemaSelectionResult,
) -> frozenset[tuple[tuple[str, str], tuple[str, str]]]:
    pairs: set[tuple[tuple[str, str], tuple[str, str]]] = set()
    for relationship in selection.relevant_relationships:
        source = relationship.source_qualified_name
        target = (
            relationship.target_qualified_name
            if relationship.target_qualified_name
            else None
        )
        if target is None:
            continue
        for source_column, target_column in zip(
            relationship.source_columns, relationship.target_columns
        ):
            left = (source, source_column)
            right = (target, target_column)
            pairs.add(tuple(sorted([left, right])))  # type: ignore[arg-type]
    return frozenset(pairs)


def _allowed_join_groups(
    selection: SchemaSelectionResult,
) -> tuple[frozenset[tuple[tuple[str, str], tuple[str, str]]], ...]:
    """
    J-05: approved FK relationships as separate, complete groups.

    Unlike _allowed_join_pairs, relationship identity is preserved:
    each group holds every index-aligned column pair of one
    relationship in the same normalized/sorted pair format.
    Relationships without a target, with no source columns, or with
    mismatched source/target column counts are skipped outright
    (never truncated via zip). The tuple order is deterministic.
    """
    groups: list[frozenset[tuple[tuple[str, str], tuple[str, str]]]] = []
    for relationship in selection.relevant_relationships:
        target = (
            relationship.target_qualified_name
            if relationship.target_qualified_name
            else None
        )
        if target is None:
            continue
        source_columns = relationship.source_columns
        target_columns = relationship.target_columns
        if not source_columns or len(source_columns) != len(target_columns):
            continue
        source = relationship.source_qualified_name
        group = frozenset(
            tuple(
                sorted([(source, source_column), (target, target_column)])  # type: ignore[arg-type]
            )
            for source_column, target_column in zip(
                source_columns, target_columns
            )
        )
        if group:
            groups.append(group)
    return tuple(sorted(groups, key=lambda group: sorted(group)))


def _find_binding(
    name: str,
    schema_name: str,
    context: _ValidationContext,
    allowed_columns: dict[str, dict[str, str]],
    cte_scope: dict[str, _CteScopeEntry],
    issues: list[SqlValidationDetail],
) -> _Binding | None:
    alias_hint = name

    if not schema_name and name in cte_scope:
        entry = cte_scope[name]
        outputs = {output: output for output in entry.columns}
        return _Binding(
            alias=alias_hint,
            kind="cte",
            qualified_name=name,
            columns=outputs,
            physical_columns=frozenset(entry.columns),
            join_columns=dict(outputs),
            lineage=dict(entry.lineage),
        )

    if not schema_name and name in context.declared_cte_names:
        issues.append(
            _issue(
                "unsupported_construct",
                f"CTE '{name}' cannot be referenced before it is defined; forward and recursive CTE references are not supported.",
            )
        )
        return None

    table: Any = None
    if schema_name:
        table = _find_inventory_table_exact(context.inventory, schema_name, name)
        if table is None:
            issues.append(
                _issue(
                    "unknown_table",
                    f"Table '{schema_name}.{name}' does not exist in the selected schema.",
                )
            )
            return None
    else:
        # J-04: unqualified physical tables are rejected outright.
        # Binding them to the selected schema would diverge from
        # PostgreSQL search_path resolution at execution time.
        # Unqualified CTE references are handled above and unaffected.
        issues.append(
            _issue(
                "ambiguous_table",
                f"Table name '{name}' is ambiguous; qualify it with a schema.",
            )
        )
        return None

    qualified = table.qualified_name
    if qualified not in context.selected_table_names:
        issues.append(
            _issue(
                "table_not_selected",
                f"Table '{qualified}' is not part of the selected schema for this question.",
            )
        )
        return None

    return _Binding(
        alias=alias_hint,
        kind="table",
        qualified_name=qualified,
        columns=allowed_columns.get(qualified, {}),
        physical_columns=frozenset(column.name for column in table.columns),
        join_columns=context.join_columns_by_table.get(qualified, {}),
    )


def _register_table(
    table_node: Any,
    context: _ValidationContext,
    allowed_columns: dict[str, dict[str, str]],
    cte_scope: dict[str, _CteScopeEntry],
    issues: list[SqlValidationDetail],
) -> _Binding | None:
    if not isinstance(table_node, exp.Table):
        issues.append(
            _issue(
                "unsupported_construct",
                "Derived tables and subqueries in FROM are not supported.",
            )
        )
        return None

    if _text_arg(table_node, "catalog"):
        issues.append(
            _issue(
                "unsupported_construct",
                "Catalog-qualified table references are not supported.",
            )
        )
        return None

    name = _table_name(table_node)
    schema_name = _table_schema(table_node)
    binding = _find_binding(
        name, schema_name, context, allowed_columns, cte_scope, issues
    )
    if binding is None:
        return None

    raw_alias = _raw_alias(table_node)
    alias = raw_alias or name
    return _Binding(
        alias=alias,
        kind=binding.kind,
        qualified_name=binding.qualified_name,
        columns=binding.columns,
        physical_columns=binding.physical_columns,
        join_columns=binding.join_columns,
        lineage=binding.lineage,
        explicit_alias=bool(raw_alias),
    )


def _resolve_column(
    column: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
    issues: list[SqlValidationDetail] | None,
    *,
    output_aliases: set[str] | None = None,
    allow_join_only: bool = False,
) -> tuple[_Binding, str] | None:
    """Resolve to (binding, normalized column). Records issues unless issues is None."""
    name, qualifier, schema_name = _column_parts(column)
    normalized = name

    if _text_arg(column, "catalog"):
        if issues is not None:
            issues.append(
                _issue(
                    "unknown_column",
                    f"Column '{name}' could not be resolved to a selected table.",
                )
            )
        return None

    def authorized(binding: _Binding) -> dict[str, str]:
        return binding.join_columns if allow_join_only else binding.columns

    if schema_name:
        matches = [
            binding
            for binding in bindings
            if binding.kind == "table"
            and binding.qualified_name == f"{schema_name}.{qualifier}"
        ]
        # An explicit alias hides the physical name in PostgreSQL, so
        # schema.table.column must not resolve against an aliased binding.
        if not qualifier or len(matches) != 1 or matches[0].explicit_alias:
            if issues is not None:
                issues.append(
                    _issue(
                        "unknown_column",
                        f"Column '{name}' could not be resolved to a selected table.",
                    )
                )
            return None
        binding = matches[0]
        if (
            normalized not in binding.physical_columns
            or normalized not in authorized(binding)
        ):
            if issues is not None:
                issues.append(
                    _issue(
                        "unknown_column",
                        f"Column '{name}' is not available in the selected schema.",
                    )
                )
            return None
        return binding, normalized

    if qualifier:
        binding = alias_map.get(qualifier)
        if binding is None:
            if issues is not None:
                issues.append(
                    _issue(
                        "unknown_table_alias",
                        f"Unknown table or alias '{qualifier}'.",
                    )
                )
            return None
        if (
            normalized not in binding.physical_columns
            or normalized not in authorized(binding)
        ):
            if issues is not None:
                issues.append(
                    _issue(
                        "unknown_column",
                        f"Column '{name}' is not available in the selected schema.",
                    )
                )
            return None
        return binding, normalized

    if output_aliases is not None and normalized in output_aliases:
        return None, normalized  # output alias reference (ORDER BY / GROUP BY only)

    # PostgreSQL resolves unqualified names against all physical columns
    # in scope first; ambiguity exists even when only one of those columns
    # is in the selected-column allowlist.
    candidates = [
        binding
        for binding in bindings
        if normalized in binding.physical_columns
    ]
    if not candidates:
        if issues is not None:
            issues.append(
                _issue(
                    "unknown_column",
                    f"Column '{name}' is not available in the selected schema.",
                )
            )
        return None
    if len(candidates) > 1:
        if issues is not None:
            issues.append(
                _issue(
                    "ambiguous_column",
                    f"Column '{name}' is ambiguous; qualify it with a table.",
                )
            )
        return None
    if normalized not in authorized(candidates[0]):
        if issues is not None:
            issues.append(
                _issue(
                    "unknown_column",
                    f"Column '{name}' is not available in the selected schema.",
                )
            )
        return None
    return candidates[0], normalized


def _unwrap_paren(node: Any) -> Any:
    """Strip Paren wrappers; parentheses do not change an operand."""
    while isinstance(node, exp.Paren) and node.this is not None:
        node = node.this
    return node


def _flatten_conjuncts(node: Any) -> list[Any]:
    conjuncts: list[Any] = []
    stack: list[Any] = [node]
    while stack:
        current = _unwrap_paren(stack.pop())
        if isinstance(current, exp.And):
            stack.append(current.expression)
            stack.append(current.this)
        else:
            conjuncts.append(current)
    return conjuncts


def _is_within_join_on(node: Any, select: Any) -> bool:
    """True only when `node` is inside a JOIN ON expression of `select`."""
    child = node
    parent = getattr(node, "parent", None)
    while parent is not None and parent is not select:
        if isinstance(parent, exp.Join):
            return child is parent.args.get("on")
        child = parent
        parent = getattr(parent, "parent", None)
    return False


def _validate_join(
    join: Any,
    introduced_binding: _Binding | None,
    earlier_aliases: frozenset[str],
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
    context: _ValidationContext,
    issues: list[SqlValidationDetail],
) -> None:
    """
    Validate one JOIN against approved FK relationships (J-01/J-02).

    Cross-table equalities must be direct Column = Column pairs in
    `context.allowed_join_pairs`; expression-wrapped operands
    (CAST/COALESCE/arithmetic/CASE/ANY/...) never bypass the pair
    check. Cross-table comparisons are unsupported. Same-table and
    column-to-literal predicates are preserved as additional
    filters but never count as anchors. Every JOIN must contain
    every column pair of at least one complete approved FK
    relationship connecting the binding this JOIN introduces to a
    binding introduced earlier.
    """
    method = str(join.args.get("method") or "").upper()
    kind = str(join.args.get("kind") or "").upper()
    if "NATURAL" in method or "NATURAL" in kind:
        issues.append(
            _issue(
                "unsupported_construct",
                "NATURAL JOIN is not supported; use explicit ON conditions.",
            )
        )
        return
    if "CROSS" in method or "CROSS" in kind:
        issues.append(
            _issue("cross_join", "CROSS JOIN is not allowed.")
        )
        return
    if join.args.get("using"):
        issues.append(
            _issue(
                "unsupported_construct",
                "JOIN ... USING is not supported; use explicit ON conditions.",
            )
        )
        return

    on_expression = join.args.get("on")
    if on_expression is None:
        # J-03: in sqlglot 25.34.1 a comma-separated FROM entry parses
        # as a bare Join(this=Table) with no on/using/method -- the
        # same shape as an explicit JOIN without ON -- so both are
        # rejected here, whether or not the table is referenced.
        issues.append(
            _issue(
                "cartesian_join",
                "A JOIN without an ON condition would create a Cartesian product; comma-separated FROM entries are not allowed, use explicit JOIN ... ON conditions.",
            )
        )
        return

    def columns_in(node: Any) -> list[Any]:
        if not isinstance(node, exp.Expression):
            return []
        return [item for item in node.walk() if isinstance(item, exp.Column)]

    def is_safe_one_sided(other: Any, column_binding: _Binding | None) -> bool:
        """True when `other` references no column, or only `column_binding`."""
        other_columns = columns_in(other)
        if not other_columns:
            return True
        if column_binding is None:
            return False
        for other_column in other_columns:
            resolved = _resolve_column(
                other_column,
                bindings,
                alias_map,
                None,
                allow_join_only=True,
            )
            if (
                resolved is None
                or resolved[0] is None
                or resolved[0].alias != column_binding.alias
            ):
                return False
        return True

    def physical_join_column(
        binding: _Binding, column_name: str
    ) -> tuple[str, str] | None:
        if binding.kind == "table":
            return binding.qualified_name, column_name
        if binding.kind == "cte":
            return binding.lineage.get(column_name)
        return None

    def check_direct_pair(
        left: Any, right: Any
    ) -> tuple[
        _Binding,
        str,
        _Binding,
        str,
        tuple[str, str],
        tuple[str, str],
    ] | None:
        """Resolve a direct Column pair and map CTE outputs to physical lineage."""
        resolved_left = _resolve_column(
            left,
            bindings,
            alias_map,
            None,
            allow_join_only=True,
        )
        resolved_right = _resolve_column(
            right,
            bindings,
            alias_map,
            None,
            allow_join_only=True,
        )
        if resolved_left is None or resolved_right is None:
            return None  # global column walk reports the resolution issue
        left_binding, left_column = resolved_left
        right_binding, right_column = resolved_right
        if left_binding is None or right_binding is None:
            return None  # alias reference; not a join equality
        if left_binding.alias == right_binding.alias:
            return None  # same-table condition, not a join key
        left_physical = physical_join_column(left_binding, left_column)
        right_physical = physical_join_column(right_binding, right_column)
        if left_physical is None or right_physical is None:
            issues.append(
                _issue(
                    "unapproved_join",
                    "JOIN conditions must match a foreign-key relationship between selected tables.",
                )
            )
            return None
        return (
            left_binding,
            left_column,
            right_binding,
            right_column,
            left_physical,
            right_physical,
        )

    anchor_pairs: set[tuple[tuple[str, str], tuple[str, str]]] = set()

    for conjunct in _flatten_conjuncts(on_expression):
        if isinstance(conjunct, exp.EQ):
            left = _unwrap_paren(conjunct.this)
            right = _unwrap_paren(conjunct.expression)
            if isinstance(left, exp.Column) and isinstance(right, exp.Column):
                pair_resolution = check_direct_pair(left, right)
                if pair_resolution is None:
                    continue
                (
                    left_binding,
                    _left_column,
                    right_binding,
                    _right_column,
                    left_physical,
                    right_physical,
                ) = pair_resolution
                pair = tuple(sorted([left_physical, right_physical]))
                if pair not in context.allowed_join_pairs:
                    issues.append(
                        _issue(
                            "unapproved_join",
                            "JOIN conditions must match a foreign-key relationship between selected tables.",
                        )
                    )
                elif introduced_binding is not None and (
                    (
                        left_binding.alias == introduced_binding.alias
                        and right_binding.alias in earlier_aliases
                    )
                    or (
                        right_binding.alias == introduced_binding.alias
                        and left_binding.alias in earlier_aliases
                    )
                ):
                    anchor_pairs.add(pair)
            elif isinstance(left, exp.Column) or isinstance(right, exp.Column):
                column_side = left if isinstance(left, exp.Column) else right
                other = right if isinstance(left, exp.Column) else left
                resolved = _resolve_column(
                    column_side,
                    bindings,
                    alias_map,
                    None,
                    allow_join_only=True,
                )
                if resolved is None:
                    continue  # global column walk reports the resolution issue
                if not is_safe_one_sided(other, resolved[0]):
                    issues.append(
                        _issue(
                            "unsupported_join_condition",
                            "JOIN equalities must compare direct columns from the joined tables or a column to a literal.",
                        )
                    )
            else:
                issues.append(
                    _issue(
                        "unsupported_join_condition",
                        "JOIN conditions must compare columns from the joined tables.",
                    )
                )
        elif isinstance(
            conjunct,
            (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NEQ, exp.Like, exp.ILike),
        ):
            left = _unwrap_paren(conjunct.this)
            right = _unwrap_paren(conjunct.expression)
            if isinstance(left, exp.Column) and isinstance(right, exp.Column):
                pair_resolution = check_direct_pair(left, right)
                if pair_resolution is None:
                    continue  # unresolved, alias reference, or same-table comparison
                issues.append(
                    _issue(
                        "unsupported_join_condition",
                        "Cross-table comparisons in JOIN ON clauses are not supported.",
                    )
                )
            elif isinstance(left, exp.Column) or isinstance(right, exp.Column):
                column_side = left if isinstance(left, exp.Column) else right
                other = right if isinstance(left, exp.Column) else left
                resolved = _resolve_column(
                    column_side,
                    bindings,
                    alias_map,
                    None,
                    allow_join_only=True,
                )
                if resolved is None:
                    continue  # global column walk reports the resolution issue
                if not is_safe_one_sided(other, resolved[0]):
                    issues.append(
                        _issue(
                            "unsupported_join_condition",
                            "Cross-table comparisons in JOIN ON clauses are not supported.",
                        )
                    )
            else:
                issues.append(
                    _issue(
                        "unsupported_join_condition",
                        "JOIN conditions must compare columns from the joined tables.",
                    )
                )
        else:
            issues.append(
                _issue(
                    "unsupported_join_condition",
                    "Only simple equality and comparison conditions are allowed in ON clauses.",
                )
            )

    if not any(group <= anchor_pairs for group in context.allowed_join_groups):
        issues.append(
            _issue(
                "unapproved_join",
                "Each JOIN must include an equality on an approved foreign-key relationship for the joined table.",
            )
        )


def _output_names(select: Any) -> tuple[list[str], set[str]]:
    outputs: list[str] = []
    aliases: set[str] = set()
    for projection in select.args.get("expressions") or []:
        if isinstance(projection, exp.Alias):
            alias = _raw_alias(projection)
            if alias:
                outputs.append(alias)
                aliases.add(alias)
        elif isinstance(projection, exp.Column):
            name, _qualifier, _schema = _column_parts(projection)
            if name:
                outputs.append(name)
    return outputs, aliases


def _projection_outputs(
    select: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
) -> list[_ProjectionOutput]:
    """Per-projection inferred output name and physical-column lineage."""
    outputs: list[_ProjectionOutput] = []
    for projection in select.args.get("expressions") or []:
        if isinstance(projection, exp.Alias):
            name = _raw_alias(projection) or None
            expression = projection.this
        elif isinstance(projection, exp.Column):
            column_name, _qualifier, _schema = _column_parts(projection)
            name = column_name or None
            expression = projection
        else:
            name = None
            expression = projection

        lineage: tuple[str, str] | None = None
        unwrapped = (
            _unwrap_paren(expression)
            if isinstance(expression, exp.Expression)
            else expression
        )
        if isinstance(unwrapped, exp.Column):
            resolved = _resolve_column(unwrapped, bindings, alias_map, None)
            if resolved is not None and resolved[0] is not None:
                binding, column_name = resolved
                if binding.kind == "table":
                    lineage = (binding.qualified_name, column_name)
                elif binding.kind == "cte":
                    lineage = binding.lineage.get(column_name)
        outputs.append(_ProjectionOutput(name=name, lineage=lineage))
    return outputs


def _simple_output_alias_context(
    column: Any, parent: Any, select: Any
) -> str | None:
    """Return 'order'/'group' for a simple output-alias reference only."""
    order_clause = select.args.get("order")
    if isinstance(order_clause, exp.Expression):
        if (
            isinstance(parent, exp.Ordered)
            and parent.this is column
            and parent.parent is order_clause
        ):
            return "order"
        if parent is order_clause and column in (
            order_clause.expressions or []
        ):
            return "order"
    group_clause = select.args.get("group")
    if (
        isinstance(group_clause, exp.Expression)
        and parent is group_clause
        and column in (group_clause.expressions or [])
    ):
        return "group"
    return None


def _validate_select(
    select: Any,
    context: _ValidationContext,
    allowed_columns: dict[str, dict[str, str]],
    cte_scope: dict[str, _CteScopeEntry],
    issues: list[SqlValidationDetail],
    *,
    own_with_handled: bool = False,
) -> list[_ProjectionOutput]:
    """Validate one SELECT level; returns projection names and lineage."""
    if select.args.get("with") is not None and not own_with_handled:
        issues.append(
            _issue(
                "unsupported_construct",
                "Nested CTEs are not supported.",
            )
        )
    if select.args.get("into"):
        issues.append(
            _issue("select_into", "SELECT INTO is not allowed.")
        )
    if select.args.get("locks") or select.args.get("lock"):
        issues.append(
            _issue(
                "unsupported_construct",
                "Locking clauses (FOR UPDATE / FOR SHARE) are not supported.",
            )
        )

    # --- register FROM/JOIN table bindings (two-pass: tables first) ---
    bindings: list[_Binding] = []
    alias_map: dict[str, _Binding] = {}

    def register(table_node: Any) -> _Binding | None:
        binding = _register_table(
            table_node, context, allowed_columns, cte_scope, issues
        )
        if binding is None:
            return None
        if binding.alias in alias_map:
            issues.append(
                _issue(
                    "duplicate_alias",
                    f"Duplicate table alias '{binding.alias}'.",
                )
            )
            return None
        bindings.append(binding)
        alias_map[binding.alias] = binding
        return binding

    from_clause = select.args.get("from")
    if from_clause is not None:
        register(from_clause.this)
        # J-03: additional comma-separated FROM entries are cartesian
        # joins. In sqlglot 25.34.1 the PostgreSQL parser represents
        # them as bare Join nodes (no on/using/method), which
        # _validate_join already rejects via its missing-ON branch;
        # this guard covers the From.expressions representation.
        if from_clause.args.get("expressions"):
            issues.append(
                _issue(
                    "cartesian_join",
                    "Comma-separated FROM entries would create a Cartesian product; use explicit JOIN ... ON conditions.",
                )
            )
    joins = select.args.get("joins") or []
    # Per JOIN (J-02): the binding it introduces and the aliases that
    # were already introduced earlier in the FROM/JOIN sequence. An
    # FK equality can anchor a JOIN only across that boundary.
    join_bindings: list[_Binding | None] = []
    earlier_aliases_by_join: list[frozenset[str]] = []
    for join in joins:
        earlier_aliases_by_join.append(frozenset(alias_map))
        if join.args.get("method") and "LATERAL" in str(
            join.args.get("method")
        ).upper():
            issues.append(
                _issue(
                    "unsupported_construct",
                    "LATERAL joins are not supported.",
                )
            )
        side = join.this
        if isinstance(side, exp.Lateral):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "LATERAL joins are not supported.",
                )
            )
            join_bindings.append(None)
            continue
        join_bindings.append(register(side))

    outputs, output_aliases = _output_names(select)
    ambiguous_output_aliases = {
        alias for alias in output_aliases if outputs.count(alias) > 1
    }

    # --- JOIN conditions against foreign-key relationships ---
    for join, introduced_binding, earlier_aliases in zip(
        joins, join_bindings, earlier_aliases_by_join
    ):
        _validate_join(
            join,
            introduced_binding,
            earlier_aliases,
            bindings,
            alias_map,
            context,
            issues,
        )

    # --- columns, stars, functions at this level ---
    visited, nested_found = _walk_level(select)
    if nested_found:
        issues.append(
            _issue(
                "unsupported_construct",
                "Subqueries are not supported.",
            )
        )

    for node, parent in visited:
        if isinstance(node, exp.Column):
            name, qualifier, schema_name = _column_parts(node)
            normalized = name
            alias_context = _simple_output_alias_context(node, parent, select)
            if (
                alias_context is not None
                and not qualifier
                and not schema_name
                and normalized in output_aliases
            ):
                if normalized in ambiguous_output_aliases:
                    issues.append(
                        _issue(
                            "ambiguous_column",
                            f"Column '{name}' is ambiguous; qualify it with a table.",
                        )
                    )
                    continue
                if alias_context == "order":
                    _resolve_column(
                        node,
                        bindings,
                        alias_map,
                        issues,
                        output_aliases=output_aliases,
                    )
                    continue
                # PostgreSQL GROUP BY gives an input column precedence
                # over an output alias of the same name.
                physical_matches = [
                    binding
                    for binding in bindings
                    if normalized in binding.physical_columns
                ]
                if len(physical_matches) > 1:
                    issues.append(
                        _issue(
                            "ambiguous_column",
                            f"Column '{name}' is ambiguous; qualify it with a table.",
                        )
                    )
                    continue
                if physical_matches:
                    _resolve_column(node, bindings, alias_map, issues)
                    continue
                _resolve_column(
                    node,
                    bindings,
                    alias_map,
                    issues,
                    output_aliases=output_aliases,
                )
                continue
            _resolve_column(
                node,
                bindings,
                alias_map,
                issues,
                allow_join_only=_is_within_join_on(node, select),
            )
        elif isinstance(node, exp.Star):
            if not isinstance(parent, exp.Count):
                issues.append(
                    _issue(
                        "select_star",
                        "SELECT * is not allowed; name the required columns explicitly.",
                    )
                )
        elif isinstance(node, exp.Window):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "Window functions are not supported.",
                )
            )
        elif isinstance(node, (exp.RegexpLike, exp.RegexpILike)):
            # PostgreSQL ~ / ~* scalar comparisons. Token provenance is
            # checked globally so MySQL REGEXP/RLIKE or REGEXP_LIKE()
            # cannot enter through this branch.
            pass
        elif isinstance(node, exp.Func):
            _validate_function(node, parent, issues)
        elif isinstance(node, exp.Operator):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "Custom OPERATOR(...) syntax is not supported.",
                )
            )
        elif isinstance(node, exp.Lock):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "Locking clauses (FOR UPDATE / FOR SHARE) are not supported.",
                )
            )

    return _projection_outputs(select, bindings, alias_map)


def _declared_cte_names(with_node: Any) -> frozenset[str]:
    if not isinstance(with_node, exp.With):
        return frozenset()
    names: set[str] = set()
    for cte in with_node.args.get("expressions") or []:
        alias = _raw_alias(cte)
        if alias:
            names.add(alias)
    return frozenset(names)


def _validate_with_clause(
    with_node: Any,
    context: _ValidationContext,
    allowed_columns: dict[str, dict[str, str]],
    cte_scope: dict[str, _CteScopeEntry],
    issues: list[SqlValidationDetail],
) -> dict[str, _CteScopeEntry]:
    """
    Validate root-level CTE definitions in declaration order.

    Each CTE body is validated as its own SELECT level with access only
    to previously defined CTEs. Data-modifying bodies and nested WITH
    clauses are rejected. Output names come from the declared column
    alias list or inferred projection names; duplicate/ambiguous names
    are rejected rather than guessed. Lineage of simple projected
    columns is retained so later JOIN ON validation can still enforce
    approved physical FK pairs.
    """
    if not isinstance(with_node, exp.With):
        issues.append(
            _issue(
                "unsupported_construct",
                "WITH clauses must contain CTE definitions.",
            )
        )
        return cte_scope

    if with_node.args.get("recursive"):
        issues.append(
            _issue(
                "unsupported_construct",
                "Recursive CTEs are not supported.",
            )
        )

    modifying_types = tuple(
        candidate
        for candidate in (
            getattr(exp, "Insert", None),
            getattr(exp, "Update", None),
            getattr(exp, "Delete", None),
            getattr(exp, "Merge", None),
        )
        if isinstance(candidate, type)
    )

    seen_names: set[str] = set()
    for cte in with_node.args.get("expressions") or []:
        alias = _raw_alias(cte)
        if not alias:
            issues.append(
                _issue(
                    "unsupported_construct",
                    "CTE definitions require a name.",
                )
            )
            continue
        if alias in seen_names:
            issues.append(
                _issue(
                    "duplicate_alias",
                    f"Duplicate CTE name '{alias}'.",
                )
            )
            continue
        seen_names.add(alias)

        body = cte.this
        while isinstance(body, exp.Subquery) and isinstance(
            body.this, exp.Expression
        ):
            body = body.this
        if not isinstance(body, exp.Select):
            if modifying_types and isinstance(body, modifying_types):
                message = (
                    "Data-modifying CTE bodies are not allowed; CTE bodies must be read-only SELECT queries."
                )
            else:
                message = "CTE bodies must be plain SELECT queries."
            issues.append(_issue("unsupported_construct", message))
            continue

        projection_outputs = _validate_select(
            body, context, allowed_columns, cte_scope, issues
        )

        column_aliases: list[str] = []
        alias_node = cte.args.get("alias")
        if isinstance(alias_node, exp.TableAlias):
            for column_alias in alias_node.args.get("columns") or []:
                if isinstance(column_alias, expressions.Expression):
                    column_aliases.append(_identifier_text(column_alias))
                elif isinstance(column_alias, str):
                    column_aliases.append(column_alias.lower())

        if column_aliases:
            if len(column_aliases) != len(projection_outputs):
                issues.append(
                    _issue(
                        "unsupported_construct",
                        "CTE column alias list must match the number of projected columns.",
                    )
                )
                continue
            names = column_aliases
            lineage: dict[str, tuple[str, str]] = {}
            for index, output_name in enumerate(names):
                output_lineage = projection_outputs[index].lineage
                if output_lineage is not None:
                    lineage[output_name] = output_lineage
        else:
            names = []
            determinable = True
            for projection in projection_outputs:
                if projection.name is None:
                    determinable = False
                    break
                names.append(projection.name)
            if not determinable:
                issues.append(
                    _issue(
                        "unsupported_construct",
                        "Every CTE projection must have a determinable output name; add an explicit column alias.",
                    )
                )
                continue
            lineage = {}
            for projection in projection_outputs:
                if projection.name is not None and projection.lineage is not None:
                    lineage[projection.name] = projection.lineage

        if len(set(names)) != len(names):
            duplicate = next(
                name for name in names if names.count(name) > 1
            )
            issues.append(
                _issue(
                    "ambiguous_column",
                    f"CTE '{alias}' has duplicate output column '{duplicate}'.",
                )
            )
            continue

        cte_scope[alias] = _CteScopeEntry(
            columns=tuple(names),
            lineage=lineage,
        )

    return cte_scope


_DOLLAR_QUOTE_TAG = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$")


@dataclass(frozen=True)
class _PlaceholderScan:
    normalized_sql: str
    positional_count: int
    placeholder_positions: tuple[int, ...]
    unsupported_forms: frozenset[str]
    has_comment: bool


def _scan_placeholders(sql: str) -> _PlaceholderScan:
    """
    Single lexical pass over raw SQL mirroring Psycopg's percent scanner.

    Psycopg scans percent sequences in the raw query bytes, including
    inside string literals, quoted identifiers, comments and dollar
    quotes. We therefore scan every region rather than copying literal
    spans verbatim:
      - ``%s`` outside literals/quoted identifiers/comments/dollar
        quotes is a supported positional placeholder and becomes ``?``
        for SQLGlot parsing.
      - ``%%`` becomes ``%`` everywhere (the SQL Psycopg sends).
      - ``%s`` inside a literal/quoted/comment/dollar region is
        ambiguous with Psycopg placeholder processing and is rejected.
      - ``%b``/``%t``, named ``%(name)s``, and any other raw percent
        are unsupported and rejected.
    The original SQL is never modified. Comment spans are also recorded
    so SQL comment rejection is lexical rather than a raw substring test.
    """
    output: list[str] = []
    output_length = 0
    positional_count = 0
    placeholder_positions: list[int] = []
    unsupported_forms: set[str] = set()
    has_comment = False
    index = 0
    length = len(sql)
    state = "normal"
    dollar_tag = ""
    block_depth = 0
    escape_string = False

    def append(text: str) -> None:
        nonlocal output_length
        output.append(text)
        output_length += len(text)

    def consume_percent(start: int, in_region: bool) -> int:
        nonlocal positional_count
        following = sql[start + 1] if start + 1 < length else ""
        if following == "%":
            append("%")
            return start + 2
        if following == "s":
            if in_region:
                unsupported_forms.add("literal_region")
            else:
                placeholder_positions.append(output_length)
                positional_count += 1
            append("?")
            return start + 2
        if following in ("b", "t"):
            unsupported_forms.add("format")
            append("?")
            return start + 2
        if following == "(":
            unsupported_forms.add("named")
            close = sql.find(")", start + 2)
            if close != -1 and close + 1 < length:
                append("?")
                return close + 2
            append("?")
            return start + 2
        unsupported_forms.add("raw_percent")
        append("%")
        return start + 1

    while index < length:
        char = sql[index]

        if state == "line_comment":
            if char == "\n":
                append("\n")
                state = "normal"
                index += 1
                continue
            if char == "%":
                index = consume_percent(index, True)
                continue
            append(char)
            index += 1
            continue

        if state == "block_comment":
            if sql.startswith("*/", index):
                block_depth -= 1
                append("*/")
                index += 2
                if block_depth == 0:
                    state = "normal"
                continue
            if sql.startswith("/*", index):
                block_depth += 1
                append("/*")
                index += 2
                continue
            if char == "%":
                index = consume_percent(index, True)
                continue
            append(char)
            index += 1
            continue

        if state == "single":
            if escape_string and char == "\\":
                chunk = sql[index : index + 2]
                append(chunk)
                index += len(chunk)
                continue
            if char == "'":
                if index + 1 < length and sql[index + 1] == "'":
                    append("''")
                    index += 2
                    continue
                append("'")
                state = "normal"
                index += 1
                continue
            if char == "%":
                index = consume_percent(index, True)
                continue
            append(char)
            index += 1
            continue

        if state == "double":
            if char == '"':
                if index + 1 < length and sql[index + 1] == '"':
                    append('""')
                    index += 2
                    continue
                append('"')
                state = "normal"
                index += 1
                continue
            if char == "%":
                index = consume_percent(index, True)
                continue
            append(char)
            index += 1
            continue

        if state == "dollar":
            if sql.startswith(dollar_tag, index):
                append(dollar_tag)
                index += len(dollar_tag)
                state = "normal"
                dollar_tag = ""
                continue
            if char == "%":
                index = consume_percent(index, True)
                continue
            append(char)
            index += 1
            continue

        # Ordinary SQL text.
        if sql.startswith("--", index):
            has_comment = True
            state = "line_comment"
            append("--")
            index += 2
            continue
        if sql.startswith("/*", index):
            has_comment = True
            state = "block_comment"
            block_depth = 1
            append("/*")
            index += 2
            continue
        if char == "'":
            escape_string = (
                index > 0
                and sql[index - 1] in "Ee"
                and (
                    index < 2
                    or not (sql[index - 2].isalnum() or sql[index - 2] in "_$")
                )
            )
            state = "single"
            append("'")
            index += 1
            continue
        if char == '"':
            state = "double"
            append('"')
            index += 1
            continue
        if char == "$":
            match = _DOLLAR_QUOTE_TAG.match(sql, index)
            if match:
                dollar_tag = match.group(0)
                state = "dollar"
                append(dollar_tag)
                index = match.end()
                continue
        if char == "%":
            index = consume_percent(index, False)
            continue
        append(char)
        index += 1

    return _PlaceholderScan(
        normalized_sql="".join(output),
        positional_count=positional_count,
        placeholder_positions=tuple(placeholder_positions),
        unsupported_forms=frozenset(unsupported_forms),
        has_comment=has_comment,
    )


def _normalize_placeholders_for_parse(
    sql: str,
) -> tuple[str, int, bool, tuple[int, ...]]:
    """
    Compatibility wrapper returning normalized SQL, positional count,
    whether a named placeholder was seen, and normalized placeholder
    positions. See _scan_placeholders for the full lexical contract.
    """
    scan = _scan_placeholders(sql)
    return (
        scan.normalized_sql,
        scan.positional_count,
        "named" in scan.unsupported_forms,
        scan.placeholder_positions,
    )


def _count_placeholders(sql: str) -> tuple[int, bool]:
    """Return (positional %s count, has_named_placeholder) via the parse scanner."""
    scan = _scan_placeholders(sql)
    return scan.positional_count, "named" in scan.unsupported_forms


def _is_valid_scalar_parameter(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, str):
        return len(value) <= PARAM_STRING_MAX_LENGTH
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def _validate_parameter_values(
    candidate: GeneratedSql, issues: list[SqlValidationDetail]
) -> None:
    """Deterministic scalar-only parameter enforcement (defense in depth)."""
    params = candidate.params
    if not isinstance(params, list) or any(
        not _is_valid_scalar_parameter(value) for value in params
    ):
        issues.append(
            _issue(
                "invalid_parameter",
                "SQL parameters must be scalar values.",
            )
        )


def _validate_placeholders(
    candidate: GeneratedSql,
    issues: list[SqlValidationDetail],
    *,
    scan: _PlaceholderScan | None = None,
) -> None:
    scan = scan or _scan_placeholders(candidate.sql)
    if scan.unsupported_forms:
        if "named" in scan.unsupported_forms:
            issues.append(
                _issue(
                    "unsupported_placeholder",
                    "Named placeholders are not supported; use positional %s placeholders.",
                )
            )
        if "format" in scan.unsupported_forms:
            issues.append(
                _issue(
                    "unsupported_placeholder",
                    "Only positional %s placeholders are supported; %b and %t placeholders are not allowed.",
                )
            )
        if "raw_percent" in scan.unsupported_forms:
            issues.append(
                _issue(
                    "unsupported_placeholder",
                    "Literal percent signs must be escaped as %%.",
                )
            )
        if "literal_region" in scan.unsupported_forms:
            issues.append(
                _issue(
                    "unsupported_placeholder",
                    "Placeholders inside string literals, quoted identifiers, comments, or dollar-quoted strings are not supported.",
                )
            )
        return
    param_count = len(candidate.params) if isinstance(candidate.params, list) else 0
    if scan.positional_count != param_count:
        issues.append(
            _issue(
                "parameter_count_mismatch",
                "The number of placeholders does not match the parameter count.",
            )
        )


def _validate_ast_placeholders(
    root: Any,
    scan: _PlaceholderScan,
    issues: list[SqlValidationDetail],
) -> None:
    """
    Cross-check lexical placeholders against SQLGlot's AST representation.

    The normalized SQL turns only supported %s placeholders into '?',
    so any additional Placeholder, named Placeholder or Parameter node
    comes from unsupported '?', ':name' or '$n' syntax.
    """
    if scan.unsupported_forms:
        return
    placeholder_nodes = [
        node for node in root.walk() if isinstance(node, exp.Placeholder)
    ]
    if any(isinstance(node, exp.Parameter) for node in root.walk()):
        issues.append(
            _issue(
                "unsupported_placeholder",
                "Positional $1-style placeholders are not supported; use positional %s placeholders.",
            )
        )
        return
    if any(node.this for node in placeholder_nodes):
        issues.append(
            _issue(
                "unsupported_placeholder",
                "Named placeholders are not supported; use positional %s placeholders.",
            )
        )
        return
    if len(placeholder_nodes) != scan.positional_count:
        issues.append(
            _issue(
                "unsupported_placeholder",
                "The SQL contains unsupported or ambiguous placeholder syntax.",
            )
        )


def _clause_placeholder_ordinals(
    normalized_sql: str, placeholder_positions: tuple[int, ...]
) -> tuple[list[int], bool]:
    """
    Ordinals (1-based) of placeholders that are the first value token
    of a LIMIT/FETCH/OFFSET clause in the normalized SQL, plus whether
    any such token could not be mapped to a real %s placeholder.
    Association is textual (token order in the normalized SQL), never
    AST traversal order; AST Placeholder nodes carry no offsets.
    """
    tokenize = getattr(sqlglot, "tokenize", None)
    if tokenize is None:
        return [], True
    try:
        tokens = tokenize(normalized_sql, read="postgres")
    except TypeError:
        try:
            tokens = tokenize(normalized_sql, "postgres")
        except Exception:
            return [], True
    except Exception:
        return [], True

    def token_type(name: str) -> Any:
        return getattr(TokenType, name, None)

    clause_types = {
        token_type(name)
        for name in ("LIMIT", "FETCH", "OFFSET")
        if token_type(name) is not None
    }
    terminator_types = {
        token_type(name)
        for name in (
            "FROM",
            "WHERE",
            "GROUP",
            "ORDER",
            "HAVING",
            "WINDOW",
            "QUALIFY",
            "JOIN",
            "LEFT",
            "RIGHT",
            "INNER",
            "OUTER",
            "FULL",
            "CROSS",
            "ON",
            "UNION",
            "INTERSECT",
            "EXCEPT",
            "INTO",
            "VALUES",
            "SEMICOLON",
        )
        if token_type(name) is not None
    }
    placeholder_type = token_type("PLACEHOLDER")
    l_paren_type = token_type("L_PAREN")
    r_paren_type = token_type("R_PAREN")

    position_to_ordinal = {
        position: index + 1 for index, position in enumerate(placeholder_positions)
    }
    ordinals: list[int] = []
    unresolved = False
    awaiting = False
    depth = 0
    clause_depth = 0
    for token in tokens:
        token_kind = getattr(token, "token_type", None)
        if token_kind in clause_types:
            awaiting = True
            clause_depth = depth
            continue
        if l_paren_type is not None and token_kind == l_paren_type:
            depth += 1
            continue
        if r_paren_type is not None and token_kind == r_paren_type:
            if awaiting and depth == clause_depth:
                awaiting = False
            depth = max(depth - 1, 0)
            continue
        if not awaiting:
            continue
        if depth == clause_depth and token_kind in terminator_types:
            awaiting = False
            continue
        if placeholder_type is not None and token_kind == placeholder_type:
            start = getattr(token, "start", None)
            ordinal = (
                position_to_ordinal.get(start) if isinstance(start, int) else None
            )
            if ordinal is None:
                unresolved = True
            else:
                ordinals.append(ordinal)
            awaiting = False
    return ordinals, unresolved


def _tokens_use_mysql_limit_comma(tokens: list[Any]) -> bool:
    """Detect MySQL LIMIT offset, count at the LIMIT clause's own depth."""
    def token_type(name: str) -> Any:
        return getattr(TokenType, name, None)

    limit_type = token_type("LIMIT")
    comma_type = token_type("COMMA")
    l_paren_type = token_type("L_PAREN")
    r_paren_type = token_type("R_PAREN")
    if limit_type is None or comma_type is None:
        return False
    terminator_types = {
        token_type(name)
        for name in (
            "OFFSET",
            "FETCH",
            "FOR",
            "UNION",
            "INTERSECT",
            "EXCEPT",
            "SEMICOLON",
            "SELECT",
            "FROM",
            "WHERE",
            "GROUP",
            "HAVING",
            "ORDER",
            "WINDOW",
            "QUALIFY",
            "INTO",
            "VALUES",
            "JOIN",
            "ON",
            "RETURNING",
        )
        if token_type(name) is not None
    }

    depth = 0
    awaiting = False
    limit_depth = 0
    for token in tokens:
        kind = getattr(token, "token_type", None)
        if awaiting:
            if l_paren_type is not None and kind == l_paren_type:
                depth += 1
                continue
            if r_paren_type is not None and kind == r_paren_type:
                if depth == limit_depth:
                    awaiting = False
                depth = max(depth - 1, 0)
                continue
            if depth == limit_depth:
                if kind == comma_type:
                    return True
                if kind in terminator_types:
                    awaiting = False
            continue
        if l_paren_type is not None and kind == l_paren_type:
            depth += 1
        elif r_paren_type is not None and kind == r_paren_type:
            depth = max(depth - 1, 0)
        elif kind == limit_type:
            awaiting = True
            limit_depth = depth
    return False


def _validate_regex_operator_syntax(
    tokens: list[Any],
    root: Any,
    issues: list[SqlValidationDetail],
) -> None:
    """
    Ensure regex AST nodes came only from PostgreSQL ~ / ~* tokens.

    SQLGlot represents ~, ~*, MySQL REGEXP/RLIKE and REGEXP_LIKE(...)
    with the same RegexpLike/RegexpILike nodes. Comparing token text
    and counts keeps the allowance narrow to the actual PostgreSQL
    operators without adding any regex function to the allowlist.
    """
    rlike_type = getattr(TokenType, "RLIKE", None)
    irlike_type = getattr(TokenType, "IRLIKE", None)
    tilde_count = 0
    tilde_star_count = 0
    invalid_syntax = False
    for token in tokens:
        kind = getattr(token, "token_type", None)
        text = getattr(token, "text", "")
        if rlike_type is not None and kind == rlike_type:
            if text == "~":
                tilde_count += 1
            else:
                invalid_syntax = True
        elif irlike_type is not None and kind == irlike_type:
            if text == "~*":
                tilde_star_count += 1
            else:
                invalid_syntax = True

    ast_tilde = sum(
        1 for node in root.walk() if isinstance(node, exp.RegexpLike)
    )
    ast_tilde_star = sum(
        1 for node in root.walk() if isinstance(node, exp.RegexpILike)
    )
    if (
        invalid_syntax
        or ast_tilde != tilde_count
        or ast_tilde_star != tilde_star_count
    ):
        issues.append(
            _issue(
                "unsupported_construct",
                "PostgreSQL regex comparisons must use the ~ or ~* operators; other regex syntax is not supported.",
            )
        )


def _validate_dialect_compatibility(
    root: Any,
    normalized_sql: str,
    issues: list[SqlValidationDetail],
) -> None:
    """Reject non-PostgreSQL syntax SQLGlot accepts or silently rewrites."""
    for node in root.walk():
        if isinstance(node, exp.Pivot):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "PIVOT and UNPIVOT are not supported.",
                )
            )
        elif isinstance(node, exp.TableSample):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "TABLESAMPLE is not supported.",
                )
            )
        elif isinstance(node, exp.Qualify):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "QUALIFY is not supported in PostgreSQL.",
                )
            )
        elif isinstance(node, exp.Group) and node.args.get("all"):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "GROUP BY ALL is not supported in PostgreSQL.",
                )
            )
        elif isinstance(node, (exp.Rollup, exp.Cube)) and not (
            node.args.get("expressions") or []
        ):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "WITH ROLLUP/CUBE is not supported in PostgreSQL.",
                )
            )
        elif isinstance(node, exp.Table) and node.args.get("only"):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "ONLY table modifiers are not supported.",
                )
            )
        elif isinstance(node, exp.Ordered) and isinstance(
            node.this, exp.Column
        ):
            ordered_column = node.this
            identifier = ordered_column.args.get("this")
            if (
                not ordered_column.args.get("table")
                and not ordered_column.args.get("db")
                and isinstance(identifier, exp.Identifier)
                and not identifier.args.get("quoted")
                and (identifier.name or "").upper() == "ALL"
            ):
                issues.append(
                    _issue(
                        "unsupported_construct",
                        "ORDER BY ALL is not supported in PostgreSQL.",
                    )
                )

    tokenize = getattr(sqlglot, "tokenize", None)
    if tokenize is None:
        return
    try:
        tokens = tokenize(normalized_sql, read="postgres")
    except TypeError:
        try:
            tokens = tokenize(normalized_sql, "postgres")
        except Exception:
            issues.append(
                _issue(
                    "parse_error",
                    "The generated SQL could not be parsed.",
                )
            )
            return
    except Exception:
        issues.append(
            _issue(
                "parse_error",
                "The generated SQL could not be parsed.",
            )
        )
        return

    if _tokens_use_mysql_limit_comma(tokens):
        issues.append(
            _issue(
                "unsupported_construct",
                "MySQL-style LIMIT offset, count syntax is not supported; use LIMIT ... OFFSET ....",
            )
        )
    _validate_regex_operator_syntax(tokens, root, issues)


def _validate_limits(
    root: Any, candidate: GeneratedSql, issues: list[SqlValidationDetail]
) -> None:
    """
    M3: every SELECT level needs an explicit LIMIT of at most 1000
    rows; FETCH counts and OFFSET values obey the same cap. Only
    non-negative integer literals and associated positional
    placeholders holding a true int are accepted.
    """
    scan = _scan_placeholders(candidate.sql)
    normalized_sql = scan.normalized_sql
    placeholder_positions = scan.placeholder_positions
    textual_ordinals, textual_unresolved = _clause_placeholder_ordinals(
        normalized_sql, placeholder_positions
    )
    for ordinal in textual_ordinals:
        if (
            not isinstance(candidate.params, list)
            or ordinal < 1
            or ordinal > len(candidate.params)
        ):
            textual_unresolved = True
            continue
        value = candidate.params[ordinal - 1]
        if type(value) is not int or value < 0 or value > _MAX_LIMIT_VALUE:
            issues.append(
                _issue(
                    "limit_too_large",
                    "The LIMIT/OFFSET parameter value is invalid or exceeds the maximum allowed.",
                )
            )

    ast_placeholder_count = 0

    def check_count(node: Any) -> None:
        nonlocal ast_placeholder_count
        unwrapped = _unwrap_paren(node) if node is not None else None
        if isinstance(unwrapped, exp.Placeholder):
            ast_placeholder_count += 1
            return
        if (
            isinstance(unwrapped, exp.Literal)
            and not unwrapped.is_string
            and re.fullmatch(r"[0-9]+", unwrapped.name or "")
        ):
            digits = (unwrapped.name or "").lstrip("0") or "0"
            if len(digits) <= 4 and int(digits) <= _MAX_LIMIT_VALUE:
                return
        issues.append(
            _issue(
                "limit_too_large",
                "LIMIT and OFFSET values must be non-negative integers within the maximum allowed.",
            )
        )

    def check_offset_node(offset_node: Any) -> None:
        expression = offset_node.args.get("expression")
        expressions = offset_node.args.get("expressions") or []
        if expression is not None:
            check_count(expression)
        for item in expressions:
            check_count(item)
        if expression is None and not expressions:
            issues.append(
                _issue(
                    "limit_too_large",
                    "LIMIT and OFFSET values must be non-negative integers within the maximum allowed.",
                )
            )

    for node in root.walk():
        if isinstance(node, exp.Select):
            if not isinstance(node.args.get("limit"), (exp.Limit, exp.Fetch)):
                issues.append(
                    _issue(
                        "limit_required",
                        "Every SELECT must include an explicit LIMIT.",
                    )
                )
        elif isinstance(node, exp.Limit):
            check_count(node.args.get("expression"))
            internal_offset = node.args.get("offset")
            if isinstance(internal_offset, exp.Offset):
                check_offset_node(internal_offset)
            elif internal_offset is not None:
                check_count(internal_offset)
        elif isinstance(node, exp.Fetch):
            if node.args.get("percent"):
                issues.append(
                    _issue(
                        "limit_too_large",
                        "FETCH PERCENT is not supported; use an explicit row LIMIT.",
                    )
                )
            if node.args.get("with_ties"):
                issues.append(
                    _issue(
                        "limit_too_large",
                        "FETCH WITH TIES is not supported; use an explicit row LIMIT.",
                    )
                )
            check_count(node.args.get("count"))
        elif isinstance(node, exp.Offset):
            check_offset_node(node)

    if ast_placeholder_count and (
        textual_unresolved or ast_placeholder_count != len(textual_ordinals)
    ):
        issues.append(
            _issue(
                "limit_too_large",
                "A LIMIT/OFFSET placeholder could not be associated with a parameter.",
            )
        )


_INTENT_UNRESOLVED = object()
_PLACEHOLDER_MARKER_PREFIX = "870000000"


@dataclass
class _IntentProjection:
    output_name: str | None
    direct_field: tuple[str, str] | None
    physical_columns: tuple[tuple[str, str], ...]
    aggregates: tuple[
        tuple[str, bool, tuple[tuple[str, str], ...]], ...
    ]


@dataclass
class _IntentPredicate:
    column: tuple[str, str]
    operator: str
    value: Any
    parameterized: bool
    accounted: bool = False
    expression: Any = None


@dataclass
class _IntentOrderItem:
    fields: tuple[tuple[str, str], ...]
    aggregates: tuple[
        tuple[str, bool, tuple[tuple[str, str], ...]], ...
    ]
    direction: str


@dataclass
class _IntentFacts:
    physical_tables: set[str] = field(default_factory=set)
    predicates: list[_IntentPredicate] = field(default_factory=list)
    projections: list[_IntentProjection] = field(default_factory=list)
    group_fields: list[tuple[tuple[str, str], ...]] = field(
        default_factory=list
    )
    has_group_clause: bool = False
    order_items: list[_IntentOrderItem] = field(default_factory=list)
    limit_found: bool = False
    limit_value: Any = None
    date_truncs: list[tuple[tuple[str, str], str]] = field(
        default_factory=list
    )


def _intent_field_key(field: Any) -> tuple[str, str]:
    return (f"{field.schema_name}.{field.table}", field.column)


def _intent_unit_text(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return node.lower()
    if isinstance(node, exp.Expression):
        return (node.name or "").lower()
    return str(node).lower()


def _map_ast_placeholder_ordinals(
    root: Any, scan: _PlaceholderScan
) -> dict[int, int]:
    """
    Map each AST Placeholder node to its 1-based textual parameter ordinal.

    SQLGlot Placeholder nodes carry no source offsets. Parsing a parallel
    copy of the normalized SQL with each textual `?` replaced by a unique
    numeric marker lets us pair AST nodes structurally and recover the
    binding order without ever interpolating real parameter values.
    """
    positions = scan.placeholder_positions
    if not positions:
        return {}
    if scan.positional_count != len(positions):
        return {}
    normalized = scan.normalized_sql
    pieces: list[str] = []
    last = 0
    for index, position in enumerate(positions, start=1):
        if position < last or position >= len(normalized):
            return {}
        pieces.append(normalized[last:position])
        pieces.append(f"{_PLACEHOLDER_MARKER_PREFIX}{index}")
        last = position + 1
    pieces.append(normalized[last:])
    marked_sql = "".join(pieces)
    try:
        parsed = sqlglot.parse(marked_sql, read="postgres")
    except Exception:
        return {}
    marked_roots = [
        statement for statement in parsed if statement is not None
    ]
    if len(marked_roots) != 1:
        return {}
    mapping: dict[int, int] = {}

    def pair(original: Any, marked: Any) -> None:
        if isinstance(original, exp.Placeholder):
            if isinstance(marked, exp.Literal) and not marked.is_string:
                text = marked.name or ""
                prefix = _PLACEHOLDER_MARKER_PREFIX
                if text.startswith(prefix):
                    suffix = text[len(prefix) :]
                    if suffix.isdigit():
                        mapping[id(original)] = int(suffix)
            return
        if type(original) is not type(marked):
            return
        if not isinstance(original, expressions.Expression):
            return
        for key, original_value in original.args.items():
            marked_value = marked.args.get(key)
            if isinstance(original_value, expressions.Expression):
                if isinstance(marked_value, expressions.Expression):
                    pair(original_value, marked_value)
            elif isinstance(original_value, (list, tuple)):
                if isinstance(marked_value, (list, tuple)):
                    for left, right in zip(original_value, marked_value):
                        if isinstance(
                            left, expressions.Expression
                        ) and isinstance(right, expressions.Expression):
                            pair(left, right)

    pair(root, marked_roots[0])
    if len(mapping) != scan.positional_count:
        return {}
    return mapping


def _intent_literal_value(node: Any) -> Any:
    if node.is_string:
        return node.name
    raw = node.name or ""
    if re.fullmatch(r"[0-9]+", raw):
        try:
            return int(raw)
        except ValueError:
            return raw
    try:
        return float(raw)
    except (TypeError, ValueError):
        return raw


def _placeholder_operand(
    node: Any,
    placeholder_ordinals: dict[int, int],
    params: Any,
) -> tuple[bool, Any, bool]:
    ordinal = placeholder_ordinals.get(id(node))
    if (
        isinstance(ordinal, int)
        and isinstance(params, list)
        and 1 <= ordinal <= len(params)
    ):
        return True, params[ordinal - 1], True
    return True, _INTENT_UNRESOLVED, True


def _intent_extract_operand(
    expression: Any,
    placeholder_ordinals: dict[int, int],
    params: Any,
) -> tuple[bool, Any, bool]:
    """Return (parameterized, value, individual_parameterized)."""
    if expression is None:
        return False, _INTENT_UNRESOLVED, False
    current = _unwrap_paren(expression)
    cast_types = tuple(
        candidate
        for candidate in (
            getattr(exp, "Cast", None),
            getattr(exp, "TryCast", None),
        )
        if isinstance(candidate, type)
    )
    while cast_types and isinstance(current, cast_types):
        current = _unwrap_paren(current.this)
    if isinstance(current, exp.Placeholder):
        return _placeholder_operand(
            current, placeholder_ordinals, params
        )
    if isinstance(current, exp.Literal):
        return False, _intent_literal_value(current), False
    if isinstance(current, exp.Boolean):
        return False, bool(current.this), False
    if isinstance(current, exp.Neg):
        inner_parameterized, inner_value, _ = _intent_extract_operand(
            current.this, placeholder_ordinals, params
        )
        if isinstance(inner_value, (int, float)) and not isinstance(
            inner_value, bool
        ):
            return (
                inner_parameterized,
                -inner_value,
                inner_parameterized,
            )
        return False, _INTENT_UNRESOLVED, False
    if isinstance(current, exp.Null):
        return False, None, False
    # Any other wrapper (ANY/ALL/SOME, functions, arithmetic, subqueries)
    # has semantics the intent model cannot verify deterministically.
    return False, _INTENT_UNRESOLVED, False


def _date_string_matches_iso(expected_iso: str, actual: str) -> bool:
    if actual == expected_iso:
        return True
    return actual.startswith(expected_iso + "T00:00:00") or actual.startswith(
        expected_iso + " 00:00:00"
    )


def _intent_scalar_values_equal(expected: Any, actual: Any) -> bool:
    if actual is _INTENT_UNRESOLVED:
        return False
    if isinstance(expected, bool) or isinstance(actual, bool):
        return (
            type(expected) is bool
            and type(actual) is bool
            and expected == actual
        )
    if expected is None or actual is None:
        return expected is None and actual is None
    if isinstance(expected, (int, float)) and isinstance(
        actual, (int, float)
    ):
        return expected == actual
    if hasattr(expected, "isoformat") and not isinstance(expected, str):
        if not isinstance(actual, str):
            return False
        return _date_string_matches_iso(expected.isoformat(), actual)
    if isinstance(expected, str) and isinstance(actual, str):
        return expected == actual
    return expected == actual


def _intent_value_key(value: Any) -> tuple[str, Any]:
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        return ("num", float(value))
    if isinstance(value, str):
        return ("str", value)
    if value is None:
        return ("none", None)
    return ("other", repr(value))


def _intent_multiset_equal(expected: list[Any], actual: list[Any]) -> bool:
    return sorted(_intent_value_key(item) for item in expected) == sorted(
        _intent_value_key(item) for item in actual
    )


def _intent_between_equal(expected: list[Any], actual: Any) -> bool:
    if not isinstance(actual, (list, tuple)) or len(actual) != 2:
        return False
    return _intent_scalar_values_equal(
        expected[0], actual[0]
    ) and _intent_scalar_values_equal(expected[1], actual[1])


def _relative_interval_requirement(
    relative_text: str,
) -> tuple[int, str] | None:
    normalized = " ".join(relative_text.strip().lower().split())
    match = re.fullmatch(
        r"(?:the\s+)?(?:last|past|previous)\s+(\d+)\s+"
        r"(day|days|week|weeks|month|months|quarter|quarters|year|years)",
        normalized,
    )
    if match is not None:
        return int(match.group(1)), match.group(2).rstrip("s")
    match = re.fullmatch(
        r"(?:the\s+)?(?:last|past|previous)\s+"
        r"(day|week|month|quarter|year)",
        normalized,
    )
    if match is not None:
        return 1, match.group(1)
    return None


def _interval_parts(node: Any) -> tuple[int | None, str]:
    quantity_node = node.args.get("this")
    raw_text = ""
    if isinstance(quantity_node, exp.Literal):
        raw_text = str(quantity_node.name or "")
    quantity_match = re.search(r"(\d+)", raw_text)
    quantity = int(quantity_match.group(1)) if quantity_match else None
    unit = _intent_unit_text(node.args.get("unit")).rstrip("s")
    if not unit:
        unit_match = re.search(r"\d+\s*([a-z]+)", raw_text.lower())
        if unit_match:
            unit = unit_match.group(1).rstrip("s")
    return quantity, unit


def _is_supported_relative_date_expression(expression: Any) -> bool:
    """
    Recognize the narrow relative-date operand shape used by date_range:
    ``<current temporal value> +/- INTERVAL '<n> <unit>'``.

    Anything else (ANY/ALL wrappers, arbitrary functions, arithmetic over
    placeholders, subqueries) is not a deterministic scalar operand.
    """
    if not isinstance(expression, expressions.Expression):
        return False
    current = _unwrap_paren(expression)
    if not isinstance(current, (exp.Add, exp.Sub)):
        return False
    current_classes = tuple(
        candidate
        for candidate in (
            getattr(exp, "CurrentDate", None),
            getattr(exp, "CurrentTimestamp", None),
            getattr(exp, "CurrentTime", None),
            getattr(exp, "CurrentDatetime", None),
        )
        if isinstance(candidate, type)
    )
    if not current_classes:
        return False
    left = _unwrap_paren(current.this)
    right = _unwrap_paren(current.expression)
    return (
        isinstance(left, current_classes) and isinstance(right, exp.Interval)
    ) or (
        isinstance(right, current_classes) and isinstance(left, exp.Interval)
    )


def _operand_has_supported_relative_date(
    expression: Any, quantity: int, unit: str
) -> bool:
    if not _is_supported_relative_date_expression(expression):
        return False
    for node in expression.walk():
        if not isinstance(node, exp.Interval):
            continue
        interval_quantity, interval_unit = _interval_parts(node)
        if interval_quantity == quantity and interval_unit == unit:
            return True
    return False


def _intent_predicate_matches_filter(
    predicate: _IntentPredicate, filter_condition: Any
) -> bool:
    if predicate.value is _INTENT_UNRESOLVED:
        return False
    if filter_condition.operator == "in":
        return isinstance(predicate.value, list) and _intent_multiset_equal(
            list(filter_condition.value), predicate.value
        )
    if filter_condition.operator == "between":
        return _intent_between_equal(
            list(filter_condition.value), predicate.value
        )
    return _intent_scalar_values_equal(
        filter_condition.value, predicate.value
    )


def _physical_fields_in_expression(
    expression: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
) -> tuple[tuple[str, str], ...]:
    fields: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    if not isinstance(expression, expressions.Expression):
        return ()
    for node in expression.walk():
        if not isinstance(node, exp.Column):
            continue
        resolved = _resolve_column(node, bindings, alias_map, None)
        if resolved is None:
            continue
        binding, column_name = resolved
        if binding.kind == "table":
            physical: tuple[str, str] | None = (
                binding.qualified_name,
                column_name,
            )
        else:
            physical = binding.lineage.get(column_name)
        if physical is not None and physical not in seen:
            seen.add(physical)
            fields.append(physical)
    return tuple(fields)


def _resolve_expression_physical_field(
    expression: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
) -> tuple[str, str] | None:
    if not isinstance(expression, exp.Column):
        return None
    resolved = _resolve_column(expression, bindings, alias_map, None)
    if resolved is None:
        return None
    binding, column_name = resolved
    if binding.kind == "table":
        return (binding.qualified_name, column_name)
    return binding.lineage.get(column_name)


def _extract_intent_aggregates(
    expression: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
) -> tuple[tuple[str, bool, tuple[tuple[str, str], ...]], ...]:
    if not isinstance(expression, expressions.Expression):
        return ()
    aggregates: list[tuple[str, bool, tuple[tuple[str, str], ...]]] = []
    named_aggregates = (
        ("sum", exp.Sum),
        ("avg", exp.Avg),
        ("min", exp.Min),
        ("max", exp.Max),
    )
    for node in expression.walk():
        if isinstance(node, exp.Count):
            distinct = isinstance(node.this, exp.Distinct) or bool(
                node.args.get("distinct")
            )
            inner = node.this
            star = False
            fields: tuple[tuple[str, str], ...] = ()
            if isinstance(inner, exp.Distinct):
                collected: list[tuple[str, str]] = []
                for part in inner.expressions or []:
                    for field in _physical_fields_in_expression(
                        part, bindings, alias_map
                    ):
                        if field not in collected:
                            collected.append(field)
                fields = tuple(collected)
            elif isinstance(inner, exp.Star):
                star = True
            else:
                fields = _physical_fields_in_expression(
                    inner, bindings, alias_map
                )
            kind = "count_distinct" if distinct else "count"
            aggregates.append((kind, star, fields))
        else:
            for kind, aggregate_class in named_aggregates:
                if isinstance(node, aggregate_class):
                    fields = _physical_fields_in_expression(
                        node.this, bindings, alias_map
                    )
                    aggregates.append((kind, False, fields))
                    break
    return tuple(aggregates)


def _intent_projection_for_expression(
    expression: Any,
    output_name: str | None,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
) -> _IntentProjection:
    direct: tuple[str, str] | None = None
    if isinstance(expression, expressions.Expression):
        unwrapped = _unwrap_paren(expression)
        if isinstance(unwrapped, exp.Column):
            direct = _resolve_expression_physical_field(
                unwrapped, bindings, alias_map
            )
    return _IntentProjection(
        output_name=output_name,
        direct_field=direct,
        physical_columns=_physical_fields_in_expression(
            expression, bindings, alias_map
        ),
        aggregates=_extract_intent_aggregates(
            expression, bindings, alias_map
        ),
    )


def _intent_projection_from_node(
    node: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
) -> _IntentProjection:
    if isinstance(node, exp.Alias):
        name = _raw_alias(node) or None
        expression = node.this
    elif isinstance(node, exp.Column):
        name = _column_parts(node)[0] or None
        expression = node
    else:
        name = None
        expression = node
    return _intent_projection_for_expression(
        expression, name, bindings, alias_map
    )


def _apply_cte_projection_metadata(
    projection: _IntentProjection,
    expression: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
    cte_projection_outputs: dict[str, dict[str, _IntentProjection]],
) -> _IntentProjection:
    if (
        projection.direct_field is not None
        or projection.physical_columns
        or projection.aggregates
    ):
        return projection
    if not isinstance(expression, expressions.Expression):
        return projection
    unwrapped = _unwrap_paren(expression)
    if not isinstance(unwrapped, exp.Column):
        return projection
    name, qualifier, schema_name = _column_parts(unwrapped)
    if schema_name or not name:
        return projection
    binding: _Binding | None = None
    if qualifier:
        candidate = alias_map.get(qualifier)
        if candidate is not None and candidate.kind == "cte":
            binding = candidate
    else:
        matching = [
            candidate
            for candidate in bindings
            if candidate.kind == "cte" and name in candidate.columns
        ]
        if len(matching) == 1:
            binding = matching[0]
    if binding is None:
        return projection
    metadata = cte_projection_outputs.get(binding.qualified_name, {})
    inherited = metadata.get(name)
    if inherited is None:
        return projection
    return _IntentProjection(
        output_name=projection.output_name,
        direct_field=inherited.direct_field,
        physical_columns=inherited.physical_columns,
        aggregates=inherited.aggregates,
    )


def _scope_group_fields(
    select: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
    projections: list[_IntentProjection],
) -> tuple[bool, list[tuple[tuple[str, str], ...]]]:
    output_by_name: dict[str, _IntentProjection] = {}
    for projection in projections:
        if projection.output_name is not None:
            output_by_name.setdefault(projection.output_name, projection)
    group_clause = select.args.get("group")
    if not isinstance(group_clause, exp.Group):
        return False, []
    group_fields: list[tuple[tuple[str, str], ...]] = []
    for item in group_clause.expressions or []:
        current = _unwrap_paren(item)
        fields: tuple[tuple[str, str], ...] = ()
        if isinstance(current, exp.Column):
            physical = _resolve_expression_physical_field(
                current, bindings, alias_map
            )
            if physical is not None:
                fields = (physical,)
            else:
                name, qualifier, schema_name = _column_parts(current)
                if (
                    not qualifier
                    and not schema_name
                    and name in output_by_name
                ):
                    fields = output_by_name[name].physical_columns
                else:
                    fields = _physical_fields_in_expression(
                        current, bindings, alias_map
                    )
        else:
            fields = _physical_fields_in_expression(
                current, bindings, alias_map
            )
        group_fields.append(fields)
    return True, group_fields


def _intent_bindings(
    select: Any,
    context: _ValidationContext,
    allowed_columns: dict[str, dict[str, str]],
    cte_scope: dict[str, _CteScopeEntry],
) -> tuple[list[_Binding], dict[str, _Binding]]:
    bindings: list[_Binding] = []
    alias_map: dict[str, _Binding] = {}

    def add(table_node: Any) -> None:
        if not isinstance(table_node, exp.Table):
            return
        local_issues: list[SqlValidationDetail] = []
        binding = _register_table(
            table_node,
            context,
            allowed_columns,
            cte_scope,
            local_issues,
        )
        if binding is not None and binding.alias not in alias_map:
            bindings.append(binding)
            alias_map[binding.alias] = binding

    from_clause = select.args.get("from")
    if from_clause is not None:
        add(from_clause.this)
    for join in select.args.get("joins") or []:
        add(join.this)
    return bindings, alias_map


def _intent_side_field(
    expression: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
) -> tuple[str, str] | None:
    """Resolve a predicate column side only when it is a direct column."""
    if not isinstance(expression, expressions.Expression):
        return None
    current = _unwrap_paren(expression)
    if not isinstance(current, exp.Column):
        return None
    return _resolve_expression_physical_field(current, bindings, alias_map)


def _collect_intent_predicates(
    select: Any,
    bindings: list[_Binding],
    alias_map: dict[str, _Binding],
    placeholder_ordinals: dict[int, int],
    params: Any,
    predicates: list[_IntentPredicate],
    issues: list[SqlValidationDetail],
) -> None:
    """
    Collect every WHERE/HAVING predicate leaf or report it as unsupported.

    Fail-closed contract: each leaf in a WHERE/HAVING boolean tree is
    either explicitly recognized and modeled as an `_IntentPredicate`, or
    produces an `unsupported_predicate` issue. AND/OR trees are traversed
    completely; NOT is handled only for the explicitly modeled
    ``IS NOT NULL`` form and never rewritten into a different positive
    operator. LIKE/ILIKE and regex/iregex operators are modeled
    separately so intent cannot cross-satisfy them.
    """
    compare_operators = (
        (exp.EQ, "eq"),
        (exp.NEQ, "neq"),
        (exp.GT, "gt"),
        (exp.GTE, "gte"),
        (exp.LT, "lt"),
        (exp.LTE, "lte"),
    )
    inverse_operator = {
        "eq": "eq",
        "neq": "neq",
        "gt": "lt",
        "lt": "gt",
        "gte": "lte",
        "lte": "gte",
    }
    like_operators = (
        (exp.Like, "like"),
        (exp.ILike, "ilike"),
        (exp.RegexpLike, "regex"),
        (exp.RegexpILike, "iregex"),
    )

    def unsupported() -> None:
        issues.append(
            _issue(
                "unsupported_predicate",
                "The generated SQL contains a WHERE or HAVING predicate that is not supported for deterministic validation.",
            )
        )

    def add(column: tuple[str, str], operator: str, expression: Any) -> None:
        parameterized, value, _ = _intent_extract_operand(
            expression, placeholder_ordinals, params
        )
        if value is _INTENT_UNRESOLVED and not (
            _is_supported_relative_date_expression(expression)
        ):
            unsupported()
            return
        predicates.append(
            _IntentPredicate(
                column=column,
                operator=operator,
                value=value,
                parameterized=parameterized,
                expression=expression,
            )
        )

    def visit(expression: Any) -> None:
        current = _unwrap_paren(expression)
        if not isinstance(current, expressions.Expression):
            unsupported()
            return
        if isinstance(current, (exp.And, exp.Or)):
            visit(current.this)
            visit(current.expression)
            return
        if isinstance(current, exp.Not):
            inner = _unwrap_paren(current.this)
            if isinstance(inner, exp.Is) and isinstance(
                _unwrap_paren(inner.expression), exp.Null
            ):
                column = _intent_side_field(
                    inner.this, bindings, alias_map
                )
                if column is None:
                    unsupported()
                    return
                predicates.append(
                    _IntentPredicate(
                        column=column,
                        operator="is_not_null",
                        value=None,
                        parameterized=True,
                    )
                )
                return
            # Negations other than the explicitly modeled IS NOT NULL are
            # not assumed equivalent to a supported positive predicate.
            unsupported()
            return
        if isinstance(current, exp.Is):
            if isinstance(_unwrap_paren(current.expression), exp.Null):
                column = _intent_side_field(
                    current.this, bindings, alias_map
                )
                if column is None:
                    unsupported()
                    return
                predicates.append(
                    _IntentPredicate(
                        column=column,
                        operator="is_null",
                        value=None,
                        parameterized=True,
                    )
                )
            else:
                unsupported()
            return
        for expression_class, operator in compare_operators:
            if not isinstance(current, expression_class):
                continue
            left_field = _intent_side_field(
                current.this, bindings, alias_map
            )
            right_field = _intent_side_field(
                current.expression, bindings, alias_map
            )
            if left_field is not None and right_field is not None:
                unsupported()
            elif left_field is not None:
                add(left_field, operator, current.expression)
            elif right_field is not None:
                add(
                    right_field,
                    inverse_operator[operator],
                    current.this,
                )
            else:
                unsupported()
            return
        if isinstance(current, exp.In):
            if current.args.get("query") is not None:
                unsupported()
                return
            column = _intent_side_field(current.this, bindings, alias_map)
            if column is None:
                unsupported()
                return
            operands = list(current.expressions or [])
            if not operands:
                unsupported()
                return
            parameterized = True
            values: list[Any] = []
            for operand in operands:
                item_parameterized, item_value, _ = (
                    _intent_extract_operand(
                        operand, placeholder_ordinals, params
                    )
                )
                if item_value is _INTENT_UNRESOLVED:
                    unsupported()
                    return
                parameterized = parameterized and item_parameterized
                values.append(item_value)
            predicates.append(
                _IntentPredicate(
                    column=column,
                    operator="in",
                    value=values,
                    parameterized=parameterized,
                )
            )
            return
        if isinstance(current, exp.Between):
            if current.args.get("symmetric"):
                unsupported()
                return
            column = _intent_side_field(current.this, bindings, alias_map)
            if column is None:
                unsupported()
                return
            low_parameterized, low_value, _ = _intent_extract_operand(
                current.args.get("low"), placeholder_ordinals, params
            )
            high_parameterized, high_value, _ = _intent_extract_operand(
                current.args.get("high"), placeholder_ordinals, params
            )
            if (
                low_value is _INTENT_UNRESOLVED
                or high_value is _INTENT_UNRESOLVED
            ):
                unsupported()
                return
            predicates.append(
                _IntentPredicate(
                    column=column,
                    operator="between",
                    value=(low_value, high_value),
                    parameterized=low_parameterized
                    and high_parameterized,
                )
            )
            return
        for expression_class, operator in like_operators:
            if not isinstance(current, expression_class):
                continue
            column = _intent_side_field(current.this, bindings, alias_map)
            if column is None:
                unsupported()
                return
            add(column, operator, current.expression)
            return
        unsupported()

    for clause_key in ("where", "having"):
        clause = select.args.get(clause_key)
        if clause is None:
            continue
        if not isinstance(clause, expressions.Expression) or not isinstance(
            clause.this, expressions.Expression
        ):
            unsupported()
            continue
        visit(clause.this)


def _analyze_intent_scope(
    select: Any,
    context: _ValidationContext,
    allowed_columns: dict[str, dict[str, str]],
    cte_scope: dict[str, _CteScopeEntry],
    cte_projection_outputs: dict[str, dict[str, _IntentProjection]],
    placeholder_ordinals: dict[int, int],
    params: Any,
    predicates: list[_IntentPredicate],
    date_truncs: list[tuple[tuple[str, str], str]],
    issues: list[SqlValidationDetail],
) -> tuple[
    list[_Binding],
    dict[str, _Binding],
    list[_IntentProjection],
]:
    bindings, alias_map = _intent_bindings(
        select, context, allowed_columns, cte_scope
    )
    _collect_intent_predicates(
        select,
        bindings,
        alias_map,
        placeholder_ordinals,
        params,
        predicates,
        issues,
    )
    projections: list[_IntentProjection] = []
    for item in select.args.get("expressions") or []:
        if not isinstance(item, expressions.Expression):
            continue
        projection = _intent_projection_from_node(item, bindings, alias_map)
        expression = item.this if isinstance(item, exp.Alias) else item
        projections.append(
            _apply_cte_projection_metadata(
                projection,
                expression,
                bindings,
                alias_map,
                cte_projection_outputs,
            )
        )
    trunc_classes = tuple(
        candidate
        for candidate in (
            getattr(exp, "TimestampTrunc", None),
            getattr(exp, "DateTrunc", None),
        )
        if isinstance(candidate, type)
    )
    visited, _ = _walk_level(select)
    for node, _parent in visited:
        if trunc_classes and isinstance(node, trunc_classes):
            unit = _intent_unit_text(node.args.get("unit"))
            if not unit:
                continue
            for physical in _physical_fields_in_expression(
                node.this, bindings, alias_map
            ):
                date_truncs.append((physical, unit))
    return bindings, alias_map, projections


def _collect_intent_facts(
    root: Any,
    context: _ValidationContext,
    allowed_columns: dict[str, dict[str, str]],
    placeholder_ordinals: dict[int, int],
    params: Any,
    issues: list[SqlValidationDetail],
) -> _IntentFacts:
    facts = _IntentFacts()
    for node in root.walk():
        if not isinstance(node, exp.Table):
            continue
        name = _table_name(node)
        schema_name = _table_schema(node)
        if not schema_name and name in context.declared_cte_names:
            continue
        if schema_name and name:
            facts.physical_tables.add(f"{schema_name}.{name}")

    cte_scope: dict[str, _CteScopeEntry] = {}
    cte_projection_outputs: dict[str, dict[str, _IntentProjection]] = {}
    with_node = None
    main_select = None
    if isinstance(root, exp.Select):
        candidate_with = root.args.get("with")
        if isinstance(candidate_with, exp.With):
            with_node = candidate_with
        main_select = root
    elif isinstance(root, exp.With):
        with_node = root
        if isinstance(root.this, exp.Select):
            main_select = root.this

    if with_node is not None:
        for cte in with_node.args.get("expressions") or []:
            alias = _raw_alias(cte)
            if not alias:
                continue
            body = cte.this
            while isinstance(body, exp.Subquery) and isinstance(
                body.this, expressions.Expression
            ):
                body = body.this
            if not isinstance(body, exp.Select):
                continue
            _body_bindings, _body_alias_map, body_projections = (
                _analyze_intent_scope(
                    body,
                    context,
                    allowed_columns,
                    cte_scope,
                    cte_projection_outputs,
                    placeholder_ordinals,
                    params,
                    facts.predicates,
                    facts.date_truncs,
                    issues,
                )
            )
            body_has_group, body_group_fields = _scope_group_fields(
                body,
                _body_bindings,
                _body_alias_map,
                body_projections,
            )
            if body_has_group:
                facts.has_group_clause = True
                facts.group_fields.extend(body_group_fields)
            column_aliases: list[str] = []
            alias_node = cte.args.get("alias")
            if isinstance(alias_node, exp.TableAlias):
                for column_alias in alias_node.args.get("columns") or []:
                    if isinstance(column_alias, expressions.Expression):
                        column_aliases.append(
                            _identifier_text(column_alias)
                        )
                    elif isinstance(column_alias, str):
                        column_aliases.append(column_alias.lower())
            names: list[str] = []
            lineage: dict[str, tuple[str, str]] = {}
            if column_aliases:
                if len(column_aliases) != len(body_projections):
                    continue
                names = column_aliases
                for index, output_name in enumerate(names):
                    output_lineage = body_projections[index].direct_field
                    if output_lineage is not None:
                        lineage[output_name] = output_lineage
            else:
                names_ok = True
                for projection in body_projections:
                    if projection.output_name is None:
                        names_ok = False
                        break
                    names.append(projection.output_name)
                if not names_ok:
                    continue
                for projection in body_projections:
                    if (
                        projection.output_name is not None
                        and projection.direct_field is not None
                    ):
                        lineage[projection.output_name] = (
                            projection.direct_field
                        )
            if len(set(names)) != len(names):
                continue
            if column_aliases:
                cte_projection_outputs[alias] = {
                    name: body_projections[index]
                    for index, name in enumerate(names)
                }
            else:
                cte_projection_outputs[alias] = {
                    projection.output_name: projection
                    for projection in body_projections
                    if projection.output_name is not None
                }
            cte_scope[alias] = _CteScopeEntry(
                columns=tuple(names), lineage=lineage
            )

    if main_select is None:
        return facts
    bindings, alias_map, projections = _analyze_intent_scope(
        main_select,
        context,
        allowed_columns,
        cte_scope,
        cte_projection_outputs,
        placeholder_ordinals,
        params,
        facts.predicates,
        facts.date_truncs,
        issues,
    )
    facts.projections = projections

    output_by_name: dict[str, _IntentProjection] = {}
    for projection in projections:
        if projection.output_name is not None:
            output_by_name.setdefault(projection.output_name, projection)

    main_has_group, main_group_fields = _scope_group_fields(
        main_select, bindings, alias_map, projections
    )
    if main_has_group:
        facts.has_group_clause = True
        facts.group_fields.extend(main_group_fields)

    order_clause = main_select.args.get("order")
    if isinstance(order_clause, exp.Order):
        for item in order_clause.expressions or []:
            if isinstance(item, exp.Ordered):
                expression = item.this
                direction = (
                    "desc" if item.args.get("desc") else "asc"
                )
            else:
                expression = item
                direction = "asc"
            projection: _IntentProjection | None = None
            current = (
                _unwrap_paren(expression)
                if isinstance(expression, expressions.Expression)
                else expression
            )
            if isinstance(current, exp.Column):
                name, qualifier, schema_name = _column_parts(current)
                if (
                    not qualifier
                    and not schema_name
                    and name in output_by_name
                ):
                    projection = output_by_name[name]
            if projection is None and isinstance(
                expression, expressions.Expression
            ):
                projection = _intent_projection_for_expression(
                    expression, None, bindings, alias_map
                )
                projection = _apply_cte_projection_metadata(
                    projection,
                    expression,
                    bindings,
                    alias_map,
                    cte_projection_outputs,
                )
            if projection is not None:
                facts.order_items.append(
                    _IntentOrderItem(
                        fields=projection.physical_columns,
                        aggregates=projection.aggregates,
                        direction=direction,
                    )
                )

    limit_clause = main_select.args.get("limit")
    limit_node = None
    if isinstance(limit_clause, exp.Limit):
        limit_node = limit_clause.args.get("expression")
    elif isinstance(limit_clause, exp.Fetch):
        limit_node = limit_clause.args.get("count")
    if limit_node is not None:
        facts.limit_found = True
        _parameterized, limit_value, _ = _intent_extract_operand(
            limit_node, placeholder_ordinals, params
        )
        facts.limit_value = limit_value
    return facts


def _is_structural_literal(node: Any) -> bool:
    if isinstance(node, exp.Boolean):
        return False
    if not isinstance(node, exp.Literal):
        return False
    ancestor = node.parent
    while ancestor is not None:
        if isinstance(ancestor, exp.Interval):
            return True
        if isinstance(ancestor, (exp.Limit, exp.Offset, exp.Fetch)):
            return not node.is_string
        if isinstance(ancestor, exp.Select):
            break
        ancestor = ancestor.parent
    parent = node.parent
    if parent is None:
        return False
    names = (
        _function_names(parent)
        if isinstance(parent, exp.Func)
        else frozenset()
    )
    if parent.args.get("format") is node and names & {
        "to_char",
        "time_to_str",
        "to_date",
        "str_to_date",
        "to_timestamp",
        "str_to_time",
    }:
        return True
    if names & {
        "date_trunc",
        "timestamp_trunc",
        "extract",
        "date_part",
    }:
        unit = parent.args.get("unit")
        if unit is node or parent.args.get("this") is node:
            return True
    return False


def _validate_literal_parameterization(
    root: Any, issues: list[SqlValidationDetail]
) -> None:
    for node in root.walk():
        if not isinstance(node, (exp.Literal, exp.Boolean)):
            continue
        if _is_structural_literal(node):
            continue
        issues.append(
            _issue(
                "unparameterized_value",
                "Data values must be supplied as bound parameters, not hardcoded SQL literals.",
            )
        )


def _intent_expected_aggregate(
    metric: Any,
) -> tuple[str, bool, tuple[tuple[str, str], ...]]:
    if metric.aggregation == "count" and metric.field is None:
        return ("count", True, ())
    field_key = _intent_field_key(metric.field)
    if metric.aggregation == "count_distinct":
        return ("count_distinct", False, (field_key,))
    if metric.aggregation == "count":
        return ("count", False, (field_key,))
    return (metric.aggregation, False, (field_key,))


def _validate_intent_and_parameterization(
    root: Any,
    candidate: GeneratedSql,
    scan: _PlaceholderScan,
    context: _ValidationContext,
    allowed_columns: dict[str, dict[str, str]],
    understanding: QuestionUnderstanding,
    issues: list[SqlValidationDetail],
) -> None:
    if understanding.status != "ready":
        issues.append(
            _issue(
                "intent_not_ready",
                "SQL can only be validated against a ready question understanding.",
            )
        )
        return
    if understanding.intent == "unknown":
        issues.append(
            _issue(
                "unsupported_intent",
                "The understood intent is too ambiguous to validate the generated SQL deterministically.",
            )
        )
        return

    metric_problem = False
    for metric in understanding.metrics:
        if metric.aggregation == "none":
            if metric.field is None:
                metric_problem = True
        elif metric.aggregation == "count":
            if metric.field is None:
                pass
        elif metric.field is None:
            metric_problem = True
    if metric_problem:
        issues.append(
            _issue(
                "unverifiable_intent",
                "A requested metric cannot be verified deterministically because it lacks a concrete column reference.",
            )
        )
        return

    has_projection_intent = bool(
        understanding.select_all_columns or understanding.group_by
    ) or any(
        metric.aggregation != "none" or metric.field is not None
        for metric in understanding.metrics
    )
    if not has_projection_intent:
        issues.append(
            _issue(
                "unsupported_intent",
                "The question understanding does not specify a verifiable projection.",
            )
        )
        return

    _validate_literal_parameterization(root, issues)

    placeholder_ordinals = _map_ast_placeholder_ordinals(root, scan)
    facts = _collect_intent_facts(
        root,
        context,
        allowed_columns,
        placeholder_ordinals,
        candidate.params,
        issues,
    )

    # --- table usage (physical tables only; CTE names are not tables) ---
    justified_tables = set(understanding.referenced_tables)
    for metric in understanding.metrics:
        if metric.field is not None:
            justified_tables.add(
                f"{metric.field.schema_name}.{metric.field.table}"
            )
    for dimension in understanding.group_by:
        justified_tables.add(
            f"{dimension.field.schema_name}.{dimension.field.table}"
        )
    for filter_condition in understanding.filters:
        justified_tables.add(
            f"{filter_condition.field.schema_name}.{filter_condition.field.table}"
        )
    if understanding.date_range is not None:
        date_field = understanding.date_range.field
        justified_tables.add(f"{date_field.schema_name}.{date_field.table}")
    for table_name in understanding.select_all_columns:
        justified_tables.add(table_name)
    for sort_condition in understanding.sort:
        parts = sort_condition.target.split(".")
        if len(parts) == 3 and all(parts):
            justified_tables.add(f"{parts[0]}.{parts[1]}")

    for table_name in sorted(justified_tables - facts.physical_tables):
        issues.append(
            _issue(
                "missing_required_table",
                f"The generated SQL does not use the required table '{table_name}'.",
            )
        )
    for table_name in sorted(facts.physical_tables - justified_tables):
        issues.append(
            _issue(
                "unexpected_table",
                "The generated SQL uses a table that is not justified by the question understanding.",
            )
        )

    # --- projection ---
    expected_projection_columns: set[tuple[str, str]] = set()
    required_projection_columns: list[tuple[str, str]] = []
    for metric in understanding.metrics:
        if metric.field is None:
            continue
        key = _intent_field_key(metric.field)
        expected_projection_columns.add(key)
        if metric.aggregation == "none":
            required_projection_columns.append(key)
    for dimension in understanding.group_by:
        key = _intent_field_key(dimension.field)
        expected_projection_columns.add(key)
        if key not in required_projection_columns:
            required_projection_columns.append(key)
    if (
        understanding.date_range is not None
        and understanding.date_range.granularity is not None
    ):
        expected_projection_columns.add(
            _intent_field_key(understanding.date_range.field)
        )

    select_all_expected: set[tuple[str, str]] = set()
    for table_name in understanding.select_all_columns:
        parts = table_name.split(".")
        if len(parts) != 2:
            continue
        table = _find_inventory_table_exact(
            context.inventory, parts[0], parts[1]
        )
        if table is None:
            continue
        for column in table.columns:
            key = (table.qualified_name, column.name)
            select_all_expected.add(key)
            expected_projection_columns.add(key)
            if key not in required_projection_columns:
                required_projection_columns.append(key)

    sql_projection_columns: set[tuple[str, str]] = set()
    for projection in facts.projections:
        sql_projection_columns.update(projection.physical_columns)

    for key in required_projection_columns:
        if key in sql_projection_columns:
            continue
        if key in select_all_expected:
            continue
        issues.append(
            _issue(
                "missing_requested_column",
                "The generated SQL does not project a column required by the question understanding.",
            )
        )
    if any(key not in sql_projection_columns for key in select_all_expected):
        issues.append(
            _issue(
                "incomplete_select_all_projection",
                "The generated SQL does not project every column of the requested select-all table.",
            )
        )
    for key in sorted(sql_projection_columns - expected_projection_columns):
        issues.append(
            _issue(
                "unrequested_projection_column",
                "The generated SQL projects a column that was not requested in the question understanding.",
            )
        )

    # --- aggregations ---
    expected_aggregates: list[
        tuple[Any, tuple[str, bool, tuple[tuple[str, str], ...]]]
    ] = []
    for metric in understanding.metrics:
        if metric.aggregation == "none":
            continue
        expected_aggregates.append(
            (metric, _intent_expected_aggregate(metric))
        )
    sql_aggregates = [
        aggregate
        for projection in facts.projections
        for aggregate in projection.aggregates
    ]
    expected_aggregate_values = [
        aggregate for _metric, aggregate in expected_aggregates
    ]
    for metric, expected in expected_aggregates:
        if expected in sql_aggregates:
            continue
        if any(
            actual[0] == expected[0] or actual[2] == expected[2]
            for actual in sql_aggregates
        ):
            issues.append(
                _issue(
                    "intent_aggregation_mismatch",
                    "The generated SQL uses an aggregation that differs from the requested metric.",
                )
            )
        else:
            issues.append(
                _issue(
                    "missing_requested_aggregation",
                    "The generated SQL does not include a requested aggregation.",
                )
            )
    for actual in sql_aggregates:
        if actual not in expected_aggregate_values:
            issues.append(
                _issue(
                    "unexpected_aggregation",
                    "The generated SQL contains an aggregation that was not requested in the question understanding.",
                )
            )

    # --- grouping ---
    expected_group_fields = {
        _intent_field_key(dimension.field)
        for dimension in understanding.group_by
    }
    sql_group_fields: set[tuple[str, str]] = set()
    for fields in facts.group_fields:
        sql_group_fields.update(fields)
    if expected_group_fields:
        if not facts.has_group_clause:
            issues.append(
                _issue(
                    "missing_group_by",
                    "The generated SQL is missing a requested GROUP BY clause.",
                )
            )
        else:
            if (
                expected_group_fields != sql_group_fields
                or any(not fields for fields in facts.group_fields)
            ):
                issues.append(
                    _issue(
                        "intent_group_by_mismatch",
                        "The generated SQL GROUP BY does not match the requested grouping.",
                    )
                )
    elif facts.has_group_clause:
        issues.append(
            _issue(
                "unexpected_group_by",
                "The generated SQL groups rows when no grouping was requested.",
            )
        )

    # --- sorting ---
    metric_alias_map = {
        metric.alias: metric
        for metric in understanding.metrics
        if metric.alias is not None
    }
    dimension_alias_map = {
        dimension.alias: dimension
        for dimension in understanding.group_by
        if dimension.alias is not None
    }
    for sort_condition in understanding.sort:
        target = sort_condition.target
        expected_field: tuple[str, str] | None = None
        expected_aggregate: (
            tuple[str, bool, tuple[tuple[str, str], ...]] | None
        ) = None
        parts = target.split(".")
        if len(parts) == 3 and all(parts):
            expected_field = (f"{parts[0]}.{parts[1]}", parts[2])
        elif len(parts) == 1 and target in metric_alias_map:
            metric = metric_alias_map[target]
            if metric.aggregation == "none":
                if metric.field is None:
                    issues.append(
                        _issue(
                            "unverifiable_intent",
                            "A requested sort target cannot be verified deterministically.",
                        )
                    )
                    continue
                expected_field = _intent_field_key(metric.field)
            else:
                expected_aggregate = _intent_expected_aggregate(metric)
        elif len(parts) == 1 and target in dimension_alias_map:
            expected_field = _intent_field_key(
                dimension_alias_map[target].field
            )
        else:
            issues.append(
                _issue(
                    "unverifiable_intent",
                    "A requested sort target does not match a known metric alias or qualified column.",
                )
            )
            continue

        def order_matches(item: _IntentOrderItem) -> bool:
            if expected_aggregate is not None:
                return expected_aggregate in item.aggregates
            return (
                expected_field is not None
                and expected_field in item.fields
                and not item.aggregates
            )

        matches = [
            item for item in facts.order_items if order_matches(item)
        ]
        if not matches:
            issues.append(
                _issue(
                    "missing_requested_sort",
                    "The generated SQL is missing a requested sort order.",
                )
            )
        elif not any(
            item.direction == sort_condition.direction for item in matches
        ):
            issues.append(
                _issue(
                    "intent_sort_direction_mismatch",
                    "The generated SQL sort direction does not match the requested ordering.",
                )
            )

    # --- limit ---
    if understanding.limit is not None:
        if (
            not facts.limit_found
            or not _intent_scalar_values_equal(
                understanding.limit, facts.limit_value
            )
        ):
            issues.append(
                _issue(
                    "intent_limit_mismatch",
                    "The generated SQL limit does not match the requested result limit.",
                )
            )

    # --- filters ---
    for filter_condition in understanding.filters:
        field_key = _intent_field_key(filter_condition.field)
        candidates = [
            predicate
            for predicate in facts.predicates
            if predicate.column == field_key
        ]
        if not candidates:
            issues.append(
                _issue(
                    "missing_requested_filter",
                    "The generated SQL is missing a filter requested by the question understanding.",
                )
            )
            continue
        operator_candidates = [
            predicate
            for predicate in candidates
            if predicate.operator == filter_condition.operator
        ]
        if not operator_candidates:
            for predicate in candidates:
                predicate.accounted = True
            issues.append(
                _issue(
                    "intent_filter_operator_mismatch",
                    "The generated SQL filter operator does not match the requested filter.",
                )
            )
            continue
        if filter_condition.operator in {"is_null", "is_not_null"}:
            for predicate in operator_candidates:
                predicate.accounted = True
            continue
        value_matches = [
            predicate
            for predicate in operator_candidates
            if _intent_predicate_matches_filter(
                predicate, filter_condition
            )
        ]
        if not value_matches:
            for predicate in operator_candidates:
                predicate.accounted = True
            issues.append(
                _issue(
                    "intent_filter_value_mismatch",
                    "The generated SQL filter parameters do not match the requested filter value.",
                )
            )
            continue
        parameterized_matches = [
            predicate
            for predicate in value_matches
            if predicate.parameterized
        ]
        if parameterized_matches:
            for predicate in parameterized_matches:
                predicate.accounted = True
        else:
            for predicate in value_matches:
                predicate.accounted = True
            issues.append(
                _issue(
                    "unparameterized_value",
                    "Data values must be supplied as bound parameters, not hardcoded SQL literals.",
                )
            )

    # --- date range ---
    date_range = understanding.date_range
    if date_range is not None:
        field_key = _intent_field_key(date_range.field)
        field_predicates = [
            predicate
            for predicate in facts.predicates
            if predicate.column == field_key
        ]
        start = date_range.start
        end = date_range.end
        if (
            date_range.relative_text is not None
            and start is None
            and end is None
        ):
            requirement = _relative_interval_requirement(
                date_range.relative_text
            )
            matching_relative: list[_IntentPredicate] = []
            if requirement is not None:
                quantity, unit = requirement
                matching_relative = [
                    predicate
                    for predicate in field_predicates
                    if predicate.operator == "gte"
                    and _operand_has_supported_relative_date(
                        predicate.expression, quantity, unit
                    )
                ]
            if matching_relative:
                for predicate in matching_relative:
                    predicate.accounted = True
            else:
                for predicate in field_predicates:
                    predicate.accounted = True
                if requirement is None:
                    issues.append(
                        _issue(
                            "unverifiable_intent",
                            "The requested relative date range cannot be verified deterministically.",
                        )
                    )
                else:
                    issues.append(
                        _issue(
                            "missing_requested_date_range",
                            "The generated SQL is missing the requested relative date range.",
                        )
                    )
        elif start is not None or end is not None:
            start_ok = start is None
            end_ok = end is None
            if start is not None and end is not None:
                for predicate in field_predicates:
                    if (
                        predicate.operator == "between"
                        and predicate.parameterized
                        and _intent_between_equal(
                            [start, end], predicate.value
                        )
                    ):
                        predicate.accounted = True
                        start_ok = True
                        end_ok = True
                        break
            if start is not None and not start_ok:
                matching = [
                    predicate
                    for predicate in field_predicates
                    if predicate.operator == "gte"
                    and predicate.parameterized
                    and _intent_scalar_values_equal(
                        start, predicate.value
                    )
                ]
                if matching:
                    for predicate in matching:
                        predicate.accounted = True
                    start_ok = True
                else:
                    directional = [
                        predicate
                        for predicate in field_predicates
                        if predicate.operator == "gte"
                    ]
                    if directional:
                        for predicate in directional:
                            predicate.accounted = True
                        issues.append(
                            _issue(
                                "intent_date_range_value_mismatch",
                                "The generated SQL start-date parameter does not match the requested date range.",
                            )
                        )
                    else:
                        issues.append(
                            _issue(
                                "missing_requested_date_range",
                                "The generated SQL is missing the requested start of the date range.",
                            )
                        )
            if end is not None and not end_ok:
                matching = [
                    predicate
                    for predicate in field_predicates
                    if predicate.operator == "lte"
                    and predicate.parameterized
                    and _intent_scalar_values_equal(end, predicate.value)
                ]
                if matching:
                    for predicate in matching:
                        predicate.accounted = True
                    end_ok = True
                else:
                    directional = [
                        predicate
                        for predicate in field_predicates
                        if predicate.operator == "lte"
                    ]
                    if directional:
                        for predicate in directional:
                            predicate.accounted = True
                        issues.append(
                            _issue(
                                "intent_date_range_value_mismatch",
                                "The generated SQL end-date parameter does not match the requested date range.",
                            )
                        )
                    else:
                        issues.append(
                            _issue(
                                "missing_requested_date_range",
                                "The generated SQL is missing the requested end of the date range.",
                            )
                        )
        if date_range.granularity is not None:
            expected_unit = date_range.granularity.lower()
            if not any(
                field == field_key and unit == expected_unit
                for field, unit in facts.date_truncs
            ):
                issues.append(
                    _issue(
                        "missing_date_truncation",
                        "The generated SQL does not apply the requested date granularity.",
                    )
                )

    # --- invented / extra restrictive filters ---
    for predicate in facts.predicates:
        if not predicate.accounted:
            issues.append(
                _issue(
                    "unexpected_filter",
                    "The generated SQL contains a filter restriction that was not requested in the question understanding.",
                )
            )


def _dedupe_issues(
    issues: list[SqlValidationDetail],
) -> list[SqlValidationDetail]:
    seen: set[tuple[str, str]] = set()
    unique: list[SqlValidationDetail] = []
    for issue in issues:
        key = (issue.code, issue.message)
        if key in seen:
            continue
        seen.add(key)
        unique.append(issue)
    return unique[:_MAX_ISSUES]


def _rejected(
    candidate: GeneratedSql,
    issues: list[SqlValidationDetail],
    *,
    validation_mode: str = "execution_eligible",
) -> SqlGenerationResult:
    return SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(
            status="rejected",
            validation_mode=validation_mode,
            issues=_dedupe_issues(issues),
        ),
    )


def _validate_inputs(
    candidate: GeneratedSql,
    inventory: SchemaInventory,
    selection: SchemaSelectionResult,
) -> None:
    if not isinstance(candidate, GeneratedSql):
        raise SqlValidationError("A GeneratedSql candidate is required")
    if not isinstance(inventory, SchemaInventory):
        raise SqlValidationError("A SchemaInventory is required")
    if not isinstance(selection, SchemaSelectionResult):
        raise SqlValidationError("A SchemaSelectionResult is required")
    if selection.inventory_fingerprint != inventory.fingerprint:
        raise SqlValidationError(
            "The schema selection does not match the supplied inventory."
        )


def validate_generated_sql(
    candidate: GeneratedSql,
    inventory: SchemaInventory,
    selection: SchemaSelectionResult,
    understanding: QuestionUnderstanding | None = None,
) -> SqlGenerationResult:
    """
    Execution-eligible validation of one candidate (PostgreSQL dialect).

    Requires a valid `QuestionUnderstanding` at runtime (missing or wrong
    type raises `SqlValidationError`). Returns a `SqlGenerationResult`
    whose `validated_sql` property yields a `ValidatedSql` for Phase 6
    only when all structural checks, deterministic intent checks and the
    data-value parameterization policy pass against that exact
    understanding. Otherwise the result is "rejected" with safe issue
    codes/messages. Parameter values are never interpolated into the SQL
    and never logged.

    Structural validation without a `QuestionUnderstanding` must use the
    explicitly named `validate_generated_sql_structurally`; its results
    are marked `structural_only` and can never produce `ValidatedSql`.
    """
    _validate_inputs(candidate, inventory, selection)
    if not isinstance(understanding, QuestionUnderstanding):
        raise SqlValidationError(
            "A QuestionUnderstanding is required for execution-eligible validation."
        )
    try:
        return _validate_generated_sql_inner(
            candidate,
            inventory,
            selection,
            understanding=understanding,
            validation_mode="execution_eligible",
        )
    except RecursionError:
        logger.info("SQL validation rejected: RecursionError")
        return _rejected(
            candidate,
            [_issue("parse_error", "SQL expression is too deeply nested.")],
            validation_mode="execution_eligible",
        )
    except Exception as exc:
        logger.info("SQL validation rejected: %s", type(exc).__name__)
        return _rejected(
            candidate,
            [_issue("parse_error", "The generated SQL could not be parsed.")],
            validation_mode="execution_eligible",
        )


def validate_generated_sql_structurally(
    candidate: GeneratedSql,
    inventory: SchemaInventory,
    selection: SchemaSelectionResult,
) -> SqlGenerationResult:
    """
    Structural-only validation (no intent or parameterization checks).

    This API exists for structural test/tooling callers. Its results are
    explicitly marked `validation_mode="structural_only"` and are never
    execution-eligible: `SqlGenerationResult.validated_sql` is always
    None and constructing a `ValidatedSql` from the result is refused.
    The conversation lifecycle must use `validate_generated_sql` /
    `validate_generation_result` with the resolved QuestionUnderstanding.
    """
    _validate_inputs(candidate, inventory, selection)
    try:
        return _validate_generated_sql_inner(
            candidate,
            inventory,
            selection,
            understanding=None,
            validation_mode="structural_only",
        )
    except RecursionError:
        logger.info("Structural SQL validation rejected: RecursionError")
        return _rejected(
            candidate,
            [_issue("parse_error", "SQL expression is too deeply nested.")],
            validation_mode="structural_only",
        )
    except Exception as exc:
        logger.info(
            "Structural SQL validation rejected: %s", type(exc).__name__
        )
        return _rejected(
            candidate,
            [_issue("parse_error", "The generated SQL could not be parsed.")],
            validation_mode="structural_only",
        )


def _validate_generated_sql_inner(
    candidate: GeneratedSql,
    inventory: SchemaInventory,
    selection: SchemaSelectionResult,
    *,
    understanding: QuestionUnderstanding | None,
    validation_mode: str,
) -> SqlGenerationResult:
    """Post-parse validation body; see the public validation functions."""
    if validation_mode == "execution_eligible":
        if not isinstance(understanding, QuestionUnderstanding):
            raise SqlValidationError(
                "Execution-eligible validation requires a QuestionUnderstanding."
            )
    elif validation_mode == "structural_only":
        if understanding is not None:
            raise SqlValidationError(
                "Structural-only validation cannot accept a QuestionUnderstanding."
            )
    else:
        raise SqlValidationError("Unknown SQL validation mode.")

    issues: list[SqlValidationDetail] = []
    scan = _scan_placeholders(candidate.sql)

    if scan.has_comment:
        issues.append(
            _issue(
                "unsupported_construct",
                "SQL comments are not allowed.",
            )
        )
    _validate_parameter_values(candidate, issues)

    try:
        parsed = sqlglot.parse(scan.normalized_sql, read="postgres")
    except SqlglotError as exc:
        logger.info("SQL parse failed: %s", type(exc).__name__)
        issues.append(
            _issue("parse_error", "The generated SQL could not be parsed.")
        )
        _validate_placeholders(candidate, issues, scan=scan)
        return _rejected(candidate, issues, validation_mode=validation_mode)
    except RecursionError:
        logger.info("SQL parse failed: RecursionError")
        issues.append(
            _issue("parse_error", "The generated SQL could not be parsed.")
        )
        _validate_placeholders(candidate, issues, scan=scan)
        return _rejected(candidate, issues, validation_mode=validation_mode)
    except Exception as exc:
        logger.info("SQL parse failed: %s", type(exc).__name__)
        issues.append(
            _issue("parse_error", "The generated SQL could not be parsed.")
        )
        _validate_placeholders(candidate, issues, scan=scan)
        return _rejected(candidate, issues, validation_mode=validation_mode)

    statements = [statement for statement in parsed if statement is not None]
    if not statements:
        issues.append(
            _issue("parse_error", "The generated SQL could not be parsed.")
        )
        return _rejected(candidate, issues, validation_mode=validation_mode)
    if len(statements) > 1:
        issues.append(
            _issue(
                "multiple_statements",
                "Only a single SQL statement is allowed.",
            )
        )
        return _rejected(candidate, issues, validation_mode=validation_mode)

    root = statements[0]
    _validate_ast_placeholders(root, scan, issues)
    _validate_dialect_compatibility(root, scan.normalized_sql, issues)
    root_with: Any = None
    if isinstance(root, exp.Select):
        root_with = root.args.get("with")
    elif isinstance(root, exp.With):
        root_with = root
    allowed_columns = _allowed_columns_by_table(inventory, selection)
    context = _ValidationContext(
        inventory=inventory,
        selection=selection,
        selected_table_names=frozenset(selection.selected_tables),
        allowed_join_pairs=_allowed_join_pairs(selection),
        allowed_join_groups=_allowed_join_groups(selection),
        join_columns_by_table=_join_columns_by_table(
            inventory, selection, allowed_columns
        ),
        declared_cte_names=_declared_cte_names(root_with),
    )

    into_class = getattr(exp, "Into", None)
    if into_class is not None and any(
        isinstance(node, into_class) for node in root.walk()
    ):
        issues.append(_issue("select_into", "SELECT INTO is not allowed."))

    if isinstance(root, (exp.Union, exp.Intersect, exp.Except)):
        issues.append(
            _issue(
                "unsupported_construct",
                "Set operations (UNION/INTERSECT/EXCEPT) are not supported.",
            )
        )
    elif isinstance(root, exp.With):
        cte_scope: dict[str, _CteScopeEntry] = {}
        cte_scope = _validate_with_clause(
            root, context, allowed_columns, cte_scope, issues
        )
        main = root.this
        if not isinstance(main, exp.Select):
            issues.append(
                _issue(
                    "unsupported_construct",
                    "A WITH clause must end in a SELECT query.",
                )
            )
        else:
            _validate_select(main, context, allowed_columns, cte_scope, issues)
    elif isinstance(root, exp.Select):
        cte_scope = {}
        if root_with is not None:
            cte_scope = _validate_with_clause(
                root_with, context, allowed_columns, cte_scope, issues
            )
        _validate_select(
            root,
            context,
            allowed_columns,
            cte_scope,
            issues,
            own_with_handled=root_with is not None,
        )
    else:
        issues.append(
            _issue(
                "not_select",
                "Only a single read-only SELECT query is allowed.",
            )
        )

    _validate_limits(root, candidate, issues)
    _validate_placeholders(candidate, issues, scan=scan)

    structural_issues = _dedupe_issues(issues)
    if (
        not structural_issues
        and validation_mode == "execution_eligible"
        and isinstance(understanding, QuestionUnderstanding)
    ):
        intent_issues: list[SqlValidationDetail] = []
        _validate_intent_and_parameterization(
            root,
            candidate,
            scan,
            context,
            allowed_columns,
            understanding,
            intent_issues,
        )
        issues.extend(intent_issues)

    unique_issues = _dedupe_issues(issues)
    if unique_issues:
        logger.info(
            "SQL validation rejected: %s issue(s)", len(unique_issues)
        )
        return SqlGenerationResult(
            candidate=candidate,
            validation=SqlValidationResult(
                status="rejected",
                validation_mode=validation_mode,
                issues=unique_issues,
            ),
        )

    logger.info("SQL validation passed")
    return SqlGenerationResult(
        candidate=candidate,
        validation=SqlValidationResult(
            status="validated", validation_mode=validation_mode
        ),
    )


def validate_generation_result(
    result: SqlGenerationResult,
    inventory: SchemaInventory,
    selection: SchemaSelectionResult,
    understanding: QuestionUnderstanding | None = None,
) -> SqlGenerationResult:
    """
    Validate the candidate inside a generation result (execution-eligible).

    A result without a candidate (generation already failed) is
    returned unchanged after precondition checks. A valid
    `QuestionUnderstanding` is required at runtime and is forwarded to
    deterministic intent and parameterization validation; this function
    cannot silently downgrade to structural-only validation.
    """
    if not isinstance(result, SqlGenerationResult):
        raise SqlValidationError("A SqlGenerationResult is required")
    if not isinstance(understanding, QuestionUnderstanding):
        raise SqlValidationError(
            "A QuestionUnderstanding is required for execution-eligible validation."
        )
    if result.candidate is None:
        return result
    return validate_generated_sql(
        result.candidate, inventory, selection, understanding
    )
