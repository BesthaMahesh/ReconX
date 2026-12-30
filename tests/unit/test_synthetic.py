"""Unit tests for synthetic ledger generation, persistence, and evaluation."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from reconx.models import ErrorRatesConfig, MatchingConfig, SyntheticConfig, Transaction
from reconx.synthetic import (
    evaluate_matching,
    generate_synthetic_ledger,
    load_answer_key,
    load_synthetic_ledger,
    save_synthetic_dataset,
)


def _sample_bank(n: int = 120) -> list[Transaction]:
    txs: list[Transaction] = []
    start = date(2022, 1, 1)
    for i in range(n):
        amt = Decimal(f"-{(i + 1) * 1.37:.2f}")
        txs.append(
            Transaction(
                transaction_id=f"B-{i:04d}",
                source="bank",
                date=start + timedelta(days=i),
                description=f"MERCHANT STORE {i}",
                reference=None,
                amount=amt,
                currency="GBP",
                source_file="bank.xlsx",
                sheet="S1",
                row_number=i + 2,
            )
        )
    return txs


def test_synthetic_generator_is_deterministic_and_separates_answer_key(tmp_path: Path) -> None:
    bank = _sample_bank(100)
    cfg = SyntheticConfig(
        tuning_seed=42,
        evaluation_seed=123,
        error_rates=ErrorRatesConfig(
            date_shift=0.15,
            description_change=0.20,
            missing_entry=0.05,
            extra_entry=0.05,
            duplicate_entry=0.05,
            amount_difference=0.05,
            split_payment=0.05,
        ),
    )
    ds1 = generate_synthetic_ledger(bank, cfg, seed=42)
    ds2 = generate_synthetic_ledger(bank, cfg, seed=42)
    assert ds1.ledger_transactions == ds2.ledger_transactions
    assert ds1.answer_key == ds2.answer_key
    assert ds1.mutation_counts == ds2.mutation_counts
    assert all(v > 0 for v in ds1.mutation_counts.values())

    ledger_path, key_path = save_synthetic_dataset(ds1, tmp_path)
    assert ledger_path != key_path
    loaded_ledger = load_synthetic_ledger(ledger_path)
    loaded_key = load_answer_key(key_path)
    assert len(loaded_ledger) == len(ds1.ledger_transactions)
    assert len(loaded_key) == len(ds1.answer_key)

    metrics = evaluate_matching(
        bank,
        loaded_ledger,
        loaded_key,
        MatchingConfig(),
        seed=42,
    )
    assert metrics.expected_match_count == len(loaded_key)
    assert 0.0 <= metrics.precision <= 1.0
    assert 0.0 <= metrics.recall <= 1.0
    assert metrics.runtime_seconds >= 0.0
