"""Automated KPI, Reconciliation, and CRM Hygiene Scorecard for synthetic-crm."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
from rich.console import Console
from rich.table import Table

from synthetic_crm.storage.export import TABLE_ORDER


def build_scorecard(duckdb_path: Path) -> dict[str, Any]:
    """Run reconciliation & benchmark queries against the DuckDB database."""
    con = duckdb.connect(str(duckdb_path), read_only=True)
    try:
        # 1. Row counts
        counts = {}
        for tbl in TABLE_ORDER:
            counts[tbl] = int(con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])

        # 2. ARR Snapshot & Trajectory
        arr_traj = con.execute(
            """
            SELECT
                month_start,
                active_customers,
                ending_arr,
                new_arr,
                expansion_arr,
                contraction_arr,
                churn_arr
            FROM vw_arr_monthly_waterfall
            WHERE month_start IN (
                DATE '2023-01-01', DATE '2023-12-01', DATE '2024-12-01', DATE '2025-12-01'
            )
            ORDER BY month_start
            """
        ).fetchdf()

        # 3. Ending ARR by segment
        arr_by_seg = con.execute(
            """
            SELECT
                segment,
                COUNT(DISTINCT CASE WHEN ending_arr > 0 THEN account_id END) AS active_accounts,
                ROUND(SUM(ending_arr), 2) AS ending_arr,
                ROUND(SUM(ending_arr) / NULLIF(COUNT(DISTINCT CASE WHEN ending_arr > 0 THEN account_id END), 0), 2) AS avg_arr
            FROM vw_subscription_ledger_monthly
            WHERE month_start = DATE '2025-12-01' AND ending_arr > 0
            GROUP BY 1
            ORDER BY ending_arr DESC
            """
        ).fetchdf()

        # 4. Trailing 12M & 24M GRR / NRR
        retention = con.execute(
            """
            SELECT * FROM vw_retention_trailing
            ORDER BY window_label, segment
            """
        ).fetchdf()

        # 5. Blended Win Rates & ASP by Opp Type
        win_rates = con.execute(
            """
            SELECT
                opportunity_type,
                COUNT(*) AS closed_opps,
                SUM(CASE WHEN is_won THEN 1 ELSE 0 END) AS won_opps,
                ROUND(100.0 * SUM(CASE WHEN is_won THEN 1 ELSE 0 END) / COUNT(*), 2) AS win_rate_pct,
                ROUND(AVG(CASE WHEN is_won THEN total_arr END), 2) AS avg_won_arr,
                ROUND(AVG(CASE WHEN is_won THEN sales_cycle_days END), 1) AS avg_cycle_days
            FROM opportunities
            WHERE is_closed = TRUE
            GROUP BY 1
            ORDER BY 1
            """
        ).fetchdf()

        # 6. Open Pipeline Horizon (Past-Due, Q4 2025, Q1 2026, Q2 2026)
        open_pipe = con.execute(
            """
            WITH snap AS (SELECT MAX(event_date) AS d FROM opportunity_line_item_history)
            SELECT
                CASE
                    WHEN close_date < (SELECT d FROM snap) THEN '0_Past Due'
                    WHEN close_date <= DATE '2025-12-31' THEN '1_Q4 2025 (In-Flight)'
                    WHEN close_date <= DATE '2026-03-31' THEN '2_Q1 2026'
                    ELSE '3_Q2 2026'
                END AS close_bucket,
                COUNT(*) AS open_opps,
                ROUND(SUM(total_arr), 2) AS open_arr,
                ROUND(SUM(new_arr + expansion_arr), 2) AS new_exp_arr,
                ROUND(SUM(renewal_arr), 2) AS renewal_arr
            FROM opportunities
            WHERE is_closed = FALSE
            GROUP BY 1
            ORDER BY 1
            """
        ).fetchdf()

        # 7. Pipeline Bridge Check (Q4 2025 open pipeline from 2025-10-01 -> 2025-12-05)
        bridge = con.execute(
            "SELECT * FROM pipeline_bridge(DATE '2025-10-01', DATE '2025-12-31', DATE '2025-10-01', DATE '2025-12-05')"
        ).fetchdf()
        b_map = dict(zip(bridge["bucket"], bridge["arr"]))
        bridge_calc = round(
            sum(v for k, v in b_map.items() if k != "11_ending_open_pipeline"),
            2,
        )
        bridge_end = round(float(b_map["11_ending_open_pipeline"]), 2)
        bridge_diff = round(bridge_calc - bridge_end, 2)

        # 8. Funnel Summary
        funnel = con.execute(
            """
            SELECT
                COUNT(*) AS total_leads,
                SUM(CASE WHEN is_mql THEN 1 ELSE 0 END) AS mqls,
                SUM(CASE WHEN is_converted THEN 1 ELSE 0 END) AS converted,
                SUM(CASE WHEN o.is_won THEN 1 ELSE 0 END) AS won,
                ROUND(100.0 * SUM(CASE WHEN is_mql THEN 1 ELSE 0 END) / COUNT(*), 2) AS lead_to_mql_pct,
                ROUND(100.0 * SUM(CASE WHEN is_converted THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN is_mql THEN 1 ELSE 0 END), 0), 2) AS mql_to_opp_pct,
                ROUND(100.0 * SUM(CASE WHEN o.is_won THEN 1 ELSE 0 END) / COUNT(*), 2) AS lead_to_won_pct
            FROM leads l
            LEFT JOIN opportunities o ON o.opportunity_id = l.converted_opportunity_id
            """
        ).fetchdf()

        # 9. CRM Hygiene Audit Rates (Open Opps)
        hygiene = con.execute(
            """
            SELECT
                COUNT(*) AS open_opps,
                ROUND(100.0 * AVG(CASE WHEN flag_past_due_close_date THEN 1.0 ELSE 0.0 END), 1) AS past_due_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_missing_or_stale_next_step THEN 1.0 ELSE 0.0 END), 1) AS bad_next_step_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_excessive_pushes THEN 1.0 ELSE 0.0 END), 1) AS excessive_push_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_no_primary_quote THEN 1.0 ELSE 0.0 END), 1) AS no_primary_quote_pct,
                ROUND(100.0 * SUM(CASE WHEN flag_stage2_no_quote THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN stage_name = '2-Discovery' THEN 1 ELSE 0 END), 0), 1) AS stage2_no_quote_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_quote_oli_sync_drift THEN 1.0 ELSE 0.0 END), 1) AS quote_sync_drift_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_inactive_owner THEN 1.0 ELSE 0.0 END), 1) AS inactive_owner_pct
            FROM vw_crm_hygiene_audit
            """
        ).fetchdf()

        return {
            "counts": counts,
            "arr_trajectory": arr_traj,
            "arr_by_segment": arr_by_seg,
            "retention": retention,
            "win_rates": win_rates,
            "open_pipeline": open_pipe,
            "bridge": bridge,
            "bridge_diff": bridge_diff,
            "funnel": funnel,
            "hygiene": hygiene,
        }
    finally:
        con.close()


def print_scorecard(scorecard: dict[str, Any], console: Console | None = None) -> None:
    """Pretty-print the KPI and reconciliation scorecard using Rich."""
    c = console or Console()

    # Table counts
    t_cnt = Table(title="1. Salesforce Object Row Counts")
    t_cnt.add_column("Object", style="cyan")
    t_cnt.add_column("Rows", justify="right", style="bold")
    for k, v in scorecard["counts"].items():
        t_cnt.add_row(k, f"{v:,}")
    c.print(t_cnt)

    # ARR Trajectory
    t_arr = Table(title="2. ARR Trajectory (Temporal Subscription Ledger)")
    t_arr.add_column("Month")
    t_arr.add_column("Active Logos", justify="right")
    t_arr.add_column("Ending ARR", justify="right", style="green")
    for _, r in scorecard["arr_trajectory"].iterrows():
        t_arr.add_row(str(r["month_start"])[:7], f"{int(r['active_customers']):,}", f"${r['ending_arr']:,.0f}")
    c.print(t_arr)

    # ARR by Segment
    t_seg = Table(title="3. Ending ARR by Segment (Dec 2025)")
    t_seg.add_column("Segment")
    t_seg.add_column("Active Logos", justify="right")
    t_seg.add_column("Ending ARR", justify="right", style="green")
    t_seg.add_column("Avg ARR / Account", justify="right")
    for _, r in scorecard["arr_by_segment"].iterrows():
        t_seg.add_row(str(r["segment"]), f"{int(r['active_accounts']):,}", f"${r['ending_arr']:,.0f}", f"${r['avg_arr']:,.0f}")
    c.print(t_seg)

    # Retention
    t_ret = Table(title="4. Trailing 12M & 24M Retention (GRR / NRR)")
    t_ret.add_column("Window")
    t_ret.add_column("Segment")
    t_ret.add_column("GRR %", justify="right")
    t_ret.add_column("NRR %", justify="right", style="green")
    for _, r in scorecard["retention"].iterrows():
        t_ret.add_row(str(r["window_label"]), str(r["segment"]), f"{r['grr_pct']:.1f}%", f"{r['nrr_pct']:.1f}%")
    c.print(t_ret)

    # Win Rates
    t_wr = Table(title="5. Closed Opportunity Performance")
    t_wr.add_column("Type")
    t_wr.add_column("Closed", justify="right")
    t_wr.add_column("Won", justify="right")
    t_wr.add_column("Win Rate", justify="right")
    t_wr.add_column("Avg Won ARR", justify="right")
    t_wr.add_column("Avg Cycle (d)", justify="right")
    for _, r in scorecard["win_rates"].iterrows():
        t_wr.add_row(
            str(r["opportunity_type"]),
            f"{int(r['closed_opps']):,}",
            f"{int(r['won_opps']):,}",
            f"{r['win_rate_pct']:.1f}%",
            f"${r['avg_won_arr']:,.0f}",
            f"{r['avg_cycle_days']:.1f}",
        )
    c.print(t_wr)

    # Open Pipeline Horizon
    t_op = Table(title="6. Open Pipeline Horizon (Through 1H 2026)")
    t_op.add_column("Close Bucket")
    t_op.add_column("Open Opps", justify="right")
    t_op.add_column("Total Open ARR", justify="right", style="cyan")
    t_op.add_column("New+Exp ARR", justify="right")
    t_op.add_column("Renewal ARR", justify="right")
    for _, r in scorecard["open_pipeline"].iterrows():
        t_op.add_row(
            str(r["close_bucket"]),
            f"{int(r['open_opps']):,}",
            f"${r['open_arr']:,.0f}",
            f"${r['new_exp_arr']:,.0f}",
            f"${r['renewal_arr']:,.0f}",
        )
    c.print(t_op)

    # Pipeline Bridge Reconciliation
    t_br = Table(title=f"7. Q4 2025 Pipeline Bridge (Oct 1 -> Dec 5) | Tie-Out Diff: ${scorecard['bridge_diff']:,.2f}")
    t_br.add_column("Bridge Bucket")
    t_br.add_column("ARR", justify="right")
    for _, r in scorecard["bridge"].iterrows():
        t_br.add_row(str(r["bucket"]), f"${r['arr']:,.2f}")
    c.print(t_br)

    # Funnel & Hygiene
    f_row = scorecard["funnel"].iloc[0]
    c.print(
        f"\n[bold]8. Funnel Conversion:[/bold] Leads={int(f_row['total_leads']):,} | "
        f"Lead->MQL={f_row['lead_to_mql_pct']:.1f}% | MQL->Opp={f_row['mql_to_opp_pct']:.1f}% | "
        f"Lead->Won={f_row['lead_to_won_pct']:.2f}%"
    )
    h_row = scorecard["hygiene"].iloc[0]
    c.print(
        f"[bold]9. CRM Hygiene Defects (Open Opps={int(h_row['open_opps']):,}):[/bold] "
        f"Past-Due={h_row['past_due_pct']}% | Bad/Missing NextStep={h_row['bad_next_step_pct']}% | "
        f"Push>=3={h_row['excessive_push_pct']}% | Stage2 No Quote={h_row['stage2_no_quote_pct']}% | "
        f"No Primary Quote={h_row['no_primary_quote_pct']}% | Quote Sync Drift={h_row['quote_sync_drift_pct']}% | "
        f"Inactive Owner={h_row['inactive_owner_pct']}%"
    )
