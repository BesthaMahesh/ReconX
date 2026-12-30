"""Structured JSON logging with run ID support.

Privacy invariant: never log transaction descriptions or personal names.
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from datetime import UTC, datetime
from typing import Any

# Fields that must never appear in structured logs.
FORBIDDEN_LOG_KEYS = frozenset({"description", "details", "particulars", "name", "payee"})


def generate_run_id() -> str:
    """Return a short, unique identifier for a pipeline run."""
    return uuid.uuid4().hex[:12]


class StructuredJsonFormatter(logging.Formatter):
    """Format log records as single-line JSON objects with a run_id field."""

    def __init__(self, run_id: str) -> None:
        super().__init__()
        self._run_id = run_id

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "run_id": getattr(record, "run_id", self._run_id),
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_data = getattr(record, "structured_data", None)
        if isinstance(extra_data, dict):
            for key, value in extra_data.items():
                if key.lower() in FORBIDDEN_LOG_KEYS:
                    continue
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, sort_keys=True)


def configure_logging(run_id: str, level: int = logging.INFO) -> logging.Logger:
    """Configure the root ``reconx`` logger for structured JSON output."""
    logger = logging.getLogger("reconx")
    logger.setLevel(level)
    logger.handlers.clear()
    logger.propagate = False

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(StructuredJsonFormatter(run_id=run_id))
    logger.addHandler(handler)
    return logger


def log_event(
    logger: logging.Logger,
    message: str,
    *,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Emit a structured log event, stripping any forbidden PII keys."""
    safe_fields = {k: v for k, v in fields.items() if k.lower() not in FORBIDDEN_LOG_KEYS}
    logger.log(level, message, extra={"structured_data": safe_fields})
