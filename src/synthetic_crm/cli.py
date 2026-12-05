"""Command-line interface for synthetic-crm."""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
from rich.console import Console
from rich.table import Table

from synthetic_crm.config import load_config
from synthetic_crm.pipeline import run_pipeline
from synthetic_crm.validation.scorecard import build_scorecard, print_scorecard


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="synthetic-crm",
        description="Generate and inspect a realistic ~$500M ARR Salesforce + CPQ synthetic dataset.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="Generate all 12 Salesforce objects to Parquet & DuckDB")
    p_gen.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    p_gen.add_argument("--no-scorecard", action="store_true", help="Skip printing validation scorecard")

    p_val = sub.add_parser("validate", help="Print KPI & reconciliation scorecard for existing DuckDB")
    p_val.add_argument("--config", type=str, default=None, help="Path to YAML config file")

    p_br = sub.add_parser("bridge", help="Run a Pipeline Inspection Bridge query for any period/dates")
    p_br.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    p_br.add_argument("--period-start", required=True, help="Target close period start (YYYY-MM-DD)")
    p_br.add_argument("--period-end", required=True, help="Target close period end (YYYY-MM-DD)")
    p_br.add_argument("--from-date", required=True, help="Start observation date (YYYY-MM-DD)")
    p_br.add_argument("--to-date", required=True, help="End observation date (YYYY-MM-DD)")

    p_ret = sub.add_parser("retention", help="Run an LTM ARR & Retention Bridge at Account x Pillar grain")
    p_ret.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    p_ret.add_argument("--start-date", required=True, help="Prior period snapshot date (YYYY-MM-DD)")
    p_ret.add_argument("--end-date", required=True, help="Ending snapshot date (YYYY-MM-DD)")

    args = parser.parse_args()
    console = Console()
    cfg = load_config(args.config)

    if args.command == "generate":
        console.print(f"[bold cyan]Generating synthetic CRM dataset (seed={cfg.seed})...[/bold cyan]")
        _, pq_dir, db_path, elapsed = run_pipeline(cfg)
        console.print(f"[bold green]Done in {elapsed:.2f}s[/bold green]")
        console.print(f"  Parquet: {pq_dir}")
        console.print(f"  DuckDB:  {db_path}\n")
        if not args.no_scorecard:
            sc = build_scorecard(db_path)
            print_scorecard(sc, console)

    elif args.command == "validate":
        db_path = Path(cfg.output.duckdb_path)
        sc = build_scorecard(db_path)
        print_scorecard(sc, console)

    elif args.command == "bridge":
        db_path = Path(cfg.output.duckdb_path)
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            df = con.execute(
                f"SELECT * FROM pipeline_bridge(DATE '{args.period_start}', DATE '{args.period_end}', "
                f"DATE '{args.from_date}', DATE '{args.to_date}')"
            ).fetchdf()
        finally:
            con.close()
        tbl = Table(
            title=f"Pipeline Bridge: Period [{args.period_start} .. {args.period_end}] | Dates {args.from_date} -> {args.to_date}"
        )
        tbl.add_column("Bucket", style="cyan")
        tbl.add_column("ARR", justify="right", style="bold")
        for _, r in df.iterrows():
            tbl.add_row(str(r["bucket"]), f"${r['arr']:,.2f}")
        console.print(tbl)

    elif args.command == "retention":
        db_path = Path(cfg.output.duckdb_path)
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            df = con.execute(
                f"SELECT * FROM ltm_arr_bridge_summary(DATE '{args.start_date}', DATE '{args.end_date}')"
            ).fetchdf()
        finally:
            con.close()
        tbl = Table(
            title=f"LTM ARR & Retention Bridge ({args.start_date} -> {args.end_date}) | Account x Product Pillar Grain"
        )
        for col in [
            "Pillar / Grain", "Prior ARR", "Logo Churn", "Product Churn", "Downsell",
            "GRR %", "Cross-sell", "Upsell", "NRR %", "New Logos", "Ending ARR",
        ]:
            tbl.add_column(col, justify="left" if col == "Pillar / Grain" else "right")
        for _, r in df.iterrows():
            tbl.add_row(
                str(r["grouping_label"]),
                f"${r['prior_arr']:,.0f}",
                f"${r['logo_churn']:,.0f}",
                f"${r['product_churn']:,.0f}",
                f"${r['downsell']:,.0f}",
                f"{r['grr_pct']:.1f}%",
                f"${r['cross_sell']:,.0f}",
                f"${r['upsell']:,.0f}",
                f"{r['nrr_pct']:.1f}%",
                f"${r['new_logos']:,.0f}",
                f"${r['ending_arr']:,.0f}",
            )
        console.print(tbl)


if __name__ == "__main__":
    main()
