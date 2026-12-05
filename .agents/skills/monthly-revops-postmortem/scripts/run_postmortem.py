#!/usr/bin/env python3
"""Deterministic DuckDB data extractor for the Monthly RevOps Postmortem skill."""

from __future__ import annotations

import argparse
import calendar
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd


def _month_bounds(ym: str) -> tuple[date, date]:
    year, month = map(int, ym.split("-"))
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _prev_month(d: date) -> tuple[date, date]:
    first_prev = (d.replace(day=1) - timedelta(days=1)).replace(day=1)
    last_prev = date(first_prev.year, first_prev.month, calendar.monthrange(first_prev.year, first_prev.month)[1])
    return first_prev, last_prev


def _shift_year(d: date, delta_years: int) -> date:
    y = d.year + delta_years
    last_day = calendar.monthrange(y, d.month)[1]
    return date(y, d.month, min(d.day, last_day))


def _quarter_bounds(d: date) -> tuple[date, date]:
    q = (d.month - 1) // 3 + 1
    q_start = date(d.year, (q - 1) * 3 + 1, 1)
    end_m = q * 3
    q_end = date(d.year, end_m, calendar.monthrange(d.year, end_m)[1])
    return q_start, q_end


def _resolve_default_month(con: duckdb.DuckDBPyConnection) -> str:
    snap = con.execute("SELECT MAX(event_date) FROM opportunity_line_item_history").fetchone()[0]
    # Latest complete calendar month prior to snapshot_date
    last_day_snap_month = calendar.monthrange(snap.year, snap.month)[1]
    if snap.day == last_day_snap_month:
        return f"{snap.year:04d}-{snap.month:02d}"
    prev_start, _ = _prev_month(snap)
    return f"{prev_start.year:04d}-{prev_start.month:02d}"


