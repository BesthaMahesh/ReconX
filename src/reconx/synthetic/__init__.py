"""Public synthetic generation and evaluation exports."""

from reconx.synthetic.evaluator import evaluate_matching
from reconx.synthetic.generator import (
    AnswerKeyEntry,
    SyntheticDataset,
    generate_synthetic_ledger,
    load_answer_key,
    load_synthetic_ledger,
    save_synthetic_dataset,
)

__all__ = [
    "AnswerKeyEntry",
    "SyntheticDataset",
    "evaluate_matching",
    "generate_synthetic_ledger",
    "load_answer_key",
    "load_synthetic_ledger",
    "save_synthetic_dataset",
]
