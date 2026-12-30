"""Models for matching results and reconciliation summaries."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MatchStatus = Literal["matched", "bank_only", "ledger_only", "review"]
MatchRule = Literal[
    "reference_exact",
    "reference_group",
    "amount_date_window",
    "amount_fuzzy_desc",
    "group_sum",
    "group_sum_suggested",
    "exception_reference_amount_mismatch",
    "exception_reference_conflict",
    "exception_ambiguous_tie",
    "exception_weak_evidence",
    "unmatched",
]


class MatchResult(BaseModel):
    """Single reconciliation outcome linking bank and/or ledger transactions."""

    model_config = ConfigDict(frozen=True)

    status: MatchStatus
    rule_used: MatchRule
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    bank_ids: tuple[str, ...] = ()
    ledger_ids: tuple[str, ...] = ()
    bank_amount: Decimal | None = None
    ledger_amount: Decimal | None = None
    currency: str | None = None


class ReconciliationSummary(BaseModel):
    """Balance reconciliation proving ledger vs. bank closing difference."""

    model_config = ConfigDict(frozen=True)

    currency: str
    ledger_opening: Decimal
    ledger_closing: Decimal
    bank_opening: Decimal
    bank_closing: Decimal
    raw_difference: Decimal  # ledger_closing - bank_closing
    bank_only_total: Decimal  # signed sum of bank-only transactions
    ledger_only_total: Decimal  # signed sum of ledger-only transactions
    review_difference: Decimal  # signed sum of (bank - ledger) in review items
    unexplained_difference: Decimal
    is_fully_explained: bool
