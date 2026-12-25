"""
Phase C3.2 focused tests for conversation result serialization hardening.

Pure unit tests with synthetic values only: no database connection, no SQL
execution and no network access.
"""

import json
import math
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.conversation import (
    QUERY_RESULT_MAX_BYTES,
    MessageCreatedResponse,
    QueryResultResponse,
    QueryResultSerializationError,
    _check_payload_size,
    _serialize_python_value,
    _serialize_query_result_columns,
    _serialize_query_result_payload,
    _serialize_row,
)


class _UnknownValue:
    def __str__(self) -> str:
        return "SECRET_STR_REPRESENTATION"

    def __repr__(self) -> str:
        return "SECRET_STR_REPRESENTATION"


def test_serialize_uuid():
    value = uuid.UUID("12345678-1234-5678-1234-567812345678")

    assert _serialize_python_value(value) == str(value)
    assert isinstance(_serialize_python_value(value), str)


def test_serialize_decimal_exact_string():
    assert _serialize_python_value(Decimal("1234567890.1234500")) == (
        "1234567890.1234500"
    )
    assert _serialize_python_value(Decimal("-0.01")) == "-0.01"
    assert _serialize_python_value(Decimal("0")) == "0"


@pytest.mark.parametrize(
    "value,expected",
    [
        (date(2024, 1, 2), "2024-01-02"),
        (datetime(2024, 1, 2, 3, 4, 5), "2024-01-02T03:04:05"),
        (
            datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
            "2024-01-02T03:04:05+00:00",
        ),
        (time(3, 4, 5), "03:04:05"),
        (time(3, 4, 5, 123456), "03:04:05.123456"),
        (
            time(3, 4, 5, tzinfo=timezone.utc),
            "03:04:05+00:00",
        ),
    ],
)
def test_serialize_date_datetime_and_time(value, expected):
    assert _serialize_python_value(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (timedelta(0), {"total_seconds": 0.0}),
        (timedelta(seconds=90), {"total_seconds": 90.0}),
        (
            timedelta(days=1, seconds=2, microseconds=500000),
            {"total_seconds": 86402.5},
        ),
        (
            timedelta(days=-1, seconds=1),
            {"total_seconds": -86399.0},
        ),
    ],
)
def test_serialize_timedelta(value, expected):
    assert _serialize_python_value(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (b"", ""),
        (b"\x00\xab\xff", "00abff"),
        (b"abc", "616263"),
    ],
)
def test_serialize_bytes(value, expected):
    assert _serialize_python_value(value) == expected


@pytest.mark.parametrize(
    "value",
    [True, False, 0, 42, -7, 1.25, -0.0, "", "text", None],
)
def test_serialize_json_scalars_preserved(value):
    result = _serialize_python_value(value)

    assert result == value
    assert type(result) is type(value)


def test_serialize_nested_combinations():
    uuid_value = uuid.UUID("12345678-1234-5678-1234-567812345678")
    value = {
        "id": uuid_value,
        "amount": Decimal("10.50"),
        "when": datetime(
            2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc
        ),
        "day": date(2024, 1, 2),
        "clock": time(3, 4, 5),
        "duration": timedelta(seconds=90),
        "raw": b"\x01\x02",
        "items": [
            {
                "nested": (
                    Decimal("2.00"),
                    [uuid_value, date(2024, 2, 3)],
                    (time(6, 7, 8), b"\xff"),
                )
            },
            "plain",
            7,
            None,
        ],
        "flags": {"ok": True, "ratio": 1.5},
    }

    result = _serialize_python_value(value)

    assert result == {
        "id": str(uuid_value),
        "amount": "10.50",
        "when": "2024-01-02T03:04:05+00:00",
        "day": "2024-01-02",
        "clock": "03:04:05",
        "duration": {"total_seconds": 90.0},
        "raw": "0102",
        "items": [
            {
                "nested": [
                    "2.00",
                    [str(uuid_value), "2024-02-03"],
                    ["06:07:08", "ff"],
                ]
            },
            "plain",
            7,
            None,
        ],
        "flags": {"ok": True, "ratio": 1.5},
    }
    json.dumps(result, allow_nan=False)


