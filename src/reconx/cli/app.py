"""Typer CLI for ReconX Phase 1."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from reconx.loaders import load_laramee_data, load_sample_data
from reconx.logging_config import configure_logging, generate_run_id, log_event
from reconx.matching import build_reconciliation_summary, match_transactions
from reconx.models import load_config
from reconx.report import build_report, write_excel_report, write_json_report
from reconx.synthetic import (
    evaluate_matching,
    generate_synthetic_ledger,
    load_answer_key,
    load_synthetic_ledger,
    save_synthetic_dataset,
)
from reconx.validate import validate_laramee_integrity

app = typer.Typer(
    name="reconx",
    help="Deterministic financial reconciliation engine (Phase 1).",
    no_args_is_help=True,
)


@app.command()
def run(
    config: Annotated[
        Path,
        typer.Option("--config", "-c", help="Path to YAML matching configuration."),
    ] = Path("config/matching.yaml"),
) -> None:
    """Reconcile Input 1 (Company Cashbook vs Bank Statement) and export reports."""
    run_id = generate_run_id()
    logger = configure_logging(run_id=run_id)
    cfg = load_config(config)

    loaded = load_sample_data(
        cfg.inputs.sample.path,
        currency=cfg.inputs.sample.currency,
        cashbook_sheet=cfg.inputs.sample.cashbook_sheet,
        bank_sheet=cfg.inputs.sample.bank_sheet,
        logger=logger,
    )
    results = match_transactions(
        loaded.bank_transactions,
        loaded.ledger_transactions,
        cfg.matching,
        logger=logger,
    )
    recon = build_reconciliation_summary(loaded.ledger_balance, loaded.bank_balance, results)
    report = build_report(
        run_id=run_id,
        dataset_name="sample_reconciliation",
        bank_count=len(loaded.bank_transactions),
        ledger_count=len(loaded.ledger_transactions),
        results=results,
        transactions=[*loaded.bank_transactions, *loaded.ledger_transactions],
        reconciliation=recon,
    )

    reports_dir = Path(cfg.output.reports_dir)
    xlsx_path = write_excel_report(report, reports_dir / "sample_reconciliation.xlsx")
    json_path = write_json_report(report, reports_dir / "sample_reconciliation.json")
    log_event(
        logger,
        "reports exported",
        matched_count=report.matched_count,
        bank_only_count=report.bank_only_count,
        ledger_only_count=report.ledger_only_count,
        review_count=report.review_count,
        is_fully_explained=recon.is_fully_explained,
    )
    typer.echo(f"Excel report: {xlsx_path}")
    typer.echo(f"JSON report:  {json_path}")


@app.command()
def generate(
    seed: Annotated[
        int,
        typer.Option("--seed", "-s", help="Random seed for synthetic ledger generation."),
    ] = 42,
    config: Annotated[
        Path,
        typer.Option("--config", "-c", help="Path to YAML matching configuration."),
    ] = Path("config/matching.yaml"),
) -> None:
    """Validate Input 2 and generate a synthetic ledger + isolated answer key."""
    run_id = generate_run_id()
    logger = configure_logging(run_id=run_id)
    cfg = load_config(config)

    loaded = load_laramee_data(
        cfg.inputs.laramee.path,
        currency=cfg.inputs.laramee.currency,
        sheet_index=cfg.inputs.laramee.sheet_index,
        logger=logger,
    )
    validate_laramee_integrity(
        loaded.transactions,
        loaded.running_balances,
        expected_rows=cfg.inputs.laramee.expected_rows,
        expected_min_date=date.fromisoformat(cfg.inputs.laramee.expected_min_date),
        expected_max_date=date.fromisoformat(cfg.inputs.laramee.expected_max_date),
    )

    dataset = generate_synthetic_ledger(loaded.transactions, cfg.synthetic, seed=seed)
    ledger_path, key_path = save_synthetic_dataset(dataset, cfg.output.synthetic_dir)
    log_event(
        logger,
        "synthetic dataset saved",
        seed=seed,
        ledger_count=len(dataset.ledger_transactions),
        expected_match_count=len(dataset.answer_key),
    )
    typer.echo(f"Ledger:     {ledger_path}")
    typer.echo(f"Answer key: {key_path}")


@app.command()
def evaluate(
    seed: Annotated[
        int,
        typer.Option("--seed", "-s", help="Seed of the synthetic dataset to evaluate."),
    ] = 123,
    config: Annotated[
        Path,
        typer.Option("--config", "-c", help="Path to YAML matching configuration."),
    ] = Path("config/matching.yaml"),
) -> None:
    """Evaluate matcher accuracy on a generated synthetic dataset."""
    run_id = generate_run_id()
    logger = configure_logging(run_id=run_id)
    cfg = load_config(config)

    syn_dir = Path(cfg.output.synthetic_dir)
    ledger_path = syn_dir / f"ledger_seed_{seed}.json"
    key_path = syn_dir / f"answer_key_seed_{seed}.json"

    loaded = load_laramee_data(
        cfg.inputs.laramee.path,
        currency=cfg.inputs.laramee.currency,
        sheet_index=cfg.inputs.laramee.sheet_index,
        logger=logger,
    )
    validate_laramee_integrity(
        loaded.transactions,
        loaded.running_balances,
        expected_rows=cfg.inputs.laramee.expected_rows,
        expected_min_date=date.fromisoformat(cfg.inputs.laramee.expected_min_date),
        expected_max_date=date.fromisoformat(cfg.inputs.laramee.expected_max_date),
    )

    if not ledger_path.is_file() or not key_path.is_file():
        dataset = generate_synthetic_ledger(loaded.transactions, cfg.synthetic, seed=seed)
        save_synthetic_dataset(dataset, syn_dir)

    ledger_txs = load_synthetic_ledger(ledger_path)
    answer_key = load_answer_key(key_path)
    metrics = evaluate_matching(
        loaded.transactions,
        ledger_txs,
        answer_key,
        cfg.matching,
        seed=seed,
        logger=logger,
    )

    reports_dir = Path(cfg.output.reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    out_path = reports_dir / f"evaluation_seed_{seed}.json"
    out_path.write_text(json.dumps(metrics.model_dump(mode="json"), indent=2), encoding="utf-8")
    typer.echo(json.dumps(metrics.model_dump(mode="json"), indent=2))
    typer.echo(f"Saved evaluation report: {out_path}")
