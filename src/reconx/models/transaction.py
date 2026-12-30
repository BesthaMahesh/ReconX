"""Common transaction model and deterministic ID helper."""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

TransactionSource = Literal["bank", "ledger"]


def make_transaction_id(
    *,
    source: TransactionSource,
    source_file: str,
    sheet: str,
    row_number: int,
    tx_date: date,
    amount: Decimal,
    reference: str | None = None,
    side: str = "",
) -> str:
    """Build a deterministic SHA-256 prefix ID for a transaction.

    Includes ``side`` so debit and credit entries sharing a spreadsheet row
    (e.g., Company Cashbook) never collide.
    """
    payload = "|".join(
        [
            source,
            source_file,
            sheet,
            str(row_number),
            side,
            tx_date.isoformat(),
            f"{amount:.2f}",
            reference or "",
        ]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"{source[0].upper()}-{digest}"


class Transaction(BaseModel):
    """Canonical representation of a single bank or ledger transaction."""

    model_config = ConfigDict(frozen=True)

    transaction_id: str
    source: TransactionSource
    date: date
    description: str
    reference: str | None = None
    amount: Decimal  # signed: money in positive, money out negative
    currency: str
    source_file: str
    sheet: str
    row_number: int

    @field_validator("amount", mode="before")
    @classmethod
    def _reject_float_amount(cls, value: object) -> Decimal:
        if isinstance(value, float):
            raise TypeError("Transaction.amount must be Decimal, int, or str; never float.")
        if isinstance(value, Decimal):
            return value
        if isinstance(value, (int, str)):
            return Decimal(str(value))
        raise TypeError(f"Unsupported amount type: {type(value).__name__}")

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("currency must be non-empty")
        return cleaned

    @field_validator("row_number")
    @classmethod
    def _positive_row_number(cls, value: int) -> int:
        if value < 1:
            raise ValueError("row_number must be >= 1")
        return value

    @property
    def sign(self) -> int:
        """Return +1 for inflow, -1 for outflow, or 0 for zero amount."""
        if self.amount > 0:
            return 1
        if self.amount < 0:
            return -1
        return 0


class BalanceSummary(BaseModel):
    """Opening and closing balances extracted from an account statement."""

    model_config = ConfigDict(frozen=True)

    source: TransactionSource
    currency: str
    opening_balance: Decimal
    closing_balance: Decimal
    source_file: str
    sheet: str
