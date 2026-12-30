"""Seeded synthetic ledger generator with separate answer key storage."""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from reconx.models import SyntheticConfig, Transaction, make_transaction_id

TWO_PLACES = Decimal("0.01")


@dataclass(frozen=True)
class AnswerKeyEntry:
    """Ground-truth link between bank and ledger transaction IDs."""

    bank_ids: tuple[str, ...]
    ledger_ids: tuple[str, ...]
    mutation_kind: str


@dataclass(frozen=True)
class SyntheticDataset:
    """Generated ledger transactions paired with an isolated answer key."""

    seed: int
    ledger_transactions: tuple[Transaction, ...]
    answer_key: tuple[AnswerKeyEntry, ...]
    mutation_counts: dict[str, int]


def _mutate_description(desc: str, rng: random.Random) -> str:
    tokens = desc.split()
    if len(tokens) >= 2:
        mode = rng.choice(["prefix", "suffix", "swap", "case"])
        if mode == "prefix":
            return f"POS {desc}"
        if mode == "suffix":
            return f"{desc} UK"
        if mode == "swap":
            reordered = list(tokens)
            reordered[0], reordered[1] = reordered[1], reordered[0]
            return " ".join(reordered)
        return desc.title()
    return f"CARD {desc.upper()}"


def _split_amount(amount: Decimal, parts: int, rng: random.Random) -> list[Decimal]:
    """Split a non-zero Decimal amount into ``parts`` same-sign pieces summing exactly."""
    cents = int((abs(amount) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    if cents < parts:
        return [amount]
    cuts = sorted(rng.sample(range(1, cents), parts - 1))
    pieces_cents = [
        cuts[0],
        *(cuts[i] - cuts[i - 1] for i in range(1, len(cuts))),
        cents - cuts[-1],
    ]
    sign = Decimal("-1") if amount < 0 else Decimal("1")
    return [sign * (Decimal(c) / Decimal(100)).quantize(TWO_PLACES) for c in pieces_cents]


def _make_ledger_tx(
    *,
    row_number: int,
    tx_date: Any,
    description: str,
    reference: str | None,
    amount: Decimal,
    currency: str,
    seed: int,
    tag: str,
) -> Transaction:
    tx_id = make_transaction_id(
        source="ledger",
        source_file=f"synthetic_seed_{seed}.json",
        sheet="synthetic_ledger",
        row_number=row_number,
        tx_date=tx_date,
        amount=amount,
        reference=reference,
        side=tag,
    )
    return Transaction(
        transaction_id=tx_id,
        source="ledger",
        date=tx_date,
        description=description,
        reference=reference,
        amount=amount,
        currency=currency,
        source_file=f"synthetic_seed_{seed}.json",
        sheet="synthetic_ledger",
        row_number=row_number,
    )


def generate_synthetic_ledger(
    bank_transactions: Sequence[Transaction],
    config: SyntheticConfig,
    *,
    seed: int,
) -> SyntheticDataset:
    """Create a synthetic ledger and ground-truth answer key from bank transactions.

    Mutation order per bank transaction (mutually exclusive for clean ground truth):
    missing_entry, split_payment, amount_difference, date_shift, description_change,
    or exact copy. Optionally appends duplicate_entry and extra_entry rows.
    """
    rng = random.Random(seed)
    rates = config.error_rates

    ledger: list[Transaction] = []
    answer_key: list[AnswerKeyEntry] = []
    counts: dict[str, int] = {
        "exact": 0,
        "date_shift": 0,
        "description_change": 0,
        "missing_entry": 0,
        "extra_entry": 0,
        "duplicate_entry": 0,
        "amount_difference": 0,
        "split_payment": 0,
    }

    row_counter = 1
    p_missing = rates.missing_entry
    p_split = p_missing + rates.split_payment
    p_amount = p_split + rates.amount_difference
    p_date = p_amount + rates.date_shift
    p_desc = p_date + rates.description_change

    for bt in sorted(bank_transactions, key=lambda t: (t.date, t.row_number, t.transaction_id)):
        roll = rng.random()

        if roll < p_missing:
            counts["missing_entry"] += 1
            continue

        if roll < p_split and abs(bt.amount) >= Decimal("0.05"):
            parts = rng.randint(2, config.max_split_parts)
            pieces = _split_amount(bt.amount, parts, rng)
            if len(pieces) >= 2:
                part_ids: list[str] = []
                for idx, piece in enumerate(pieces):
                    shift = rng.randint(0, 2)
                    l_tx = _make_ledger_tx(
                        row_number=row_counter,
                        tx_date=bt.date + timedelta(days=shift),
                        description=f"{bt.description} PART {idx + 1}",
                        reference=bt.reference,
                        amount=piece,
                        currency=bt.currency,
                        seed=seed,
                        tag=f"split-{idx}",
                    )
                    row_counter += 1
                    ledger.append(l_tx)
                    part_ids.append(l_tx.transaction_id)
                answer_key.append(
                    AnswerKeyEntry(
                        bank_ids=(bt.transaction_id,),
                        ledger_ids=tuple(sorted(part_ids)),
                        mutation_kind="split_payment",
                    )
                )
                counts["split_payment"] += 1
                continue

        if roll < p_amount:
            delta_cents = rng.randint(1, 500)
            delta = (Decimal(delta_cents) / Decimal(100)).quantize(TWO_PLACES)
            new_amt = bt.amount + (delta if rng.random() < 0.5 else -delta)
            if new_amt == Decimal("0.00") or (new_amt > 0) != (bt.amount > 0):
                new_amt = bt.amount + (delta if bt.amount > 0 else -delta)
            l_tx = _make_ledger_tx(
                row_number=row_counter,
                tx_date=bt.date,
                description=bt.description,
                reference=bt.reference,
                amount=new_amt,
                currency=bt.currency,
                seed=seed,
                tag="amt-diff",
            )
            row_counter += 1
            ledger.append(l_tx)
            counts["amount_difference"] += 1
            continue

        if roll < p_date:
            shift = rng.choice([-1, 1]) * rng.randint(1, config.max_date_shift_days)
            l_tx = _make_ledger_tx(
                row_number=row_counter,
                tx_date=bt.date + timedelta(days=shift),
                description=bt.description,
                reference=bt.reference,
                amount=bt.amount,
                currency=bt.currency,
                seed=seed,
                tag="date-shift",
            )
            row_counter += 1
            ledger.append(l_tx)
            answer_key.append(
                AnswerKeyEntry(
                    bank_ids=(bt.transaction_id,),
                    ledger_ids=(l_tx.transaction_id,),
                    mutation_kind="date_shift",
                )
            )
            counts["date_shift"] += 1
        elif roll < p_desc:
            new_desc = _mutate_description(bt.description, rng)
            l_tx = _make_ledger_tx(
                row_number=row_counter,
                tx_date=bt.date,
                description=new_desc,
                reference=bt.reference,
                amount=bt.amount,
                currency=bt.currency,
                seed=seed,
                tag="desc-chg",
            )
            row_counter += 1
            ledger.append(l_tx)
            answer_key.append(
                AnswerKeyEntry(
                    bank_ids=(bt.transaction_id,),
                    ledger_ids=(l_tx.transaction_id,),
                    mutation_kind="description_change",
                )
            )
            counts["description_change"] += 1
        else:
            l_tx = _make_ledger_tx(
                row_number=row_counter,
                tx_date=bt.date,
                description=bt.description,
                reference=bt.reference,
                amount=bt.amount,
                currency=bt.currency,
                seed=seed,
                tag="exact",
            )
            row_counter += 1
            ledger.append(l_tx)
            answer_key.append(
                AnswerKeyEntry(
                    bank_ids=(bt.transaction_id,),
                    ledger_ids=(l_tx.transaction_id,),
                    mutation_kind="exact",
                )
            )
            counts["exact"] += 1

        # Independent chance to also append a duplicate ledger row.
        if rng.random() < rates.duplicate_entry:
            dup_tx = _make_ledger_tx(
                row_number=row_counter,
                tx_date=l_tx.date,
                description=l_tx.description,
                reference=l_tx.reference,
                amount=l_tx.amount,
                currency=l_tx.currency,
                seed=seed,
                tag=f"dup-{row_counter}",
            )
            row_counter += 1
            ledger.append(dup_tx)
            counts["duplicate_entry"] += 1

    # Add ledger-only extra entries.
    n_extra = round(len(bank_transactions) * rates.extra_entry)
    if bank_transactions and n_extra > 0:
        min_d = min(t.date for t in bank_transactions)
        max_d = max(t.date for t in bank_transactions)
        span = max((max_d - min_d).days, 1)
        currency = bank_transactions[0].currency
        for idx in range(n_extra):
            extra_date = min_d + timedelta(days=rng.randint(0, span))
            extra_amt = Decimal(rng.randint(100, 9999)) / Decimal(100)
            if rng.random() < 0.7:
                extra_amt = -extra_amt
            extra_tx = _make_ledger_tx(
                row_number=row_counter,
                tx_date=extra_date,
                description=f"SYNTHETIC EXTRA ENTRY {idx + 1}",
                reference=None,
                amount=extra_amt.quantize(TWO_PLACES),
                currency=currency,
                seed=seed,
                tag=f"extra-{idx}",
            )
            row_counter += 1
            ledger.append(extra_tx)
            counts["extra_entry"] += 1

    ledger.sort(key=lambda t: (t.date, t.row_number, t.transaction_id))
    answer_key.sort(key=lambda e: (e.bank_ids, e.ledger_ids))

    return SyntheticDataset(
        seed=seed,
        ledger_transactions=tuple(ledger),
        answer_key=tuple(answer_key),
        mutation_counts=counts,
    )


def save_synthetic_dataset(
    dataset: SyntheticDataset,
    output_dir: Path | str,
) -> tuple[Path, Path]:
    """Save ledger and answer key as two separate JSON files."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    ledger_path = out / f"ledger_seed_{dataset.seed}.json"
    key_path = out / f"answer_key_seed_{dataset.seed}.json"

    ledger_payload = {
        "seed": dataset.seed,
        "transactions": [tx.model_dump(mode="json") for tx in dataset.ledger_transactions],
    }
    key_payload = {
        "seed": dataset.seed,
        "mutation_counts": dataset.mutation_counts,
        "expected_matches": [
            {
                "bank_ids": list(entry.bank_ids),
                "ledger_ids": list(entry.ledger_ids),
                "mutation_kind": entry.mutation_kind,
            }
            for entry in dataset.answer_key
        ],
    }
    ledger_path.write_text(json.dumps(ledger_payload, indent=2, sort_keys=True), encoding="utf-8")
    key_path.write_text(json.dumps(key_payload, indent=2, sort_keys=True), encoding="utf-8")
    return ledger_path, key_path


def load_synthetic_ledger(path: Path | str) -> list[Transaction]:
    """Load synthetic ledger transactions (never reads any answer key)."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [Transaction.model_validate(item) for item in raw["transactions"]]


def load_answer_key(path: Path | str) -> list[AnswerKeyEntry]:
    """Load ground-truth answer key entries for evaluation only."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        AnswerKeyEntry(
            bank_ids=tuple(item["bank_ids"]),
            ledger_ids=tuple(item["ledger_ids"]),
            mutation_kind=item["mutation_kind"],
        )
        for item in raw["expected_matches"]
    ]
