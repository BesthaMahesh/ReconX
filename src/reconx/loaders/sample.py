"""Loader for Input 1 (Company Cashbook and Bank Statement sheets only)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from reconx.errors import DataLoadError, ValidationError
from reconx.logging_config import log_event
from reconx.models import BalanceSummary, Transaction, make_transaction_id
from reconx.normalize import extract_reference, is_blank, parse_decimal_amount, parse_standard_date
from reconx.validate import validate_required_columns, validate_required_sheets

_OPENING_MARKERS = ("balance b/d", "opening balance")
_CLOSING_MARKERS = ("balance c/d", "closing balance")


@dataclass(frozen=True)
class SampleLoadResult:
    """Structured result of loading Input 1."""

    ledger_transactions: tuple[Transaction, ...]
    bank_transactions: tuple[Transaction, ...]
    ledger_balance: BalanceSummary
    bank_balance: BalanceSummary
    bank_running_balances: tuple[Decimal, ...]
    row_errors: tuple[str, ...]


def _cell_str(value: object) -> str:
    return "" if value is None else str(value).strip()


def _is_total_label(text: str) -> bool:
    return text.lower() in {"total", "totals"}


def _load_cashbook_side(
    ws: Worksheet,
    *,
    side: str,
    date_col: int,
    desc_col: int,
    amt_col: int,
    currency: str,
    source_file: str,
    sheet_name: str,
    start_row: int,
) -> tuple[list[Transaction], Decimal | None, Decimal | None, list[str]]:
    """Parse one side (debit or credit) of the Company Cashbook sheet."""
    sign = Decimal("1") if side == "debit" else Decimal("-1")
    transactions: list[Transaction] = []
    opening: Decimal | None = None
    closing: Decimal | None = None
    errors: list[str] = []

    for row_idx in range(start_row, ws.max_row + 1):
        d_val = ws.cell(row=row_idx, column=date_col).value
        desc_val = ws.cell(row=row_idx, column=desc_col).value
        amt_val = ws.cell(row=row_idx, column=amt_col).value

        if is_blank(d_val) and is_blank(desc_val) and is_blank(amt_val):
            continue

        desc = _cell_str(desc_val)
        desc_lower = desc.lower()

        if desc_lower in _OPENING_MARKERS:
            if not is_blank(amt_val):
                opening = parse_decimal_amount(amt_val, row_number=row_idx, field=f"{side}.amount")
            continue

        if desc_lower in _CLOSING_MARKERS:
            if not is_blank(amt_val):
                closing = parse_decimal_amount(amt_val, row_number=row_idx, field=f"{side}.amount")
            continue

        if is_blank(d_val) and is_blank(desc_val) and not is_blank(amt_val):
            # Likely a cashbook total row sitting beneath Balance c/d.
            continue

        if _is_total_label(desc):
            continue

        if is_blank(d_val) or is_blank(desc_val) or is_blank(amt_val):
            errors.append(
                f"{sheet_name} row {row_idx} ({side}): partly filled row "
                f"(date={not is_blank(d_val)}, desc={not is_blank(desc_val)}, "
                f"amount={not is_blank(amt_val)})"
            )
            continue

        try:
            tx_date = parse_standard_date(d_val, row_number=row_idx)
            raw_amount = parse_decimal_amount(amt_val, row_number=row_idx, field=f"{side}.amount")
        except ValidationError as exc:
            errors.append(f"{sheet_name} ({side}): {exc}")
            continue

        signed_amount = sign * raw_amount
        ref = extract_reference(desc)
        tx_id = make_transaction_id(
            source="ledger",
            source_file=source_file,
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
                source="ledger",
                date=tx_date,
                description=desc,
                reference=ref,
                amount=signed_amount,
                currency=currency,
                source_file=source_file,
                sheet=sheet_name,
                row_number=row_idx,
            )
        )

    return transactions, opening, closing, errors


def _load_cashbook(
    ws: Worksheet,
    *,
    currency: str,
    source_file: str,
    sheet_name: str,
) -> tuple[list[Transaction], BalanceSummary, list[str]]:
    header_row = 5
    debit_headers = [_cell_str(ws.cell(row=header_row, column=c).value) for c in (2, 3, 4)]
    credit_headers = [_cell_str(ws.cell(row=header_row, column=c).value) for c in (6, 7, 8)]
    validate_required_columns(debit_headers, ["Date", "Details", "Amount ($)"], sheet=sheet_name)
    validate_required_columns(credit_headers, ["Date", "Details", "Amount ($)"], sheet=sheet_name)

    dr_txs, dr_open, dr_close, dr_errs = _load_cashbook_side(
        ws,
        side="debit",
        date_col=2,
        desc_col=3,
        amt_col=4,
        currency=currency,
        source_file=source_file,
        sheet_name=sheet_name,
        start_row=6,
    )
    cr_txs, cr_open, cr_close, cr_errs = _load_cashbook_side(
        ws,
        side="credit",
        date_col=6,
        desc_col=7,
        amt_col=8,
        currency=currency,
        source_file=source_file,
        sheet_name=sheet_name,
        start_row=6,
    )

    opening = dr_open if dr_open is not None else (Decimal("0.00") if cr_open is None else -cr_open)
    if cr_close is not None:
        closing = cr_close
    elif dr_close is not None:
        closing = dr_close
    else:
        closing = Decimal("0.00")
    if dr_open is None and cr_open is None:
        raise ValidationError(f"Sheet '{sheet_name}' missing opening Balance b/d")
    if dr_close is None and cr_close is None:
        raise ValidationError(f"Sheet '{sheet_name}' missing closing Balance c/d")

    summary = BalanceSummary(
        source="ledger",
        currency=currency,
        opening_balance=opening,
        closing_balance=closing,
        source_file=source_file,
        sheet=sheet_name,
    )
    all_txs = sorted(
        [*dr_txs, *cr_txs],
        key=lambda t: (t.date, t.row_number, t.transaction_id),
    )
    return all_txs, summary, [*dr_errs, *cr_errs]


def _load_bank_statement(
    ws: Worksheet,
    *,
    currency: str,
    source_file: str,
    sheet_name: str,
) -> tuple[list[Transaction], BalanceSummary, list[Decimal], list[str]]:
    header_row = 6
    headers = [_cell_str(ws.cell(row=header_row, column=c).value) for c in range(2, 7)]
    validate_required_columns(
        headers, ["Date", "Particulars", "Debit", "Credit", "Balance"], sheet=sheet_name
    )

    opening_label = _cell_str(ws.cell(row=7, column=3).value).lower()
    opening_val = ws.cell(row=7, column=6).value
    if opening_label not in _OPENING_MARKERS or is_blank(opening_val):
        raise ValidationError(f"Sheet '{sheet_name}' row 7 must contain the opening balance")
    opening = parse_decimal_amount(opening_val, row_number=7, field="balance")

    transactions: list[Transaction] = []
    running_balances: list[Decimal] = []
    errors: list[str] = []
    closing = opening

    for row_idx in range(8, ws.max_row + 1):
        d_val = ws.cell(row=row_idx, column=2).value
        desc_val = ws.cell(row=row_idx, column=3).value
        dr_val = ws.cell(row=row_idx, column=4).value
        cr_val = ws.cell(row=row_idx, column=5).value
        bal_val = ws.cell(row=row_idx, column=6).value

        if all(is_blank(v) for v in (d_val, desc_val, dr_val, cr_val, bal_val)):
            continue

        desc = _cell_str(desc_val)
        if _is_total_label(desc):
            continue

        has_dr = not is_blank(dr_val)
        has_cr = not is_blank(cr_val)
        if is_blank(d_val) or is_blank(desc_val) or (has_dr == has_cr):
            errors.append(
                f"{sheet_name} row {row_idx}: partly filled or invalid row "
                f"(date={not is_blank(d_val)}, desc={not is_blank(desc_val)}, "
                f"debit={has_dr}, credit={has_cr})"
            )
            continue

        try:
            tx_date = parse_standard_date(d_val, row_number=row_idx)
            if has_cr:
                signed_amount = parse_decimal_amount(cr_val, row_number=row_idx, field="credit")
                side = "credit"
            else:
                debit_amt = parse_decimal_amount(dr_val, row_number=row_idx, field="debit")
                signed_amount = -debit_amt
                side = "debit"
            bal = parse_decimal_amount(bal_val, row_number=row_idx, field="balance")
        except ValidationError as exc:
            errors.append(f"{sheet_name}: {exc}")
            continue

        ref = extract_reference(desc)
        tx_id = make_transaction_id(
            source="bank",
            source_file=source_file,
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
                source_file=source_file,
                sheet=sheet_name,
                row_number=row_idx,
            )
        )
        running_balances.append(bal)
        closing = bal

    summary = BalanceSummary(
        source="bank",
        currency=currency,
        opening_balance=opening,
        closing_balance=closing,
        source_file=source_file,
        sheet=sheet_name,
    )
    return transactions, summary, running_balances, errors


def load_sample_data(
    path: Path | str,
    *,
    currency: str = "USD",
    cashbook_sheet: str = "Company Cashbook",
    bank_sheet: str = "Bank Statement",
    logger: logging.Logger | None = None,
) -> SampleLoadResult:
    """Load Input 1 using only the cashbook and bank statement sheets."""
    file_path = Path(path)
    if not file_path.is_file():
        raise DataLoadError(f"Sample file not found: {file_path}")

    wb = load_workbook(file_path, read_only=False, data_only=True)
    try:
        validate_required_sheets(wb.sheetnames, [cashbook_sheet, bank_sheet], str(file_path))
        ledger_txs, ledger_bal, ledger_errs = _load_cashbook(
            wb[cashbook_sheet],
            currency=currency,
            source_file=file_path.name,
            sheet_name=cashbook_sheet,
        )
        bank_txs, bank_bal, bank_running, bank_errs = _load_bank_statement(
            wb[bank_sheet],
            currency=currency,
            source_file=file_path.name,
            sheet_name=bank_sheet,
        )
    finally:
        wb.close()

    all_errors = [*ledger_errs, *bank_errs]
    if logger is not None:
        log_event(
            logger,
            "loaded sample dataset",
            ledger_count=len(ledger_txs),
            bank_count=len(bank_txs),
            row_error_count=len(all_errors),
        )

    return SampleLoadResult(
        ledger_transactions=tuple(ledger_txs),
        bank_transactions=tuple(bank_txs),
        ledger_balance=ledger_bal,
        bank_balance=bank_bal,
        bank_running_balances=tuple(bank_running),
        row_errors=tuple(all_errors),
    )
