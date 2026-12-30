"""Unit tests for structured JSON logging and PII redaction."""

from __future__ import annotations

import json
import logging

from reconx.logging_config import (
    StructuredJsonFormatter,
    configure_logging,
    generate_run_id,
    log_event,
)


def test_generate_run_id_is_unique_and_short() -> None:
    r1 = generate_run_id()
    r2 = generate_run_id()
    assert len(r1) == 12
    assert r1 != r2


def test_structured_formatter_includes_run_id_and_strips_pii() -> None:
    formatter = StructuredJsonFormatter(run_id="abc123def456")
    record = logging.LogRecord(
        name="reconx.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="loaded rows",
        args=(),
        exc_info=None,
    )
    record.structured_data = {
        "row_count": 10,
        "description": "SECRET PAYEE NAME",
        "name": "Alice",
        "details": "Cheque #123",
    }
    parsed = json.loads(formatter.format(record))
    assert parsed["run_id"] == "abc123def456"
    assert parsed["row_count"] == 10
    assert "description" not in parsed
    assert "name" not in parsed
    assert "details" not in parsed


def test_configure_logging_and_log_event(capsys: object) -> None:
    logger = configure_logging(run_id="run-001")
    log_event(logger, "date fix complete", fixed_count=12, description="MUST NOT APPEAR")
    # Also ensure handler was configured
    assert len(logger.handlers) == 1
    assert logger.propagate is False
