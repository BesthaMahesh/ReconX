"""Unit tests covering partly filled and malformed row handling in loaders."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook

from reconx.errors import DataLoadError
from reconx.loaders import load_laramee_data, load_sample_data


def test_laramee_reports_partly_filled_and_bad_rows(tmp_path: Path) -> None:
    path = tmp_path / "laramee_bad.xlsx"
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(
        [
            "Transaction Number",
            "Transaction Date",
            "Transaction Type",
            "Transaction Description",
            "Debit Amount",
            "Credit Amount",
            "Balance",
            "Category",
            "Location City",
            "Location Country",
        ]
    )
    # Row 2: completely blank (should be skipped silently)
    ws.append([None] * 10)
    # Row 3: missing Transaction Number
    ws.append([None, "25/07/2022", "DEB", "X", 10, None, 90, "C", "City", "UK"])
    # Row 4: missing Transaction Date
    ws.append([1, None, "DEB", "X", 10, None, 90, "C", "City", "UK"])
    # Row 5: missing Balance
    ws.append([2, "25/07/2022", "DEB", "X", 10, None, None, "C", "City", "UK"])
    # Row 6: both Debit and Credit missing
    ws.append([3, "25/07/2022", "DEB", "X", None, None, 90, "C", "City", "UK"])
    # Row 7: both Debit and Credit populated
    ws.append([4, "25/07/2022", "DEB", "X", 10, 5, 90, "C", "City", "UK"])
    # Row 8: invalid swapped date (day=25, month=1 -> swapping yields month=25)
    ws.append([5, datetime(2022, 1, 25), "DEB", "X", 10, None, 90, "C", "City", "UK"])
    # Row 9: valid row
    ws.append([6, "25/07/2022", "DEB", "OK", 10, None, 90, "C", "City", "UK"])
    wb.save(path)

    res = load_laramee_data(path, currency="GBP")
    assert len(res.transactions) == 1
    assert len(res.rejected_rows) == 6
    assert any("row 3:" in r for r in res.rejected_rows)
    assert any("row 4:" in r for r in res.rejected_rows)
    assert any("row 5:" in r for r in res.rejected_rows)
    assert any("row 6:" in r for r in res.rejected_rows)
    assert any("row 7:" in r for r in res.rejected_rows)
    assert any("Row 8:" in r for r in res.rejected_rows)


def test_sample_reports_partly_filled_rows(tmp_path: Path) -> None:
    path = tmp_path / "sample_bad.xlsx"
    wb = Workbook()
    cb = wb.active
    assert cb is not None
    cb.title = "Company Cashbook"
    cb.cell(5, 2, "Date")
    cb.cell(5, 3, "Details")
    cb.cell(5, 4, "Amount ($)")
    cb.cell(5, 6, "Date")
    cb.cell(5, 7, "Details")
    cb.cell(5, 8, "Amount ($)")
    cb.cell(6, 2, datetime(2023, 6, 1))
    cb.cell(6, 3, "Balance b/d")
    cb.cell(6, 4, 100)
    # Partly filled debit row 7 (missing amount)
    cb.cell(7, 2, datetime(2023, 6, 2))
    cb.cell(7, 3, "Partial item")
    cb.cell(8, 6, datetime(2023, 6, 30))
    cb.cell(8, 7, "Balance c/d")
    cb.cell(8, 8, 100)

    bs = wb.create_sheet("Bank Statement")
    for idx, name in enumerate(["Date", "Particulars", "Debit", "Credit", "Balance"], start=2):
        bs.cell(6, idx, name)
    bs.cell(7, 2, datetime(2023, 6, 1))
    bs.cell(7, 3, "Opening Balance")
    bs.cell(7, 6, 100)
    # Partly filled bank row 8 (both debit and credit blank)
    bs.cell(8, 2, datetime(2023, 6, 2))
    bs.cell(8, 3, "Partial bank row")
    bs.cell(8, 6, 100)
    wb.save(path)

    res = load_sample_data(path, currency="USD")
    assert len(res.row_errors) == 2
    assert any("row 7" in e for e in res.row_errors)
    assert any("row 8" in e for e in res.row_errors)


def test_loader_missing_file_errors(tmp_path: Path) -> None:
    with pytest.raises(DataLoadError, match="not found"):
        load_sample_data(tmp_path / "nope.xlsx")
    with pytest.raises(DataLoadError, match="not found"):
        load_laramee_data(tmp_path / "nope.xlsx")
