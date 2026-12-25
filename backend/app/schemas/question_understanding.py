"""
Structured representation of what the user asked for (Phase 4B).

This is the contract between question understanding (later: an LLM call)
and the future Text-to-SQL step. It describes requirements only -- it never
contains SQL. Every field reference is fully qualified
(``schema.table.column``) and is validated against the connection's schema
snapshot by the understanding service before it is trusted.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

UnderstandingStatus = Literal["ready", "clarification_required", "unsupported"]
QuestionIntent = Literal[
    "aggregate", "list", "count", "trend", "calculation", "unknown"
]
Aggregation = Literal[
    "sum", "count", "count_distinct", "avg", "min", "max", "none"
]
# Pattern-matching operators are deliberately distinct:
# - like / ilike map to SQL LIKE / ILIKE (% and _ wildcards)
# - regex / iregex map to PostgreSQL ~ / ~* regular-expression operators
FilterOperator = Literal[
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "between",
    "is_null",
    "is_not_null",
    "like",
    "ilike",
    "regex",
    "iregex",
]
SortDirection = Literal["asc", "desc"]
DateGranularity = Literal["day", "week", "month", "quarter", "year"]
AmbiguityKind = Literal[
    "ambiguous_column",
    "missing_metric",
    "missing_filter",
    "missing_date_range",
    "unknown_entity",
    "other",
]

FilterValue = (
    str
    | int
    | float
    | bool
    | list[str | int | float | bool]
    | None
)

_MAX_IDENTIFIER_LENGTH = 128
_MAX_NAME_LENGTH = 128
_MAX_TEXT_LENGTH = 512


def _clean_text(value: str, label: str) -> str:
    if "\x00" in value:
        raise ValueError("Invalid characters")

    value = value.strip()
    if not value:
        raise ValueError(f"{label} must not be empty")

    return value


def _clean_identifier(value: str, label: str) -> str:
    value = _clean_text(value, label)
    if "." in value or any(character.isspace() for character in value):
        raise ValueError(f"{label} must be a single identifier")

    return value


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None

    if "\x00" in value:
        raise ValueError("Invalid characters")

    value = value.strip()
    return value or None


class FieldReference(BaseModel):
    """A fully qualified ``schema.table.column`` reference."""

    schema_name: str = Field(
        max_length=_MAX_IDENTIFIER_LENGTH,
        description="Schema name, e.g. 'public'",
    )
    table: str = Field(
        max_length=_MAX_IDENTIFIER_LENGTH,
        description="Table or view name",
    )
    column: str = Field(
        max_length=_MAX_IDENTIFIER_LENGTH,
        description="Column name",
    )

    @field_validator("schema_name", "table", "column")
    @classmethod
    def clean_identifier(cls, value: str) -> str:
        return _clean_identifier(value, "Identifier")

    @property
    def qualified_name(self) -> str:
        return f"{self.schema_name}.{self.table}.{self.column}"


class Metric(BaseModel):
    """A measured value, optionally aggregated over a column."""

    name: str = Field(
        min_length=1,
        max_length=_MAX_NAME_LENGTH,
        description="Human-readable metric name, e.g. 'total revenue'",
    )
    aggregation: Aggregation = Field(
        default="none",
        description="Aggregation applied to the field, if any",
    )
    field: FieldReference | None = Field(
        default=None,
        description="Column the metric is calculated from, if applicable",
    )
    expression: str | None = Field(
        default=None,
        max_length=_MAX_TEXT_LENGTH,
        description="Optional raw expression hint for calculated metrics",
    )
    alias: str | None = Field(
        default=None,
        max_length=_MAX_NAME_LENGTH,
        description="Output alias usable from sort conditions",
    )

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _clean_text(value, "Metric name")

    @field_validator("expression", "alias")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class Dimension(BaseModel):
    """A group-by dimension."""

    field: FieldReference = Field(description="Column to group by")
    alias: str | None = Field(
        default=None,
        max_length=_MAX_NAME_LENGTH,
        description="Optional output alias",
    )

    @field_validator("alias")
    @classmethod
    def clean_alias(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class FilterCondition(BaseModel):
    """One comparison applied to a column."""

    field: FieldReference = Field(description="Column being filtered")
    operator: FilterOperator = Field(description="Comparison operator")
    value: FilterValue = Field(
        default=None,
        description=(
            "Scalar value; a non-empty list for 'in'; exactly two items "
            "[start, end] for 'between'; must be null for is_null/is_not_null"
        ),
    )
    raw_text: str | None = Field(
        default=None,
        max_length=_MAX_TEXT_LENGTH,
        description="Original question fragment this filter came from",
    )

    @field_validator("raw_text")
    @classmethod
    def clean_raw_text(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_value_for_operator(self) -> "FilterCondition":
        if self.operator in {"is_null", "is_not_null"}:
            if self.value is not None:
                raise ValueError(
                    f"Value must be null for operator '{self.operator}'"
                )
        elif self.operator == "in":
            if not isinstance(self.value, list) or not self.value:
                raise ValueError("Operator 'in' requires a non-empty list value")
        elif self.operator == "between":
            if not isinstance(self.value, list) or len(self.value) != 2:
                raise ValueError("Operator 'between' requires exactly two values")
        elif self.value is None or isinstance(self.value, list):
            raise ValueError(
                f"Operator '{self.operator}' requires a single scalar value"
            )

        return self


class DateRange(BaseModel):
    """A date restriction and/or time bucketing requirement."""

    field: FieldReference = Field(
        description="Date/datetime column the range applies to"
    )
    start: date | None = Field(default=None, description="Inclusive start date")
    end: date | None = Field(default=None, description="Inclusive end date")
    granularity: DateGranularity | None = Field(
        default=None,
        description="Time bucket for trend questions, if requested",
    )
    relative_text: str | None = Field(
        default=None,
        max_length=_MAX_NAME_LENGTH,
        description="Original relative phrase, e.g. 'last month' (resolved by the service)",
    )

    @field_validator("relative_text")
    @classmethod
    def clean_relative_text(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_range_order(self) -> "DateRange":
        if self.start is not None and self.end is not None and self.end < self.start:
            raise ValueError("Date range end must not be before its start")

        return self


class SortCondition(BaseModel):
    """One ordering requirement."""

    target: str = Field(
        min_length=1,
        max_length=_MAX_TEXT_LENGTH,
        description=(
            "Fully qualified schema.table.column reference or a metric alias"
        ),
    )
    direction: SortDirection = Field(default="asc")

    @field_validator("target")
    @classmethod
    def clean_target(cls, value: str) -> str:
        return _clean_text(value, "Sort target")


class ClarificationOption(BaseModel):
    """One concrete choice offered when asking the user to clarify."""

    label: str = Field(
        min_length=1,
        max_length=_MAX_NAME_LENGTH,
        description="User-facing option label",
    )
    value: str | None = Field(
        default=None,
        max_length=_MAX_TEXT_LENGTH,
        description="Machine value, e.g. a fully qualified column reference",
    )

    @field_validator("label")
    @classmethod
    def clean_label(cls, value: str) -> str:
        return _clean_text(value, "Option label")

    @field_validator("value")
    @classmethod
    def clean_value(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class Ambiguity(BaseModel):
    """Something in the question that must be resolved before proceeding."""

    kind: AmbiguityKind = Field(description="Category of the ambiguity")
    question: str = Field(
        min_length=1,
        max_length=_MAX_TEXT_LENGTH,
        description="The clarifying question to ask the user",
    )
    blocking: bool = Field(
        default=True,
        description="True if the question cannot be answered until this is resolved",
    )
    options: list[ClarificationOption] = Field(
        default_factory=list,
        max_length=10,
        description="Concrete choices, when they can be enumerated from the schema",
    )
    related_field: FieldReference | None = Field(
        default=None,
        description="Column involved in the ambiguity, if applicable",
    )

    @field_validator("question")
    @classmethod
    def clean_question(cls, value: str) -> str:
        return _clean_text(value, "Clarification question")


class QuestionUnderstanding(BaseModel):
    """
    Complete structured understanding of one user question.

    ``status`` drives the next step: ``ready`` hands this object to the
    Text-to-SQL module; ``clarification_required`` means the assistant
    must ask the blocking ambiguity questions first; ``unsupported``
    means the request is outside what QueryAgent can answer.
    """

    status: UnderstandingStatus = Field(
        description="Whether the question can be answered as understood"
    )
    intent: QuestionIntent = Field(
        default="unknown",
        description="What kind of answer the user is asking for",
    )
    metrics: list[Metric] = Field(
        default_factory=list,
        max_length=20,
        description="Measured values requested",
    )
    group_by: list[Dimension] = Field(
        default_factory=list,
        max_length=20,
        description="Dimensions to group results by",
    )
    filters: list[FilterCondition] = Field(
        default_factory=list,
        max_length=50,
        description="Row restrictions requested by the user",
    )
    date_range: DateRange | None = Field(
        default=None,
        description="Date restriction and/or time bucketing, if any",
    )
    sort: list[SortCondition] = Field(
        default_factory=list,
        max_length=10,
        description="Requested result ordering",
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        le=10000,
        description="Top-N row limit, if the user asked for one",
    )
    referenced_tables: list[str] = Field(
        default_factory=list,
        max_length=100,
        description="Fully qualified schema.table names involved",
    )
    assumptions: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Non-blocking interpretations that were assumed",
    )
    ambiguities: list[Ambiguity] = Field(
        default_factory=list,
        max_length=10,
        description="Open questions that may block answering",
    )
    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Model-reported confidence (advisory only, never a sole gate)",
    )
    select_all_columns: list[str] = Field(
        default_factory=list,
        max_length=100,
        description=(
            "Fully qualified schema.table names whose columns should all be "
            "selected for list requests that ask for whole rows"
        ),
    )

    @field_validator("referenced_tables")
    @classmethod
    def clean_referenced_tables(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            item = _clean_text(item, "Referenced table")
            parts = item.split(".")
            if len(parts) != 2 or not all(parts):
                raise ValueError(
                    "Referenced tables must be fully qualified as schema.table"
                )
            cleaned.append(item)

        return cleaned

    @field_validator("select_all_columns")
    @classmethod
    def clean_select_all_columns(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            item = _clean_text(item, "Select-all table")
            parts = item.split(".")
            if len(parts) != 2 or not all(parts):
                raise ValueError(
                    "Select-all columns must reference tables fully qualified "
                    "as schema.table"
                )
            cleaned.append(item)

        return cleaned

    @field_validator("assumptions")
    @classmethod
    def clean_assumptions(cls, value: list[str]) -> list[str]:
        return [
            _clean_text(item, "Assumption")[:_MAX_TEXT_LENGTH] for item in value
        ]

    @model_validator(mode="after")
    def validate_status_consistency(self) -> "QuestionUnderstanding":
        blocking = [item for item in self.ambiguities if item.blocking]

        if self.status == "ready" and blocking:
            raise ValueError(
                "Status 'ready' cannot have blocking ambiguities; "
                "use 'clarification_required'"
            )

        if self.status == "clarification_required" and not self.ambiguities:
            raise ValueError(
                "Status 'clarification_required' requires at least one ambiguity"
            )

        if (
            self.status == "ready"
            and self.intent in {"aggregate", "trend"}
            and not self.metrics
        ):
            raise ValueError(
                f"Intent '{self.intent}' with status 'ready' requires at least one metric"
            )

        return self