def run_postmortem(db_path: Path, month_str: str | None) -> dict[str, Any]:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        ym = month_str or _resolve_default_month(con)
        m_start, m_end = _month_bounds(ym)
        pm_start, pm_end = _prev_month(m_start)
        yoy_end = _shift_year(m_end, -1)
        q_start, q_end = _quarter_bounds(m_start)
        snap_date = con.execute("SELECT MAX(event_date) FROM opportunity_line_item_history").fetchone()[0]

        # ---------------------------------------------------------------------
        # 1. Executive Scorecard
        # ---------------------------------------------------------------------
        def _arr_as_of(d: date) -> tuple[int, float]:
            row = con.execute(
                """
                SELECT
                    COUNT(DISTINCT account_id) AS logos,
                    COALESCE(ROUND(SUM(arr), 2), 0.0) AS total_arr
                FROM subscriptions
                WHERE start_date <= ? AND COALESCE(terminated_date, end_date) >= ?
                """,
                [d, d],
            ).fetchone()
            return int(row[0]), float(row[1])

        logos_now, arr_now = _arr_as_of(m_end)
        logos_pm, arr_pm = _arr_as_of(pm_end)
        logos_yoy, arr_yoy = _arr_as_of(yoy_end)

        # ---------------------------------------------------------------------
        # 2. MoM Bookings Metric Decomposition (New Business + Expansion ARR)
        # ---------------------------------------------------------------------
        seg_df = con.execute(
            """
            WITH seg_m AS (
                SELECT
                    DATE_TRUNC('month', close_date)::DATE AS m,
                    segment,
                    COUNT(*)::DOUBLE AS opps,
                    SUM(CASE WHEN is_won THEN 1 ELSE 0 END)::DOUBLE AS deals,
                    SUM(CASE WHEN is_won THEN new_arr + expansion_arr ELSE 0.0 END)::DOUBLE AS bookings,
                    AVG(CASE WHEN is_won THEN discount_pct END) * 100.0 AS avg_disc_pct,
                    AVG(CASE WHEN is_won THEN location_count_at_close END) AS avg_locs,
                    SUM(CASE WHEN is_won AND opportunity_type = 'New Business' THEN 1 ELSE 0 END) AS nb_won,
                    SUM(CASE WHEN is_won AND opportunity_type = 'Expansion' THEN 1 ELSE 0 END) AS exp_won
                FROM opportunities
                WHERE is_closed = TRUE
                  AND opportunity_type IN ('New Business', 'Expansion')
                  AND DATE_TRUNC('month', close_date)::DATE IN (?, ?)
                GROUP BY 1, 2
            ),
            piv AS (
                SELECT
                    COALESCE(p.segment, c.segment) AS segment,
                    COALESCE(p.opps, 0.0) AS o0, COALESCE(c.opps, 0.0) AS o1,
                    COALESCE(p.deals, 0.0) AS d0, COALESCE(c.deals, 0.0) AS d1,
                    COALESCE(p.deals / NULLIF(p.opps, 0), 0.0) AS w0,
                    COALESCE(c.deals / NULLIF(c.opps, 0), 0.0) AS w1,
                    COALESCE(p.bookings / NULLIF(p.deals, 0), 0.0) AS a0,
                    COALESCE(c.bookings / NULLIF(c.deals, 0), 0.0) AS a1,
                    COALESCE(p.bookings, 0.0) AS b0, COALESCE(c.bookings, 0.0) AS b1,
                    COALESCE(p.avg_disc_pct, 0.0) AS disc0, COALESCE(c.avg_disc_pct, 0.0) AS disc1,
                    COALESCE(p.avg_locs, 0.0) AS loc0, COALESCE(c.avg_locs, 0.0) AS loc1,
                    COALESCE(p.nb_won, 0) AS nb0, COALESCE(c.nb_won, 0) AS nb1,
                    COALESCE(p.exp_won, 0) AS exp0, COALESCE(c.exp_won, 0) AS exp1
                FROM (SELECT * FROM seg_m WHERE m = ?) p
                FULL OUTER JOIN (SELECT * FROM seg_m WHERE m = ?) c ON p.segment = c.segment
            )
            SELECT
                segment,
                ROUND(b0, 2) AS prior_bookings,
                ROUND(b1, 2) AS curr_bookings,
                ROUND(b1 - b0, 2) AS delta_bookings,
                ROUND((o1 - o0) * ((w0*a0 + w1*a1)/3.0 + (w0*a1 + w1*a0)/6.0), 2) AS opp_vol_effect,
                ROUND((w1 - w0) * ((o0*a0 + o1*a1)/3.0 + (o0*a1 + o1*a0)/6.0), 2) AS win_rate_effect,
                ROUND((a1 - a0) * ((o0*w0 + o1*w1)/3.0 + (o0*w1 + o1*w0)/6.0), 2) AS asp_effect,
                CAST(o0 AS INT) AS prior_opps, CAST(o1 AS INT) AS curr_opps,
                ROUND(w0 * 100.0, 1) AS prior_wr_pct, ROUND(w1 * 100.0, 1) AS curr_wr_pct,
                CAST(d0 AS INT) AS prior_deals, CAST(d1 AS INT) AS curr_deals,
                ROUND(a0, 2) AS prior_asp, ROUND(a1, 2) AS curr_asp,
                ROUND(disc0, 1) AS prior_disc_pct, ROUND(disc1, 1) AS curr_disc_pct,
                nb0 AS prior_nb_won, nb1 AS curr_nb_won,
                exp0 AS prior_exp_won, exp1 AS curr_exp_won
            FROM piv
            ORDER BY CASE segment WHEN 'Enterprise' THEN 1 WHEN 'Mid-Market' THEN 2 ELSE 3 END
            """,
            [pm_start, m_start, pm_start, m_start],
        ).fetchdf()

        tot_prior_b = round(float(seg_df["prior_bookings"].sum()), 2)
        tot_curr_b = round(float(seg_df["curr_bookings"].sum()), 2)
        tot_delta_b = round(tot_curr_b - tot_prior_b, 2)
        shapley_sum = round(
            float(seg_df["opp_vol_effect"].sum() + seg_df["win_rate_effect"].sum() + seg_df["asp_effect"].sum()),
            2,
        )
        bookings_tie_diff = round(shapley_sum - tot_delta_b, 2)

        d0_tot = int(seg_df["prior_deals"].sum())
        d1_tot = int(seg_df["curr_deals"].sum())
        blended_a0 = round(tot_prior_b / d0_tot, 2) if d0_tot else 0.0
        blended_a1 = round(tot_curr_b / d1_tot, 2) if d1_tot else 0.0
        mix_effect = round(
            sum(
                (r["curr_deals"] / max(1, d1_tot) - r["prior_deals"] / max(1, d0_tot))
                * (r["prior_asp"] + r["curr_asp"])
                / 2.0
                for _, r in seg_df.iterrows()
            ),
            2,
        )
        rate_effect = round(
            sum(
                (r["curr_asp"] - r["prior_asp"])
                * (r["prior_deals"] / max(1, d0_tot) + r["curr_deals"] / max(1, d1_tot))
                / 2.0
                for _, r in seg_df.iterrows()
            ),
            2,
        )

        # ---------------------------------------------------------------------
        # 3. LTM ARR & Retention Bridge (Account x Product Pillar Grain)
        # ---------------------------------------------------------------------
        ltm_summary_df = con.execute(
            "SELECT * FROM ltm_arr_bridge_summary(?, ?)",
            [yoy_end, m_end],
        ).fetchdf()

        ltm_tot_row = ltm_summary_df[ltm_summary_df["grain"] == "Account x Pillar"].iloc[0]
        ltm_calc_end = round(
            float(
                ltm_tot_row["prior_arr"]
                + ltm_tot_row["logo_churn"]
                + ltm_tot_row["product_churn"]
                + ltm_tot_row["downsell"]
                + ltm_tot_row["cross_sell"]
                + ltm_tot_row["upsell"]
                + ltm_tot_row["new_logos"]
            ),
            2,
        )
        ltm_tie_diff = round(ltm_calc_end - float(ltm_tot_row["ending_arr"]), 2)

        top_churn_df = con.execute(
            """
            SELECT
                account_name, segment,
                ROUND(SUM(prior_arr), 2) AS prior_arr,
                ROUND(SUM(logo_churn), 2) AS logo_churn,
                ROUND(SUM(product_churn), 2) AS product_churn,
                ROUND(SUM(downsell), 2) AS downsell,
                ROUND(SUM(logo_churn + product_churn + downsell), 2) AS total_gross_loss
            FROM ltm_arr_bridge_account_pillar(?, ?)
            GROUP BY 1, 2
            HAVING SUM(logo_churn + product_churn + downsell) < 0
            ORDER BY total_gross_loss ASC
            LIMIT 5
            """,
            [yoy_end, m_end],
        ).fetchdf()

        top_expand_df = con.execute(
            """
            SELECT
                account_name, segment,
                ROUND(SUM(prior_arr), 2) AS prior_arr,
                ROUND(SUM(cross_sell), 2) AS cross_sell,
                ROUND(SUM(upsell), 2) AS upsell,
                ROUND(SUM(cross_sell + upsell), 2) AS total_expansion,
                ROUND(SUM(ending_arr), 2) AS ending_arr
            FROM ltm_arr_bridge_account_pillar(?, ?)
            GROUP BY 1, 2
            HAVING SUM(prior_arr) > 0 AND SUM(cross_sell + upsell) > 0
            ORDER BY total_expansion DESC
            LIMIT 5
            """,
            [yoy_end, m_end],
        ).fetchdf()

        # ---------------------------------------------------------------------
        # 4. Pipeline Inspection Bridge (In-Quarter movement across target month)
        # ---------------------------------------------------------------------
        pipe_bridge_df = con.execute(
            "SELECT * FROM pipeline_bridge(?, ?, ?, ?)",
            [q_start, q_end, pm_end, m_end],
        ).fetchdf()
        pb_map = dict(zip(pipe_bridge_df["bucket"], pipe_bridge_df["arr"]))
        pb_calc = round(sum(float(v) for k, v in pb_map.items() if k != "11_ending_open_pipeline"), 2)
        pb_tie_diff = round(pb_calc - float(pb_map["11_ending_open_pipeline"]), 2)

        # Forward Open Pipeline snapshot as of m_end
        forward_pipe_df = con.execute(
            """
            WITH snap_open AS (
                SELECT
                    opportunity_id,
                    MIN(close_date) AS close_date,
                    ROUND(SUM(total_arr), 2) AS total_arr,
                    ROUND(SUM(new_arr + expansion_arr), 2) AS new_exp_arr,
                    ROUND(SUM(renewal_arr), 2) AS renewal_arr
                FROM opportunity_line_item_history
                WHERE valid_from <= ?
                  AND (valid_to IS NULL OR valid_to > ?)
                  AND is_active_line = TRUE
                  AND is_closed = FALSE
                GROUP BY 1
            )
            SELECT
                CASE
                    WHEN close_date < ? THEN '0_Past Due'
                    WHEN close_date <= ? THEN '1_Current Quarter'
                    WHEN close_date <= (? + INTERVAL 3 MONTH)::DATE THEN '2_Next Quarter'
                    ELSE '3_Beyond Next Quarter'
                END AS close_bucket,
                COUNT(*) AS open_opps,
                ROUND(SUM(total_arr), 2) AS total_open_arr,
                ROUND(SUM(new_exp_arr), 2) AS new_exp_arr,
                ROUND(SUM(renewal_arr), 2) AS renewal_arr
            FROM snap_open
            GROUP BY 1
            ORDER BY 1
            """,
            [m_end, m_end, m_end, q_end, q_end],
        ).fetchdf()

        # Trailing 90-Day Pipeline Velocity by Segment
        vel_start = m_end - timedelta(days=90)
        velocity_df = con.execute(
            """
            SELECT
                segment,
                COUNT(*) AS closed_opps_90d,
                SUM(CASE WHEN is_won THEN 1 ELSE 0 END) AS won_opps_90d,
                ROUND(100.0 * SUM(CASE WHEN is_won THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 1) AS win_rate_pct,
                ROUND(AVG(CASE WHEN is_won THEN new_arr + expansion_arr END), 0) AS asp_arr,
                ROUND(AVG(CASE WHEN is_won THEN sales_cycle_days END), 1) AS avg_cycle_days,
                ROUND(
                    (COUNT(*) * (SUM(CASE WHEN is_won THEN 1.0 ELSE 0.0 END) / NULLIF(COUNT(*), 0))
                     * COALESCE(AVG(CASE WHEN is_won THEN new_arr + expansion_arr END), 0))
                    / NULLIF(AVG(CASE WHEN is_won THEN sales_cycle_days END), 0),
                    0
                ) AS velocity_arr_per_day
            FROM opportunities
            WHERE is_closed = TRUE
              AND opportunity_type IN ('New Business', 'Expansion')
              AND close_date BETWEEN ? AND ?
            GROUP BY 1
            ORDER BY CASE segment WHEN 'Enterprise' THEN 1 WHEN 'Mid-Market' THEN 2 ELSE 3 END
            """,
            [vel_start, m_end],
        ).fetchdf()

        # ---------------------------------------------------------------------
        # 5. Top-of-Funnel Conversion (Target Month vs Prior Month)
        # ---------------------------------------------------------------------
        funnel_df = con.execute(
            """
            WITH f AS (
                SELECT
                    DATE_TRUNC('month', created_date)::DATE AS m,
                    COALESCE(lead_source, '(Missing)') AS lead_source,
                    COUNT(*) AS leads,
                    SUM(CASE WHEN is_mql THEN 1 ELSE 0 END) AS mqls,
                    SUM(CASE WHEN is_converted THEN 1 ELSE 0 END) AS converted_opps
                FROM leads
                WHERE DATE_TRUNC('month', created_date)::DATE IN (?, ?)
                GROUP BY 1, 2
            )
            SELECT
                COALESCE(c.lead_source, p.lead_source) AS lead_source,
                COALESCE(p.leads, 0) AS prior_leads,
                COALESCE(c.leads, 0) AS curr_leads,
                COALESCE(c.mqls, 0) AS curr_mqls,
                COALESCE(c.converted_opps, 0) AS curr_opps,
                ROUND(100.0 * COALESCE(c.mqls, 0) / NULLIF(COALESCE(c.leads, 0), 0), 1) AS lead_to_mql_pct,
                ROUND(100.0 * COALESCE(c.converted_opps, 0) / NULLIF(COALESCE(c.mqls, 0), 0), 1) AS mql_to_opp_pct
            FROM (SELECT * FROM f WHERE m = ?) c
            FULL OUTER JOIN (SELECT * FROM f WHERE m = ?) p ON c.lead_source = p.lead_source
            ORDER BY curr_leads DESC
            """,
            [pm_start, m_start, m_start, pm_start],
        ).fetchdf()

        # ---------------------------------------------------------------------
        # 6. CRM Hygiene Audit (Current Live Open Pipeline)
        # ---------------------------------------------------------------------
        hygiene_row = con.execute(
            """
            SELECT
                COUNT(*) AS open_opps,
                ROUND(SUM(total_arr), 2) AS open_arr,
                SUM(CASE WHEN flag_past_due_close_date THEN 1 ELSE 0 END) AS past_due_opps,
                ROUND(100.0 * AVG(CASE WHEN flag_past_due_close_date THEN 1.0 ELSE 0.0 END), 1) AS past_due_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_missing_or_stale_next_step THEN 1.0 ELSE 0.0 END), 1) AS bad_next_step_pct,
                SUM(CASE WHEN flag_excessive_pushes THEN 1 ELSE 0 END) AS excessive_push_opps,
                ROUND(100.0 * AVG(CASE WHEN flag_excessive_pushes THEN 1.0 ELSE 0.0 END), 1) AS excessive_push_pct,
                ROUND(100.0 * SUM(CASE WHEN flag_stage2_no_quote THEN 1 ELSE 0 END) / NULLIF(SUM(CASE WHEN stage_name = '2-Discovery' THEN 1 ELSE 0 END), 0), 1) AS stage2_no_quote_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_no_primary_quote THEN 1.0 ELSE 0.0 END), 1) AS no_primary_quote_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_quote_oli_sync_drift THEN 1.0 ELSE 0.0 END), 1) AS quote_sync_drift_pct,
                ROUND(100.0 * AVG(CASE WHEN flag_inactive_owner THEN 1.0 ELSE 0.0 END), 1) AS inactive_owner_pct
            FROM vw_crm_hygiene_audit
            """
        ).fetchdf().iloc[0].to_dict()

        return {
            "meta": {
                "target_month": ym,
                "month_start": str(m_start),
                "month_end": str(m_end),
                "prior_month": f"{pm_start.year:04d}-{pm_start.month:02d}",
                "yoy_date": str(yoy_end),
                "quarter_start": str(q_start),
                "quarter_end": str(q_end),
                "db_snapshot_date": str(snap_date),
            },
            "executive_scorecard": {
                "ending_arr": arr_now,
                "prior_month_arr": arr_pm,
                "yoy_arr": arr_yoy,
                "mom_arr_delta": round(arr_now - arr_pm, 2),
                "mom_arr_growth_pct": round(100.0 * (arr_now - arr_pm) / max(1.0, arr_pm), 2),
                "yoy_arr_delta": round(arr_now - arr_yoy, 2),
                "yoy_arr_growth_pct": round(100.0 * (arr_now - arr_yoy) / max(1.0, arr_yoy), 2),
                "active_logos": logos_now,
                "prior_month_logos": logos_pm,
                "yoy_logos": logos_yoy,
                "avg_arr_per_logo": round(arr_now / max(1, logos_now), 2),
                "monthly_bookings_arr": tot_curr_b,
                "prior_month_bookings_arr": tot_prior_b,
                "mom_bookings_delta": tot_delta_b,
                "mom_bookings_growth_pct": round(100.0 * tot_delta_b / max(1.0, tot_prior_b), 2),
            },
            "bookings_decomposition": {
                "by_segment": seg_df,
                "blended_asp_prior": blended_a0,
                "blended_asp_curr": blended_a1,
                "blended_asp_delta": round(blended_a1 - blended_a0, 2),
                "asp_segment_mix_effect": mix_effect,
                "asp_within_segment_rate_effect": rate_effect,
            },
            "ltm_retention": {
                "bridge_summary": ltm_summary_df,
                "top_churn": top_churn_df,
                "top_expansion": top_expand_df,
            },
            "pipeline": {
                "in_quarter_bridge": pipe_bridge_df,
                "forward_open": forward_pipe_df,
                "velocity_90d": velocity_df,
            },
            "funnel": funnel_df,
            "hygiene": hygiene_row,
            "reconciliation": {
                "bookings_shapley_diff": bookings_tie_diff,
                "ltm_bridge_diff": ltm_tie_diff,
                "pipeline_bridge_diff": pb_tie_diff,
                "all_passed": (
                    abs(bookings_tie_diff) < 0.10
                    and abs(ltm_tie_diff) < 0.10
                    and abs(pb_tie_diff) < 0.10
                ),
            },
        }
    finally:
        con.close()


