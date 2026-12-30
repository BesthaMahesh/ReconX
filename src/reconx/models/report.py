"""Report and evaluation metric models."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from reconx.models.matching import MatchResult, ReconciliationSummary
from reconx.models.transaction import Transaction


class ReconciliationReport(BaseModel):
    """Complete reconciliation output serialized to Excel and JSON."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    dataset_name: str
    bank_count: int
    ledger_count: int
    matched_count: int
    bank_only_count: int
    ledger_only_count: int
    review_count: int
    results: tuple[MatchResult, ...]
    transactions: dict[str, Transaction]
    reconciliation: ReconciliationSummary | None = None


class EvaluationMetrics(BaseModel):
    """Accuracy and performance metrics against a synthetic answer key."""

    model_config = ConfigDict(frozen=True)

    seed: int
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1_score: float
    false_match_rate: float
    interchangeable_tp: int = 0
    interchangeable_fp: int = 0
    interchangeable_fn: int = 0
    interchangeable_precision: float = 0.0
    interchangeable_recall: float = 0.0
    interchangeable_fmr: float = 0.0
    review_count: int
    review_share: float = 0.0
    review_contains_correct: int = 0
    review_hit_rate_on_fn: float = 0.0
    runtime_seconds: float
    expected_match_count: int
    predicted_match_count: int
