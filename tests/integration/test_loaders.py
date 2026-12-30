"""Integration tests for loading Input 1 and Input 2 real Excel files."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from reconx.loaders import load_laramee_data, load_sample_data
from reconx.validate import validate_balance_recalculation, validate_laramee_integrity

SAMPLE_PATH = Path("data/raw/1. Bank Reconciliation Sample.xlsx")
LARAMEE_PATH = Path("data/raw/laramee26openBankTransactionData.xlsx")


@pytest.mark.integration
def test_load_sample_real_file() -> None:
    result = load_sample_data(SAMPLE_PATH, currency="USD")
    assert result.row_errors == ()
    assert result.ledger_balance.closing_balance == Decimal("179300.00")
    assert result.bank_balance.closing_balance == Decimal("155700.00")

    ok_ledger, calc_ledger, diff_ledger = validate_balance_recalculation(
        result.ledger_balance, result.ledger_transactions
    )
    ok_bank, calc_bank, diff_bank = validate_balance_recalculation(
        result.bank_balance, result.bank_transactions
    )
    assert ok_ledger, f"Ledger balance mismatch: calc={calc_ledger}, diff={diff_ledger}"
    assert ok_bank, f"Bank balance mismatch: calc={calc_bank}, diff={diff_bank}"


@pytest.mark.integration
def test_load_laramee_real_file() -> None:
    result = load_laramee_data(LARAMEE_PATH, currency="GBP")
    assert len(result.transactions) == 6567
    assert result.rejected_rows == ()
    assert result.swapped_date_count > 0
    assert result.text_date_count > 0

    passed, total = validate_laramee_integrity(
        result.transactions,
        result.running_balances,
        expected_rows=6567,
        expected_min_date=date(2015, 7, 27),
        expected_max_date=date(2022, 7, 25),
    )
    assert passed == total == 6566
