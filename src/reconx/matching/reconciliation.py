"""Reconciliation summary builder proving closing balance differences."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from reconx.models import BalanceSummary, MatchResult, ReconciliationSummary

ZERO = Decimal("0.00")


def build_reconciliation_summary(
    ledger_balance: BalanceSummary,
    bank_balance: BalanceSummary,
    results: Sequence[MatchResult],
) -> ReconciliationSummary:
    """Compute opening/closing reconciliation and verify zero unexplained variance."""
    currency = ledger_balance.currency
    raw_difference = ledger_balance.closing_balance - bank_balance.closing_balance
    opening_difference = ledger_balance.opening_balance - bank_balance.opening_balance

    bank_only_total = sum(
        (r.bank_amount for r in results if r.status == "bank_only" and r.bank_amount is not None),
        start=ZERO,
    )
    ledger_only_total = sum(
        (
            r.ledger_amount
            for r in results
            if r.status == "ledger_only" and r.ledger_amount is not None
        ),
        start=ZERO,
    )
    review_difference = sum(
        (
            (r.bank_amount or ZERO) - (r.ledger_amount or ZERO)
            for r in results
            if r.status == "review"
        ),
        start=ZERO,
    )

    explained = opening_difference + (ledger_only_total - bank_only_total) - review_difference
    unexplained = raw_difference - explained

    return ReconciliationSummary(
        currency=currency,
        ledger_opening=ledger_balance.opening_balance,
        ledger_closing=ledger_balance.closing_balance,
        bank_opening=bank_balance.opening_balance,
        bank_closing=bank_balance.closing_balance,
        raw_difference=raw_difference,
        bank_only_total=bank_only_total,
        ledger_only_total=ledger_only_total,
        review_difference=review_difference,
        unexplained_difference=unexplained,
        is_fully_explained=unexplained == ZERO,
    )
