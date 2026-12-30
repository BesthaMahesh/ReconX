"""Date parsing and Excel day/month-swap repair."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from reconx.errors import DateFixError, ValidationError

DateSourceKind = Literal["swapped_excel", "text_dmy"]


def swap_day_month(value: date | datetime, *, row_number: int) -> date:
    """Swap day and month on an Excel-parsed date/datetime object.

    Raises ``DateFixError`` if the swapped components do not form a valid date.
    """
    try:
        return date(value.year, value.day, value.month)
    except ValueError as exc:
        raise DateFixError(
            f"Row {row_number}: swapping day={value.day} and month={value.month} "
            f"for year={value.year} yields an invalid date"
        ) from exc


def parse_laramee_date(value: object, *, row_number: int) -> tuple[date, DateSourceKind]:
    """Parse a date cell from the Laramee bank dataset.

    - Excel ``datetime``/``date`` cells have day and month swapped and are swapped back.
    - Text cells are formatted ``dd/mm/yyyy`` and are already correct.
    """
    if isinstance(value, (datetime, date)):
        return swap_day_month(value, row_number=row_number), "swapped_excel"
    if isinstance(value, str):
        cleaned = value.strip()
        try:
            return datetime.strptime(cleaned, "%d/%m/%Y").date(), "text_dmy"
        except ValueError as exc:
            raise ValidationError(
                f"Row {row_number}: invalid dd/mm/yyyy date string",
                row_errors=[f"row {row_number}: invalid dd/mm/yyyy date string"],
            ) from exc
    raise ValidationError(
        f"Row {row_number}: unsupported date cell type {type(value).__name__}",
        row_errors=[f"row {row_number}: unsupported date cell type {type(value).__name__}"],
    )


def parse_standard_date(value: object, *, row_number: int) -> date:
    """Parse a standard Excel date cell or common date string."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(cleaned, fmt).date()
            except ValueError:
                continue
        raise ValidationError(
            f"Row {row_number}: unparseable date string",
            row_errors=[f"row {row_number}: unparseable date string"],
        )
    raise ValidationError(
        f"Row {row_number}: unsupported date cell type {type(value).__name__}",
        row_errors=[f"row {row_number}: unsupported date cell type {type(value).__name__}"],
    )
