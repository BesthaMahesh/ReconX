"""Configuration models loaded from YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from reconx.errors import ConfigError


class SampleInputConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    currency: str = "USD"
    cashbook_sheet: str = "Company Cashbook"
    bank_sheet: str = "Bank Statement"


class LarameeInputConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    currency: str = "GBP"
    sheet_index: int = 0
    expected_rows: int = 6567
    expected_min_date: str = "2015-07-27"
    expected_max_date: str = "2022-07-25"


class InputsConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    sample: SampleInputConfig
    laramee: LarameeInputConfig


class MatchingConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    date_window_days: int = Field(default=3, ge=0)
    fuzzy_window_days: int = Field(default=10, ge=0)
    fuzzy_threshold: float = Field(default=80.0, ge=0.0, le=100.0)
    group_window_days: int = Field(default=7, ge=0)
    max_group_size: int = Field(default=3, ge=2, le=6)


class ErrorRatesConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    date_shift: float = Field(default=0.15, ge=0.0, le=1.0)
    description_change: float = Field(default=0.20, ge=0.0, le=1.0)
    missing_entry: float = Field(default=0.03, ge=0.0, le=1.0)
    extra_entry: float = Field(default=0.02, ge=0.0, le=1.0)
    duplicate_entry: float = Field(default=0.01, ge=0.0, le=1.0)
    amount_difference: float = Field(default=0.02, ge=0.0, le=1.0)
    split_payment: float = Field(default=0.03, ge=0.0, le=1.0)


class SyntheticConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    tuning_seed: int = 42
    evaluation_seed: int = 123
    error_rates: ErrorRatesConfig = ErrorRatesConfig()
    max_date_shift_days: int = Field(default=5, ge=1)
    max_split_parts: int = Field(default=3, ge=2, le=5)


class OutputConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    reports_dir: str = "reports"
    synthetic_dir: str = "data/synthetic"
    processed_dir: str = "data/processed"


class ReconXConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    inputs: InputsConfig
    matching: MatchingConfig = MatchingConfig()
    synthetic: SyntheticConfig = SyntheticConfig()
    output: OutputConfig = OutputConfig()


def load_config(path: Path | str) -> ReconXConfig:
    """Load and validate a ReconX YAML configuration file."""
    config_path = Path(path)
    if not config_path.is_file():
        raise ConfigError(f"Config file not found: {config_path}")
    try:
        raw: Any = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Failed to parse config file {config_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"Config root must be a mapping in {config_path}")
    try:
        return ReconXConfig.model_validate(raw)
    except Exception as exc:
        raise ConfigError(f"Invalid configuration in {config_path}: {exc}") from exc
