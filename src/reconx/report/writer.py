"""Excel and JSON report writers with formula-injection protection."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet

from reconx.models import MatchResult, ReconciliationReport, Transaction

CellScalar = str | int | float | bool | None

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_excel_cell(value: CellScalar) -> CellScalar:
    """Guard against spreadsheet formula injection in text cells.

    Leaves numeric/bool/None types untouched; prefixes risky strings with ``'``.
    """
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def _write_row(
    ws: Worksheet,
    row_idx: int,
    values: Sequence[CellScalar],
    *,
    bold: bool = False,
) -> None:
    for col_idx, val in enumerate(values, start=1):
        cell = ws.cell(row=row_idx, column=col_idx, value=sanitize_excel_cell(val))
        if bold:
            cell.font = Font(bold=True)


def _format_tx_summary(ids: Sequence[str], tx_map: dict[str, Transaction]) -> tuple[str, str, str]:
    dates = "; ".join(tx_map[i].date.isoformat() for i in ids if i in tx_map)
    refs = "; ".join(tx_map[i].reference or "" for i in ids if i in tx_map)
    descs = "; ".join(tx_map[i].description for i in ids if i in tx_map)
    return dates, refs, descs


def _write_result_sheet(
    ws: Worksheet,
    results: Sequence[MatchResult],
    tx_map: dict[str, Transaction],
) -> None:
    headers = [
        "Status",
        "Rule Used",
        "Confidence",
        "Reason",
        "Currency",
        "Bank IDs",
        "Bank Dates",
        "Bank Refs",
        "Bank Description",
        "Bank Amount",
        "Ledger IDs",
        "Ledger Dates",
        "Ledger Refs",
        "Ledger Description",
        "Ledger Amount",
    ]
    _write_row(ws, 1, headers, bold=True)
    for idx, res in enumerate(results, start=2):
        b_dates, b_refs, b_descs = _format_tx_summary(res.bank_ids, tx_map)
        l_dates, l_refs, l_descs = _format_tx_summary(res.ledger_ids, tx_map)
        _write_row(
            ws,
            idx,
            [
                res.status,
                res.rule_used,
                res.confidence,
                res.reason,
                res.currency or "",
                "; ".join(res.bank_ids),
                b_dates,
                b_refs,
                b_descs,
                str(res.bank_amount) if res.bank_amount is not None else "",
                "; ".join(res.ledger_ids),
                l_dates,
                l_refs,
                l_descs,
                str(res.ledger_amount) if res.ledger_amount is not None else "",
            ],
        )


def _write_summary_sheet(ws: Worksheet, report: ReconciliationReport) -> None:
    _write_row(ws, 1, ["Metric", "Value"], bold=True)
    rows: list[tuple[str, CellScalar]] = [
        ("Run ID", report.run_id),
        ("Dataset", report.dataset_name),
        ("Bank Transactions", report.bank_count),
        ("Ledger Transactions", report.ledger_count),
        ("Matched Groups", report.matched_count),
        ("Bank Only", report.bank_only_count),
        ("Ledger Only", report.ledger_only_count),
        ("Review", report.review_count),
    ]
    for idx, (label, val) in enumerate(rows, start=2):
        _write_row(ws, idx, [label, val])


def _write_reconciliation_sheet(ws: Worksheet, report: ReconciliationReport) -> None:
    _write_row(ws, 1, ["Line Item", "Amount / Status"], bold=True)
    rec = report.reconciliation
    if rec is None:
        _write_row(ws, 2, ["Status", "No opening/closing balances supplied"])
        return
    rows: list[tuple[str, CellScalar]] = [
        ("Currency", rec.currency),
        ("Ledger Opening Balance", str(rec.ledger_opening)),
        ("Ledger Closing Balance", str(rec.ledger_closing)),
        ("Bank Opening Balance", str(rec.bank_opening)),
        ("Bank Closing Balance", str(rec.bank_closing)),
        ("Raw Difference (Ledger - Bank)", str(rec.raw_difference)),
        ("Bank Only Total (signed)", str(rec.bank_only_total)),
        ("Ledger Only Total (signed)", str(rec.ledger_only_total)),
        ("Review Difference (Bank - Ledger)", str(rec.review_difference)),
        ("Unexplained Difference", str(rec.unexplained_difference)),
        ("Fully Explained", "YES" if rec.is_fully_explained else "NO"),
    ]
    for idx, (label, val) in enumerate(rows, start=2):
        _write_row(ws, idx, [label, val])


def write_excel_report(report: ReconciliationReport, output_path: Path | str) -> Path:
    """Write a 6-sheet reconciliation workbook with formula-injection protection."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws_summary = wb.active
    assert ws_summary is not None
    ws_summary.title = "Summary"
    _write_summary_sheet(ws_summary, report)

    ws_matched = wb.create_sheet("Matched")
    ws_bank_only = wb.create_sheet("Bank Only")
    ws_ledger_only = wb.create_sheet("Ledger Only")
    ws_review = wb.create_sheet("Review")
    ws_recon = wb.create_sheet("Reconciliation")

    _write_result_sheet(
        ws_matched,
        [r for r in report.results if r.status == "matched"],
        report.transactions,
    )
    _write_result_sheet(
        ws_bank_only,
        [r for r in report.results if r.status == "bank_only"],
        report.transactions,
    )
    _write_result_sheet(
        ws_ledger_only,
        [r for r in report.results if r.status == "ledger_only"],
        report.transactions,
    )
    _write_result_sheet(
        ws_review,
        [r for r in report.results if r.status == "review"],
        report.transactions,
    )
    _write_reconciliation_sheet(ws_recon, report)

    wb.save(path)
    wb.close()
    return path


def write_json_report(report: ReconciliationReport, output_path: Path | str) -> Path:
    """Write a deterministic JSON reconciliation report."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = report.model_dump(mode="json")
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def build_report(
    *,
    run_id: str,
    dataset_name: str,
    bank_count: int,
    ledger_count: int,
    results: Sequence[MatchResult],
    transactions: Sequence[Transaction],
    reconciliation: Any | None = None,
) -> ReconciliationReport:
    """Assemble a canonical ``ReconciliationReport`` from matcher outputs."""
    tx_map = {t.transaction_id: t for t in sorted(transactions, key=lambda x: x.transaction_id)}
    return ReconciliationReport(
        run_id=run_id,
        dataset_name=dataset_name,
        bank_count=bank_count,
        ledger_count=ledger_count,
        matched_count=sum(1 for r in results if r.status == "matched"),
        bank_only_count=sum(1 for r in results if r.status == "bank_only"),
        ledger_only_count=sum(1 for r in results if r.status == "ledger_only"),
        review_count=sum(1 for r in results if r.status == "review"),
        results=tuple(results),
        transactions=tx_map,
        reconciliation=reconciliation,
    )
