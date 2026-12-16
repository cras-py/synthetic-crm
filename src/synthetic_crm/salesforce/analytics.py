"""Chained SOQL + Python RevOps Analytics Engine.

Pulls live data from Salesforce via `simple-salesforce` and chains multiple SOQL
queries into executive RevOps analytics that are difficult or impossible to build
in native Salesforce Reports alone:
  1. Bookings & ARR Composition (New / Expansion / Renewal) by Segment, Type, and Quarter
  2. Multi-hop Product Pillar Mix & Customer Attach Rates
  3. Pipeline Velocity (`Opps * Win Rate * ASP / Cycle Days`) + What-If Sensitivity Levers
  4. Open Pipeline CRM Hygiene Risk Scoring (`Clean` / `Watch` / `At Risk`)
  5. Franchise Parent-Child Account Hierarchy Rollup
  6. Account x Product Pillar Cross-Sell Whitespace TAM + Target Buyer Contacts
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Reusable SOQL Queries (exported so notebooks can display & teach exact SOQL)
# ---------------------------------------------------------------------------

SOQL_OPPORTUNITIES = """
SELECT Id, Name, AccountId, Account.Name, Account.ParentId, Account.Parent.Name,
       Account.Segment__c, Account.Cuisine_Type__c, Account.Location_Count__c,
       Type, StageName, Probability, IsClosed, IsWon, CloseDate, CreatedDate,
       Amount, LeadSource, NextStep, Segment__c,
       New_ARR__c, Expansion_ARR__c, Renewal_ARR__c, Contraction_ARR__c,
       Total_ARR__c, One_Time_Revenue__c, Term_Months__c, Push_Count__c,
       Discount_Pct__c, Closed_Lost_Reason__c, Synthetic_Owner_Name__c
FROM Opportunity
ORDER BY CloseDate ASC
""".strip()

SOQL_WON_LINE_ITEMS = """
SELECT Id, OpportunityId, Opportunity.Name, Opportunity.CloseDate,
       Opportunity.AccountId, Opportunity.Account.Name, Opportunity.Segment__c,
       Opportunity.Type,
       Product2Id, Product2.ProductCode, Product2.Name,
       Product2.Product_Pillar__c, Product2.Product_Subfamily__c,
       Product2.Revenue_Type__c, Product2.Is_Recurring__c,
       Quantity, UnitPrice, TotalPrice,
       New_ARR__c, Expansion_ARR__c, Renewal_ARR__c, Total_ARR__c,
       One_Time_Amount__c, Term_Months__c, Discount_Pct__c
FROM OpportunityLineItem
WHERE Opportunity.IsWon = true
""".strip()

SOQL_ACCOUNTS_WITH_CONTACTS_AND_CONTRACTS = """
SELECT Id, Name, ParentId, Parent.Name, Type, BillingCity, BillingState,
       AnnualRevenue, NumberOfEmployees,
       Segment__c, Cuisine_Type__c, Location_Count__c, Account_Status__c,
       Billing_Region__c, Synthetic_Owner_Name__c,
       (SELECT Id, Name, Title, Email, Buying_Role__c, Is_Primary_Contact__c
        FROM Contacts
        ORDER BY Is_Primary_Contact__c DESC, Name ASC
        LIMIT 3),
       (SELECT Id, ContractNumber, Status, StartDate, ContractTerm,
               Contract_ARR__c, Auto_Renew__c, Synthetic_Status__c
        FROM Contracts
        ORDER BY StartDate DESC
        LIMIT 5)
FROM Account
ORDER BY Name ASC
""".strip()

SOQL_PRODUCTS = """
SELECT Id, Name, ProductCode, Family, IsActive,
       Product_Pillar__c, Product_Subfamily__c, Revenue_Type__c,
       Is_Recurring__c, Pricing_Model__c
