#!/usr/bin/env python3
"""Standalone simple-salesforce SOQL demo script.

Usage (after loading data with `uv run synthetic-crm sf-load --target-org my-dev`):

  # Option 1: Using Salesforce CLI auth (recommended for MFA-enabled Dev orgs)
  uv run python examples/soql_demo.py --target-org my-dev

  # Option 2: Using environment variables (SF_USERNAME + SF_PASSWORD + SF_SECURITY_TOKEN
  #           or SF_INSTANCE_URL + SF_ACCESS_TOKEN)
  uv run python examples/soql_demo.py
"""

from __future__ import annotations

import argparse

from rich.console import Console

from synthetic_crm.salesforce.auth import connect_salesforce
from synthetic_crm.salesforce.soql_demo import run_soql_demo


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Demo running RevOps SOQL queries via simple-salesforce."
    )
    parser.add_argument(
        "--target-org",
        default=None,
        help="Salesforce CLI org alias (from `sf org login web --alias my-dev`)",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        default=None,
        help="Run only specific query keys (e.g. top_open_opps pipeline_by_stage oli_traversal)",
    )
    args = parser.parse_args()

    console = Console()
    sf = connect_salesforce(target_org=args.target_org)
    console.print(f"[bold green]Connected to Salesforce:[/bold green] https://{sf.sf_instance}")

    results = run_soql_demo(sf, query_keys=args.only, console=console)

    # Show quick pandas takeaway
    if "pipeline_by_stage" in results and not results["pipeline_by_stage"].empty:
        df = results["pipeline_by_stage"]
        console.print("\n[bold cyan]Pandas DataFrame preview (`pipeline_by_stage`):[/bold cyan]")
        console.print(df.to_string(index=False))


if __name__ == "__main__":
    main()
