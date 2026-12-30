"""Unit tests for core Pydantic models and YAML config loading."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from reconx.errors import ConfigError, DataLoadError, DateFixError, ValidationError
from reconx.models import (
    BalanceSummary,
    MatchResult,
    Transaction,
    load_config,
    make_transaction_id,
)


def test_make_transaction_id_is_deterministic_and_side_sensitive() -> None:
    tx_id_1 = make_transaction_id(
        source="ledger",
        source_file="sample.xlsx",
        sheet="Company Cashbook",
        row_number=6,
        tx_date=date(2023, 6, 1),
        amount=Decimal("100.00"),
        reference="7864",
        side="debit",
    )
    tx_id_2 = make_transaction_id(
        source="ledger",
        source_file="sample.xlsx",
        sheet="Company Cashbook",
        row_number=6,
        tx_date=date(2023, 6, 1),
        amount=Decimal("100.00"),
        reference="7864",
        side="debit",
    )
    tx_id_credit = make_transaction_id(
        source="ledger",
        source_file="sample.xlsx",
        sheet="Company Cashbook",
        row_number=6,
        tx_date=date(2023, 6, 1),
        amount=Decimal("100.00"),
        reference="7864",
        side="credit",
    )
    assert tx_id_1 == tx_id_2
    assert tx_id_1.startswith("L-")
    assert tx_id_1 != tx_id_credit


def test_transaction_rejects_float_amount() -> None:
    with pytest.raises(Exception, match="never float"):
        Transaction(
            transaction_id="B-1234",
            source="bank",
            date=date(2023, 6, 1),
            description="Test",
            amount=10.50,  # type: ignore[arg-type]
            currency="gbp",
            source_file="a.xlsx",
            sheet="S1",
            row_number=2,
        )


def test_transaction_sign_and_currency_normalization() -> None:
    inflow = Transaction(
        transaction_id="B-1",
        source="bank",
        date=date(2023, 6, 1),
        description="In",
        amount=Decimal("25.00"),
        currency=" gbp ",
        source_file="a.xlsx",
        sheet="S1",
        row_number=2,
    )
    outflow = Transaction(
        transaction_id="B-2",
        source="bank",
        date=date(2023, 6, 1),
        description="Out",
        amount=Decimal("-25.00"),
        currency="usd",
        source_file="a.xlsx",
        sheet="S1",
        row_number=3,
    )
    zero = Transaction(
        transaction_id="B-3",
        source="bank",
        date=date(2023, 6, 1),
        description="Zero",
        amount="0.00",  # type: ignore[arg-type]
        currency="usd",
        source_file="a.xlsx",
        sheet="S1",
        row_number=4,
    )
    assert inflow.currency == "GBP"
    assert inflow.sign == 1
    assert outflow.sign == -1
    assert zero.sign == 0


def test_transaction_rejects_invalid_currency_row_and_type() -> None:
    with pytest.raises(Exception, match="currency"):
        Transaction(
            transaction_id="B-1",
            source="bank",
            date=date(2023, 6, 1),
            description="x",
            amount=Decimal("1"),
            currency="   ",
            source_file="a.xlsx",
            sheet="S1",
            row_number=1,
        )
    with pytest.raises(Exception, match="row_number"):
        Transaction(
            transaction_id="B-1",
            source="bank",
            date=date(2023, 6, 1),
            description="x",
            amount=Decimal("1"),
            currency="GBP",
            source_file="a.xlsx",
            sheet="S1",
            row_number=0,
        )
    with pytest.raises(Exception, match="Unsupported amount type"):
        Transaction(
            transaction_id="B-1",
            source="bank",
            date=date(2023, 6, 1),
            description="x",
            amount=[1],  # type: ignore[arg-type]
            currency="GBP",
            source_file="a.xlsx",
            sheet="S1",
            row_number=1,
        )


def test_balance_summary_and_match_result() -> None:
    bal = BalanceSummary(
        source="bank",
        currency="USD",
        opening_balance=Decimal("100.00"),
        closing_balance=Decimal("120.00"),
        source_file="s.xlsx",
        sheet="Bank Statement",
    )
    res = MatchResult(
        status="matched",
        rule_used="reference_exact",
        confidence=1.0,
        reason="exact ref",
        bank_ids=("B-1",),
        ledger_ids=("L-1",),
        bank_amount=Decimal("20.00"),
        ledger_amount=Decimal("20.00"),
        currency="USD",
    )
    assert bal.closing_balance - bal.opening_balance == Decimal("20.00")
    assert res.bank_ids == ("B-1",)


def test_load_default_config() -> None:
    cfg = load_config(Path("config/matching.yaml"))
    assert cfg.matching.date_window_days == 3
    assert cfg.matching.fuzzy_window_days == 10
    assert cfg.matching.fuzzy_threshold == 80
    assert cfg.matching.group_window_days == 7
    assert cfg.matching.max_group_size == 3
    assert cfg.synthetic.tuning_seed == 42
    assert cfg.synthetic.evaluation_seed == 123
    assert cfg.inputs.sample.path.endswith("1. Bank Reconciliation Sample.xlsx")


def test_load_config_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "missing.yaml")

    bad_root = tmp_path / "list.yaml"
    bad_root.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_config(bad_root)

    invalid_yaml = tmp_path / "bad.yaml"
    invalid_yaml.write_text("inputs: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="Failed to parse"):
        load_config(invalid_yaml)

    invalid_schema = tmp_path / "schema.yaml"
    invalid_schema.write_text("matching: {date_window_days: -1}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid configuration"):
        load_config(invalid_schema)


def test_validation_error_stores_row_errors() -> None:
    err = ValidationError("bad rows", row_errors=["row 5: bad amount"])
    assert err.row_errors == ["row 5: bad amount"]
    assert isinstance(DataLoadError("x"), Exception)
    assert isinstance(DateFixError("y"), Exception)
