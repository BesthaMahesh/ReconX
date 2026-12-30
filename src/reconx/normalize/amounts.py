"""Decimal money parsing without float arithmetic for comparisons or totals."""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from reconx.errors import ValidationError

TWO_PLACES = Decimal("0.01")


def is_blank(value: object) -> bool:
    """Return True if a spreadsheet cell value is empty or whitespace-only."""
    if value is None:
        return True
    return isinstance(value, str) and not value.strip()


def parse_decimal_amount(value: object, *, row_number: int, field: str) -> Decimal:
    """Parse a spreadsheet cell into a 2-decimal-place ``Decimal``.

    Excel stores numeric cells as IEEE-754 floats (e.g., ``541.42999999999995``),
    so we convert through ``str`` and quantize to pence/cents with
    ``ROUND_HALF_UP``. Downstream comparisons and totals use ``Decimal`` only.
    """
    if isinstance(value, bool):
        raise ValidationError(
            f"Row {row_number}: invalid boolean in {field}",
            row_errors=[f"row {row_number}: invalid boolean in {field}"],
        )
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValidationError(
                f"Row {row_number}: non-finite number in {field}",
                row_errors=[f"row {row_number}: non-finite number in {field}"],
            )
        raw = f"{value:.10f}"
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise ValidationError(
                f"Row {row_number}: non-finite Decimal in {field}",
                row_errors=[f"row {row_number}: non-finite Decimal in {field}"],
            )
        raw = str(value)
    elif isinstance(value, int):
        raw = str(value)
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("$", "").replace("£", "")
        if not cleaned:
            raise ValidationError(
                f"Row {row_number}: blank amount in {field}",
                row_errors=[f"row {row_number}: blank amount in {field}"],
            )
        raw = cleaned
    else:
        raise ValidationError(
            f"Row {row_number}: unsupported type {type(value).__name__} in {field}",
            row_errors=[f"row {row_number}: unsupported type {type(value).__name__} in {field}"],
        )

    try:
        return Decimal(raw).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValidationError(
            f"Row {row_number}: unparseable amount in {field}",
            row_errors=[f"row {row_number}: unparseable amount in {field}"],
        ) from exc
