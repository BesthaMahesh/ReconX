"""Custom exception hierarchy for ReconX."""

from __future__ import annotations


class ReconXError(Exception):
    """Base exception for all ReconX errors."""


class ConfigError(ReconXError):
    """Raised when configuration loading or validation fails."""


class DataLoadError(ReconXError):
    """Raised when an input file or required sheet/column cannot be loaded."""


class ValidationError(ReconXError):
    """Raised when data fails schema, row-level, or integrity validation."""

    def __init__(self, message: str, *, row_errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.row_errors: list[str] = row_errors or []


class DateFixError(ReconXError):
    """Raised when swapping day/month in an Excel date yields an invalid date."""


class MatchingError(ReconXError):
    """Raised when the matching engine encounters an invalid state."""


class ReportError(ReconXError):
    """Raised when report generation fails."""