FROM Product2
WHERE IsActive = true
ORDER BY Product_Pillar__c, ProductCode
""".strip()

# Segment benchmark sales cycles (days) used when Dev Edition audit `CreatedDate`
# reflects the load timestamp rather than historical deal creation dates.
BENCHMARK_CYCLE_DAYS: dict[str, float] = {
    "SMB": 30.0,
    "Mid-Market": 65.0,
    "Enterprise": 135.0,
}

SEGMENT_ORDER = ["Enterprise", "Mid-Market", "SMB"]
STAGE_ORDER = [
    "Prospecting",
    "Qualification",
    "Value Proposition",
    "Proposal/Price Quote",
    "Negotiation/Review",
]


@dataclass
class RevOpsAnalysisBundle:
    """Complete container of raw SOQL pulls and derived RevOps analytical DataFrames."""

    instance_url: str
    as_of_date: date
    api_calls: int
    raw_opportunities: pd.DataFrame
    raw_won_olis: pd.DataFrame
    raw_accounts: pd.DataFrame
    raw_products: pd.DataFrame
    arr_by_segment_type: pd.DataFrame
    bookings_by_quarter: pd.DataFrame
    product_pillar_mix: pd.DataFrame
    pipeline_velocity: pd.DataFrame
    velocity_levers: pd.DataFrame
    open_pipeline_by_stage: pd.DataFrame
    open_pipeline_hygiene: pd.DataFrame
    hygiene_summary: pd.DataFrame
    franchise_rollup: pd.DataFrame
    whitespace_by_pillar: pd.DataFrame
    whitespace_targets: pd.DataFrame
    kpis: dict[str, Any]
    reconciliation: dict[str, Any]


def _flatten_record(rec: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested parent lookup dicts while leaving child subquery dicts untouched."""
    out: dict[str, Any] = {}
    for k, v in rec.items():
        if k == "attributes":
            continue
        col = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and not ("records" in v and "totalSize" in v):
            out.update(_flatten_record(v, prefix=col))
        else:
            out[col] = v
    return out


def query_to_df(sf: Any, soql: str) -> pd.DataFrame:
    """Execute a SOQL query with `sf.query_all()` and return a flat pandas DataFrame."""
    res = sf.query_all(" ".join(soql.split()))
    records = res.get("records", [])
    if not records:
        return pd.DataFrame()
    return pd.DataFrame([_flatten_record(r) for r in records])


def _num_col(df: pd.DataFrame, col: str, default: float = 0.0) -> pd.Series:
    if col not in df.columns:
        return pd.Series(default, index=df.index, dtype="float64")
    return pd.to_numeric(df[col], errors="coerce").fillna(default)


def _str_col(df: pd.DataFrame, col: str, default: str = "") -> pd.Series:
    if col not in df.columns:
        return pd.Series(default, index=df.index, dtype="object")
    return df[col].fillna(default).astype(str)


def build_arr_by_segment_type(opps: pd.DataFrame) -> pd.DataFrame:
    """Compute Closed-Won ARR composition, win rates, ASP, and discounting by Segment x Type."""
    closed = opps[opps["IsClosed"] == True].copy()  # noqa: E712
    if closed.empty:
        return pd.DataFrame()

    closed["Segment"] = _str_col(closed, "Segment__c", "Unassigned")
    closed["Type"] = _str_col(closed, "Type", "Other")
    closed["Total_ARR"] = _num_col(closed, "Total_ARR__c")
    closed["New_ARR"] = _num_col(closed, "New_ARR__c")
    closed["Expansion_ARR"] = _num_col(closed, "Expansion_ARR__c")
    closed["Renewal_ARR"] = _num_col(closed, "Renewal_ARR__c")
    closed["Amount"] = _num_col(closed, "Amount")
    closed["Discount_Pct"] = _num_col(closed, "Discount_Pct__c")

    rows: list[dict[str, Any]] = []
    for (seg, otype), grp in closed.groupby(["Segment", "Type"], dropna=False):
        won = grp[grp["IsWon"] == True]  # noqa: E712
        lost = grp[grp["IsWon"] == False]  # noqa: E712
        won_cnt = int(len(won))
        lost_cnt = int(len(lost))
        total_closed = won_cnt + lost_cnt
        win_rate = round(100.0 * won_cnt / total_closed, 1) if total_closed else 0.0
        won_arr = float(won["Total_ARR"].sum())
        rows.append(
            {
                "Segment": seg,
                "Opportunity_Type": otype,
                "Won_Deals": won_cnt,
                "Lost_Deals": lost_cnt,
                "Win_Rate_Pct": win_rate,
                "New_ARR": round(float(won["New_ARR"].sum()), 2),
                "Expansion_ARR": round(float(won["Expansion_ARR"].sum()), 2),
                "Renewal_ARR": round(float(won["Renewal_ARR"].sum()), 2),
                "Total_Won_ARR": round(won_arr, 2),
                "Total_Won_TCV": round(float(won["Amount"].sum()), 2),
                "ASP_ARR": round(won_arr / won_cnt, 2) if won_cnt else 0.0,
                "Avg_Discount_Pct": round(float(won["Discount_Pct"].mean()), 1) if won_cnt else 0.0,
            }
        )

    df = pd.DataFrame(rows)
    seg_rank = {s: i for i, s in enumerate(SEGMENT_ORDER)}
    type_rank = {"New Business": 0, "Expansion": 1, "Renewal": 2}
    df["_sr"] = df["Segment"].map(lambda x: seg_rank.get(x, 99))
    df["_tr"] = df["Opportunity_Type"].map(lambda x: type_rank.get(x, 99))
    df = df.sort_values(["_sr", "_tr"]).drop(columns=["_sr", "_tr"]).reset_index(drop=True)
    return df


