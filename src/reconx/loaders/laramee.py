"""Loader for Input 2 (Laramee open bank transaction dataset)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from reconx.errors import DataLoadError, DateFixError, ValidationError
from reconx.logging_config import log_event
from reconx.models import Transaction, make_transaction_id
from reconx.normalize import (
    extract_reference,
    is_blank,
    parse_decimal_amount,
    parse_laramee_date,
)
from reconx.validate import validate_required_columns

REQUIRED_LARAMEE_COLUMNS: tuple[str, ...] = (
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
)


@dataclass(frozen=True)
class LarameeLoadResult:
    """Structured result of loading Input 2."""

    transactions: tuple[Transaction, ...]
    running_balances: tuple[Decimal, ...]
    swapped_date_count: int
    text_date_count: int
    rejected_rows: tuple[str, ...]
    sheet_name: str


def _header_index(headers: list[str]) -> dict[str, int]:
    return {h.strip().lower(): idx for idx, h in enumerate(headers)}


def load_laramee_data(
    path: Path | str,
    *,
    currency: str = "GBP",
    sheet_index: int = 0,
    logger: logging.Logger | None = None,
) -> LarameeLoadResult:
    """Load the first sheet of the Laramee dataset and repair swapped dates.

    Only completely blank rows are skipped. Any partly filled or invalid row
    is recorded in ``rejected_rows`` with its Excel row number and reason.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise DataLoadError(f"Laramee file not found: {file_path}")

    wb = load_workbook(file_path, read_only=True, data_only=True)
    try:
        if sheet_index < 0 or sheet_index >= len(wb.sheetnames):
            raise DataLoadError(f"Sheet index {sheet_index} out of range for {file_path}")
        sheet_name = wb.sheetnames[sheet_index]
        ws = wb[sheet_name]

        row_iter = ws.iter_rows(values_only=True)
        try:
            header_tuple = next(row_iter)
        except StopIteration as exc:
            raise DataLoadError(f"Sheet '{sheet_name}' is empty") from exc

        headers = ["" if c is None else str(c).strip() for c in header_tuple]
        validate_required_columns(headers, REQUIRED_LARAMEE_COLUMNS, sheet=sheet_name)
        col = _header_index(headers)

        i_num = col["transaction number"]
        i_date = col["transaction date"]
        i_desc = col["transaction description"]
        i_dr = col["debit amount"]
        i_cr = col["credit amount"]
        i_bal = col["balance"]

        transactions: list[Transaction] = []
        balances: list[Decimal] = []
        rejected: list[str] = []
        swapped_count = 0
        text_count = 0

        for row_idx, row in enumerate(row_iter, start=2):
            if all(is_blank(v) for v in row):
                continue

            def _get(idx: int, _row: tuple[object, ...] = row) -> object:
                return _row[idx] if idx < len(_row) else None

            tx_num_val = _get(i_num)
            date_val = _get(i_date)
            desc_val = _get(i_desc)
            dr_val = _get(i_dr)
            cr_val = _get(i_cr)
            bal_val = _get(i_bal)

            has_dr = not is_blank(dr_val)
            has_cr = not is_blank(cr_val)

            if is_blank(tx_num_val):
                rejected.append(f"row {row_idx}: missing Transaction Number")
                continue
            if is_blank(date_val):
                rejected.append(f"row {row_idx}: missing Transaction Date")
                continue
            if is_blank(bal_val):
                rejected.append(f"row {row_idx}: missing Balance")
                continue
            if not has_dr and not has_cr:
                rejected.append(f"row {row_idx}: missing both Debit Amount and Credit Amount")
                continue
            if has_dr and has_cr:
                rejected.append(f"row {row_idx}: both Debit Amount and Credit Amount populated")
                continue

            try:
                tx_date, date_kind = parse_laramee_date(date_val, row_number=row_idx)
                if has_cr:
                    signed_amount = parse_decimal_amount(
                        cr_val, row_number=row_idx, field="Credit Amount"
                    )
                    side = "credit"
                else:
                    debit_amt = parse_decimal_amount(
                        dr_val, row_number=row_idx, field="Debit Amount"
                    )
                    signed_amount = -debit_amt
                    side = "debit"
                balance = parse_decimal_amount(bal_val, row_number=row_idx, field="Balance")
            except (ValidationError, DateFixError) as exc:
                rejected.append(str(exc))
                continue

            if date_kind == "swapped_excel":
                swapped_count += 1
            else:
                text_count += 1

            desc = "" if desc_val is None else str(desc_val).strip()
            ref = extract_reference(desc)
            tx_id = make_transaction_id(
                source="bank",
                source_file=file_path.name,
                sheet=sheet_name,
                row_number=row_idx,
                tx_date=tx_date,
                amount=signed_amount,
                reference=ref,
                side=side,
            )
            transactions.append(
                Transaction(
                    transaction_id=tx_id,
                    source="bank",
                    date=tx_date,
                    description=desc,
                    reference=ref,
                    amount=signed_amount,
                    currency=currency,
                    source_file=file_path.name,
                    sheet=sheet_name,
                    row_number=row_idx,
                )
            )
            balances.append(balance)
    finally:
        wb.close()

    if logger is not None:
        log_event(
            logger,
            "loaded laramee dataset",
            row_count=len(transactions),
            dates_swapped=swapped_count,
            text_dates_parsed=text_count,
            rejected_row_count=len(rejected),
        )

    return LarameeLoadResult(
        transactions=tuple(transactions),
        running_balances=tuple(balances),
        swapped_date_count=swapped_count,
        text_date_count=text_count,
        rejected_rows=tuple(rejected),
        sheet_name=sheet_name,
    )
