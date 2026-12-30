"""Cheque and payment reference extraction and normalization."""

from __future__ import annotations

import re

# Ordered from most explicit to least explicit. No typo workarounds.
_REFERENCE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bCh\.?\s*No\.?\s*#?\s*0*(\d+)\b", re.IGNORECASE),
    re.compile(r"#\s*0*(\d+)\b"),
    re.compile(r"-\s*0*(\d+)\s*$"),
)


def normalize_reference(raw: str | None) -> str | None:
    """Normalize a reference string by stripping whitespace and leading zeros."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if cleaned.isdigit():
        return cleaned.lstrip("0") or "0"
    return cleaned.upper()


def extract_reference(description: str) -> str | None:
    """Extract and normalize a cheque/payment reference from a description.

    Handles formats such as ``# 0007864``, ``# 07982``, ``Ch. No. 0007984``,
    ``# 7870``, and ``- 7981``.
    """
    if not description:
        return None
    for pattern in _REFERENCE_PATTERNS:
        match = pattern.search(description)
        if match:
            return normalize_reference(match.group(1))
    return None
