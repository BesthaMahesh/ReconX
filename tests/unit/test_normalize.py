"""Unit tests for amount, date, reference, and description normalization."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from reconx.errors import DateFixError, ValidationError
from reconx.normalize import (
    extract_reference,
    is_blank,
    normalize_description,
    normalize_reference,
    parse_decimal_amount,
    parse_laramee_date,
    parse_standard_date,
    swap_day_month,
)


def test_is_blank() -> None:
    assert is_blank(None)
    assert is_blank("")
    assert is_blank("   \t ")
    assert not is_blank(0)
    assert not is_blank("abc")


def test_parse_decimal_amount_variants() -> None:
    assert parse_decimal_amount(100, row_number=2, field="amt") == Decimal("100.00")
    assert parse_decimal_amount(541.42999999999995, row_number=2, field="amt") == Decimal("541.43")
    assert parse_decimal_amount("1,234.5", row_number=2, field="amt") == Decimal("1234.50")
    assert parse_decimal_amount("$2,600", row_number=2, field="amt") == Decimal("2600.00")
    assert parse_decimal_amount("£12.34", row_number=2, field="amt") == Decimal("12.34")
    assert parse_decimal_amount(Decimal("9.995"), row_number=2, field="amt") == Decimal("10.00")


@pytest.mark.parametrize(
    "bad_value",
    [True, False, float("nan"), float("inf"), Decimal("NaN"), "", "   ", "abc", [1]],
)
def test_parse_decimal_amount_rejects_bad_values(bad_value: object) -> None:
    with pytest.raises(ValidationError):
        parse_decimal_amount(bad_value, row_number=5, field="amount")


def test_swap_day_month_and_invalid_swap() -> None:
    assert swap_day_month(datetime(2022, 1, 12, 0, 0), row_number=3) == date(2022, 12, 1)
    assert swap_day_month(date(2021, 5, 10), row_number=4) == date(2021, 10, 5)
    with pytest.raises(DateFixError, match="invalid date"):
        swap_day_month(datetime(2022, 1, 25), row_number=9)


def test_parse_laramee_date() -> None:
    d_swap, kind_swap = parse_laramee_date(datetime(2022, 7, 1), row_number=2)
    assert d_swap == date(2022, 1, 7)
    assert kind_swap == "swapped_excel"

    d_text, kind_text = parse_laramee_date("25/07/2022", row_number=3)
    assert d_text == date(2022, 7, 25)
    assert kind_text == "text_dmy"

    with pytest.raises(ValidationError):
        parse_laramee_date("2022-07-25", row_number=4)
    with pytest.raises(ValidationError):
        parse_laramee_date(12345, row_number=5)


def test_parse_standard_date() -> None:
    assert parse_standard_date(datetime(2023, 6, 1, 12, 0), row_number=2) == date(2023, 6, 1)
    assert parse_standard_date(date(2023, 6, 2), row_number=2) == date(2023, 6, 2)
    assert parse_standard_date("2023-06-03", row_number=2) == date(2023, 6, 3)
    assert parse_standard_date("04/06/2023", row_number=2) == date(2023, 6, 4)
    with pytest.raises(ValidationError):
        parse_standard_date("not-a-date", row_number=2)
    with pytest.raises(ValidationError):
        parse_standard_date(object(), row_number=2)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Electricity Bill Cheque # 0007864", "7864"),
        ("Receipt Cheque # 07982", "7982"),
        ("Deposit Ch. No. 0007984", "7984"),
        ("Payment # 7870", "7870"),
        ("Mr. Ali - 7981", "7981"),
        ("Dividend Income - Online Transfer", None),
        ("Bank Charges", None),
        ("", None),
    ],
)
def test_extract_reference(text: str, expected: str | None) -> None:
    assert extract_reference(text) == expected


def test_normalize_reference() -> None:
    assert normalize_reference("0007864") == "7864"
    assert normalize_reference("0000") == "0"
    assert normalize_reference(" ab-1 ") == "AB-1"
    assert normalize_reference("   ") is None
    assert normalize_reference(None) is None


def test_normalize_description() -> None:
    assert normalize_description("LIDL GB  NOTTINGHA!") == "lidl gb nottingha"
