# ReconX — Phase 1 (Deterministic Core)

ReconX is a modular, deterministic financial reconciliation system built in Python.
Phase 1 covers loading, normalizing, validating, matching, synthetic evaluation, and reporting—without LLMs, APIs, databases, or Docker.

## Stack
- Python 3.12+ (`.venv` with pinned versions in `requirements.lock`)
- `pandas`, `openpyxl`, `pydantic` v2, `rapidfuzz`, `typer`, `PyYAML`
- Dev / QA: `pytest`, `pytest-cov`, `ruff`, `mypy`

## Setup (Windows PowerShell)
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[dev]"
```

## Project Layout
```text
config/matching.yaml
data/raw/         # read-only source workbooks (excluded by .gitignore)
data/processed/
data/synthetic/   # generated synthetic ledgers and separate answer keys
reports/          # exported Excel and JSON reports
src/reconx/
  models/         # Pydantic v2 models and YAML config loader
  loaders/        # Input 1 (cashbook + bank) and Input 2 (Laramee) loaders
  normalize/      # Decimal parsing, date-swap fix, reference extraction, text cleanup
  validate/       # schema, balance recalculation, and newest-first balance checks
  matching/       # deterministic multi-rule engine + reconciliation summary
  synthetic/      # seeded ledger generator + isolated answer key evaluator
  report/         # 6-sheet Excel (formula-injection safe) + JSON writers
  cli/            # Typer CLI: run, generate, evaluate
tests/{unit,integration}/
```

## Matching Rules (in order, single-use, same currency & sign)
1. **`reference_exact`** — same normalized reference and signed amount (no date-gap limit so late-clearing cheques match).
2. **`reference_group` / `exception_reference_amount_mismatch`** — unmatched items sharing a reference first try split-payment grouping; remaining mismatches go to `Review`.
3. **`amount_date_window`** — same signed amount within `date_window_days`.
4. **`amount_fuzzy_desc`** — same signed amount within `fuzzy_window_days` and `rapidfuzz` score ≥ `fuzzy_threshold`.
5. **`group_sum`** — 1:N and N:1 subset-sum within `group_window_days`, capped at `max_group_size`.

Conflicting non-null references and tied candidates are always routed to `Review` instead of guessing.

## CLI Commands
```powershell
# Reconcile Input 1 and write Excel + JSON reports to reports/
.\.venv\Scripts\reconx.exe run --config config/matching.yaml

# Validate Input 2 and generate a synthetic ledger + separate answer key
.\.venv\Scripts\reconx.exe generate --seed 42 --config config/matching.yaml

# Evaluate matcher against a synthetic dataset (answer key never passed to matcher)
.\.venv\Scripts\reconx.exe evaluate --seed 123 --config config/matching.yaml
```

## Synthetic-Data Evaluation Results

> **Important:** The metrics below are **synthetic-data results** generated with a seeded error injector. The matcher never reads the answer key. Real-world production accuracy will vary depending on ledger formatting, recurring identical-amount items, and reference coverage.

### 1. Real Input 2 Bank Data (6,567 rows) + Synthetic Ledger — Held-Out Seed `999`
- **Strict Precision:** `0.9983` (`5,871` TP / `5,881` predicted)
- **Strict Recall:** `0.9430` (`5,871` TP / `6,226` expected)
- **Strict False Match Rate:** `0.0017` (`0.17%`, `10` FP)
- **Interchangeable Precision / Recall / FMR:** `0.9983` / `0.9430` / `0.0017`
- **Review Share:** `4.90%` (`298` review items; `293 / 355` = `82.54%` of missed expected matches appear inside Review suggestions)
- **Matching Runtime:** `0.20s`

### 2. Large-Scale Synthetic Benchmark (500,000 bank rows × 522,043 ledger rows, Seed `2026`)
- **Strict Precision:** `0.9999` (`455,469` TP / `455,524` predicted)
- **Strict Recall:** `0.9587` (`455,469` TP / `475,094` expected)
- **Strict False Match Rate:** `0.0001` (`0.012%`, `55` FP)
- **Interchangeable Precision / Recall / FMR:** `0.9999` / `0.9587` / `0.0001`
- **Review Share:** `1.20%` (`5,786` review items; `5,353 / 19,625` = `27.28%` of missed expected matches appear inside Review suggestions)
- **Matching Runtime (no `tracemalloc`):** `68.48s` (`96.24s` including generating 500k bank + 522k ledger rows)
- **Peak Memory (measured with `tracemalloc` enabled):** `2,345.8 MB`
- **Candidate Pruning Proof:** `465,547` pairwise description comparisons vs. `261,021,500,000` naive all-pairs (ratio `1.78 × 10⁻⁶`).

## Known Limitations
- **Synthetic vs. real error distributions:** Synthetic ledgers use random mutations and (for the 500k benchmark) uniformly sampled amounts (`£0.50`–`£2,500.00`) and merchant IDs, which produces fewer recurring identical-amount collisions than real-world bank statements.
- **Unreferenced split payments:** Unreferenced 1:N / N:1 group matches are never auto-matched; they are surfaced in `Review` as `group_sum_suggested` to prevent false positives.
- **Reference coverage:** Rules 2–4 rely heavily on description similarity when dates differ (`date_gap > 0`). Heavily obfuscated or truncated descriptions with shifted dates may route to `Review` or remain unmatched.
- **Memory footprint at 500k+ rows:** Holding 1M+ Pydantic `Transaction` objects in memory uses ~2.3 GB peak under `tracemalloc`. Future phases can adopt streaming/columnar storage (e.g., DuckDB, Polars, or Arrow) for much lower RAM usage.
- **No LLM / human-in-the-loop UI yet:** Phase 1 is strictly the deterministic core (`load`, `clean`, `validate`, `match`, `report`).

## Quality Checks
```powershell
.\.venv\Scripts\pytest.exe --cov=src/reconx --cov-report=term-missing
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\mypy.exe src/reconx
```

## Notes
- Input 1 file in `data/raw/` is named `1. Bank Reconciliation Sample.xlsx`; only sheets `Company Cashbook` and `Bank Statement` are loaded.
- Monetary values use `Decimal` exclusively for comparisons and totals (never `float`).
- Excel exports guard against formula injection by prefixing risky text cells (`=`, `+`, `-`, `@`, `\t`, `\r`) with `'`.
- Structured JSON logs include a `run_id` and strip description/name fields.
