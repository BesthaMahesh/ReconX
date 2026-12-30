"""Schema, balance recalculation, and dataset integrity validators."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from reconx.errors import DataLoadError, ValidationError
from reconx.models import BalanceSummary, Transaction


def validate_required_sheets(available: Sequence[str], required: Sequence[str], path: str) -> None:
    """Fail loudly if any required worksheet is missing from a workbook."""
    missing = [name for name in required if name not in available]
    if missing:
        raise DataLoadError(f"Workbook {path} is missing required sheets: {missing}")


def validate_required_columns(
    available: Sequence[str],
    required: Sequence[str],
    *,
    sheet: str,
) -> None:
    """Fail loudly if any required column header is missing from a sheet."""
    normalized = {col.strip().lower() for col in available}
    missing = [col for col in required if col.strip().lower() not in normalized]
    if missing:
        raise DataLoadError(f"Sheet '{sheet}' is missing required columns: {missing}")


def validate_balance_recalculation(
    summary: BalanceSummary,
    transactions: Sequence[Transaction],
) -> tuple[bool, Decimal, Decimal]:
    """Check whether ``opening_balance + sum(amount) == closing_balance``."""
    tx_total = sum((tx.amount for tx in transactions), start=Decimal("0.00"))
    calculated_closing = summary.opening_balance + tx_total
    difference = summary.closing_balance - calculated_closing
    return difference == Decimal("0.00"), calculated_closing, difference


def validate_laramee_running_balances(
    transactions: Sequence[Transaction],
    running_balances: Sequence[Decimal],
) -> tuple[int, int, list[str]]:
    """Verify newest-first running balances.

    Equation: ``balance[i] == balance[i + 1] + signed_amount[i]``.
    """
    if len(transactions) != len(running_balances):
        raise ValidationError(
            f"Transaction count ({len(transactions)}) != balance count ({len(running_balances)})"
        )
    if len(transactions) < 2:
        return 0, 0, []

    total_checks = len(transactions) - 1
    passed = 0
    failures: list[str] = []
    for idx in range(total_checks):
        expected = running_balances[idx + 1] + transactions[idx].amount
        actual = running_balances[idx]
        if actual == expected:
            passed += 1
        else:
            failures.append(
                f"row {transactions[idx].row_number}: balance {actual} != expected {expected}"
            )
    return passed, total_checks, failures


def validate_laramee_integrity(
    transactions: Sequence[Transaction],
    running_balances: Sequence[Decimal],
    *,
    expected_rows: int,
    expected_min_date: date,
    expected_max_date: date,
) -> tuple[int, int]:
    """Fail loudly if the Laramee dataset does not satisfy all integrity checks.

    Returns ``(passed_balance_checks, total_balance_checks)``.
    """
    errors: list[str] = []

    if len(transactions) != expected_rows:
        errors.append(f"Row count mismatch: got {len(transactions)}, expected {expected_rows}")

    if transactions:
        actual_min = min(tx.date for tx in transactions)
        actual_max = max(tx.date for tx in transactions)
        if actual_min != expected_min_date:
            errors.append(
                f"Min date mismatch: got {actual_min.isoformat()}, "
                f"expected {expected_min_date.isoformat()}"
            )
        if actual_max != expected_max_date:
            errors.append(
                f"Max date mismatch: got {actual_max.isoformat()}, "
                f"expected {expected_max_date.isoformat()}"
            )
        for idx in range(len(transactions) - 1):
            if transactions[idx].date < transactions[idx + 1].date:
                errors.append(
                    f"Non-increasing date order violated at row {transactions[idx].row_number}: "
                    f"{transactions[idx].date.isoformat()} < "
                    f"{transactions[idx + 1].date.isoformat()}"
                )
                break

    passed, total, balance_failures = validate_laramee_running_balances(
        transactions, running_balances
    )
    if balance_failures:
        errors.append(
            f"Running balance check failed ({len(balance_failures)} of {total}): "
            + "; ".join(balance_failures[:5])
        )

    if errors:
        raise ValidationError("Laramee integrity checks failed", row_errors=errors)
    return passed, total
