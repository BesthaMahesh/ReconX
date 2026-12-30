"""Evaluation metrics comparing matcher output against an isolated answer key."""

from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal

from reconx.logging_config import log_event
from reconx.matching import match_transactions
from reconx.models import EvaluationMetrics, MatchingConfig, Transaction
from reconx.normalize import normalize_description
from reconx.synthetic.generator import AnswerKeyEntry


def _tx_sig(tx: Transaction) -> tuple[str, str, Decimal, str]:
    return (tx.currency, tx.date.isoformat(), tx.amount, normalize_description(tx.description))


def _group_sig(
    bank_ids: tuple[str, ...],
    ledger_ids: tuple[str, ...],
    bank_map: dict[str, Transaction],
    ledger_map: dict[str, Transaction],
) -> tuple[tuple[tuple[str, str, Decimal, str], ...], tuple[tuple[str, str, Decimal, str], ...]]:
    b_sig = tuple(sorted(_tx_sig(bank_map[i]) for i in bank_ids if i in bank_map))
    l_sig = tuple(sorted(_tx_sig(ledger_map[i]) for i in ledger_ids if i in ledger_map))
    return (b_sig, l_sig)


def evaluate_matching(
    bank_transactions: Sequence[Transaction],
    ledger_transactions: Sequence[Transaction],
    answer_key: Sequence[AnswerKeyEntry],
    config: MatchingConfig,
    *,
    seed: int,
    logger: logging.Logger | None = None,
) -> EvaluationMetrics:
    """Run the matcher (without answer key access) and score its predictions.

    Reports both:
    - **Strict** (primary): exact ``(bank_ids, ledger_ids)`` equality.
    - **Interchangeable** (secondary): treats transactions with identical
      ``(currency, date, amount, normalized_description)`` as interchangeable.
    """
    start = time.perf_counter()
    results = match_transactions(bank_transactions, ledger_transactions, config, logger=logger)
    runtime = time.perf_counter() - start

    expected = {(entry.bank_ids, entry.ledger_ids) for entry in answer_key}
    predicted = {(r.bank_ids, r.ledger_ids) for r in results if r.status == "matched"}
    review_items = [r for r in results if r.status == "review"]
    review_count = len(review_items)

    # Strict scores
    tp = len(expected & predicted)
    fp = len(predicted - expected)
    fn = len(expected - predicted)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    fmr = fp / (tp + fp) if (tp + fp) else 0.0

    # Interchangeable scores (multiset equality on transaction signatures)
    bank_map = {t.transaction_id: t for t in bank_transactions}
    ledger_map = {t.transaction_id: t for t in ledger_transactions}
    exp_counter = Counter(_group_sig(b, led, bank_map, ledger_map) for b, led in expected)
    pred_counter = Counter(_group_sig(b, led, bank_map, ledger_map) for b, led in predicted)
    inter_tp = sum((exp_counter & pred_counter).values())
    inter_fp = sum((pred_counter - exp_counter).values())
    inter_fn = sum((exp_counter - pred_counter).values())
    inter_prec = inter_tp / (inter_tp + inter_fp) if (inter_tp + inter_fp) else 0.0
    inter_rec = inter_tp / (inter_tp + inter_fn) if (inter_tp + inter_fn) else 0.0
    inter_fmr = inter_fp / (inter_tp + inter_fp) if (inter_tp + inter_fp) else 0.0

    # Review coverage: how often a missed expected match is inside a Review item
    missed = expected - predicted
    review_sets = [(set(r.bank_ids), set(r.ledger_ids)) for r in review_items]
    review_hits = sum(
        1
        for exp_b, exp_l in missed
        if any(set(exp_b).issubset(rb) and set(exp_l).issubset(rl) for rb, rl in review_sets)
    )
    total_bank_items = max(len(bank_transactions), 1)
    review_share = sum(len(r.bank_ids) for r in review_items) / total_bank_items
    review_hit_rate = review_hits / len(missed) if missed else 0.0

    metrics = EvaluationMetrics(
        seed=seed,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        precision=round(precision, 6),
        recall=round(recall, 6),
        f1_score=round(f1, 6),
        false_match_rate=round(fmr, 6),
        interchangeable_tp=inter_tp,
        interchangeable_fp=inter_fp,
        interchangeable_fn=inter_fn,
        interchangeable_precision=round(inter_prec, 6),
        interchangeable_recall=round(inter_rec, 6),
        interchangeable_fmr=round(inter_fmr, 6),
        review_count=review_count,
        review_share=round(review_share, 6),
        review_contains_correct=review_hits,
        review_hit_rate_on_fn=round(review_hit_rate, 6),
        runtime_seconds=round(runtime, 4),
        expected_match_count=len(expected),
        predicted_match_count=len(predicted),
    )

    if logger is not None:
        log_event(
            logger,
            "synthetic evaluation complete",
            seed=seed,
            precision=metrics.precision,
            recall=metrics.recall,
            false_match_rate=metrics.false_match_rate,
            review_count=metrics.review_count,
            review_share=metrics.review_share,
            runtime_seconds=metrics.runtime_seconds,
        )
    return metrics
