"""Core CRM lifecycle simulation engine.

Simulates:
1. Legacy Day-0 active customer base (Contracts & Subscriptions active on start_date)
2. Chronological Renewals, Mid-Term Expansions, and New Business Opportunities
   across start_date -> snapshot_date, with open pipeline extending through pipeline_horizon_date
3. Opportunity Line Items (OLIs) with realistic product baskets, pricing, and discounts
4. Event-driven SCD Type 2 Opportunity Line Item History (Stage, CloseDate, Push Count, ARR deltas)
5. Contracts & Subscriptions strictly reconciled to Closed-Won OLIs
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from synthetic_crm.config import SimulationConfig
from synthetic_crm.utils.calendar import (
    add_months,
    apply_hockey_stick_close_date,
    clamp_date,
    quarter_end,
    sample_dates_weighted,
)
from synthetic_crm.utils.ids import SalesforceIdGenerator

STAGES_OPEN = [
    "1-Prospecting",
    "2-Discovery",
    "3-Validation",
    "4-Proposal/Quote",
    "5-Negotiation",
]
STAGE_PROB = {
    "1-Prospecting": 10,
    "2-Discovery": 20,
    "3-Validation": 40,
    "4-Proposal/Quote": 65,
    "5-Negotiation": 85,
    "6-Closed Won": 100,
    "6-Closed Lost": 0,
}
STAGE_FORECAST = {
    "1-Prospecting": "Pipeline",
    "2-Discovery": "Pipeline",
    "3-Validation": "Best Case",
    "4-Proposal/Quote": "Best Case",
    "5-Negotiation": "Commit",
    "6-Closed Won": "Closed",
    "6-Closed Lost": "Omitted",
}

LEAD_SOURCES = [
    "Inbound Demo",
    "Organic Search",
    "Paid Search",
    "Trade Show (NRA)",
    "Partner / Referral",
    "Outbound BDR",
    "Webinar / Content",
]
LEAD_SOURCE_WEIGHTS = [0.22, 0.14, 0.14, 0.13, 0.11, 0.18, 0.08]
LEAD_SOURCE_WIN_MULT = {
    "Inbound Demo": 1.25,
    "Partner / Referral": 1.38,
    "Organic Search": 1.12,
    "Webinar / Content": 0.95,
    "Paid Search": 0.88,
    "Trade Show (NRA)": 0.78,
    "Outbound BDR": 0.72,
    None: 0.90,
}

CLOSED_LOST_REASONS = [
    "Price / Processing Rate",
    "Competitor - Toast",
    "Competitor - Square",
    "Competitor - Clover / SpotOn",
    "No Decision / Status Quo",
    "Timing / Renovation Delay",
    "Missing Feature / Integration",
    "Budget Freeze",
    "Champion Left",
]
CLOSED_LOST_WEIGHTS = [0.24, 0.18, 0.12, 0.09, 0.16, 0.08, 0.06, 0.04, 0.03]

NEXT_STEPS_HEALTHY = [
    "Schedule technical POS & menu architecture review with SE",
    "Send redlined MSA and payment processing schedule to CFO",
    "Complete live kitchen KDS demo with Regional GM",
    "Finalize location rollout timeline and hardware quote",
    "Review ROI deck and processing statement comparison",
    "Confirm pilot store go-live dates with VP Operations",
    "Align on multi-year volume discount approval with Deal Desk",
    "Walk through NetSuite / R365 accounting integration requirements",
    "Executive sponsor alignment call scheduled for next Tuesday",
    "Review renewal uplift terms and cross-sell Loyalty add-on",
]
NEXT_STEPS_STALE = [
    "TBD",
    "Follow up next week",
    "Check in",
    "Waiting on prospect",
    "Sent email",
]


@dataclass
class LifecycleResult:
    accounts_df: pd.DataFrame
    opportunities_df: pd.DataFrame
    olis_df: pd.DataFrame
    oli_history_df: pd.DataFrame
    contracts_df: pd.DataFrame
    subscriptions_df: pd.DataFrame


def _qty_for_product(
    pricing_model: str,
    locations: int,
    employees: int,
    rng: np.random.Generator,
) -> int:
    if pricing_model == "Per Location" or pricing_model == "Tiered GMV":
        return max(1, int(locations))
    if pricing_model == "Per Device":
        return max(1, int(locations * rng.integers(2, 5)))
    if pricing_model == "Per Employee":
        return max(5, int(employees))
    return 1  # Flat


def _build_product_cache(products_df: pd.DataFrame) -> dict[tuple[str, str, bool], list[dict]]:
    """Pre-index eligible non-core products by (segment, cuisine, recurring_only) for fast sampling."""
    from synthetic_crm.generators.accounts_contacts import CUISINES

    cache: dict[tuple[str, str, bool], list[dict]] = {}
    for seg in ("SMB", "Mid-Market", "Enterprise"):
        seg_mask = products_df["target_segments"].str.contains(seg, regex=False)
        for cuisine in CUISINES:
            c_mask = (products_df["applicable_cuisines"] == "All") | (
                products_df["applicable_cuisines"].str.contains(cuisine, regex=False)
            )
            for rec_only in (True, False):
                if rec_only:
                    m = (
                        seg_mask
                        & c_mask
                        & products_df["is_recurring"]
                        & (~products_df["product_code"].str.startswith("POS-CORE-"))
                        & (~products_df["product_code"].str.startswith("PAY-CP-"))
                    )
                else:
                    m = seg_mask & c_mask & (~products_df["is_recurring"])
                cache[(seg, cuisine, rec_only)] = products_df.loc[m].to_dict("records")
    return cache


def _pick_landing_basket(
    products_by_code: dict[str, dict],
    product_cache: dict[tuple[str, str, bool], list[dict]],
    segment: str,
    cuisine: str,
    as_of: date,
    rng: np.random.Generator,
    include_onetime: bool = True,
) -> list[dict]:
    """Select realistic initial landing basket: Core POS + Payments + 0..2 add-ons (+ optional HW/PS)."""
    chosen: list[dict] = []
    chosen_ids: set[str] = set()

    # 1. Core POS tier
    if segment == "SMB":
        pos_code = "POS-CORE-STR" if rng.random() < 0.60 else "POS-CORE-PRO"
    elif segment == "Mid-Market":
        pos_code = "POS-CORE-PRO" if rng.random() < 0.58 else "POS-CORE-ENT"
    else:
        pos_code = "POS-CORE-ENT"
    p_pos = products_by_code[pos_code]
    chosen.append(p_pos)
    chosen_ids.add(p_pos["product_id"])

    # 2. Card-Present Payments (90% attach at land — Toast-style fintech core)
    if rng.random() < 0.90:
        pay_code = {"SMB": "PAY-CP-SMB", "Mid-Market": "PAY-CP-MM", "Enterprise": "PAY-CP-ENT"}[segment]
        p_pay = products_by_code[pay_code]
        chosen.append(p_pay)
        chosen_ids.add(p_pay["product_id"])

    # 3. Additional recurring SaaS modules (attach rate rises subtly 2024 -> 2026 for ASP mix storyline!)
    year_attach_bump = {2022: 0.0, 2023: 0.04, 2024: 0.08, 2025: 0.22, 2026: 0.38}.get(as_of.year, 0.32)
    base_extra = {"SMB": 0.32, "Mid-Market": 0.65, "Enterprise": 0.95}[segment] + year_attach_bump
    n_extra = int(np.clip(rng.poisson(base_extra), 0, 2))

    if n_extra > 0:
        pool = [
            p for p in product_cache[(segment, cuisine, True)]
            if p["launch_date"] <= as_of and p["product_id"] not in chosen_ids
        ]
        if pool:
            k = min(n_extra, len(pool))
            weights = np.array([p["attach_weight"] for p in pool], dtype=float)
            weights = weights / weights.sum()
            picks = rng.choice(len(pool), size=k, replace=False, p=weights)
            for idx in picks:
                rec = pool[int(idx)]
                chosen.append(rec)
                chosen_ids.add(rec["product_id"])

    # 4. Optional Hardware or Implementation One-Time line (~20% of new business opps)
    if include_onetime and rng.random() < 0.20:
        ot_pool = [
            p for p in product_cache[(segment, cuisine, False)]
            if p["launch_date"] <= as_of and p["product_id"] not in chosen_ids
        ]
        if ot_pool:
            weights = np.array([p["attach_weight"] for p in ot_pool], dtype=float)
            weights = weights / weights.sum()
            rec = ot_pool[int(rng.choice(len(ot_pool), p=weights))]
            chosen.append(rec)

    return chosen


def _pick_expansion_products(
    product_cache: dict[tuple[str, str, bool], list[dict]],
    segment: str,
    cuisine: str,
    as_of: date,
    owned_product_ids: set[str],
    rng: np.random.Generator,
) -> list[dict]:
    """Select 1..2 unowned recurring products for an Expansion/Cross-Sell opp."""
    pool = [
        p for p in product_cache[(segment, cuisine, True)]
        if p["launch_date"] <= as_of and p["product_id"] not in owned_product_ids
    ]
    if not pool:
        return []

    k = min(int(rng.choice([1, 2], p=[0.55, 0.45])), len(pool))
    weights = np.array([p["attach_weight"] for p in pool], dtype=float)
    if as_of >= date(2026, 7, 15):
        for idx, p in enumerate(pool):
            if p["product_code"] in ("GST-UPS-AI", "BOH-WST-AI"):
                weights[idx] *= 3.2
    weights = weights / weights.sum()
    picks = rng.choice(len(pool), size=k, replace=False, p=weights)
    return [pool[int(idx)] for idx in picks]


def _discount_for_deal(
    cfg: SimulationConfig,
    segment: str,
    close_d: date,
    rng: np.random.Generator,
) -> float:
    sc = cfg.segments[segment]
    base = rng.normal(sc.avg_discount, 0.05)
    # End-of-quarter discounting jump (+4-7 pts in month 3 of quarter, last 2 weeks)
    qe = quarter_end(close_d)
    if (qe - close_d).days <= 16:
        base += rng.uniform(0.03, 0.07)
    return round(float(np.clip(base, 0.0, sc.max_discount)), 4)


def _build_opp_and_oli_history(
    opp_id: str,
    account_id: str,
    owner_id: str,
    opp_type: str,
    segment: str,
    created_date: date,
    final_close_date: date,
    is_closed: bool,
    is_won: bool,
    final_stage: str,
    final_olis: list[dict],
    cfg: SimulationConfig,
    rng: np.random.Generator,
    id_gen: SalesforceIdGenerator,
) -> tuple[list[dict], int, date]:
    """Generate chronological SCD Type 2 opportunity_line_item_history for an opp.

    Returns:
      - history_rows: list of dicts
      - push_count: total close-date pushes on the opportunity
      - initial_close_date: initial forecasted close date at creation
    """
    snap = cfg.dates.snapshot_date
    horizon_date = min(final_close_date, snap) if is_closed else snap
    if horizon_date < created_date:
        horizon_date = created_date

    # Determine whether this opp has excessive push counts (hygiene imperfection!)
    excessive_push = rng.random() < cfg.hygiene.excessive_push_rate
    if excessive_push:
        n_pushes = int(rng.integers(3, 8))
    else:
        n_pushes = int(rng.choice([0, 1, 2], p=[0.52, 0.34, 0.14]))

    # Pull-ins (~18% of won or active late-stage deals pulled earlier from a future quarter/month!)
    has_pull_in = (is_won or (not is_closed)) and (not excessive_push) and (n_pushes == 0) and (rng.random() < 0.18)

    # Reconstruct initial close date backwards from final_close_date
    push_deltas = [int(rng.integers(14, 48)) for _ in range(n_pushes)]
    pull_delta = int(rng.integers(25, 70)) if has_pull_in else 0
    net_shift = sum(push_deltas) - pull_delta
    initial_close = final_close_date - timedelta(days=net_shift)
    if initial_close < created_date + timedelta(days=7):
        initial_close = created_date + timedelta(days=int(rng.integers(14, 45)))
        # Recompute deltas cleanly so final close date is exact
        if final_close_date > initial_close and n_pushes > 0:
            total_gap = (final_close_date - initial_close).days
            push_deltas = []
            rem = total_gap
            for p_i in range(n_pushes):
                if p_i == n_pushes - 1:
                    push_deltas.append(max(1, rem))
                else:
                    step = max(1, int(rem / (n_pushes - p_i) * rng.uniform(0.6, 1.3)))
                    step = min(step, max(1, rem - (n_pushes - p_i - 1)))
                    push_deltas.append(step)
                    rem -= step
            has_pull_in = False
        else:
            n_pushes = 0
            push_deltas = []
            has_pull_in = False
            initial_close = final_close_date

    # Determine stage path (with ~12% stage skipping hygiene defect)
    skip_stages = rng.random() < cfg.hygiene.stage_skip_rate
    if is_closed and is_won:
        full_path = STAGES_OPEN + ["6-Closed Won"]
        if skip_stages:
            stage_path = ["1-Prospecting", "3-Validation", "6-Closed Won"]
        else:
            stage_path = full_path
    elif is_closed and not is_won:
        max_open_idx = int(rng.choice([1, 2, 3, 4], p=[0.28, 0.32, 0.25, 0.15]))
        if skip_stages and max_open_idx >= 2:
            stage_path = ["1-Prospecting", STAGES_OPEN[max_open_idx], "6-Closed Lost"]
        else:
            stage_path = STAGES_OPEN[: max_open_idx + 1] + ["6-Closed Lost"]
    else:
        target_idx = STAGES_OPEN.index(final_stage)
        if skip_stages and target_idx >= 2:
            stage_path = ["1-Prospecting", final_stage]
        else:
            stage_path = STAGES_OPEN[: target_idx + 1]

    # Build event timeline across [created_date, horizon_date]
    span_days = max(0, (horizon_date - created_date).days)
    # List of non-creation intermediate events: tuples of (event_kind, payload)
    mid_events: list[tuple[str, Any]] = []
    for st in stage_path[1 : (-1 if is_closed else len(stage_path))]:
        mid_events.append(("stage", st))
    for pd_days in push_deltas:
        mid_events.append(("push", pd_days))
    if has_pull_in:
        mid_events.append(("pull", pull_delta))

    # Optional ARR revision event (~38% of opps revise scope/discount during cycle)
    has_arr_rev = (span_days >= 12) and (len(final_olis) > 0) and (rng.random() < 0.38)
    arr_rev_factor = 1.0
    if has_arr_rev:
        # Either upward revision (initial was 0.78..0.93x final) or downward (initial was 1.08..1.28x final)
        if rng.random() < 0.46:
            arr_rev_factor = float(rng.uniform(0.76, 0.92))  # Initial lower -> ARR Increase
        else:
            arr_rev_factor = float(rng.uniform(1.08, 1.28))  # Initial higher -> ARR Decrease
        mid_events.append(("arr_rev", arr_rev_factor))

    # Interleave push/pull/arr_rev among stage transitions realistically while preserving stage order
    # Assign strictly increasing distinct dates in (created_date, horizon_date)
    n_mid = len(mid_events)
    if span_days <= 1 or n_mid == 0:
        mid_events = []
        event_dates: list[date] = []
    else:
        max_distinct = min(n_mid, span_days - 1) if is_closed else min(n_mid, span_days)
        if max_distinct < n_mid:
            # Keep stage changes prioritized, trim excess pushes if span too short
            stage_ev = [e for e in mid_events if e[0] == "stage"]
            other_ev = [e for e in mid_events if e[0] != "stage"]
            mid_events = (stage_ev + other_ev)[:max_distinct]
            n_mid = len(mid_events)

        high_bound = span_days if is_closed else span_days + 1
        if high_bound <= 1 or n_mid == 0:
            mid_events = []
            event_dates = []
        else:
            chosen_offsets = sorted(
                int(x) for x in rng.choice(np.arange(1, high_bound), size=n_mid, replace=False)
            )
            event_dates = [created_date + timedelta(days=o) for o in chosen_offsets]

    # Recompute exact push count & initial_close based on kept events
    kept_pushes = [e[1] for e in mid_events if e[0] == "push"]
    kept_pulls = [e[1] for e in mid_events if e[0] == "pull"]
    kept_arr_rev = [e[1] for e in mid_events if e[0] == "arr_rev"]
    actual_push_count = len(kept_pushes)
    cur_close = final_close_date - timedelta(days=sum(kept_pushes) - sum(kept_pulls))
    if cur_close < created_date:
        cur_close = created_date + timedelta(days=14)
    initial_close = cur_close

    # Determine initial ARR multiplier for lines before arr_rev event
    init_mult = kept_arr_rev[0] if kept_arr_rev else 1.0

    # Order mid_events so stage changes remain monotonically ordered while other events interleave
    stage_queue = [e for e in mid_events if e[0] == "stage"]
    other_queue = [e for e in mid_events if e[0] != "stage"]
    rng.shuffle(other_queue)
    ordered_events: list[tuple[str, Any]] = []
    s_i, o_i = 0, 0
    for _ in range(len(mid_events)):
        rem_s = len(stage_queue) - s_i
        rem_o = len(other_queue) - o_i
        if rem_s > 0 and (rem_o == 0 or rng.random() < rem_s / (rem_s + rem_o)):
            ordered_events.append(stage_queue[s_i])
            s_i += 1
        else:
            ordered_events.append(other_queue[o_i])
            o_i += 1

    # Emit SCD Type 2 rows for each OLI in final_olis
    history_rows: list[dict] = []
    for oli in final_olis:
        oli_id = oli["opportunity_line_item_id"]
        prod_id = oli["product_id"]
        final_new = float(oli["new_arr"])
        final_exp = float(oli["expansion_arr"])
        final_ren = float(oli["renewal_arr"])
        final_tot = float(oli["total_arr"])
        final_ot = float(oli["one_time_amount"])
        final_qty = int(oli["quantity"])
        final_disc = float(oli["discount_pct"])

        cur_stage = stage_path[0]
        cur_cd = initial_close
        cur_push = 0
        cur_new = round(final_new * init_mult, 2)
        cur_exp = round(final_exp * init_mult, 2)
        cur_ren = round(final_ren * init_mult, 2)
        cur_tot = round(cur_new + cur_exp + cur_ren, 2)
        cur_disc = round(float(np.clip(final_disc - (0.04 if init_mult > 1.0 else -0.02), 0.0, 0.50)), 4)

        oli_snapshots: list[dict] = [
            {
                "history_id": id_gen.next_id("opportunity_line_item_history"),
                "opportunity_line_item_id": oli_id,
                "opportunity_id": opp_id,
                "account_id": account_id,
                "product_id": prod_id,
                "owner_id": owner_id,
                "opportunity_type": opp_type,
                "segment": segment,
                "event_date": created_date,
                "valid_from": created_date,
                "valid_to": None,
                "is_current": False,
                "change_type": "Created",
                "stage_name": cur_stage,
                "old_stage_name": None,
                "close_date": cur_cd,
                "old_close_date": None,
                "push_count": 0,
                "new_arr": cur_new,
                "expansion_arr": cur_exp,
                "renewal_arr": cur_ren,
                "total_arr": cur_tot,
                "old_total_arr": 0.0,
                "arr_delta": cur_tot,
                "one_time_amount": final_ot,
                "quantity": final_qty,
                "discount_pct": cur_disc,
                "is_closed": False,
                "is_won": False,
                "is_active_line": True,
            }
        ]

        for ev_date, (ev_kind, payload) in zip(event_dates, ordered_events):
            old_stage = cur_stage
            old_cd = cur_cd
            old_tot = cur_tot
            if ev_kind == "stage":
                cur_stage = str(payload)
                ctype = "Stage Change"
            elif ev_kind == "push":
                cur_cd = cur_cd + timedelta(days=int(payload))
                cur_push += 1
                ctype = "CloseDate Push"
            elif ev_kind == "pull":
                cur_cd = cur_cd - timedelta(days=int(payload))
                ctype = "CloseDate Pull-In"
            elif ev_kind == "arr_rev":
                cur_new = final_new
                cur_exp = final_exp
                cur_ren = final_ren
                cur_tot = final_tot
                cur_disc = final_disc
                ctype = "ARR Increase" if cur_tot >= old_tot else "ARR Decrease"
            else:
                continue

            oli_snapshots.append(
                {
                    "history_id": id_gen.next_id("opportunity_line_item_history"),
                    "opportunity_line_item_id": oli_id,
                    "opportunity_id": opp_id,
                    "account_id": account_id,
                    "product_id": prod_id,
                    "owner_id": owner_id,
                    "opportunity_type": opp_type,
                    "segment": segment,
                    "event_date": ev_date,
                    "valid_from": ev_date,
                    "valid_to": None,
                    "is_current": False,
                    "change_type": ctype,
                    "stage_name": cur_stage,
                    "old_stage_name": old_stage if ev_kind == "stage" else None,
                    "close_date": cur_cd,
                    "old_close_date": old_cd if ev_kind in ("push", "pull") else None,
                    "push_count": cur_push,
                    "new_arr": cur_new,
                    "expansion_arr": cur_exp,
                    "renewal_arr": cur_ren,
                    "total_arr": cur_tot,
                    "old_total_arr": old_tot,
                    "arr_delta": round(cur_tot - old_tot, 2),
                    "one_time_amount": final_ot,
                    "quantity": final_qty,
                    "discount_pct": cur_disc,
                    "is_closed": False,
                    "is_won": False,
                    "is_active_line": True,
                }
            )

        # Ensure final open or closed row matches final OLI exact state
        if is_closed:
            old_stage = cur_stage
            old_cd = cur_cd
            old_tot = cur_tot
            cur_stage = "6-Closed Won" if is_won else "6-Closed Lost"
            cur_cd = final_close_date
            cur_new = final_new
            cur_exp = final_exp
            cur_ren = final_ren
            cur_tot = final_tot
            cur_disc = final_disc
            oli_snapshots.append(
                {
                    "history_id": id_gen.next_id("opportunity_line_item_history"),
                    "opportunity_line_item_id": oli_id,
                    "opportunity_id": opp_id,
                    "account_id": account_id,
                    "product_id": prod_id,
                    "owner_id": owner_id,
                    "opportunity_type": opp_type,
                    "segment": segment,
                    "event_date": horizon_date,
                    "valid_from": horizon_date,
                    "valid_to": None,
                    "is_current": True,
                    "change_type": "Closed Won" if is_won else "Closed Lost",
                    "stage_name": cur_stage,
                    "old_stage_name": old_stage,
                    "close_date": cur_cd,
                    "old_close_date": old_cd if old_cd != cur_cd else None,
                    "push_count": cur_push,
                    "new_arr": cur_new,
                    "expansion_arr": cur_exp,
                    "renewal_arr": cur_ren,
                    "total_arr": cur_tot,
                    "old_total_arr": old_tot,
                    "arr_delta": round(cur_tot - old_tot, 2),
                    "one_time_amount": final_ot,
                    "quantity": final_qty,
                    "discount_pct": cur_disc,
                    "is_closed": True,
                    "is_won": is_won,
                    "is_active_line": True,
                }
            )
        else:
            # Make sure the last open snapshot matches exact final_stage, final_close_date, final ARR
            last = oli_snapshots[-1]
            last["stage_name"] = final_stage
            last["close_date"] = final_close_date
            last["new_arr"] = final_new
            last["expansion_arr"] = final_exp
            last["renewal_arr"] = final_ren
            last["total_arr"] = final_tot
            last["discount_pct"] = final_disc
            last["is_current"] = True

        # Stitch valid_to cleanly so valid_from <= D AND (valid_to IS NULL OR valid_to > D)
        # returns at most ONE row per OLI on any date D
        for idx in range(len(oli_snapshots) - 1):
            oli_snapshots[idx]["valid_to"] = oli_snapshots[idx + 1]["valid_from"]
            oli_snapshots[idx]["is_current"] = False
        oli_snapshots[-1]["valid_to"] = None
        oli_snapshots[-1]["is_current"] = True

        history_rows.extend(oli_snapshots)

    return history_rows, actual_push_count, initial_close


def simulate_crm_lifecycle(
    cfg: SimulationConfig,
    users_df: pd.DataFrame,
    products_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    contacts_df: pd.DataFrame,
    rng: np.random.Generator,
    id_gen: SalesforceIdGenerator,
) -> LifecycleResult:
    """Run the complete 3-year SaaS CRM + CPQ lifecycle simulation."""
    start = cfg.dates.start_date
    snap = cfg.dates.snapshot_date
    pipe_horizon = cfg.dates.pipeline_horizon_date
    legacy_earliest = cfg.dates.legacy_earliest_date

    accounts_df = accounts_df.copy()
    products_by_code = {row["product_code"]: row.to_dict() for _, row in products_df.iterrows()}
    products_by_id = {row["product_id"]: row.to_dict() for _, row in products_df.iterrows()}
    product_cache = _build_product_cache(products_df)

    # Primary contact per account
    primary_contact_map = (
        contacts_df[contacts_df["is_primary_contact"]]
        .set_index("account_id")["contact_id"]
        .to_dict()
    )

    # User lookup pools + performance multipliers
    user_perf = users_df.set_index("user_id")["performance_multiplier"].to_dict()
    user_ramp_end = users_df.set_index("user_id")["ramp_end_date"].to_dict()
    active_aes_by_seg = {
        seg: users_df.loc[
            (users_df["role"] == "Account Executive") & (users_df["segment"] == seg) & users_df["is_active"],
            "user_id",
        ].tolist()
        for seg in cfg.segments
    }
    active_ams_by_seg = {
        seg: users_df.loc[
            (users_df["role"] == "Account Manager") & (users_df["segment"] == seg) & users_df["is_active"],
            "user_id",
        ].tolist()
        for seg in cfg.segments
    }
    inactive_reps = users_df.loc[
        users_df["role"].isin(["Account Executive", "Account Manager"]) & (~users_df["is_active"]),
        "user_id",
    ].tolist()

    # Output accumulators
    opp_rows: list[dict] = []
    oli_rows: list[dict] = []
    history_rows: list[dict] = []
    contract_rows: list[dict] = []
    sub_rows: list[dict] = []

    # Account state tracker keyed by account_id
    acc_records = accounts_df.set_index("account_id").to_dict("index")
    all_acc_ids = list(acc_records.keys())

    # Split accounts into Legacy Active Customers (Day-0 ARR base) vs Prospects on start_date
    rng_perm = rng.permutation(len(all_acc_ids))
    n_legacy = min(cfg.scale.legacy_active_customers, len(all_acc_ids))
    legacy_ids = [all_acc_ids[int(i)] for i in rng_perm[:n_legacy]]
    prospect_ids = [all_acc_ids[int(i)] for i in rng_perm[n_legacy:]]

    # Track active contracts to schedule renewals & expansions
    # contract_state: contract_id -> dict(account_id, start_date, end_date, term_months, subs=[...])
    active_contracts_queue: list[dict] = []
    # Track account active subscriptions for expansion & renewal processing
    account_active_subs: dict[str, list[dict]] = {}

    def _pick_owner(seg: str, opp_type: str, fallback_owner: str) -> str:
        if inactive_reps and rng.random() < cfg.hygiene.inactive_owner_rate:
            return inactive_reps[int(rng.integers(0, len(inactive_reps)))]
        pool = active_aes_by_seg[seg] if opp_type == "New Business" else active_ams_by_seg[seg]
        if not pool:
            return fallback_owner
        return pool[int(rng.integers(0, len(pool)))]

    def _next_step_text(is_closed: bool) -> str | None:
        if is_closed:
            return None
        r = rng.random()
        if r < cfg.hygiene.missing_next_step_rate:
            return None
        if r < cfg.hygiene.missing_next_step_rate + cfg.hygiene.stale_next_step_rate:
            return NEXT_STEPS_STALE[int(rng.integers(0, len(NEXT_STEPS_STALE)))]
        return NEXT_STEPS_HEALTHY[int(rng.integers(0, len(NEXT_STEPS_HEALTHY)))]

    def _add_contract_and_subs(
        acc_id: str,
        start_d: date,
        term_months: int,
        originating_opp_id: str | None,
        prev_contract_id: str | None,
        items: list[dict],
        sub_type: str,
        owner_id: str,
        auto_renew: bool,
    ) -> dict:
        c_id = id_gen.next_id("contract")
        end_d = add_months(start_d, term_months) - timedelta(days=1)
        uplift = round(float(rng.choice([0.04, 0.06, 0.08], p=[0.30, 0.45, 0.25])), 4)
        total_arr = round(sum(float(it["arr"]) for it in items), 2)
        c_rec = {
            "contract_id": c_id,
            "account_id": acc_id,
            "originating_opportunity_id": originating_opp_id,
            "previous_contract_id": prev_contract_id,
            "renewal_opportunity_id": None,
            "owner_id": owner_id,
            "start_date": start_d,
            "end_date": end_d,
            "contract_term_months": term_months,
            "status": "Activated",
            "auto_renew": auto_renew,
            "annual_uplift_pct": uplift,
            "contract_arr": total_arr,
            "is_legacy": originating_opp_id is None,
        }
        contract_rows.append(c_rec)

        created_subs: list[dict] = []
        for it in items:
            s_id = id_gen.next_id("subscription")
            arr_val = round(float(it["arr"]), 2)
            s_rec = {
                "subscription_id": s_id,
                "contract_id": c_id,
                "account_id": acc_id,
                "product_id": it["product_id"],
                "originating_opportunity_id": originating_opp_id,
                "originating_oli_id": it.get("oli_id"),
                "renewed_from_subscription_id": it.get("renewed_from_sub_id"),
                "subscription_type": sub_type,
                "start_date": start_d,
                "end_date": end_d,
                "terminated_date": None,
                "status": "Active",
                "quantity": int(it["quantity"]),
                "list_price": float(it["list_price"]),
                "discount_pct": float(it["discount_pct"]),
                "net_unit_price": round(arr_val / max(1, int(it["quantity"])), 2),
                "arr": arr_val,
                "mrr": round(arr_val / 12.0, 2),
            }
            sub_rows.append(s_rec)
            created_subs.append(s_rec)

        account_active_subs[acc_id] = created_subs
        c_bundle = {
            "contract": c_rec,
            "subs": created_subs,
        }
        active_contracts_queue.append(c_bundle)
        return c_bundle

    # =========================================================================
    # PHASE 1: Seed Day-0 Legacy Active Customer Base (active on start_date)
    # =========================================================================
    for acc_id in legacy_ids:
        acc = acc_records[acc_id]
        seg = acc["segment"]
        sc = cfg.segments[seg]
        term = int(rng.choice(sc.term_choices, p=sc.term_weights))
        # Ensure contract is active on start_date (2023-01-01):
        # end_date in [2023-01-15, add_months(start_date, term)]
        max_lookback_days = max(30, term * 30 - 15)
        days_before_start = int(rng.integers(15, max_lookback_days))
        c_start = max(legacy_earliest, start - timedelta(days=days_before_start))
        # Initial customer date could be even earlier (1-2 years prior for vintage cohorts)
        vintage_back = int(rng.choice([0, 365, 730], p=[0.45, 0.35, 0.20]))
        init_cust_date = max(date(2020, 1, 1), c_start - timedelta(days=vintage_back))

        acc["account_status"] = "Customer"
        acc["initial_customer_date"] = init_cust_date
        acc["created_date"] = min(acc["created_date"], init_cust_date - timedelta(days=int(rng.integers(15, 75))))

        basket = _pick_landing_basket(
            products_by_code, product_cache, seg, acc["cuisine_type"], c_start, rng, include_onetime=False
        )
        disc = _discount_for_deal(cfg, seg, c_start, rng)
        sub_items = []
        for prod in basket:
            qty = _qty_for_product(prod["pricing_model"], acc["location_count"], acc["employee_count"], rng)
            arr_val = round(prod["list_price"] * qty * (1.0 - disc), 2)
            sub_items.append(
                {
                    "product_id": prod["product_id"],
                    "quantity": qty,
                    "list_price": prod["list_price"],
                    "discount_pct": disc,
                    "arr": arr_val,
                }
            )
        _add_contract_and_subs(
            acc_id=acc_id,
            start_d=c_start,
            term_months=term,
            originating_opp_id=None,
            prev_contract_id=None,
            items=sub_items,
            sub_type="New",
            owner_id=acc["owner_id"],
            auto_renew=rng.random() < 0.65,
        )

    # =========================================================================
    # PHASE 2: Generate New Business Opportunities (2023-01-01 -> 2025-12-05)
    # =========================================================================
    n_new_biz_opps = 7200
    nb_created_dates = sorted(sample_dates_weighted(rng, start, snap, n_new_biz_opps))

    # Map prospect accounts; once won, remove from prospect pool
    won_prospects: set[str] = set()
    prospect_idx_pool = list(prospect_ids)

    for created_d in nb_created_dates:
        # Pick a prospect not yet won
        acc_id = prospect_idx_pool[int(rng.integers(0, len(prospect_idx_pool)))]
        tries = 0
        while acc_id in won_prospects and tries < 8:
            acc_id = prospect_idx_pool[int(rng.integers(0, len(prospect_idx_pool)))]
            tries += 1
        if acc_id in won_prospects:
            continue

        acc = acc_records[acc_id]
        seg = acc["segment"]
        sc = cfg.segments[seg]
        owner_id = _pick_owner(seg, "New Business", acc["owner_id"])

        # Lead source (inject ~5% missing lead_source hygiene defect)
        if rng.random() < cfg.hygiene.missing_lead_source_rate:
            lead_source = None
        else:
            # May/June trade show surge
            if created_d.month in (5, 6) and rng.random() < 0.34:
                lead_source = "Trade Show (NRA)"
            else:
                lead_source = str(rng.choice(LEAD_SOURCES, p=LEAD_SOURCE_WEIGHTS))

        # Sales cycle length (longer for Enterprise -> pushes pipeline cleanly into 1H 2026!)
        cycle_days = int(np.clip(rng.normal(sc.sales_cycle_mean_days, sc.sales_cycle_std_days), 8, 240))
        # Ensure late-2025 Enterprise/MM deals realistically project into Q1-Q2 2026
        raw_close = created_d + timedelta(days=cycle_days)
        if raw_close > pipe_horizon:
            raw_close = pipe_horizon - timedelta(days=int(rng.integers(0, 45)))

        # Win probability calibrated to segment * lead_source * rep_perf * ramp * subtle macro trend
        perf = user_perf.get(owner_id, 1.0)
        ramp_mult = 0.72 if created_d < user_ramp_end.get(owner_id, date(2020, 1, 1)) else 1.0
        # Slight SMB win rate softening in 2026 vs Enterprise steady -> rich metric decomposition storyline
        macro_mult = 0.93 if (seg == "SMB" and created_d.year == 2026) else (1.05 if (seg == "Enterprise" and created_d.year == 2026) else 1.0)
        win_prob = float(
            np.clip(
                sc.new_biz_win_rate
                * LEAD_SOURCE_WIN_MULT.get(lead_source, 1.0)
                * (0.65 + 0.35 * perf)
                * ramp_mult
                * macro_mult,
                0.08,
                0.62,
            )
        )

        # Determine if Closed vs Open as of snapshot_date
        if raw_close <= snap:
            # ~15% of recent deals near snapshot stay Open with past-due CloseDate!
            if (snap - raw_close).days <= 75 and rng.random() < cfg.hygiene.past_due_close_date_rate:
                is_closed = False
                is_won = False
                final_close = raw_close  # Past-due open opp!
                final_stage = str(rng.choice(["2-Discovery", "3-Validation", "4-Proposal/Quote", "5-Negotiation"], p=[0.20, 0.32, 0.30, 0.18]))
            else:
                is_closed = True
                is_won = bool(rng.random() < win_prob)
                final_close = apply_hockey_stick_close_date(rng, raw_close, seg, is_won, snap)
                final_stage = "6-Closed Won" if is_won else "6-Closed Lost"
        else:
            is_closed = False
            is_won = False
            final_close = clamp_date(raw_close, snap + timedelta(days=1), pipe_horizon)
            # Stage correlates with progress toward close_date
            days_open = (snap - created_d).days
            progress = days_open / max(1, (final_close - created_d).days)
            if progress < 0.22:
                final_stage = "1-Prospecting"
            elif progress < 0.45:
                final_stage = "2-Discovery"
            elif progress < 0.68:
                final_stage = "3-Validation"
            elif progress < 0.85:
                final_stage = "4-Proposal/Quote"
            else:
                final_stage = "5-Negotiation"

        opp_id = id_gen.next_id("opportunity")
        term_months = int(rng.choice(sc.term_choices, p=sc.term_weights))
        disc = _discount_for_deal(cfg, seg, final_close, rng)

        # Hygiene defect: ~4% of early-stage open opps have zero OLIs yet
        zero_oli_defect = (
            (not is_closed)
            and (final_stage in ("1-Prospecting", "2-Discovery"))
            and (rng.random() < cfg.hygiene.early_stage_zero_oli_rate)
        )

        opp_olis: list[dict] = []
        if not zero_oli_defect:
            basket = _pick_landing_basket(
                products_by_code, product_cache, seg, acc["cuisine_type"], created_d, rng, include_onetime=True
            )
            for prod in basket:
                oli_id = id_gen.next_id("opportunity_line_item")
                qty = _qty_for_product(prod["pricing_model"], acc["location_count"], acc["employee_count"], rng)
                lp = float(prod["list_price"])
                net_unit = round(lp * (1.0 - disc), 2)
                if prod["is_recurring"]:
                    new_arr = round(net_unit * qty, 2)
                    ot_amt = 0.0
                    tcv_line = round(new_arr * (term_months / 12.0), 2)
                else:
                    new_arr = 0.0
                    ot_amt = round(net_unit * qty, 2)
                    tcv_line = ot_amt
                opp_olis.append(
                    {
                        "opportunity_line_item_id": oli_id,
                        "opportunity_id": opp_id,
                        "account_id": acc_id,
                        "product_id": prod["product_id"],
                        "quote_line_id": None,  # Populated by quotes generator
                        "quantity": qty,
                        "list_price": lp,
                        "discount_pct": disc,
                        "unit_price": net_unit,
                        "term_months": term_months if prod["is_recurring"] else 0,
                        "new_arr": new_arr,
                        "expansion_arr": 0.0,
                        "renewal_arr": 0.0,
                        "total_arr": new_arr,
                        "one_time_amount": ot_amt,
                        "total_price_tcv": tcv_line,
                    }
                )

        hist, push_cnt, init_close = _build_opp_and_oli_history(
            opp_id=opp_id,
            account_id=acc_id,
            owner_id=owner_id,
            opp_type="New Business",
            segment=seg,
            created_date=created_d,
            final_close_date=final_close,
            is_closed=is_closed,
            is_won=is_won,
            final_stage=final_stage,
            final_olis=opp_olis,
            cfg=cfg,
            rng=rng,
            id_gen=id_gen,
        )
        history_rows.extend(hist)
        oli_rows.extend(opp_olis)

        tot_new = round(sum(o["new_arr"] for o in opp_olis), 2)
        tot_ot = round(sum(o["one_time_amount"] for o in opp_olis), 2)
        tot_tcv = round(sum(o["total_price_tcv"] for o in opp_olis), 2)

        lost_reason = None
        if is_closed and not is_won:
            if rng.random() >= cfg.hygiene.missing_closed_lost_reason_rate:
                lost_reason = str(rng.choice(CLOSED_LOST_REASONS, p=CLOSED_LOST_WEIGHTS))

        opp_rows.append(
            {
                "opportunity_id": opp_id,
                "account_id": acc_id,
                "primary_contact_id": primary_contact_map.get(acc_id),
                "owner_id": owner_id,
                "opportunity_name": f"{acc['account_name']} - New Business ({acc['location_count']} loc)",
                "opportunity_type": "New Business",
                "segment": seg,
                "stage_name": final_stage,
                "probability": STAGE_PROB[final_stage],
                "forecast_category": STAGE_FORECAST[final_stage],
                "lead_source": lead_source,
                "created_date": created_d,
                "initial_close_date": init_close,
                "close_date": final_close,
                "is_closed": is_closed,
                "is_won": is_won,
                "closed_lost_reason": lost_reason,
                "next_step": _next_step_text(is_closed),
                "push_count": push_cnt,
                "primary_quote_id": None,  # Populated by quotes generator
                "contract_id": None,
                "term_months": term_months,
                "new_arr": tot_new,
                "expansion_arr": 0.0,
                "renewal_arr": 0.0,
                "contraction_arr": 0.0,
                "total_arr": tot_new,
                "one_time_revenue": tot_ot,
                "amount_tcv": tot_tcv,
                "discount_pct": disc,
                "location_count_at_close": acc["location_count"],
                "sales_cycle_days": (final_close - created_d).days if is_closed else (snap - created_d).days,
            }
        )

        # If Won -> convert Prospect to Customer & create Contract + Subscriptions!
        if is_won:
            won_prospects.add(acc_id)
            acc["account_status"] = "Customer"
            if acc["initial_customer_date"] is None or final_close < acc["initial_customer_date"]:
                acc["initial_customer_date"] = final_close
            acc["created_date"] = min(acc["created_date"], created_d)

            rec_items = [
                {
                    "product_id": o["product_id"],
                    "oli_id": o["opportunity_line_item_id"],
                    "quantity": o["quantity"],
                    "list_price": o["list_price"],
                    "discount_pct": o["discount_pct"],
                    "arr": o["total_arr"],
                }
                for o in opp_olis
                if o["total_arr"] > 0
            ]
            if rec_items:
                c_bundle = _add_contract_and_subs(
                    acc_id=acc_id,
                    start_d=final_close,
                    term_months=term_months,
                    originating_opp_id=opp_id,
                    prev_contract_id=None,
                    items=rec_items,
                    sub_type="New",
                    owner_id=owner_id,
                    auto_renew=rng.random() < 0.65,
                )
                opp_rows[-1]["contract_id"] = c_bundle["contract"]["contract_id"]

    # =========================================================================
    # PHASE 3: Process Renewals & Mid-Term Expansions Chronologically
    # =========================================================================
    # Process contracts in chronological order of end_date; newly won renewals
    # append to active_contracts_queue so multi-year renewal chains unfold cleanly!
    processed_idx = 0
    while processed_idx < len(active_contracts_queue):
        # Keep processing in order; sort remaining slice periodically isn't strictly
        # required per-account because each contract's child starts after its parent's end_date.
        c_bundle = active_contracts_queue[processed_idx]
        processed_idx += 1

        contract = c_bundle["contract"]
        subs = c_bundle["subs"]
        acc_id = contract["account_id"]
        acc = acc_records[acc_id]
        seg = acc["segment"]
        sc = cfg.segments[seg]
        c_start = contract["start_date"]
        c_end = contract["end_date"]

        # ---------------------------------------------------------------------
        # 3A. Mid-term Expansion Opportunities during this contract's active window
        # ---------------------------------------------------------------------
        exp_window_start = max(start, c_start + timedelta(days=90))
        exp_window_end = min(snap, c_end - timedelta(days=45))
        if exp_window_end > exp_window_start:
            years_in_window = (exp_window_end - exp_window_start).days / 365.0
            # Expected expansions scaled by segment annual expansion propensity
            # Boosted slightly in Q3-Q4 2025 due to AI product launch
            expected_exp = sc.expansion_annual_rate * years_in_window * 1.85
            n_exp_opps = int(np.clip(rng.poisson(expected_exp), 0, 2))
            for _ in range(n_exp_opps):
                exp_created = exp_window_start + timedelta(
                    days=int(rng.integers(0, max(1, (exp_window_end - exp_window_start).days)))
                )
                owned_ids = {s["product_id"] for s in subs if s["status"] == "Active"}
                exp_prods = _pick_expansion_products(
                    product_cache, seg, acc["cuisine_type"], exp_created, owned_ids, rng
                )
                # Or location expansion on existing products (~55% of MM/ENT expansions!)
                is_loc_expansion = (len(exp_prods) == 0) or (rng.random() < 0.56 and seg != "SMB") or (rng.random() < 0.30 and seg == "SMB")
                if not exp_prods and not is_loc_expansion:
                    continue

                owner_id = _pick_owner(seg, "Expansion", acc["owner_id"])
                exp_cycle = int(np.clip(rng.normal(sc.sales_cycle_mean_days * 0.72, 18), 10, 150))
                raw_close = exp_created + timedelta(days=exp_cycle)
                if raw_close > pipe_horizon:
                    raw_close = pipe_horizon - timedelta(days=int(rng.integers(0, 30)))

                perf = user_perf.get(owner_id, 1.0)
                exp_win_prob = float(np.clip(sc.expansion_win_rate * (0.72 + 0.28 * perf), 0.20, 0.80))

                if raw_close <= snap:
                    if (snap - raw_close).days <= 60 and rng.random() < cfg.hygiene.past_due_close_date_rate:
                        is_closed = False
                        is_won = False
                        final_close = raw_close
                        final_stage = str(rng.choice(["2-Discovery", "3-Validation", "4-Proposal/Quote", "5-Negotiation"]))
                    else:
                        is_closed = True
                        is_won = bool(rng.random() < exp_win_prob)
                        final_close = apply_hockey_stick_close_date(rng, raw_close, seg, is_won, snap)
                        final_stage = "6-Closed Won" if is_won else "6-Closed Lost"
                else:
                    is_closed = False
                    is_won = False
                    final_close = clamp_date(raw_close, snap + timedelta(days=1), pipe_horizon)
                    final_stage = str(rng.choice(["2-Discovery", "3-Validation", "4-Proposal/Quote", "5-Negotiation"], p=[0.25, 0.30, 0.28, 0.17]))

                # Ensure won mid-term expansion closes before contract ends
                if is_won and final_close >= c_end:
                    final_close = c_end - timedelta(days=5)
                    if final_close < exp_created:
                        continue

                exp_opp_id = id_gen.next_id("opportunity")
                disc = _discount_for_deal(cfg, seg, final_close, rng)
                rem_months = max(3, int(round((c_end - final_close).days / 30.0)))
                exp_olis: list[dict] = []

                if is_loc_expansion and subs:
                    add_locs = 1 if seg == "SMB" else (int(rng.integers(3, 8)) if seg == "Mid-Market" else int(rng.integers(8, 30)))
                    # Expand Core POS + Payments for the new locations
                    for s in subs[:2]:
                        prod = products_by_id[s["product_id"]]
                        if prod["pricing_model"] in ("Per Location", "Tiered GMV"):
                            oli_id = id_gen.next_id("opportunity_line_item")
                            lp = float(prod["list_price"])
                            net_u = round(lp * (1.0 - disc), 2)
                            exp_arr = round(net_u * add_locs, 2)
                            exp_olis.append(
                                {
                                    "opportunity_line_item_id": oli_id,
                                    "opportunity_id": exp_opp_id,
                                    "account_id": acc_id,
                                    "product_id": prod["product_id"],
                                    "quote_line_id": None,
                                    "quantity": add_locs,
                                    "list_price": lp,
                                    "discount_pct": disc,
                                    "unit_price": net_u,
                                    "term_months": rem_months,
                                    "new_arr": 0.0,
                                    "expansion_arr": exp_arr,
                                    "renewal_arr": 0.0,
                                    "total_arr": exp_arr,
                                    "one_time_amount": 0.0,
                                    "total_price_tcv": round(exp_arr * (rem_months / 12.0), 2),
                                }
                            )
                    if is_won and exp_olis:
                        acc["location_count"] += add_locs
                else:
                    for prod in exp_prods:
                        oli_id = id_gen.next_id("opportunity_line_item")
                        qty = _qty_for_product(prod["pricing_model"], acc["location_count"], acc["employee_count"], rng)
                        lp = float(prod["list_price"])
                        net_u = round(lp * (1.0 - disc), 2)
                        exp_arr = round(net_u * qty, 2)
                        exp_olis.append(
                            {
                                "opportunity_line_item_id": oli_id,
                                "opportunity_id": exp_opp_id,
                                "account_id": acc_id,
                                "product_id": prod["product_id"],
                                "quote_line_id": None,
                                "quantity": qty,
                                "list_price": lp,
                                "discount_pct": disc,
                                "unit_price": net_u,
                                "term_months": rem_months,
                                "new_arr": 0.0,
                                "expansion_arr": exp_arr,
                                "renewal_arr": 0.0,
                                "total_arr": exp_arr,
                                "one_time_amount": 0.0,
                                "total_price_tcv": round(exp_arr * (rem_months / 12.0), 2),
                            }
                        )

                if not exp_olis:
                    continue

                hist, push_cnt, init_close = _build_opp_and_oli_history(
                    opp_id=exp_opp_id,
                    account_id=acc_id,
                    owner_id=owner_id,
                    opp_type="Expansion",
                    segment=seg,
                    created_date=exp_created,
                    final_close_date=final_close,
                    is_closed=is_closed,
                    is_won=is_won,
                    final_stage=final_stage,
                    final_olis=exp_olis,
                    cfg=cfg,
                    rng=rng,
                    id_gen=id_gen,
                )
                history_rows.extend(hist)
                oli_rows.extend(exp_olis)

                tot_exp = round(sum(o["expansion_arr"] for o in exp_olis), 2)
                tot_tcv = round(sum(o["total_price_tcv"] for o in exp_olis), 2)
                lost_reason = None
                if is_closed and not is_won and rng.random() >= cfg.hygiene.missing_closed_lost_reason_rate:
                    lost_reason = str(rng.choice(CLOSED_LOST_REASONS, p=CLOSED_LOST_WEIGHTS))

                opp_rows.append(
                    {
                        "opportunity_id": exp_opp_id,
                        "account_id": acc_id,
                        "primary_contact_id": primary_contact_map.get(acc_id),
                        "owner_id": owner_id,
                        "opportunity_name": f"{acc['account_name']} - {'Location Expansion' if is_loc_expansion else 'Cross-Sell Expansion'}",
                        "opportunity_type": "Expansion",
                        "segment": seg,
                        "stage_name": final_stage,
                        "probability": STAGE_PROB[final_stage],
                        "forecast_category": STAGE_FORECAST[final_stage],
                        "lead_source": "Customer Expansion",
                        "created_date": exp_created,
                        "initial_close_date": init_close,
                        "close_date": final_close,
                        "is_closed": is_closed,
                        "is_won": is_won,
                        "closed_lost_reason": lost_reason,
                        "next_step": _next_step_text(is_closed),
                        "push_count": push_cnt,
                        "primary_quote_id": None,
                        "contract_id": contract["contract_id"],
                        "term_months": rem_months,
                        "new_arr": 0.0,
                        "expansion_arr": tot_exp,
                        "renewal_arr": 0.0,
                        "contraction_arr": 0.0,
                        "total_arr": tot_exp,
                        "one_time_revenue": 0.0,
                        "amount_tcv": tot_tcv,
                        "discount_pct": disc,
                        "location_count_at_close": acc["location_count"],
                        "sales_cycle_days": (final_close - exp_created).days if is_closed else (snap - exp_created).days,
                    }
                )

                # If Won -> add co-termed Expansion Subscription(s) to current active contract!
                if is_won:
                    for o in exp_olis:
                        s_id = id_gen.next_id("subscription")
                        s_rec = {
                            "subscription_id": s_id,
                            "contract_id": contract["contract_id"],
                            "account_id": acc_id,
                            "product_id": o["product_id"],
                            "originating_opportunity_id": exp_opp_id,
                            "originating_oli_id": o["opportunity_line_item_id"],
                            "renewed_from_subscription_id": None,
                            "subscription_type": "Expansion",
                            "start_date": final_close,
                            "end_date": c_end,
                            "terminated_date": None,
                            "status": "Active",
                            "quantity": int(o["quantity"]),
                            "list_price": float(o["list_price"]),
                            "discount_pct": float(o["discount_pct"]),
                            "net_unit_price": float(o["unit_price"]),
                            "arr": float(o["expansion_arr"]),
                            "mrr": round(float(o["expansion_arr"]) / 12.0, 2),
                        }
                        sub_rows.append(s_rec)
                        subs.append(s_rec)
                    contract["contract_arr"] = round(contract["contract_arr"] + tot_exp, 2)

        # ---------------------------------------------------------------------
        # 3B. Renewal Opportunity if contract expires <= pipeline_horizon_date
        # ---------------------------------------------------------------------
        if c_end > pipe_horizon:
            continue

        # Aggregate active subscriptions by product_id for renewal baseline
        active_subs = [s for s in subs if s["status"] == "Active"]
        if not active_subs:
            continue

        ren_created = max(start, c_end - timedelta(days=int(rng.integers(95, 130))))
        if ren_created > snap:
            # Renewal opp not created yet as of snapshot_date (e.g., late Q2 2027 renewal)
            # Still create earlier for Enterprise (180 days out) so 1H 2027 Enterprise pipeline is rich!
            if seg == "Enterprise":
                ren_created = min(snap - timedelta(days=5), c_end - timedelta(days=180))
            elif seg == "Mid-Market" and c_end <= snap + timedelta(days=150):
                ren_created = min(snap - timedelta(days=3), c_end - timedelta(days=150))
            else:
                continue

        ren_opp_id = id_gen.next_id("opportunity")
        contract["renewal_opportunity_id"] = ren_opp_id
        owner_id = _pick_owner(seg, "Renewal", acc["owner_id"])

        ren_term = int(rng.choice(sc.term_choices, p=sc.term_weights))
        uplift_pct = contract["annual_uplift_pct"]
        # Determine renewal outcome
        if c_end <= snap:
            # Small chance (~6%) of late-Nov/early-Dec renewal still negotiating (holdover)
            if (snap - c_end).days <= 25 and rng.random() < 0.12:
                is_closed = False
                is_won = False
                final_close = c_end  # Past-due open renewal!
                final_stage = "5-Negotiation"
            else:
                is_closed = True
                # Slightly higher retention for multi-product accounts (sticky platform effect!)
                n_prods = len({s["product_id"] for s in active_subs})
                stickiness_bonus = min(0.035, 0.008 * max(0, n_prods - 2))
                ren_win_prob = float(np.clip(sc.renewal_win_rate + stickiness_bonus, 0.72, 0.985))
                is_won = bool(rng.random() < ren_win_prob)
                final_close = c_end
                final_stage = "6-Closed Won" if is_won else "6-Closed Lost"
        else:
            is_closed = False
            is_won = False
            final_close = c_end
            days_until = (c_end - snap).days
            if days_until <= 30:
                final_stage = "5-Negotiation"
            elif days_until <= 65:
                final_stage = "4-Proposal/Quote"
            elif days_until <= 115:
                final_stage = "3-Validation"
            else:
                final_stage = "2-Discovery"

        # Aggregate prior ARR per product_id
        by_prod: dict[str, dict] = {}
        for s in active_subs:
            pid = s["product_id"]
            if pid not in by_prod:
                by_prod[pid] = {
                    "product_id": pid,
                    "quantity": int(s["quantity"]),
                    "list_price": float(s["list_price"]),
                    "discount_pct": float(s["discount_pct"]),
                    "arr": float(s["arr"]),
                    "sub_id": s["subscription_id"],
                }
            else:
                by_prod[pid]["quantity"] += int(s["quantity"])
                by_prod[pid]["arr"] = round(by_prod[pid]["arr"] + float(s["arr"]), 2)

        prior_total_arr = round(sum(v["arr"] for v in by_prod.values()), 2)

        # Contraction (Downsell vs Product Churn) vs Uplift on renewal
        # Product Churn: renewing customer stays active on Core POS/Payments, but drops 1 non-core pillar!
        non_core_pillars = sorted(
            {
                products_by_id[pid]["product_pillar"]
                for pid in by_prod
                if products_by_id[pid]["product_pillar"] not in ("Core POS & Hardware", "Payments & FinTech")
            }
        )
        dropped_pillar: str | None = None
        if (is_won or not is_closed) and non_core_pillars and (rng.random() < 0.14):
            dropped_pillar = non_core_pillars[int(rng.integers(0, len(non_core_pillars)))]

        is_downsell = (is_won or not is_closed) and (dropped_pillar is None) and (rng.random() < sc.contraction_on_renewal_rate)
        contraction_factor = float(rng.uniform(0.76, 0.92)) if is_downsell else 1.0
        effective_uplift = 0.0 if is_downsell else (uplift_pct if rng.random() < 0.72 else 0.0)

        ren_olis: list[dict] = []
        new_contract_items: list[dict] = []
        dropped_sub_ids: set[str] = set()
        total_contraction = 0.0

        for pid, pinfo in by_prod.items():
            prior_arr = pinfo["arr"]
            # If this SKU belongs to a dropped pillar, record as Product Churn (excluded from renewed OLIs/subs)
            if dropped_pillar is not None and products_by_id[pid]["product_pillar"] == dropped_pillar:
                total_contraction += prior_arr
                dropped_sub_ids.add(pinfo["sub_id"])
                continue

            oli_id = id_gen.next_id("opportunity_line_item")
            if is_downsell:
                new_arr_line = round(prior_arr * contraction_factor, 2)
                ren_part = new_arr_line
                exp_part = 0.0
                total_contraction += round(prior_arr - new_arr_line, 2)
            else:
                uplift_amt = round(prior_arr * effective_uplift, 2)
                ren_part = prior_arr
                exp_part = uplift_amt
                new_arr_line = round(ren_part + exp_part, 2)

            qty = max(1, int(round(pinfo["quantity"] * contraction_factor)))
            net_u = round(new_arr_line / qty, 2)
            ren_olis.append(
                {
                    "opportunity_line_item_id": oli_id,
                    "opportunity_id": ren_opp_id,
                    "account_id": acc_id,
                    "product_id": pid,
                    "quote_line_id": None,
                    "quantity": qty,
                    "list_price": pinfo["list_price"],
                    "discount_pct": pinfo["discount_pct"],
                    "unit_price": net_u,
                    "term_months": ren_term,
                    "new_arr": 0.0,
                    "expansion_arr": exp_part,
                    "renewal_arr": ren_part,
                    "total_arr": new_arr_line,
                    "one_time_amount": 0.0,
                    "total_price_tcv": round(new_arr_line * (ren_term / 12.0), 2),
                }
            )
            new_contract_items.append(
                {
                    "product_id": pid,
                    "oli_id": oli_id,
                    "renewed_from_sub_id": pinfo["sub_id"],
                    "quantity": qty,
                    "list_price": pinfo["list_price"],
                    "discount_pct": pinfo["discount_pct"],
                    "arr": new_arr_line,
                }
            )

        hist, push_cnt, init_close = _build_opp_and_oli_history(
            opp_id=ren_opp_id,
            account_id=acc_id,
            owner_id=owner_id,
            opp_type="Renewal",
            segment=seg,
            created_date=ren_created,
            final_close_date=final_close,
            is_closed=is_closed,
            is_won=is_won,
            final_stage=final_stage,
            final_olis=ren_olis,
            cfg=cfg,
            rng=rng,
            id_gen=id_gen,
        )
        history_rows.extend(hist)
        oli_rows.extend(ren_olis)

        tot_ren = round(sum(o["renewal_arr"] for o in ren_olis), 2)
        tot_exp = round(sum(o["expansion_arr"] for o in ren_olis), 2)
        tot_arr = round(sum(o["total_arr"] for o in ren_olis), 2)
        tot_tcv = round(sum(o["total_price_tcv"] for o in ren_olis), 2)

        lost_reason = None
        if is_closed and not is_won:
            if rng.random() >= cfg.hygiene.missing_closed_lost_reason_rate:
                lost_reason = str(
                    rng.choice(
                        [
                            "Restaurant Closed / Out of Business",
                            "Competitor - Toast",
                            "Competitor - Square",
                            "Price / Processing Rate",
                            "Support / Reliability Issues",
                            "Acquired / Consolidated Brand",
                        ],
                        p=[0.30, 0.20, 0.14, 0.16, 0.12, 0.08],
                    )
                )

        opp_rows.append(
            {
                "opportunity_id": ren_opp_id,
                "account_id": acc_id,
                "primary_contact_id": primary_contact_map.get(acc_id),
                "owner_id": owner_id,
                "opportunity_name": f"{acc['account_name']} - FY{str(c_end.year)[2:]} Renewal",
                "opportunity_type": "Renewal",
                "segment": seg,
                "stage_name": final_stage,
                "probability": STAGE_PROB[final_stage],
                "forecast_category": STAGE_FORECAST[final_stage],
                "lead_source": "Renewal",
                "created_date": ren_created,
                "initial_close_date": init_close,
                "close_date": final_close,
                "is_closed": is_closed,
                "is_won": is_won,
                "closed_lost_reason": lost_reason,
                "next_step": _next_step_text(is_closed),
                "push_count": push_cnt,
                "primary_quote_id": None,
                "contract_id": contract["contract_id"],
                "term_months": ren_term,
                "new_arr": 0.0,
                "expansion_arr": tot_exp,
                "renewal_arr": tot_ren,
                "contraction_arr": round(total_contraction, 2) if is_won else 0.0,
                "total_arr": tot_arr,
                "one_time_revenue": 0.0,
                "amount_tcv": tot_tcv,
                "discount_pct": round(float(np.mean([o["discount_pct"] for o in ren_olis])), 4),
                "location_count_at_close": acc["location_count"],
                "sales_cycle_days": (final_close - ren_created).days if is_closed else (snap - ren_created).days,
            }
        )

        # Update contract & subscription lifecycle states
        if is_closed and is_won:
            contract["status"] = "Renewed"
            for s in active_subs:
                if dropped_pillar is not None and products_by_id[s["product_id"]]["product_pillar"] == dropped_pillar:
                    s["status"] = "Churned"
                    s["terminated_date"] = c_end
                else:
                    s["status"] = "Renewed"
            new_start = c_end + timedelta(days=1)
            new_bundle = _add_contract_and_subs(
                acc_id=acc_id,
                start_d=new_start,
                term_months=ren_term,
                originating_opp_id=ren_opp_id,
                prev_contract_id=contract["contract_id"],
                items=new_contract_items,
                sub_type="Renewal",
                owner_id=owner_id,
                auto_renew=contract["auto_renew"],
            )
            opp_rows[-1]["contract_id"] = new_bundle["contract"]["contract_id"]
        elif is_closed and not is_won:
            contract["status"] = "Churned"
            for s in active_subs:
                s["status"] = "Churned"
                s["terminated_date"] = c_end
            acc["account_status"] = "Churned"
        else:
            # Renewal still Open as of snapshot_date: if contract end_date < snap (holdover),
            # extend active subscription end_date through snap+15 so customer isn't falsely churned!
            if c_end < snap:
                holdover_end = snap + timedelta(days=15)
                contract["status"] = "Holdover"
                contract["end_date"] = holdover_end
                for s in active_subs:
                    s["end_date"] = holdover_end

    # Rebuild updated accounts DataFrame
    updated_accounts_df = pd.DataFrame.from_dict(acc_records, orient="index").reset_index()
    updated_accounts_df = updated_accounts_df.rename(columns={"index": "account_id"})

    return LifecycleResult(
        accounts_df=updated_accounts_df,
        opportunities_df=pd.DataFrame(opp_rows),
        olis_df=pd.DataFrame(oli_rows),
        oli_history_df=pd.DataFrame(history_rows),
        contracts_df=pd.DataFrame(contract_rows),
        subscriptions_df=pd.DataFrame(sub_rows),
    )