def build_bookings_by_quarter(opps: pd.DataFrame) -> pd.DataFrame:
    """Compute quarterly Closed-Won ARR trend, win rate, ASP, and QoQ growth."""
    closed = opps[opps["IsClosed"] == True].copy()  # noqa: E712
    if closed.empty:
        return pd.DataFrame()

    closed["CloseDate_dt"] = pd.to_datetime(closed["CloseDate"], errors="coerce")
    closed = closed.dropna(subset=["CloseDate_dt"])
    closed["Quarter"] = closed["CloseDate_dt"].dt.to_period("Q").astype(str)
    closed["Total_ARR"] = _num_col(closed, "Total_ARR__c")
    closed["New_ARR"] = _num_col(closed, "New_ARR__c")
    closed["Expansion_ARR"] = _num_col(closed, "Expansion_ARR__c")
    closed["Renewal_ARR"] = _num_col(closed, "Renewal_ARR__c")
    closed["Amount"] = _num_col(closed, "Amount")

    rows: list[dict[str, Any]] = []
    for qtr, grp in closed.groupby("Quarter", sort=True):
        won = grp[grp["IsWon"] == True]  # noqa: E712
        won_cnt = int(len(won))
        tot_cnt = int(len(grp))
        won_arr = float(won["Total_ARR"].sum())
        rows.append(
            {
                "Quarter": qtr,
                "Closed_Deals": tot_cnt,
                "Won_Deals": won_cnt,
                "Win_Rate_Pct": round(100.0 * won_cnt / tot_cnt, 1) if tot_cnt else 0.0,
                "New_ARR": round(float(won["New_ARR"].sum()), 2),
                "Expansion_ARR": round(float(won["Expansion_ARR"].sum()), 2),
                "Renewal_ARR": round(float(won["Renewal_ARR"].sum()), 2),
                "Total_Won_ARR": round(won_arr, 2),
                "Total_Won_TCV": round(float(won["Amount"].sum()), 2),
                "ASP_ARR": round(won_arr / won_cnt, 2) if won_cnt else 0.0,
            }
        )

    df = pd.DataFrame(rows)
    df["QoQ_ARR_Delta"] = df["Total_Won_ARR"].diff().round(2)
    df["QoQ_ARR_Pct"] = (df["Total_Won_ARR"].pct_change() * 100.0).round(1)
    return df


def build_product_pillar_mix(won_olis: pd.DataFrame) -> pd.DataFrame:
    """Aggregate won OpportunityLineItems by Product Pillar with customer attach rates."""
    if won_olis.empty:
        return pd.DataFrame()

    df = won_olis.copy()
    df["Pillar"] = _str_col(df, "Product2.Product_Pillar__c", "Unassigned")
    df["Total_ARR"] = _num_col(df, "Total_ARR__c")
    df["One_Time"] = _num_col(df, "One_Time_Amount__c")
    df["TotalPrice"] = _num_col(df, "TotalPrice")
    df["Discount_Pct"] = _num_col(df, "Discount_Pct__c")

    total_won_accounts = max(1, int(df["Opportunity.AccountId"].nunique()))
    total_arr = max(1.0, float(df["Total_ARR"].sum()))

    rows: list[dict[str, Any]] = []
    for pillar, grp in df.groupby("Pillar", dropna=False):
        accts = int(grp["Opportunity.AccountId"].nunique())
        arr = float(grp["Total_ARR"].sum())
        rows.append(
            {
                "Product_Pillar": pillar,
                "Line_Items": int(len(grp)),
                "Customer_Accounts": accts,
                "Attach_Rate_Pct": round(100.0 * accts / total_won_accounts, 1),
                "Won_ARR": round(arr, 2),
                "ARR_Share_Pct": round(100.0 * arr / total_arr, 1),
                "One_Time_Revenue": round(float(grp["One_Time"].sum()), 2),
                "Total_TCV": round(float(grp["TotalPrice"].sum()), 2),
                "Avg_Discount_Pct": round(float(grp["Discount_Pct"].mean()), 1),
            }
        )
    return pd.DataFrame(rows).sort_values("Won_ARR", ascending=False).reset_index(drop=True)


