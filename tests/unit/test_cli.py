"""Smoke tests for Typer CLI commands."""

from __future__ import annotations

from typer.testing import CliRunner

from reconx.cli import app

runner = CliRunner()


def test_cli_run_command() -> None:
    result = runner.invoke(app, ["run", "--config", "config/matching.yaml"])
    assert result.exit_code == 0, result.output
    assert "sample_reconciliation.xlsx" in result.output
    assert "sample_reconciliation.json" in result.output


def test_cli_generate_and_evaluate_commands() -> None:
    gen = runner.invoke(app, ["generate", "--seed", "42", "--config", "config/matching.yaml"])
    assert gen.exit_code == 0, gen.output
    assert "ledger_seed_42.json" in gen.output

    ev = runner.invoke(app, ["evaluate", "--seed", "123", "--config", "config/matching.yaml"])
    assert ev.exit_code == 0, ev.output
    assert '"precision"' in ev.output
    assert '"recall"' in ev.output
