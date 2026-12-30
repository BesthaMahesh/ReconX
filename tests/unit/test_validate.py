"""Unit tests for schema, balance recalculation, and integrity validators."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from reconx.errors import DataLoadError, ValidationError
from reconx.models import BalanceSummary, Transaction
from reconx.validate import (
    validate_balance_recalculation,
    validate_laramee_integrity,
    validate_laramee_running_balances,
    validate_required_columns,
    validate_required_sheets,
)


def _tx(tx_id: str, d: date, amt: str, row: int) -> Transaction:
    return Transaction(
        transaction_id=tx_id,
        source="bank",
        date=d,
        description="tx",
        amount=Decimal(amt),
        currency="GBP",
        source_file="f.xlsx",
        sheet="S1",
        row_number=row,
    )


def test_required_sheets_and_columns() -> None:
    validate_required_sheets(["A", "B"], ["A"], "x.xlsx")
    with pytest.raises(DataLoadError, match="missing required sheets"):
        validate_required_sheets(["A"], ["A", "B"], "x.xlsx")

    validate_required_columns(["Date", "Amount"], ["date", "amount"], sheet="S1")
    with pytest.raises(DataLoadError, match="missing required columns"):
        validate_required_columns(["Date"], ["Date", "Amount"], sheet="S1")


def test_validate_balance_recalculation() -> None:
    summary = BalanceSummary(
        source="ledger",
        currency="USD",
        opening_balance=Decimal("100.00"),
        closing_balance=Decimal("125.00"),
        source_file="f.xlsx",
        sheet="Cashbook",
    )
    txs = [_tx("L-1", date(2023, 6, 1), "50.00", 6), _tx("L-2", date(2023, 6, 2), "-25.00", 7)]
    ok, calc, diff = validate_balance_recalculation(summary, txs)
    assert ok is True
    assert calc == Decimal("125.00")
    assert diff == Decimal("0.00")


def test_validate_laramee_running_balances_newest_first() -> None:
    # Newest first: balance[i] = balance[i+1] + signed_amount[i]
    txs = [
        _tx("B-1", date(2022, 7, 25), "-10.00", 2),  # newest
        _tx("B-2", date(2022, 7, 24), "50.00", 3),  # oldest
    ]
    balances = [Decimal("90.00"), Decimal("100.00")]
    passed, total, failures = validate_laramee_running_balances(txs, balances)
    assert passed == 1
    assert total == 1
    assert failures == []

    bad_balances = [Decimal("91.00"), Decimal("100.00")]
    passed2, total2, failures2 = validate_laramee_running_balances(txs, bad_balances)
    assert passed2 == 0
    assert total2 == 1
    assert len(failures2) == 1


def test_validate_laramee_integrity_failures() -> None:
    txs = [
        _tx("B-1", date(2022, 7, 24), "-10.00", 2),
        _tx("B-2", date(2022, 7, 25), "50.00", 3),  # out of order
    ]
    balances = [Decimal("90.00"), Decimal("100.00")]
    with pytest.raises(ValidationError) as exc_info:
        validate_laramee_integrity(
            txs,
            balances,
            expected_rows=5,
            expected_min_date=date(2022, 7, 20),
            expected_max_date=date(2022, 7, 26),
        )
    joined = "\n".join(exc_info.value.row_errors)
    assert "Row count mismatch" in joined
    assert "Min date mismatch" in joined
    assert "Max date mismatch" in joined
    assert "Non-increasing date order" in joined
