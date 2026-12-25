"""
Structured SQL generation/validation contract (Phase 5, Step 2).

This module only defines data shapes. It performs no SQL parsing, no
security checks, no LLM calls and no execution -- those belong to later
Phase 5 steps. The central safety property is structural: *generated*
SQL (`GeneratedSql`) is kept separate from *validated* SQL
(`ValidatedSql`), and only a `SqlValidationResult` with status
"validated" can produce the latter. A pending or rejected result
never exposes SQL as validated.
"""

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SqlValidationStatus = Literal["pending", "validated", "rejected"]
SqlValidationMode = Literal["execution_eligible", "structural_only"]

# JSON-compatible scalar parameter values: strings, numbers, booleans
# and null. Lists, mappings and arbitrary objects are not valid params;
# each IN-list element must be supplied as its own %s placeholder.
ParamValue = str | int | float | bool | None

SQL_MAX_LENGTH = 10000
PARAMS_MAX_COUNT = 1000
PARAM_STRING_MAX_LENGTH = 8000
MESSAGE_MAX_LENGTH = 512
ISSUES_MAX_COUNT = 50


def _clean_sql(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Invalid characters")

    value = value.strip()
    if not value:
        raise ValueError("SQL must not be empty")

    return value


def _clean_safe_text(value: str | None, label: str) -> str | None:
    if value is None:
        return None

    if "\x00" in value:
        raise ValueError("Invalid characters")

    value = value.strip()
    if not value:
        raise ValueError(f"{label} must not be empty")

    return value


def _validate_param_scalar(value: object) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        if isinstance(value, str) and len(value) > PARAM_STRING_MAX_LENGTH:
            raise ValueError("Parameter string is too long")
        return

    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Parameter must be a finite number")
        return

    raise ValueError("Parameter must be a JSON-compatible scalar or null")


class GeneratedSql(BaseModel):
    """
    Raw SQL candidate produced by the model (untrusted).

    Existence of this object says nothing about safety: it becomes
    consumable downstream only by passing validation and being wrapped
    in `ValidatedSql` by a later step.
    """

    model_config = ConfigDict(extra="forbid")

    sql: str = Field(
        min_length=1,
        max_length=SQL_MAX_LENGTH,
        description="Single SQL statement candidate (not yet validated)",
    )
    params: list[ParamValue] = Field(
        default_factory=list,
        max_length=PARAMS_MAX_COUNT,
        description="Bound parameter values in placeholder order",
    )

    @field_validator("sql")
    @classmethod
    def clean_sql(cls, value: str) -> str:
        return _clean_sql(value)

    @field_validator("params")
    @classmethod
    def validate_params(cls, value: list[ParamValue]) -> list[ParamValue]:
        for item in value:
            _validate_param_scalar(item)
        return value


class SqlValidationDetail(BaseModel):
    """One safe, user-presentable validation finding (never a raw exception)."""

    code: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Stable machine-readable reason code, e.g. 'not_read_only'",
    )
    message: str = Field(
        min_length=1,
        max_length=MESSAGE_MAX_LENGTH,
        description="Safe human-readable explanation",
    )

    @field_validator("code", "message")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = _clean_safe_text(value, "Validation detail")
        # _clean_safe_text returns None only for None input, which the
        # str field type already excludes.
        return cleaned or value.strip()


class SqlValidationResult(BaseModel):
    """Outcome of deterministic validation of one generated candidate."""

    status: SqlValidationStatus = Field(
        description="pending (not yet checked), validated, or rejected"
    )
    validation_mode: SqlValidationMode = Field(
        default="execution_eligible",
        description=(
            "execution_eligible when intent and parameterization checks ran "
            "against a QuestionUnderstanding; structural_only when only "
            "structural checks ran (never executable)"
        ),
    )
    issues: list[SqlValidationDetail] = Field(
        default_factory=list,
        max_length=ISSUES_MAX_COUNT,
        description="Safe findings; empty when validated",
    )

    @property
    def is_validated(self) -> bool:
        return self.status == "validated"

    @property
    def is_execution_eligible(self) -> bool:
        return (
            self.status == "validated"
            and self.validation_mode == "execution_eligible"
        )

    @property
    def is_rejected(self) -> bool:
        return self.status == "rejected"

    @model_validator(mode="after")
    def validate_status_consistency(self) -> "SqlValidationResult":
        if self.status == "validated" and self.issues:
            raise ValueError("A validated result must not contain issues")

        if self.status == "rejected" and not self.issues:
            raise ValueError("A rejected result must contain at least one issue")

        return self


class ValidatedSql(BaseModel):
    """
    SQL that has passed deterministic validation (Phase 5, later step).

    This is the only SQL-bearing type Phase 6 may consume. Construction
    requires an execution-eligible `SqlValidationResult` whose status is
    "validated"; rejected, pending or structural-only results are refused
    at model-validation time.
    """

    validated: GeneratedSql = Field(
        description="The candidate that was validated"
    )
    validation: SqlValidationResult = Field(
        description="Validation proof; status must be 'validated'"
    )

    @property
    def sql(self) -> str:
        return self.validated.sql

    @property
    def params(self) -> list[ParamValue]:
        return self.validated.params

    @model_validator(mode="after")
    def require_validated_status(self) -> "ValidatedSql":
        if not self.validation.is_execution_eligible:
            raise ValueError(
                "ValidatedSql requires an execution-eligible validation "
                "result with status 'validated'"
            )

        return self


class SqlGenerationResult(BaseModel):
    """
    Outcome of one generation attempt plus its validation state.

    `candidate` is untrusted generated SQL (or None when generation
    failed before producing output). Use `validated_sql` -- never
    `candidate` directly -- as the gate for downstream consumption;
    it returns a `ValidatedSql` only when validation status is
    "validated", otherwise None.
    """

    candidate: GeneratedSql | None = Field(
        default=None,
        description="Generated SQL candidate, if the model produced one",
    )
    validation: SqlValidationResult = Field(
        default_factory=lambda: SqlValidationResult(status="pending"),
        description="Validation state of the candidate",
    )
    error_message: str | None = Field(
        default=None,
        max_length=MESSAGE_MAX_LENGTH,
        description="Safe failure explanation (never raw exception text)",
    )

    @field_validator("error_message")
    @classmethod
    def clean_error_message(cls, value: str | None) -> str | None:
        return _clean_safe_text(value, "Error message")

    @property
    def validated_sql(self) -> ValidatedSql | None:
        if (
            self.candidate is None
            or not self.validation.is_validated
            or not self.validation.is_execution_eligible
        ):
            return None
        return ValidatedSql(validated=self.candidate, validation=self.validation)

    @model_validator(mode="after")
    def validate_consistency(self) -> "SqlGenerationResult":
        if self.validation.is_validated:
            if self.candidate is None:
                raise ValueError(
                    "A validated generation result must contain a candidate"
                )
            if self.error_message is not None:
                raise ValueError(
                    "A validated generation result must not contain an error message"
                )

        return self