def _print_text(res: dict[str, Any]) -> None:
    pd.set_option("display.max_columns", 25)
    pd.set_option("display.width", 220)
    m = res["meta"]
    sc = res["executive_scorecard"]
    print(f"=== MONTHLY REVOPS POSTMORTEM DATA: {m['target_month']} ({m['month_start']} .. {m['month_end']}) ===")
    print(f"DB Snapshot: {m['db_snapshot_date']} | Prior Month: {m['prior_month']} | LTM Start: {m['yoy_date']}\n")

    print("--- 1. EXECUTIVE SCORECARD ---")
    print(
        f"Ending ARR:        ${sc['ending_arr']:>14,.2f}  "
        f"(MoM: ${sc['mom_arr_delta']:+,.2f} / {sc['mom_arr_growth_pct']:+.2f}% | "
        f"YoY: ${sc['yoy_arr_delta']:+,.2f} / {sc['yoy_arr_growth_pct']:+.2f}%)"
    )
    print(
        f"Active Logos:      {sc['active_logos']:>14,}  "
        f"(Prior Mo: {sc['prior_month_logos']:,} | YoY: {sc['yoy_logos']:,} | "
        f"Avg ARR/Logo: ${sc['avg_arr_per_logo']:,.0f})"
    )
    print(
        f"Monthly Bookings:  ${sc['monthly_bookings_arr']:>14,.2f}  "
        f"(Prior Mo: ${sc['prior_month_bookings_arr']:,.2f} | "
        f"MoM: ${sc['mom_bookings_delta']:+,.2f} / {sc['mom_bookings_growth_pct']:+.1f}%)\n"
    )

    print("--- 2. MOM BOOKINGS METRIC DECOMPOSITION (3-FACTOR SHAPLEY) ---")
    bd = res["bookings_decomposition"]
    print(bd["by_segment"].to_string(index=False))
    print(
        f"Blended ASP: ${bd['blended_asp_prior']:,.0f} -> ${bd['blended_asp_curr']:,.0f} "
        f"(Delta ${bd['blended_asp_delta']:+,.0f} = Segment Mix ${bd['asp_segment_mix_effect']:+,.0f} + "
        f"Within-Segment Rate ${bd['asp_within_segment_rate_effect']:+,.0f})\n"
    )

    print(f"--- 3. LTM ARR & RETENTION BRIDGE ({m['yoy_date']} -> {m['month_end']}) ---")
    print(res["ltm_retention"]["bridge_summary"].to_string(index=False))
    print("\nTop 5 Gross Loss (Logo + Product Churn + Downsell):")
    print(res["ltm_retention"]["top_churn"].to_string(index=False))
    print("\nTop 5 Expansion (Cross-sell + Upsell):")
    print(res["ltm_retention"]["top_expansion"].to_string(index=False))

    print(
        f"\n--- 4. IN-QUARTER PIPELINE BRIDGE "
        f"(Period {m['quarter_start']}..{m['quarter_end']} | Obs {m['prior_month']}-End -> {m['month_end']}) ---"
    )
    print(res["pipeline"]["in_quarter_bridge"].to_string(index=False))
    print(f"\nForward Open Pipeline (as of {m['month_end']}):")
    print(res["pipeline"]["forward_open"].to_string(index=False))
    print("\nTrailing 90-Day Pipeline Velocity (New Business + Expansion):")
    print(res["pipeline"]["velocity_90d"].to_string(index=False))

    print(f"\n--- 5. TOP-OF-FUNNEL CONVERSION ({m['prior_month']} vs {m['target_month']}) ---")
    print(res["funnel"].to_string(index=False))

    print(f"\n--- 6. CRM HYGIENE AUDIT (Live Open Pipeline as of {m['db_snapshot_date']}) ---")
    h = res["hygiene"]
    print(
        f"Open Opps={int(h['open_opps']):,} (${h['open_arr']:,.0f}) | "
        f"Past-Due={h['past_due_pct']}% ({int(h['past_due_opps'])}) | "
        f"Bad/Missing NextStep={h['bad_next_step_pct']}% | "
        f"Push>=3={h['excessive_push_pct']}% ({int(h['excessive_push_opps'])}) | "
        f"Stage2 No Quote={h['stage2_no_quote_pct']}% | "
        f"No Primary Quote={h['no_primary_quote_pct']}% | "
        f"Quote Sync Drift={h['quote_sync_drift_pct']}% | "
        f"Inactive Owner={h['inactive_owner_pct']}%"
    )

    rec = res["reconciliation"]
    status = "PASS" if rec["all_passed"] else "FAIL"
    print(
        f"\n--- 7. RECONCILIATION CHECKS [{status}] ---\n"
        f"  Bookings Shapley Diff: ${rec['bookings_shapley_diff']:,.2f}\n"
        f"  LTM ARR Bridge Diff:   ${rec['ltm_bridge_diff']:,.2f}\n"
        f"  Pipeline Bridge Diff:  ${rec['pipeline_bridge_diff']:,.2f}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Monthly RevOps Postmortem queries against synthetic_crm.duckdb.")
    parser.add_argument("--month", type=str, default=None, help="Target month YYYY-MM (default: latest full month)")
    parser.add_argument(
        "--db",
        type=str,
        default=str(Path(__file__).resolve().parents[4] / "data" / "synthetic_crm.duckdb"),
        help="Path to synthetic_crm.duckdb",
    )
    parser.add_argument("--format", choices=["text", "json"], default="text", help="Output format")
    args = parser.parse_args()

    res = run_postmortem(Path(args.db), args.month)
    if args.format == "json":
        def _serialize(obj: Any) -> Any:
            if isinstance(obj, pd.DataFrame):
                return obj.to_dict(orient="records")
            raise TypeError(f"Unserializable type: {type(obj)}")

        print(json.dumps(res, indent=2, default=_serialize))
    else:
        _print_text(res)


if __name__ == "__main__":
    main()
