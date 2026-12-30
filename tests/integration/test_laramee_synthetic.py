"""Integration test: synthetic ledger generation & evaluation on Input 2."""

from __future__ import annotations

from pathlib import Path

import pytest

from reconx.loaders import load_laramee_data
from reconx.models import load_config
from reconx.synthetic import evaluate_matching, generate_synthetic_ledger

CONFIG_PATH = Path("config/matching.yaml")


@pytest.mark.integration
def test_laramee_synthetic_evaluation_runs_cleanly() -> None:
    cfg = load_config(CONFIG_PATH)
    loaded = load_laramee_data(
        cfg.inputs.laramee.path,
        currency=cfg.inputs.laramee.currency,
        sheet_index=cfg.inputs.laramee.sheet_index,
    )
    dataset = generate_synthetic_ledger(
        loaded.transactions,
        cfg.synthetic,
        seed=cfg.synthetic.evaluation_seed,
    )
    metrics = evaluate_matching(
        loaded.transactions,
        dataset.ledger_transactions,
        dataset.answer_key,
        cfg.matching,
        seed=cfg.synthetic.evaluation_seed,
    )
    assert metrics.expected_match_count > 5000
    assert metrics.precision >= 0.90
    assert metrics.recall >= 0.80
