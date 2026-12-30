"""Unit tests for Excel/JSON reporting and formula-injection protection."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from reconx.matching import build_reconciliation_summary
from reconx.models import BalanceSummary, MatchResult, Transaction
from reconx.report import (
    build_report,
    sanitize_excel_cell,
    write_excel_report,
    write_json_report,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("=SUM(A1:A2)", "'=SUM(A1:A2)"),
        ("+1+1", "'+1+1"),
        ("-cmd|' /C calc'!A0", "'-cmd|' /C calc'!A0"),
        ("@evil", "'@evil"),
        ("\tprefix", "'\tprefix"),
        ("\rprefix", "'\rprefix"),
        ("Normal description", "Normal description"),
        (123, 123),
        (None, None),
    ],
)
def test_sanitize_excel_cell(
    raw: str | int | float | bool | None,
    expected: str | int | float | bool | None,
) -> None:
    assert sanitize_excel_cell(raw) == expected


def test_write_excel_and_json_reports(tmp_path: Path) -> None:
    bt = Transaction(
        transaction_id="B-1",
        source="bank",
        date=date(2023, 6, 1),
        description="=CMD|' /C calc'!A0",
        reference="7864",
        amount=Decimal("-100.00"),
        currency="USD",
        source_file="s.xlsx",
        sheet="Bank Statement",
        row_number=8,
    )
    lt = Transaction(
        transaction_id="L-1",
        source="ledger",
        date=date(2023, 6, 1),
        description="Payment - 7864",
        reference="7864",
        amount=Decimal("-100.00"),
        currency="USD",
        source_file="s.xlsx",
        sheet="Company Cashbook",
        row_number=6,
    )
    results = [
        MatchResult(
            status="matched",
            rule_used="reference_exact",
            confidence=1.0,
            reason="exact ref",
            bank_ids=("B-1",),
            ledger_ids=("L-1",),
            bank_amount=Decimal("-100.00"),
            ledger_amount=Decimal("-100.00"),
            currency="USD",
        )
    ]
    rec = build_reconciliation_summary(
        BalanceSummary(
            source="ledger",
            currency="USD",
            opening_balance=Decimal("200.00"),
            closing_balance=Decimal("100.00"),
            source_file="s.xlsx",
            sheet="CB",
        ),
        BalanceSummary(
            source="bank",
            currency="USD",
            opening_balance=Decimal("200.00"),
            closing_balance=Decimal("100.00"),
            source_file="s.xlsx",
            sheet="BS",
        ),
        results,
    )
    report = build_report(
        run_id="run-test",
        dataset_name="unit_test",
        bank_count=1,
        ledger_count=1,
        results=results,
        transactions=[bt, lt],
        reconciliation=rec,
    )

    xlsx_path = write_excel_report(report, tmp_path / "out.xlsx")
    json_path = write_json_report(report, tmp_path / "out.json")

    wb = load_workbook(xlsx_path)
    try:
        assert wb.sheetnames == [
            "Summary",
            "Matched",
            "Bank Only",
            "Ledger Only",
            "Review",
            "Reconciliation",
        ]
        matched_ws = wb["Matched"]
        assert matched_ws.cell(row=2, column=9).value == "'=CMD|' /C calc'!A0"
    finally:
        wb.close()

    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed["run_id"] == "run-test"
    assert parsed["matched_count"] == 1
    assert parsed["reconciliation"]["is_fully_explained"] is True