def build_pipeline_velocity_and_levers(
    opps: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Compute Pipeline Velocity (`Opps * Win Rate * ASP / Cycle`), stage funnel, and what-if levers."""
    df = opps.copy()
    df["Segment"] = _str_col(df, "Segment__c", "Unassigned")
    df["Total_ARR"] = _num_col(df, "Total_ARR__c")
    df["Amount"] = _num_col(df, "Amount")
    df["Probability"] = _num_col(df, "Probability")
    df["Weighted_ARR"] = df["Total_ARR"] * (df["Probability"] / 100.0)

    # Check if org has historical CreatedDate spread (>14 days between oldest and newest CreatedDate)
    created_dt = pd.to_datetime(df.get("CreatedDate"), errors="coerce", utc=True)
    close_dt = pd.to_datetime(df.get("CloseDate"), errors="coerce", utc=True)
    has_historical_created = (
        created_dt.notna().any()
        and (created_dt.max() - created_dt.min()).days > 14
    )
    if has_historical_created:
        df["Cycle_Days"] = (close_dt - created_dt).dt.days.clip(lower=1)
    else:
        df["Cycle_Days"] = df["Segment"].map(lambda s: BENCHMARK_CYCLE_DAYS.get(s, 60.0))

    closed = df[df["IsClosed"] == True]  # noqa: E712
    open_df = df[df["IsClosed"] == False]  # noqa: E712

    vel_rows: list[dict[str, Any]] = []
    lever_rows: list[dict[str, Any]] = []

    for seg in SEGMENT_ORDER:
        c_seg = closed[closed["Segment"] == seg]
        o_seg = open_df[open_df["Segment"] == seg]
        won_seg = c_seg[c_seg["IsWon"] == True]  # noqa: E712

        open_opps = int(len(o_seg))
        open_arr = float(o_seg["Total_ARR"].sum())
        weighted_arr = float(o_seg["Weighted_ARR"].sum())
        win_rate = float(len(won_seg) / len(c_seg)) if len(c_seg) else 0.0
        asp_arr = float(won_seg["Total_ARR"].mean()) if len(won_seg) else 0.0
        cycle_days = (
            float(won_seg["Cycle_Days"].mean())
            if (has_historical_created and len(won_seg))
            else BENCHMARK_CYCLE_DAYS.get(seg, 60.0)
        )

        # Classic SaaS Pipeline Velocity = (Open Opps * Win Rate * ASP) / Sales Cycle Days
        vel_per_day = (open_opps * win_rate * asp_arr) / cycle_days if cycle_days > 0 else 0.0
        vel_per_qtr = vel_per_day * 90.0

        vel_rows.append(
            {
                "Segment": seg,
                "Open_Opps": open_opps,
                "Open_Pipe_ARR": round(open_arr, 2),
                "Weighted_Pipe_ARR": round(weighted_arr, 2),
                "Historical_Win_Rate_Pct": round(win_rate * 100.0, 1),
                "Historical_ASP_ARR": round(asp_arr, 2),
                "Avg_Cycle_Days": round(cycle_days, 1),
                "Cycle_Source": "Live CreatedDate" if has_historical_created else "Segment Benchmark",
                "Velocity_ARR_Per_Day": round(vel_per_day, 2),
                "Velocity_ARR_Per_Quarter": round(vel_per_qtr, 2),
            }
        )

        # What-if quarterly velocity gains from 3 operational levers
        wr_plus_3 = (open_opps * min(0.98, win_rate + 0.03) * asp_arr) / cycle_days * 90.0 if cycle_days else 0.0
        cycle_minus_10 = (open_opps * win_rate * asp_arr) / (cycle_days * 0.90) * 90.0 if cycle_days else 0.0
        asp_plus_10 = (open_opps * win_rate * (asp_arr * 1.10)) / cycle_days * 90.0 if cycle_days else 0.0
        lever_rows.append(
            {
                "Segment": seg,
                "Baseline_Qtr_Velocity": round(vel_per_qtr, 2),
                "Lever_WinRate_Plus_3pts": round(wr_plus_3 - vel_per_qtr, 2),
                "Lever_Cycle_Minus_10pct": round(cycle_minus_10 - vel_per_qtr, 2),
                "Lever_ASP_Plus_10pct": round(asp_plus_10 - vel_per_qtr, 2),
            }
        )

    # Open pipeline stage funnel
    stage_rows: list[dict[str, Any]] = []
    for stage, grp in open_df.groupby("StageName", dropna=False):
        stage_rows.append(
            {
                "StageName": stage,
                "Open_Deals": int(len(grp)),
                "Avg_Probability_Pct": round(float(grp["Probability"].mean()), 1),
                "Open_ARR": round(float(grp["Total_ARR"].sum()), 2),
                "Weighted_ARR": round(float(grp["Weighted_ARR"].sum()), 2),
                "Open_TCV": round(float(grp["Amount"].sum()), 2),
            }
        )
    stage_df = pd.DataFrame(stage_rows)
    if not stage_df.empty:
        st_rank = {s: i for i, s in enumerate(STAGE_ORDER)}
        stage_df["_r"] = stage_df["StageName"].map(lambda x: st_rank.get(x, 99))
        stage_df = stage_df.sort_values(["_r", "Avg_Probability_Pct"]).drop(columns=["_r"]).reset_index(drop=True)

    return pd.DataFrame(vel_rows), pd.DataFrame(lever_rows), stage_df


def build_open_pipeline_hygiene(
    opps: pd.DataFrame,
    as_of_date: date,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Score every open opportunity for CRM hygiene defects (past-due, missing NextStep, pushes)."""
    open_df = opps[opps["IsClosed"] == False].copy()  # noqa: E712
    if open_df.empty:
        return pd.DataFrame(), pd.DataFrame()

    open_df["Total_ARR"] = _num_col(open_df, "Total_ARR__c")
    open_df["Probability"] = _num_col(open_df, "Probability")
    open_df["Weighted_ARR"] = open_df["Total_ARR"] * (open_df["Probability"] / 100.0)
    open_df["Push_Count"] = _num_col(open_df, "Push_Count__c").astype(int)
    open_df["CloseDate_d"] = pd.to_datetime(open_df["CloseDate"], errors="coerce").dt.date

    open_df["Flag_Past_Due"] = open_df["CloseDate_d"].apply(
        lambda d: bool(d is not None and pd.notna(d) and d < as_of_date)
    )
    open_df["Flag_Missing_NextStep"] = _str_col(open_df, "NextStep").str.strip() == ""
    open_df["Flag_Excessive_Pushes"] = open_df["Push_Count"] >= 3
    open_df["Defect_Count"] = (
        open_df["Flag_Past_Due"].astype(int)
        + open_df["Flag_Missing_NextStep"].astype(int)
        + open_df["Flag_Excessive_Pushes"].astype(int)
    )

    def _risk_tier(r: pd.Series) -> str:
        if r["Defect_Count"] >= 2 or (r["Flag_Past_Due"] and r["Total_ARR"] >= 50_000):
            return "At Risk"
        if r["Defect_Count"] == 1:
            return "Watch"
        return "Clean"

    open_df["Risk_Tier"] = open_df.apply(_risk_tier, axis=1)

    deal_cols = pd.DataFrame(
        {
            "Opportunity_Name": _str_col(open_df, "Name"),
            "Account_Name": _str_col(open_df, "Account.Name"),
            "Segment": _str_col(open_df, "Segment__c"),
            "Type": _str_col(open_df, "Type"),
            "StageName": _str_col(open_df, "StageName"),
            "CloseDate": open_df["CloseDate"].astype(str),
            "Total_ARR": open_df["Total_ARR"].round(2),
            "Weighted_ARR": open_df["Weighted_ARR"].round(2),
            "Push_Count": open_df["Push_Count"],
            "NextStep": _str_col(open_df, "NextStep"),
            "Owner": _str_col(open_df, "Synthetic_Owner_Name__c"),
            "Flag_Past_Due": open_df["Flag_Past_Due"],
            "Flag_Missing_NextStep": open_df["Flag_Missing_NextStep"],
            "Flag_Excessive_Pushes": open_df["Flag_Excessive_Pushes"],
            "Defect_Count": open_df["Defect_Count"],
            "Risk_Tier": open_df["Risk_Tier"],
        }
    ).sort_values(["Defect_Count", "Total_ARR"], ascending=[False, False]).reset_index(drop=True)

    total_open_arr = max(1.0, float(deal_cols["Total_ARR"].sum()))
    tier_order = ["At Risk", "Watch", "Clean"]
    sum_rows = []
    for tier in tier_order:
        sub = deal_cols[deal_cols["Risk_Tier"] == tier]
        arr = float(sub["Total_ARR"].sum())
        sum_rows.append(
            {
                "Risk_Tier": tier,
                "Deal_Count": int(len(sub)),
                "Open_ARR": round(arr, 2),
                "Share_of_Open_ARR_Pct": round(100.0 * arr / total_open_arr, 1),
                "Weighted_ARR": round(float(sub["Weighted_ARR"].sum()), 2),
            }
        )
    return deal_cols, pd.DataFrame(sum_rows)


def build_franchise_rollup(
    accounts: pd.DataFrame,
    opps: pd.DataFrame,
) -> pd.DataFrame:
    """Roll up multi-unit franchise parent + child account trees across contracts & pipeline."""
    if accounts.empty:
        return pd.DataFrame()

    accts = accounts.copy()
    accts["Root_Id"] = np.where(accts["ParentId"].notna(), accts["ParentId"], accts["Id"])

    # Identify roots that actually have >= 1 child account
    child_counts = accts[accts["ParentId"].notna()].groupby("ParentId")["Id"].count()
    franchise_roots = set(child_counts.index.tolist())
    if not franchise_roots:
        return pd.DataFrame()

    # Extract active Contract ARR from nested Contracts subquery on each Account
    def _active_contract_arr(subq: Any) -> float:
        if not isinstance(subq, dict):
            return 0.0
        total = 0.0
        for rec in subq.get("records", []):
            if rec.get("Synthetic_Status__c") in ("Activated", "Renewed") or rec.get("Status") == "Activated":
                total += float(rec.get("Contract_ARR__c") or 0.0)
        return total

    accts["Active_Contract_ARR"] = accts["Contracts"].apply(_active_contract_arr) if "Contracts" in accts.columns else 0.0
    accts["Locations"] = _num_col(accts, "Location_Count__c").astype(int)

    opp_df = opps.copy()
    opp_df["Total_ARR"] = _num_col(opp_df, "Total_ARR__c")
    acct_to_root = dict(zip(accts["Id"], accts["Root_Id"]))
    opp_df["Root_Id"] = opp_df["AccountId"].map(acct_to_root)

    won_by_root = opp_df[opp_df["IsWon"] == True].groupby("Root_Id")["Total_ARR"].sum().to_dict()  # noqa: E712
    open_by_root = opp_df[opp_df["IsClosed"] == False].groupby("Root_Id")["Total_ARR"].sum().to_dict()  # noqa: E712

    rows: list[dict[str, Any]] = []
    for root_id in sorted(franchise_roots):
        tree = accts[accts["Root_Id"] == root_id]
        parent_row = tree[tree["Id"] == root_id]
        parent_name = str(parent_row.iloc[0]["Name"]) if len(parent_row) else str(tree.iloc[0]["Name"])
        segment = str(parent_row.iloc[0].get("Segment__c", "")) if len(parent_row) else ""
        cuisine = str(parent_row.iloc[0].get("Cuisine_Type__c", "")) if len(parent_row) else ""
        child_cnt = int((tree["ParentId"] == root_id).sum())

        rows.append(
            {
                "Franchise_Parent": parent_name,
                "Segment": segment,
                "Cuisine_Type": cuisine,
                "Child_Accounts": child_cnt,
                "Total_Locations": int(tree["Locations"].sum()),
                "Active_Contract_ARR": round(float(tree["Active_Contract_ARR"].sum()), 2),
                "Historical_Won_ARR": round(float(won_by_root.get(root_id, 0.0)), 2),
                "Open_Pipeline_ARR": round(float(open_by_root.get(root_id, 0.0)), 2),
            }
        )

    return pd.DataFrame(rows).sort_values("Historical_Won_ARR", ascending=False).reset_index(drop=True)


def build_cross_sell_whitespace(
    accounts: pd.DataFrame,
    won_olis: pd.DataFrame,
    products: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute Account x Product Pillar whitespace TAM and ranked target accounts with buyer contacts."""
    if accounts.empty or won_olis.empty or products.empty:
        return pd.DataFrame(), pd.DataFrame()

    # Focus on recurring SaaS/FinTech pillars present in Product2
    all_pillars = sorted(
        p for p in products["Product_Pillar__c"].dropna().unique().tolist() if str(p).strip()
    )
    if not all_pillars:
        return pd.DataFrame(), pd.DataFrame()

    # Customer accounts (have at least 1 won OLI or Customer status)
    oli = won_olis.copy()
    oli["Total_ARR"] = _num_col(oli, "Total_ARR__c")
    oli["Pillar"] = _str_col(oli, "Product2.Product_Pillar__c")
    oli["Segment"] = _str_col(oli, "Opportunity.Segment__c", "Mid-Market")

    # Peer median ARR per (Segment, Pillar) among accounts that bought that pillar
    acct_pillar_arr = (
        oli.groupby(["Opportunity.AccountId", "Segment", "Pillar"], as_index=False)["Total_ARR"].sum()
    )
    seg_pillar_median = (
        acct_pillar_arr.groupby(["Segment", "Pillar"])["Total_ARR"].median().to_dict()
    )
    global_pillar_median = (
        acct_pillar_arr.groupby("Pillar")["Total_ARR"].median().to_dict()
    )

    owned_by_acct: dict[str, set[str]] = {}
    won_arr_by_acct: dict[str, float] = {}
    for aid, grp in acct_pillar_arr.groupby("Opportunity.AccountId"):
        owned_by_acct[str(aid)] = set(grp["Pillar"].tolist())
        won_arr_by_acct[str(aid)] = float(grp["Total_ARR"].sum())

    # Active customer accounts from Account pull (with Primary Contact from subquery)
    cust_accts = accounts[
        (accounts["Account_Status__c"] == "Customer") | (accounts["Id"].isin(owned_by_acct))
    ].copy()

    def _primary_contact(subq: Any) -> tuple[str, str, str]:
        if not isinstance(subq, dict):
            return "", "", ""
        recs = subq.get("records", [])
        if not recs:
            return "", "", ""
        c = recs[0]
        return str(c.get("Name") or ""), str(c.get("Title") or ""), str(c.get("Email") or "")

    pillar_gaps: list[dict[str, Any]] = []
    target_rows: list[dict[str, Any]] = []

    for _, a in cust_accts.iterrows():
        aid = str(a["Id"])
        seg = str(a.get("Segment__c") or "Mid-Market")
        owned = owned_by_acct.get(aid, set())
        missing = [p for p in all_pillars if p not in owned]
        if not missing:
            continue

        est_upside = 0.0
        for p in missing:
            est = float(seg_pillar_median.get((seg, p), global_pillar_median.get(p, 15_000.0)))
            est_upside += est
            pillar_gaps.append({"Product_Pillar": p, "AccountId": aid, "Est_Whitespace_ARR": est})

        cname, ctitle, cemail = _primary_contact(a.get("Contacts"))
        target_rows.append(
            {
                "Account_Name": str(a["Name"]),
                "Segment": seg,
                "Cuisine_Type": str(a.get("Cuisine_Type__c") or ""),
                "Locations": int(a.get("Location_Count__c") or 0),
                "Current_Won_ARR": round(won_arr_by_acct.get(aid, 0.0), 2),
                "Pillars_Owned": len(owned),
                "Missing_Pillars": ", ".join(missing),
                "Est_Cross_Sell_TAM": round(est_upside, 2),
                "Primary_Contact": cname,
                "Contact_Title": ctitle,
                "Contact_Email": cemail,
            }
        )

    gap_df = pd.DataFrame(pillar_gaps)
    if not gap_df.empty:
        ws_by_pillar = (
            gap_df.groupby("Product_Pillar", as_index=False)
            .agg(
                Whitespace_Accounts=("AccountId", "nunique"),
                Est_Whitespace_TAM=("Est_Whitespace_ARR", "sum"),
            )
            .sort_values("Est_Whitespace_TAM", ascending=False)
            .reset_index(drop=True)
        )
        ws_by_pillar["Est_Whitespace_TAM"] = ws_by_pillar["Est_Whitespace_TAM"].round(2)
    else:
        ws_by_pillar = pd.DataFrame()

    targets_df = (
        pd.DataFrame(target_rows)
        .sort_values("Est_Cross_Sell_TAM", ascending=False)
        .reset_index(drop=True)
    )
    return ws_by_pillar, targets_df


def run_revops_analysis(
    sf: Any,
    as_of_date: date | None = None,
) -> RevOpsAnalysisBundle:
    """Execute 4 chained SOQL queries and build the full RevOps analytical bundle."""
    as_of = as_of_date or date.today()

    raw_opps = query_to_df(sf, SOQL_OPPORTUNITIES)
    raw_olis = query_to_df(sf, SOQL_WON_LINE_ITEMS)
    raw_accts = query_to_df(sf, SOQL_ACCOUNTS_WITH_CONTACTS_AND_CONTRACTS)
    raw_prods = query_to_df(sf, SOQL_PRODUCTS)

    arr_seg_type = build_arr_by_segment_type(raw_opps)
    qtr_bookings = build_bookings_by_quarter(raw_opps)
    pillar_mix = build_product_pillar_mix(raw_olis)
    pipe_vel, vel_levers, open_by_stage = build_pipeline_velocity_and_levers(raw_opps)
    hygiene_deals, hygiene_sum = build_open_pipeline_hygiene(raw_opps, as_of_date=as_of)
    franchise_df = build_franchise_rollup(raw_accts, raw_opps)
    ws_pillar, ws_targets = build_cross_sell_whitespace(raw_accts, raw_olis, raw_prods)

    # Headline KPIs & zero-variance tie-outs
    won_opps = raw_opps[raw_opps["IsWon"] == True]  # noqa: E712
    closed_opps = raw_opps[raw_opps["IsClosed"] == True]  # noqa: E712
    open_opps = raw_opps[raw_opps["IsClosed"] == False]  # noqa: E712

    total_won_arr = float(_num_col(won_opps, "Total_ARR__c").sum())
    component_arr = float(
        _num_col(won_opps, "New_ARR__c").sum()
        + _num_col(won_opps, "Expansion_ARR__c").sum()
        + _num_col(won_opps, "Renewal_ARR__c").sum()
    )
    won_tcv_opps = float(_num_col(won_opps, "Amount").sum())
    won_tcv_olis = float(_num_col(raw_olis, "TotalPrice").sum())

    open_pipe_arr = float(_num_col(open_opps, "Total_ARR__c").sum())
    weighted_pipe_arr = float(
        (_num_col(open_opps, "Total_ARR__c") * _num_col(open_opps, "Probability") / 100.0).sum()
    )
    at_risk_arr = (
        float(hygiene_sum.loc[hygiene_sum["Risk_Tier"] == "At Risk", "Open_ARR"].sum())
        if not hygiene_sum.empty
        else 0.0
    )
    total_qtr_velocity = float(pipe_vel["Velocity_ARR_Per_Quarter"].sum()) if not pipe_vel.empty else 0.0
    total_ws_tam = float(ws_pillar["Est_Whitespace_TAM"].sum()) if not ws_pillar.empty else 0.0

    kpis = {
        "total_won_arr": round(total_won_arr, 2),
        "won_deals": int(len(won_opps)),
        "blended_win_rate_pct": round(100.0 * len(won_opps) / max(1, len(closed_opps)), 1),
        "open_pipeline_arr": round(open_pipe_arr, 2),
        "weighted_pipeline_arr": round(weighted_pipe_arr, 2),
        "open_deals": int(len(open_opps)),
        "quarterly_velocity_arr": round(total_qtr_velocity, 2),
        "at_risk_pipeline_arr": round(at_risk_arr, 2),
        "at_risk_pipeline_pct": round(100.0 * at_risk_arr / max(1.0, open_pipe_arr), 1),
        "cross_sell_whitespace_tam": round(total_ws_tam, 2),
        "franchise_groups": int(len(franchise_df)),
        "customer_accounts": int(len(ws_targets)),
    }

    reconciliation = {
        "arr_component_variance": round(total_won_arr - component_arr, 2),
        "opp_vs_oli_tcv_variance": round(won_tcv_opps - won_tcv_olis, 2),
        "all_passed": abs(total_won_arr - component_arr) < 1.0 and abs(won_tcv_opps - won_tcv_olis) < 1.0,
    }

    return RevOpsAnalysisBundle(
        instance_url=f"https://{getattr(sf, 'sf_instance', 'salesforce')}",
        as_of_date=as_of,
        api_calls=4,
        raw_opportunities=raw_opps,
        raw_won_olis=raw_olis,
        raw_accounts=raw_accts,
        raw_products=raw_prods,
        arr_by_segment_type=arr_seg_type,
        bookings_by_quarter=qtr_bookings,
        product_pillar_mix=pillar_mix,
        pipeline_velocity=pipe_vel,
        velocity_levers=vel_levers,
        open_pipeline_by_stage=open_by_stage,
        open_pipeline_hygiene=hygiene_deals,
        hygiene_summary=hygiene_sum,
        franchise_rollup=franchise_df,
        whitespace_by_pillar=ws_pillar,
        whitespace_targets=ws_targets,
        kpis=kpis,
        reconciliation=reconciliation,
    )
