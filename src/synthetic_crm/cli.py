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

    # Salesforce Developer Edition integration commands
    p_sfe = sub.add_parser(
        "sf-export",
        help="Slice DuckDB to fit Salesforce Developer Edition limits (5 MB) and export CSVs",
    )
    p_sfe.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    p_sfe.add_argument(
        "--profile",
        default="dev-edition",
        choices=["dev-edition", "dev-edition-tight", "scratch-org"],
        help="Target Salesforce org storage/license profile (default: dev-edition = 2,000 rows / ~3.9 MB)",
    )
    p_sfe.add_argument("--max-records", type=int, default=None, help="Override total record cap")
    p_sfe.add_argument("--max-leads", type=int, default=None, help="Override Lead record cap")
    p_sfe.add_argument("--no-contracts", action="store_true", help="Exclude Contract records")
    p_sfe.add_argument(
        "--keep-raw-stages",
        action="store_true",
        help="Keep synthetic stage/status labels instead of mapping to built-in Dev Edition picklists",
    )
    p_sfe.add_argument("--seed", type=int, default=42, help="Sampling seed (default: 42)")
    p_sfe.add_argument(
        "--output-dir",
        type=str,
        default="data/salesforce_export",
        help="Output directory for CSVs and manifest.json",
    )

    p_sfl = sub.add_parser(
        "sf-load",
        help="Load a Developer-Edition-safe slice into Salesforce via simple-salesforce",
    )
    p_sfl.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    p_sfl.add_argument("--target-org", type=str, default=None, help="Salesforce CLI org alias (recommended)")
    p_sfl.add_argument(
        "--profile",
        default="dev-edition",
        choices=["dev-edition", "dev-edition-tight", "scratch-org"],
        help="Target Salesforce org storage/license profile",
    )
    p_sfl.add_argument("--max-records", type=int, default=None, help="Override total record cap")
    p_sfl.add_argument("--max-leads", type=int, default=None, help="Override Lead record cap")
    p_sfl.add_argument("--no-contracts", action="store_true", help="Exclude Contract records")
    p_sfl.add_argument("--no-activate-contracts", action="store_true", help="Keep Contracts in Draft status")
    p_sfl.add_argument("--keep-raw-stages", action="store_true", help="Keep raw synthetic StageName/Lead Status")
    p_sfl.add_argument("--seed", type=int, default=42, help="Sampling seed (default: 42)")
    p_sfl.add_argument("--dry-run", action="store_true", help="Run pre-flight checks without writing records")
    p_sfl.add_argument("--force", action="store_true", help="Skip live storage headroom guard")
    p_sfl.add_argument(
        "--receipt",
        type=str,
        default="data/salesforce_export/sf_load_receipt.json",
        help="Path to save created record IDs for rollback (`sf-clean`)",
    )

    p_sfd = sub.add_parser(
        "sf-demo",
        help="Run a curated simple-salesforce SOQL showcase against your loaded Salesforce org",
    )
    p_sfd.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    p_sfd.add_argument("--target-org", type=str, default=None, help="Salesforce CLI org alias")
    p_sfd.add_argument(
        "--only",
        nargs="+",
        default=None,
        help="Run specific demo query keys (e.g. top_open_opps pipeline_by_stage oli_traversal)",
    )

    p_sfc = sub.add_parser(
        "sf-clean",
        help="Delete records created by a previous `sf-load` receipt in reverse dependency order",
    )
    p_sfc.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    p_sfc.add_argument("--target-org", type=str, default=None, help="Salesforce CLI org alias")
    p_sfc.add_argument(
        "--receipt",
        type=str,
        default="data/salesforce_export/sf_load_receipt.json",
        help="Path to load receipt JSON",
    )

    p_sfr = sub.add_parser(
        "sf-report",
        help="Chain live SOQL + Python RevOps analytics and curate TableStack PDF + XLSX deliverables",
    )
    p_sfr.add_argument("--config", type=str, default=None, help="Path to YAML config file")
    p_sfr.add_argument("--target-org", type=str, default=None, help="Salesforce CLI org alias")
    p_sfr.add_argument(
        "--output-dir",
        type=str,
        default="reports/salesforce",
        help="Directory for PDF, HTML, and XLSX outputs",
    )
    p_sfr.add_argument(
        "--prefix",
        type=str,
        default="tablestack_soql_revops",
        help="Output filename prefix",
    )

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

    elif args.command == "sf-export":
        from synthetic_crm.salesforce.slicer import export_salesforce_csvs, slice_for_salesforce

        db_path = Path(cfg.output.duckdb_path)
        sf_slice = slice_for_salesforce(
            duckdb_path=db_path,
            profile_name=args.profile,
            max_records=args.max_records,
            max_leads=args.max_leads,
            include_contracts=not args.no_contracts,
            use_standard_picklists=not args.keep_raw_stages,
            seed=args.seed,
        )
        manifest_path = export_salesforce_csvs(sf_slice, args.output_dir)

        tbl = Table(
            title=f"Salesforce Export Slice ({sf_slice.profile.name} | limit {sf_slice.profile.storage_limit_mb:.0f} MB)"
        )
        tbl.add_column("Salesforce Object", style="cyan")
        tbl.add_column("Rows", justify="right", style="bold")
        tbl.add_column("Est. Storage", justify="right")
        for obj, cnt in sf_slice.summary["counts"].items():
            kb = (cnt * sf_slice.profile.bytes_per_record) / 1024.0
            tbl.add_row(obj, f"{cnt:,}", f"{kb:,.0f} KB")
        tbl.add_section()
        tbl.add_row(
            "TOTAL",
            f"{sf_slice.total_records:,}",
            f"{sf_slice.estimated_storage_mb:.2f} MB ({sf_slice.storage_utilization_pct:.1f}% of {sf_slice.profile.storage_limit_mb:.0f} MB)",
            style="bold green",
        )
        console.print(tbl)
        console.print(
            f"Segments: {sf_slice.summary['account_segments']} | "
            f"Franchise child accounts: {sf_slice.summary['child_franchise_accounts']} | "
            f"Open opps: {sf_slice.summary['open_opportunities']} | "
            f"Won opps: {sf_slice.summary['closed_won_opportunities']}"
        )
        console.print(f"CSVs & manifest written to: [bold]{manifest_path.parent}[/bold]")

    elif args.command == "sf-load":
        from synthetic_crm.salesforce.auth import connect_salesforce
        from synthetic_crm.salesforce.loader import SalesforceLoader, print_load_report
        from synthetic_crm.salesforce.slicer import slice_for_salesforce

        db_path = Path(cfg.output.duckdb_path)
        sf_slice = slice_for_salesforce(
            duckdb_path=db_path,
            profile_name=args.profile,
            max_records=args.max_records,
            max_leads=args.max_leads,
            include_contracts=not args.no_contracts,
            use_standard_picklists=not args.keep_raw_stages,
            seed=args.seed,
        )
        console.print(
            f"[cyan]Prepared {sf_slice.profile.name} slice:[/cyan] "
            f"{sf_slice.total_records:,} rows (~{sf_slice.estimated_storage_mb:.2f} MB / "
            f"{sf_slice.profile.storage_limit_mb:.0f} MB)"
        )
        sf = connect_salesforce(target_org=args.target_org)
        loader = SalesforceLoader(sf, console=console)
        report = loader.load(
            sf_slice=sf_slice,
            dry_run=args.dry_run,
            force=args.force,
            activate_contracts=not args.no_activate_contracts,
            receipt_path=None if args.dry_run else args.receipt,
        )
        print_load_report(report, console=console)

    elif args.command == "sf-demo":
        from synthetic_crm.salesforce.auth import connect_salesforce
        from synthetic_crm.salesforce.soql_demo import run_soql_demo

        sf = connect_salesforce(target_org=args.target_org)
        console.print(f"[bold green]Connected to Salesforce:[/bold green] https://{sf.sf_instance}")
        run_soql_demo(sf, query_keys=args.only, console=console)

    elif args.command == "sf-clean":
        from synthetic_crm.salesforce.auth import connect_salesforce
        from synthetic_crm.salesforce.loader import clean_salesforce_load

        sf = connect_salesforce(target_org=args.target_org)
        console.print(f"[yellow]Cleaning records from receipt:[/yellow] {args.receipt}")
        clean_salesforce_load(sf, receipt_path=args.receipt, console=console)

    elif args.command == "sf-report":
        from synthetic_crm.salesforce.analytics import run_revops_analysis
        from synthetic_crm.salesforce.auth import connect_salesforce
        from synthetic_crm.salesforce.reporting import (
            export_revops_pdf,
            export_revops_xlsx,
            fmt_currency_short,
        )

        sf = connect_salesforce(target_org=args.target_org)
        console.print(f"[bold green]Connected to Salesforce:[/bold green] https://{sf.sf_instance}")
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
        console.print(
            f"[bold green]Curated RevOps Pack[/bold green] — "
            f"Won ARR: {fmt_currency_short(k['total_won_arr'])} | "
            f"Open Pipe: {fmt_currency_short(k['open_pipeline_arr'])} | "
            f"Qtr Velocity: {fmt_currency_short(k['quarterly_velocity_arr'])} | "
            f"Whitespace TAM: {fmt_currency_short(k['cross_sell_whitespace_tam'])}"
        )
        console.print(f"  PDF:  [bold]{pdf_path}[/bold]")
        console.print(f"  HTML: [bold]{html_path}[/bold]")
        console.print(f"  XLSX: [bold]{xlsx_path}[/bold]")


if __name__ == "__main__":
    main()
