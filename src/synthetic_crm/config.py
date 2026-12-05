"""Configuration models and YAML loader."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class DateConfig:
    legacy_earliest_date: date
    start_date: date
    snapshot_date: date
    pipeline_horizon_date: date


@dataclass(frozen=True)
class ScaleConfig:
    total_accounts: int
    legacy_active_customers: int
    target_leads: int
    target_users: int


@dataclass(frozen=True)
class SegmentConfig:
    name: str
    account_share: float
    locations_min: int
    locations_max: int
    avg_term_months: int
    term_choices: list[int]
    term_weights: list[float]
    new_biz_win_rate: float
    expansion_win_rate: float
    renewal_win_rate: float
    sales_cycle_mean_days: int
    sales_cycle_std_days: int
    expansion_annual_rate: float
    contraction_on_renewal_rate: float
    avg_discount: float
    max_discount: float


@dataclass(frozen=True)
class HygieneConfig:
    past_due_close_date_rate: float
    missing_next_step_rate: float
    stale_next_step_rate: float
    excessive_push_rate: float
    stage2_no_quote_rate: float
    stage3_no_quote_rate: float
    no_primary_quote_stage3plus_rate: float
    closed_won_no_primary_quote_rate: float
    quote_oli_sync_drift_rate: float
    stage_skip_rate: float
    early_stage_zero_oli_rate: float
    inactive_owner_rate: float
    missing_closed_lost_reason_rate: float
    missing_lead_source_rate: float


@dataclass(frozen=True)
class OutputConfig:
    parquet_dir: Path
    duckdb_path: Path
    export_csv: bool


@dataclass(frozen=True)
class SimulationConfig:
    seed: int
    company_name: str
    dates: DateConfig
    scale: ScaleConfig
    segments: dict[str, SegmentConfig]
    hygiene: HygieneConfig
    output: OutputConfig


def _parse_date(val: Any) -> date:
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val))


def load_config(path: str | Path | None = None) -> SimulationConfig:
    """Load simulation config from YAML file."""
    if path is None:
        cfg_path = Path(__file__).resolve().parents[2] / "config" / "default.yaml"
    else:
        cfg_path = Path(path)

    with cfg_path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    dates = DateConfig(
        legacy_earliest_date=_parse_date(raw["dates"]["legacy_earliest_date"]),
        start_date=_parse_date(raw["dates"]["start_date"]),
        snapshot_date=_parse_date(raw["dates"]["snapshot_date"]),
        pipeline_horizon_date=_parse_date(raw["dates"]["pipeline_horizon_date"]),
    )

    scale = ScaleConfig(
        total_accounts=int(raw["scale"]["total_accounts"]),
        legacy_active_customers=int(raw["scale"]["legacy_active_customers"]),
        target_leads=int(raw["scale"]["target_leads"]),
        target_users=int(raw["scale"]["target_users"]),
    )

    segments: dict[str, SegmentConfig] = {}
    for seg_name, s in raw["segments"].items():
        segments[seg_name] = SegmentConfig(
            name=seg_name,
            account_share=float(s["account_share"]),
            locations_min=int(s["locations_min"]),
            locations_max=int(s["locations_max"]),
            avg_term_months=int(s["avg_term_months"]),
            term_choices=[int(x) for x in s["term_choices"]],
            term_weights=[float(x) for x in s["term_weights"]],
            new_biz_win_rate=float(s["new_biz_win_rate"]),
            expansion_win_rate=float(s["expansion_win_rate"]),
            renewal_win_rate=float(s["renewal_win_rate"]),
            sales_cycle_mean_days=int(s["sales_cycle_mean_days"]),
            sales_cycle_std_days=int(s["sales_cycle_std_days"]),
            expansion_annual_rate=float(s["expansion_annual_rate"]),
            contraction_on_renewal_rate=float(s["contraction_on_renewal_rate"]),
            avg_discount=float(s["avg_discount"]),
            max_discount=float(s["max_discount"]),
        )

    h = raw["hygiene_defects"]
    hygiene = HygieneConfig(
        past_due_close_date_rate=float(h["past_due_close_date_rate"]),
        missing_next_step_rate=float(h["missing_next_step_rate"]),
        stale_next_step_rate=float(h["stale_next_step_rate"]),
        excessive_push_rate=float(h["excessive_push_rate"]),
        stage2_no_quote_rate=float(h["stage2_no_quote_rate"]),
        stage3_no_quote_rate=float(h["stage3_no_quote_rate"]),
        no_primary_quote_stage3plus_rate=float(h["no_primary_quote_stage3plus_rate"]),
        closed_won_no_primary_quote_rate=float(h["closed_won_no_primary_quote_rate"]),
        quote_oli_sync_drift_rate=float(h["quote_oli_sync_drift_rate"]),
        stage_skip_rate=float(h["stage_skip_rate"]),
        early_stage_zero_oli_rate=float(h["early_stage_zero_oli_rate"]),
        inactive_owner_rate=float(h["inactive_owner_rate"]),
        missing_closed_lost_reason_rate=float(h["missing_closed_lost_reason_rate"]),
        missing_lead_source_rate=float(h["missing_lead_source_rate"]),
    )

    out = raw["output"]
    base_dir = cfg_path.resolve().parents[1] if cfg_path.parent.name == "config" else Path.cwd()
    parquet_dir = Path(out["parquet_dir"])
    if not parquet_dir.is_absolute():
        parquet_dir = base_dir / parquet_dir
    duckdb_path = Path(out["duckdb_path"])
    if not duckdb_path.is_absolute():
        duckdb_path = base_dir / duckdb_path

    output = OutputConfig(
        parquet_dir=parquet_dir,
        duckdb_path=duckdb_path,
        export_csv=bool(out.get("export_csv", False)),
    )

    return SimulationConfig(
        seed=int(raw["seed"]),
        company_name=str(raw["company_name"]),
        dates=dates,
        scale=scale,
        segments=segments,
        hygiene=hygiene,
        output=output,
    )
