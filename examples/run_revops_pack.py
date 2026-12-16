#!/usr/bin/env python3
"""Productionizable SOQL + Python RevOps Executive Pack Generator.

Chains 4 live Salesforce SOQL queries via `simple-salesforce`, runs the full RevOps
analytical engine (Bookings/ARR Mix, Product Pillar Attach, Pipeline Velocity & What-If
Levers, Open Pipeline CRM Hygiene, Franchise Hierarchy Rollup, and Cross-Sell Whitespace),
and curates two executive deliverables:

  1. TableStack-branded 3-page landscape PDF Brief (+ HTML) via WeasyPrint
  2. TableStack-branded 7-tab Excel Workbook (.xlsx) with live formulas & native charts

Usage:
  uv run python examples/run_revops_pack.py --target-org my-dev
  uv run python examples/run_revops_pack.py --target-org my-dev --output-dir reports/salesforce
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console
from rich.table import Table

from synthetic_crm.salesforce.analytics import run_revops_analysis
from synthetic_crm.salesforce.auth import connect_salesforce
from synthetic_crm.salesforce.reporting import (
    export_revops_pdf,
    export_revops_xlsx,
    fmt_currency_short,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run chained Salesforce SOQL + Python RevOps analytics and curate PDF + XLSX outputs."
    )
    parser.add_argument(
        "--target-org",
        default=None,
        help="Salesforce CLI org alias (e.g. my-dev). Falls back to env vars if omitted.",
    )
    parser.add_argument(
        "--output-dir",
        default="reports/salesforce",
        help="Directory to write PDF, HTML, and XLSX outputs (default: reports/salesforce).",
    )
    parser.add_argument(
        "--prefix",
        default="tablestack_soql_revops",
        help="Filename prefix for generated deliverables.",
    )
    args = parser.parse_args()

    console = Console()
    sf = connect_salesforce(target_org=args.target_org)
    console.print(f"[bold green]Connected to Salesforce:[/bold green] https://{sf.sf_instance}")

    console.print("[cyan]Running chained SOQL queries & Python RevOps analytics...[/cyan]")
    bundle = run_revops_analysis(sf)

    out_dir = Path(args.output_dir)
    pdf_path, html_path = export_revops_pdf(
        bundle,
        pdf_path=out_dir / f"{args.prefix}_brief.pdf",
        html_path=out_dir / f"{args.prefix}_brief.html",
    )
    xlsx_path = export_revops_xlsx(
        bundle,
        xlsx_path=out_dir / f"{args.prefix}_workbook.xlsx",
    )

    k = bundle.kpis
    rec = bundle.reconciliation
    tbl = Table(title="TableStack Live Salesforce RevOps Pack — Headline KPIs")
    tbl.add_column("Metric", style="cyan")
    tbl.add_column("Value", justify="right", style="bold")
    tbl.add_row("Closed-Won ARR", f"{fmt_currency_short(k['total_won_arr'])} ({k['won_deals']} deals · {k['blended_win_rate_pct']:.1f}% win)")
    tbl.add_row("Open Pipeline ARR", f"{fmt_currency_short(k['open_pipeline_arr'])} ({fmt_currency_short(k['weighted_pipeline_arr'])} weighted)")
    tbl.add_row("Quarterly Pipeline Velocity", fmt_currency_short(k["quarterly_velocity_arr"]))
    tbl.add_row("At-Risk Open Pipeline", f"{fmt_currency_short(k['at_risk_pipeline_arr'])} ({k['at_risk_pipeline_pct']:.1f}%)")
    tbl.add_row("Cross-Sell Whitespace TAM", f"{fmt_currency_short(k['cross_sell_whitespace_tam'])} ({k['customer_accounts']} accounts)")
    tbl.add_row("Zero-Variance Tie-Out", "PASS ($0.00)" if rec["all_passed"] else f"CHECK (Δ ${rec['arr_component_variance']:.2f})")
    console.print(tbl)

    console.print(f"  PDF Brief:  [bold]{pdf_path}[/bold]")
    console.print(f"  HTML Brief: [bold]{html_path}[/bold]")
    console.print(f"  Excel Pack: [bold]{xlsx_path}[/bold]")


if __name__ == "__main__":
    main()
