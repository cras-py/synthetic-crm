"""End-to-end reconciliation, benchmark, hygiene, and repeatability tests."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from synthetic_crm.config import load_config
from synthetic_crm.pipeline import run_pipeline
from synthetic_crm.storage.export import TABLE_ORDER

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "synthetic_crm.duckdb"


@pytest.fixture(scope="session")
def con() -> duckdb.DuckDBPyConnection:
    if not DB_PATH.exists():
        cfg = load_config()
        run_pipeline(cfg)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    yield conn
    conn.close()


def test_all_12_objects_exist_and_counts_in_range(con: duckdb.DuckDBPyConnection) -> None:
    counts = {t: int(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in TABLE_ORDER}
    assert counts["products"] == 100
    assert 5_000 <= counts["accounts"] <= 10_000
    assert 10_000 <= counts["opportunities"] <= 30_000
    assert 30_000 <= counts["opportunity_line_items"] <= 60_000
    assert counts["opportunity_line_item_history"] > counts["opportunity_line_items"] * 2
    assert counts["contracts"] > 5_000
    assert counts["subscriptions"] > 15_000
    assert counts["quotes"] > 10_000
    assert counts["quote_lines"] > 25_000
    assert counts["leads"] > 35_000
    assert counts["contacts"] > 15_000
    assert counts["users"] >= 150


def test_ending_arr_around_500m_and_waterfall_ties_out(con: duckdb.DuckDBPyConnection) -> None:
    df = con.execute("SELECT * FROM vw_arr_monthly_waterfall ORDER BY month_start").fetchdf()
    ending_arr = float(df.iloc[-1]["ending_arr"])
    assert 450_000_000 <= ending_arr <= 550_000_000, f"Ending ARR {ending_arr:,.2f} outside $450M-$550M target"

    # Verify Beginning + New + Expansion - Contraction - Churn == Ending every month (after Month 1)
    for _, r in df.iloc[1:].iterrows():
        calc = round(
            float(r["beginning_arr"])
            + float(r["new_arr"])
            + float(r["expansion_arr"])
            - float(r["contraction_arr"])
            - float(r["churn_arr"]),
            2,
        )
        assert abs(calc - float(r["ending_arr"])) < 1.0, f"ARR waterfall mismatch in {r['month_start']}"


@pytest.mark.parametrize(
    "p_start,p_end,from_d,to_d",
    [
        ("2026-10-01", "2026-12-31", "2026-10-01", "2026-12-05"),
        ("2026-07-01", "2026-09-30", "2026-07-01", "2026-09-30"),
        ("2027-01-01", "2027-06-30", "2026-09-01", "2026-12-05"),
        ("2025-10-01", "2025-12-31", "2025-10-01", "2025-11-15"),
    ],
)
def test_pipeline_bridge_reconciles_to_penny(
    con: duckdb.DuckDBPyConnection,
    p_start: str,
    p_end: str,
    from_d: str,
    to_d: str,
) -> None:
    df = con.execute(
        f"SELECT * FROM pipeline_bridge(DATE '{p_start}', DATE '{p_end}', DATE '{from_d}', DATE '{to_d}')"
    ).fetchdf()
    b = dict(zip(df["bucket"], df["arr"]))
    lhs = round(sum(v for k, v in b.items() if k != "11_ending_open_pipeline"), 2)
    rhs = round(float(b["11_ending_open_pipeline"]), 2)
    assert abs(lhs - rhs) < 0.05, f"Bridge mismatch for [{p_start}..{p_end}] {from_d}->{to_d}: {lhs} != {rhs}"


def test_oli_history_matches_current_olis_and_unique_per_date(con: duckdb.DuckDBPyConnection) -> None:
    # Current history rows must equal OLI totals
    diff = con.execute(
        """
        SELECT COUNT(*) FROM opportunity_line_items oli
        JOIN opportunity_line_item_history h
          ON h.opportunity_line_item_id = oli.opportunity_line_item_id
         AND h.is_current = TRUE
        WHERE ABS(oli.total_arr - h.total_arr) > 0.01
        """
    ).fetchone()[0]
    assert diff == 0

    # At most 1 SCD2 row per OLI on any date
    dups = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT opportunity_line_item_id, COUNT(*) AS cnt
            FROM opportunity_line_item_history
            WHERE valid_from <= DATE '2026-10-15'
              AND (valid_to IS NULL OR valid_to > DATE '2026-10-15')
            GROUP BY 1
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]
    assert dups == 0


def test_open_pipeline_extends_through_1h_2027(con: duckdb.DuckDBPyConnection) -> None:
    q1_27, q2_27 = con.execute(
        """
        SELECT
            SUM(CASE WHEN close_date BETWEEN DATE '2027-01-01' AND DATE '2027-03-31' THEN 1 ELSE 0 END),
            SUM(CASE WHEN close_date BETWEEN DATE '2027-04-01' AND DATE '2027-06-30' THEN 1 ELSE 0 END)
        FROM opportunities
        WHERE is_closed = FALSE
        """
    ).fetchone()
    assert q1_27 > 200
    assert q2_27 > 50


def test_saas_benchmarks_realistic(con: duckdb.DuckDBPyConnection) -> None:
    nb_wr = con.execute(
        """
        SELECT AVG(CASE WHEN is_won THEN 1.0 ELSE 0.0 END)
        FROM opportunities
        WHERE is_closed = TRUE AND opportunity_type = 'New Business'
        """
    ).fetchone()[0]
    assert 0.22 <= nb_wr <= 0.36, f"New Business win rate {nb_wr:.3f} unrealistic"

    # Blended Trailing 12M GRR & NRR
    grr, nrr = con.execute(
        """
        SELECT
            100.0 * SUM(retained_gross_arr) / SUM(starting_arr),
            100.0 * SUM(ending_arr) / SUM(starting_arr)
        FROM vw_retention_trailing
        WHERE window_label LIKE 'Trailing 12M%'
        """
    ).fetchone()
    assert 84.0 <= grr <= 95.0, f"Blended 12M GRR {grr:.2f}% outside realistic SaaS range"
    assert 100.0 <= nrr <= 120.0, f"Blended 12M NRR {nrr:.2f}% outside realistic SaaS range"


def test_intentional_crm_hygiene_defects_present(con: duckdb.DuckDBPyConnection) -> None:
    row = con.execute(
        """
        SELECT
            SUM(CASE WHEN flag_past_due_close_date THEN 1 ELSE 0 END) AS past_due,
            SUM(CASE WHEN flag_missing_or_stale_next_step THEN 1 ELSE 0 END) AS bad_ns,
            SUM(CASE WHEN flag_excessive_pushes THEN 1 ELSE 0 END) AS excess_push,
            SUM(CASE WHEN flag_no_primary_quote THEN 1 ELSE 0 END) AS no_pq,
            SUM(CASE WHEN flag_stage2_no_quote THEN 1 ELSE 0 END) AS s2_no_q,
            SUM(CASE WHEN flag_quote_oli_sync_drift THEN 1 ELSE 0 END) AS drift,
            SUM(CASE WHEN flag_inactive_owner THEN 1 ELSE 0 END) AS inactive_own
        FROM vw_crm_hygiene_audit
        """
    ).fetchone()
    for idx, val in enumerate(row):
        assert val > 0, f"Expected CRM hygiene defect index {idx} to be present"


def test_referential_integrity(con: duckdb.DuckDBPyConnection) -> None:
    checks = [
        "SELECT COUNT(*) FROM opportunities o LEFT JOIN accounts a ON a.account_id = o.account_id WHERE a.account_id IS NULL",
        "SELECT COUNT(*) FROM opportunity_line_items oli LEFT JOIN opportunities o ON o.opportunity_id = oli.opportunity_id WHERE o.opportunity_id IS NULL",
        "SELECT COUNT(*) FROM opportunity_line_items oli LEFT JOIN products p ON p.product_id = oli.product_id WHERE p.product_id IS NULL",
        "SELECT COUNT(*) FROM subscriptions s LEFT JOIN contracts c ON c.contract_id = s.contract_id WHERE c.contract_id IS NULL",
        "SELECT COUNT(*) FROM quote_lines ql LEFT JOIN quotes q ON q.quote_id = ql.quote_id WHERE q.quote_id IS NULL",
        "SELECT COUNT(*) FROM leads l WHERE l.is_converted AND l.converted_opportunity_id NOT IN (SELECT opportunity_id FROM opportunities)",
    ]
    for sql in checks:
        assert con.execute(sql).fetchone()[0] == 0, f"FK violation: {sql}"


def test_revops_views_queryable(con: duckdb.DuckDBPyConnection) -> None:
    views = [
        "vw_subscription_ledger_monthly",
        "vw_arr_monthly_waterfall",
        "vw_arr_cohort_layer_cake",
        "vw_retention_trailing",
        "vw_pipeline_velocity",
        "vw_bookings_monthly_decomposition",
        "vw_funnel_conversion",
        "vw_account_whitespace",
        "vw_greenfield_tam",
        "vw_crm_hygiene_audit",
    ]
    for v in views:
        cnt = con.execute(f"SELECT COUNT(*) FROM {v}").fetchone()[0]
        assert cnt > 0, f"View {v} returned 0 rows"


def test_ltm_account_pillar_retention_bridge_reconciles(con: duckdb.DuckDBPyConnection) -> None:
    df = con.execute(
        "SELECT * FROM ltm_arr_bridge_summary(DATE '2025-11-30', DATE '2026-11-30')"
    ).fetchdf()
    assert len(df) == 8  # 6 pillars + Pillar-Grain Total + Account-Grain Total

    for _, r in df.iterrows():
        calc_end = round(
            float(r["prior_arr"])
            + float(r["logo_churn"])
            + float(r["product_churn"])
            + float(r["downsell"])
            + float(r["cross_sell"])
            + float(r["upsell"])
            + float(r["new_logos"]),
            2,
        )
        assert abs(calc_end - float(r["ending_arr"])) < 0.10, (
            f"ARR bridge mismatch for {r['grouping_label']}: {calc_end} != {r['ending_arr']}"
        )

    tot_pillar = df[df["grouping_label"] == "TOTAL (Account x Pillar Grain)"].iloc[0]
    tot_acct = df[df["grouping_label"] == "TOTAL (Account Grain)"].iloc[0]

    # All movement components must be populated at pillar grain
    assert float(tot_pillar["logo_churn"]) < 0
    assert float(tot_pillar["product_churn"]) < 0
    assert float(tot_pillar["downsell"]) < 0
    assert float(tot_pillar["cross_sell"]) > 0
    assert float(tot_pillar["upsell"]) > 0
    assert float(tot_pillar["new_logos"]) > 0

    # Company-wide NRR must match between Account grain and Pillar grain;
    # Pillar-grain GRR must be <= Account-grain GRR (since cross-pillar swaps aren't netted!)
    assert abs(float(tot_pillar["nrr_pct"]) - float(tot_acct["nrr_pct"])) < 0.05
    assert float(tot_pillar["grr_pct"]) <= float(tot_acct["grr_pct"])

