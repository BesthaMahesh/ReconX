"""Unit tests for every matching rule, exception guard, and tie-to-review."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from reconx.matching import build_reconciliation_summary, match_transactions
from reconx.models import BalanceSummary, MatchingConfig, Transaction


def _tx(
    tx_id: str,
    source: str,
    d: date,
    amount: str,
    desc: str = "payment",
    ref: str | None = None,
    currency: str = "GBP",
    row: int = 1,
) -> Transaction:
    return Transaction(
        transaction_id=tx_id,
        source=source,  # type: ignore[arg-type]
        date=d,
        description=desc,
        reference=ref,
        amount=Decimal(amount),
        currency=currency,
        source_file="test.xlsx",
        sheet="S1",
        row_number=row,
    )


def _cfg() -> MatchingConfig:
    return MatchingConfig(
        date_window_days=3,
        fuzzy_window_days=10,
        fuzzy_threshold=80.0,
        group_window_days=7,
        max_group_size=3,
    )


def test_rule1_reference_exact_ignores_large_date_gap() -> None:
    bank = [_tx("B-1", "bank", date(2023, 6, 20), "-500.00", ref="7864")]
    ledger = [_tx("L-1", "ledger", date(2023, 6, 2), "-500.00", ref="7864")]
    results = match_transactions(bank, ledger, _cfg())
    assert len(results) == 1
    assert results[0].status == "matched"
    assert results[0].rule_used == "reference_exact"
    assert results[0].bank_ids == ("B-1",)
    assert results[0].ledger_ids == ("L-1",)


def test_same_reference_split_payment_matches_before_review() -> None:
    bank = [_tx("B-1", "bank", date(2023, 6, 20), "-100.00", ref="9001")]
    ledger = [
        _tx("L-1", "ledger", date(2023, 6, 1), "-40.00", ref="9001", row=1),
        _tx("L-2", "ledger", date(2023, 6, 2), "-60.00", ref="9001", row=2),
    ]
    results = match_transactions(bank, ledger, _cfg())
    assert len(results) == 1
    assert results[0].status == "matched"
    assert results[0].rule_used == "reference_group"
    assert results[0].bank_ids == ("B-1",)
    assert results[0].ledger_ids == ("L-1", "L-2")


def test_same_reference_different_amount_goes_to_review() -> None:
    bank = [_tx("B-1", "bank", date(2023, 6, 5), "-100.00", ref="9002")]
    ledger = [_tx("L-1", "ledger", date(2023, 6, 5), "-120.00", ref="9002")]
    results = match_transactions(bank, ledger, _cfg())
    assert len(results) == 1
    assert results[0].status == "review"
    assert results[0].rule_used == "exception_reference_amount_mismatch"


def test_rule2_amount_date_window_and_ref_conflict_guard() -> None:
    bank = [
        _tx("B-1", "bank", date(2023, 6, 5), "-75.00", ref=None, row=1),
        _tx("B-2", "bank", date(2023, 6, 5), "-99.00", ref="111", row=2),
    ]
    ledger = [
        _tx("L-1", "ledger", date(2023, 6, 7), "-75.00", ref=None, row=1),
        _tx("L-2", "ledger", date(2023, 6, 5), "-99.00", ref="222", row=2),
    ]
    results = match_transactions(bank, ledger, _cfg())
    by_bank = {r.bank_ids: r for r in results}
    assert by_bank[("B-1",)].status == "matched"
    assert by_bank[("B-1",)].rule_used == "amount_date_window"
    assert by_bank[("B-2",)].status == "review"
    assert by_bank[("B-2",)].rule_used == "exception_reference_conflict"


def test_rule2_tie_goes_to_review() -> None:
    bank = [_tx("B-1", "bank", date(2023, 6, 5), "-50.00")]
    ledger = [
        _tx("L-1", "ledger", date(2023, 6, 4), "-50.00", row=1),
        _tx("L-2", "ledger", date(2023, 6, 6), "-50.00", row=2),
    ]
    results = match_transactions(bank, ledger, _cfg())
    assert len(results) == 1
    assert results[0].status == "review"
    assert results[0].rule_used == "exception_ambiguous_tie"


def test_rule3_fuzzy_desc_wider_window() -> None:
    bank = [_tx("B-1", "bank", date(2023, 6, 15), "-42.50", desc="TESCO STORES LONDON")]
    ledger = [_tx("L-1", "ledger", date(2023, 6, 7), "-42.50", desc="Tesco Stores London UK")]
    results = match_transactions(bank, ledger, _cfg())
    assert len(results) == 1
    assert results[0].status == "matched"
    assert results[0].rule_used == "amount_fuzzy_desc"


def test_rule3_fuzzy_blocks_conflicting_references() -> None:
    bank = [_tx("B-1", "bank", date(2023, 6, 15), "-42.50", desc="ACME CORP", ref="10")]
    ledger = [_tx("L-1", "ledger", date(2023, 6, 7), "-42.50", desc="ACME CORP", ref="20")]
    results = match_transactions(bank, ledger, _cfg())
    assert len(results) == 1
    assert results[0].status == "review"
    assert results[0].rule_used == "exception_reference_conflict"


def test_rule4_unreferenced_groups_go_to_review_as_suggestions() -> None:
    bank = [
        _tx("B-1", "bank", date(2023, 6, 10), "-150.00", row=1),
        _tx("B-2", "bank", date(2023, 6, 20), "30.00", row=2),
        _tx("B-3", "bank", date(2023, 6, 21), "70.00", row=3),
    ]
    ledger = [
        _tx("L-1", "ledger", date(2023, 6, 10), "-60.00", row=1),
        _tx("L-2", "ledger", date(2023, 6, 11), "-90.00", row=2),
        _tx("L-3", "ledger", date(2023, 6, 22), "100.00", row=3),
    ]
    results = match_transactions(bank, ledger, _cfg())
    assert len(results) == 2
    assert all(r.status == "review" and r.rule_used == "group_sum_suggested" for r in results)


def test_gap_above_zero_with_weak_description_goes_to_review() -> None:
    bank = [_tx("B-1", "bank", date(2023, 6, 5), "-80.00", desc="ALPHA SERVICES LTD")]
    ledger = [_tx("L-1", "ledger", date(2023, 6, 6), "-80.00", desc="ZEBRA HARDWARE INC")]
    results = match_transactions(bank, ledger, _cfg())
    assert len(results) == 1
    assert results[0].status == "review"
    assert results[0].rule_used == "exception_weak_evidence"


def test_global_pairing_prefers_zero_day_over_earlier_row_order() -> None:
    # B-1 is earlier in row order with a 2-day gap to L-1;
    # B-2 is later in row order with a 0-day exact match to L-1.
    bank = [
        _tx("B-1", "bank", date(2023, 6, 1), "-50.00", desc="SHOP A", row=1),
        _tx("B-2", "bank", date(2023, 6, 3), "-50.00", desc="SHOP A", row=2),
    ]
    ledger = [_tx("L-1", "ledger", date(2023, 6, 3), "-50.00", desc="SHOP A", row=1)]
    results = match_transactions(bank, ledger, _cfg())
    matched = [r for r in results if r.status == "matched"]
    bank_only = [r for r in results if r.status == "bank_only"]
    assert len(matched) == 1
    assert matched[0].bank_ids == ("B-2",)
    assert matched[0].ledger_ids == ("L-1",)
    assert len(bank_only) == 1
    assert bank_only[0].bank_ids == ("B-1",)


def test_matcher_cannot_access_answer_key() -> None:
    import ast
    import inspect
    from pathlib import Path

    from reconx.matching import engine

    sig = inspect.signature(engine.match_transactions)
    param_names = set(sig.parameters)
    assert "answer_key" not in param_names
    assert not any("key" in name.lower() for name in param_names)

    for py_file in Path("src/reconx/matching").glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert "synthetic" not in node.module
                assert "answer_key" not in node.module
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert "synthetic" not in alias.name
                    assert "answer_key" not in alias.name
        assert "answer_key" not in py_file.read_text(encoding="utf-8").lower()


def test_currency_and_sign_must_match() -> None:
    bank = [
        _tx("B-1", "bank", date(2023, 6, 5), "-100.00", ref="555", currency="GBP"),
        _tx("B-2", "bank", date(2023, 6, 5), "200.00", ref="666", currency="GBP"),
    ]
    ledger = [
        _tx("L-1", "ledger", date(2023, 6, 5), "-100.00", ref="555", currency="USD"),
        _tx("L-2", "ledger", date(2023, 6, 5), "-200.00", ref="666", currency="GBP"),
    ]
    results = match_transactions(bank, ledger, _cfg())
    statuses = [r.status for r in results]
    assert statuses.count("matched") == 0
    assert statuses.count("bank_only") == 2
    assert statuses.count("ledger_only") == 2


def test_build_reconciliation_summary() -> None:
    ledger_bal = BalanceSummary(
        source="ledger",
        currency="USD",
        opening_balance=Decimal("100.00"),
        closing_balance=Decimal("130.00"),
        source_file="a.xlsx",
        sheet="CB",
    )
    bank_bal = BalanceSummary(
        source="bank",
        currency="USD",
        opening_balance=Decimal("100.00"),
        closing_balance=Decimal("90.00"),
        source_file="a.xlsx",
        sheet="BS",
    )
    bank = [_tx("B-1", "bank", date(2023, 6, 1), "-10.00", currency="USD")]
    ledger = [_tx("L-1", "ledger", date(2023, 6, 1), "30.00", currency="USD")]
    results = match_transactions(bank, ledger, _cfg())
    rec = build_reconciliation_summary(ledger_bal, bank_bal, results)
    assert rec.raw_difference == Decimal("40.00")
    assert rec.is_fully_explained is True
    assert rec.unexplained_difference == Decimal("0.00")
