"""Acceptance integration test for Input 1 (Bank Reconciliation Sample)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from reconx.loaders import load_sample_data
from reconx.matching import build_reconciliation_summary, match_transactions
from reconx.models import load_config

CONFIG_PATH = Path("config/matching.yaml")


@pytest.mark.integration
def test_input1_acceptance() -> None:
    cfg = load_config(CONFIG_PATH)
    loaded = load_sample_data(
        cfg.inputs.sample.path,
        currency=cfg.inputs.sample.currency,
        cashbook_sheet=cfg.inputs.sample.cashbook_sheet,
        bank_sheet=cfg.inputs.sample.bank_sheet,
    )
    assert loaded.row_errors == ()

    results = match_transactions(
        loaded.bank_transactions,
        loaded.ledger_transactions,
        cfg.matching,
    )
    tx_by_id = {
        t.transaction_id: t for t in (*loaded.bank_transactions, *loaded.ledger_transactions)
    }

    matched = [r for r in results if r.status == "matched"]
    bank_only = [r for r in results if r.status == "bank_only"]
    ledger_only = [r for r in results if r.status == "ledger_only"]
    review = [r for r in results if r.status == "review"]

    # 13 matches, zero review items
    assert len(matched) == 13
    assert len(review) == 0

    # Bank only: dividend 2,600; charges 3,200 and 1,800; direct debit 8,800
    bank_only_amounts = sorted(tx_by_id[r.bank_ids[0]].amount for r in bank_only)
    assert bank_only_amounts == [
        Decimal("-8800.00"),
        Decimal("-3200.00"),
        Decimal("-1800.00"),
        Decimal("2600.00"),
    ]

    # Ledger only: references 7850, 7952, 7986, 7987
    ledger_only_refs = sorted(tx_by_id[r.ledger_ids[0]].reference or "" for r in ledger_only)
    assert ledger_only_refs == ["7850", "7952", "7986", "7987"]

    # Closing balances & full reconciliation
    rec = build_reconciliation_summary(loaded.ledger_balance, loaded.bank_balance, results)
    assert rec.ledger_closing == Decimal("179300.00")
    assert rec.bank_closing == Decimal("155700.00")
    assert rec.raw_difference == Decimal("23600.00")
    assert rec.unexplained_difference == Decimal("0.00")
    assert rec.is_fully_explained is True