def test_serialize_preserves_shared_non_cyclic_references():
    shared = [Decimal("1.0")]
    value = [shared, shared]

    assert _serialize_python_value(value) == [["1.0"], ["1.0"]]


def test_cycle_is_rejected_fail_closed():
    cyclic: list[object] = []
    cyclic.append(cyclic)

    with pytest.raises(QueryResultSerializationError):
        _serialize_python_value(cyclic)


@pytest.mark.parametrize(
    "value",
    [float("nan"), float("inf"), float("-inf")],
)
def test_non_finite_float_rejected_at_top_level(value):
    with pytest.raises(QueryResultSerializationError):
        _serialize_python_value(value)


@pytest.mark.parametrize(
    "value",
    [
        [float("nan")],
        (1, float("inf")),
        {"a": float("-inf")},
        {"outer": {"inner": [1, (float("nan"),)]}},
    ],
)
def test_non_finite_float_rejected_at_nested_levels(value):
    with pytest.raises(QueryResultSerializationError):
        _serialize_python_value(value)


@pytest.mark.parametrize(
    "value",
    [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")],
)
def test_non_finite_decimal_rejected(value):
    with pytest.raises(QueryResultSerializationError):
        _serialize_python_value(value)


@pytest.mark.parametrize(
    "value",
    [
        object(),
        _UnknownValue(),
        {"unknown": object()},
        [object()],
        (1, (_UnknownValue(),)),
        {"outer": [{"inner": _UnknownValue()}]},
    ],
)
def test_unknown_objects_rejected_at_top_and_nested_levels(value):
    with pytest.raises(QueryResultSerializationError) as exc_info:
        _serialize_python_value(value)

    assert "SECRET_STR_REPRESENTATION" not in str(exc_info.value)


def test_non_string_dictionary_key_rejected():
    with pytest.raises(QueryResultSerializationError):
        _serialize_python_value({1: "value"})


def test_payload_size_exact_boundary_and_overflow():
    columns = ["id", "value"]
    rows = [["1", "abc"]]
    expected_payload = {
        "columns": columns,
        "rows": rows,
        "row_count": 1,
        "truncated": False,
    }
    exact_size = len(
        json.dumps(expected_payload, allow_nan=False).encode("utf-8")
    )

    result = _serialize_query_result_payload(
        columns,
        rows,
        row_count=1,
        truncated=False,
        max_bytes=exact_size,
    )
    assert result == expected_payload

    with pytest.raises(QueryResultSerializationError):
        _serialize_query_result_payload(
            columns,
            rows,
            row_count=1,
            truncated=False,
            max_bytes=exact_size - 1,
        )


def test_query_result_response_payload_boundary_and_overflow():
    def payload(value: str) -> dict[str, object]:
        return {
            "columns": ["c"],
            "rows": [[value]],
            "row_count": 1,
            "truncated": False,
        }

    overhead = len(
        json.dumps(payload(""), allow_nan=False).encode("utf-8")
    )
    exact_value = "x" * (QUERY_RESULT_MAX_BYTES - overhead)
    exact_payload = payload(exact_value)
    assert (
        len(json.dumps(exact_payload, allow_nan=False).encode("utf-8"))
        == QUERY_RESULT_MAX_BYTES
    )

    response = QueryResultResponse(
        columns=["c"],
        rows=[[exact_value]],
        row_count=1,
        truncated=False,
    )
    assert response.rows == [[exact_value]]

    with pytest.raises(ValidationError):
        QueryResultResponse(
            columns=["c"],
            rows=[[exact_value + "x"]],
            row_count=1,
            truncated=False,
        )


def test_row_column_helpers_fail_closed_instead_of_truncating():
    row = ["abcdef"]
    row_size = len(json.dumps(row, allow_nan=False).encode("utf-8"))
    assert _serialize_row(row, max_bytes=row_size) == row
    with pytest.raises(QueryResultSerializationError):
        _serialize_row(row, max_bytes=row_size - 1)

    columns = ["a", "bb"]
    column_size = len(
        json.dumps(columns, allow_nan=False).encode("utf-8")
    )
    assert _serialize_query_result_columns(
        columns, max_bytes=column_size
    ) == (columns, column_size)
    with pytest.raises(QueryResultSerializationError):
        _serialize_query_result_columns(columns, max_bytes=column_size - 1)


def test_check_payload_size_boundary_and_overflow():
    rows = [["a"], ["bb"]]
    exact_size = len(json.dumps(rows, allow_nan=False).encode("utf-8"))

    assert _check_payload_size(rows, max_bytes=exact_size) == (
        False,
        exact_size,
    )
    assert _check_payload_size(rows, max_bytes=exact_size - 1) == (
        True,
        exact_size,
    )


@pytest.mark.parametrize(
    "rows",
    [
        [[float("nan")]],
        [[{"value": float("inf")}]],
        [[_UnknownValue()]],
    ],
)
def test_row_helpers_and_content_validation_reject_invalid_nested_values(
    rows,
):
    with pytest.raises(QueryResultSerializationError):
        _check_payload_size(rows)
    with pytest.raises(QueryResultSerializationError):
        _serialize_query_result_payload(["c"], rows)
    with pytest.raises(ValidationError):
        QueryResultResponse(
            columns=["c"], rows=rows, row_count=1, truncated=False
        )


def test_query_result_response_serializes_supported_nested_values():
    uuid_value = uuid.UUID("12345678-1234-5678-1234-567812345678")
    response = QueryResultResponse(
        columns=["id", "payload"],
        rows=[
            [
                uuid_value,
                {
                    "amount": Decimal("12.30"),
                    "when": datetime(
                        2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc
                    ),
                    "day": date(2024, 1, 2),
                    "clock": time(3, 4, 5),
                    "duration": timedelta(seconds=90),
                    "raw": b"\x01\x02",
                    "items": [Decimal("2.00"), (date(2024, 2, 3),)],
                },
            ]
        ],
        row_count=1,
        truncated=False,
    )

    dumped = response.model_dump(mode="json")

    assert dumped == {
        "columns": ["id", "payload"],
        "rows": [
            [
                str(uuid_value),
                {
                    "amount": "12.30",
                    "when": "2024-01-02T03:04:05+00:00",
                    "day": "2024-01-02",
                    "clock": "03:04:05",
                    "duration": {"total_seconds": 90.0},
                    "raw": "0102",
                    "items": ["2.00", ["2024-02-03"]],
                },
            ]
        ],
        "row_count": 1,
        "truncated": False,
    }
    json.dumps(dumped, allow_nan=False)


def test_message_created_response_preserves_query_result_contract():
    response = MessageCreatedResponse(
        id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        role="user",
        content="Show all customers",
        created_at=datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        execution_status="success",
        query_result=QueryResultResponse(
            columns=["id"],
            rows=[[uuid.UUID("12345678-1234-5678-1234-567812345678")]],
            row_count=1,
            truncated=False,
        ),
    )

    dumped = response.model_dump(mode="json")

    assert dumped["execution_status"] == "success"
    assert dumped["query_result"] == {
        "columns": ["id"],
        "rows": [["12345678-1234-5678-1234-567812345678"]],
        "row_count": 1,
        "truncated": False,
    }


def test_non_finite_float_is_not_json_dumped_as_valid():
    with pytest.raises(QueryResultSerializationError):
        _serialize_query_result_payload(
            ["value"], [[{"nested": math.nan}]]
        )
