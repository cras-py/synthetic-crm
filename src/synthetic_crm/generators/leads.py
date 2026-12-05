"""Generator for Salesforce Leads calibrated to B2B SaaS funnel conversion benchmarks."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
from faker import Faker

from synthetic_crm.config import SimulationConfig
from synthetic_crm.generators.accounts_contacts import CUISINES, REGION_STATES
from synthetic_crm.generators.lifecycle import LEAD_SOURCES, LEAD_SOURCE_WEIGHTS
from synthetic_crm.utils.calendar import sample_dates_weighted
from synthetic_crm.utils.ids import SalesforceIdGenerator

# Realistic channel funnel benchmarks: (mql_rate_given_unconverted, sql_rate_given_mql)
DISQUALIFIED_REASONS = [
    "Too Small / Food Truck",
    "Competitor Lock-In Contract",
    "No Budget / Timing",
    "Unresponsive After 6 Touches",
    "Out of Geography",
    "Duplicate / Existing Customer",
    "Not a Decision Maker",
]


def generate_leads(
    cfg: SimulationConfig,
    users_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    contacts_df: pd.DataFrame,
    opportunities_df: pd.DataFrame,
    rng: np.random.Generator,
    fake: Faker,
    id_gen: SalesforceIdGenerator,
) -> pd.DataFrame:
    """Generate ~52,000 Leads linked cleanly to converted New Business Opportunities."""
    start = cfg.dates.start_date
    snap = cfg.dates.snapshot_date

    bdrs = users_df.loc[(users_df["role"] == "BDR") & users_df["is_active"], "user_id"].tolist()
    inactive_bdrs = users_df.loc[(users_df["role"] == "BDR") & (~users_df["is_active"]), "user_id"].tolist()
    if not bdrs:
        bdrs = users_df["user_id"].tolist()

    acc_map = accounts_df.set_index("account_id").to_dict("index")
    con_map = contacts_df.set_index("contact_id").to_dict("index")

    lead_rows: list[dict] = []

    # 1. Generate Converted Leads backing ~86% of New Business Opportunities
    nb_opps = opportunities_df[opportunities_df["opportunity_type"] == "New Business"]
    for _, opp in nb_opps.iterrows():
        # ~14% of New Biz opps are direct AE-sourced without a Lead record
        if rng.random() < 0.14:
            continue
        acc = acc_map[opp["account_id"]]
        con = con_map.get(opp["primary_contact_id"])
        opp_created = opp["created_date"]
        lead_to_mql_days = int(rng.integers(1, 10))
        mql_to_sql_days = int(rng.integers(2, 16))
        sql_to_conv_days = int(rng.integers(0, 6))
        total_pre = lead_to_mql_days + mql_to_sql_days + sql_to_conv_days

        l_created = max(start - timedelta(days=30), opp_created - timedelta(days=total_pre))
        mql_d = min(opp_created, l_created + timedelta(days=lead_to_mql_days))
        sql_d = min(opp_created, mql_d + timedelta(days=mql_to_sql_days))
        conv_d = opp_created

        owner_id = (
            inactive_bdrs[int(rng.integers(0, len(inactive_bdrs)))]
            if (inactive_bdrs and rng.random() < cfg.hygiene.inactive_owner_rate)
            else bdrs[int(rng.integers(0, len(bdrs)))]
        )

        lead_rows.append(
            {
                "lead_id": id_gen.next_id("lead"),
                "first_name": con["first_name"] if con else fake.first_name(),
                "last_name": con["last_name"] if con else fake.last_name(),
                "email": con["email"] if con else fake.company_email(),
                "company_name": acc["account_name"],
                "title": con["title"] if con else "Owner / Founder",
                "segment": acc["segment"],
                "cuisine_type": acc["cuisine_type"],
                "estimated_locations": int(acc["initial_location_count"]),
                "region": acc["billing_region"],
                "state": acc["billing_state"],
                "lead_source": opp["lead_source"],
                "status": "Converted",
                "is_mql": True,
                "is_sql": True,
                "is_converted": True,
                "disqualified_reason": None,
                "owner_id": owner_id,
                "created_date": l_created,
                "mql_date": mql_d,
                "sql_date": sql_d,
                "converted_date": conv_d,
                "converted_account_id": opp["account_id"],
                "converted_contact_id": opp["primary_contact_id"],
                "converted_opportunity_id": opp["opportunity_id"],
            }
        )

    n_converted = len(lead_rows)
    n_unconverted = max(10000, cfg.scale.target_leads - n_converted)

    # Target overall funnel:
    # ~52,000 leads -> ~19,000 MQLs (~36.5%) -> ~7,200 SQL/Converted (~38% of MQL, ~13.8% of total Leads)
    # Since n_converted is ~7,050, we add ~11,800 unconverted MQLs + ~33,000 non-MQL leads!
    unconv_dates = sample_dates_weighted(rng, start, snap, n_unconverted)
    segs = list(cfg.segments.keys())
    seg_probs = [cfg.segments[s].account_share for s in segs]
    regions = list(REGION_STATES.keys())

    # Pre-sample vectorized arrays for speed
    unconv_segs = rng.choice(segs, size=n_unconverted, p=seg_probs)
    unconv_cuisines = rng.choice(CUISINES, size=n_unconverted)
    unconv_regions = rng.choice(regions, size=n_unconverted)
    unconv_sources_idx = rng.choice(len(LEAD_SOURCES), size=n_unconverted, p=LEAD_SOURCE_WEIGHTS)
    missing_src_mask = rng.random(n_unconverted) < cfg.hygiene.missing_lead_source_rate
    mql_rolls = rng.random(n_unconverted)
    sql_rolls = rng.random(n_unconverted)

    # Unconverted MQL probability calibrated by channel so channel conversion rates are realistic
    unconv_mql_prob = {
        "Inbound Demo": 0.42,
        "Partner / Referral": 0.38,
        "Organic Search": 0.34,
        "Webinar / Content": 0.30,
        "Paid Search": 0.25,
        "Trade Show (NRA)": 0.22,
        "Outbound BDR": 0.16,
        None: 0.20,
    }

    first_pool = [fake.first_name() for _ in range(400)]
    last_pool = [fake.last_name() for _ in range(400)]

    for i in range(n_unconverted):
        l_created = unconv_dates[i]
        seg = str(unconv_segs[i])
        cuisine = str(unconv_cuisines[i])
        region = str(unconv_regions[i])
        state = REGION_STATES[region][i % len(REGION_STATES[region])][0]

        if missing_src_mask[i]:
            src = None
        elif l_created.month in (5, 6) and (i % 3 == 0):
            src = "Trade Show (NRA)"
        else:
            src = LEAD_SOURCES[int(unconv_sources_idx[i])]

        is_mql = bool(mql_rolls[i] < unconv_mql_prob[src])
        is_sql = is_mql and bool(sql_rolls[i] < 0.08)  # Small share SQL not yet converted / lost pre-opp

        mql_d = None
        sql_d = None
        if is_mql:
            mql_d = min(snap, l_created + timedelta(days=int(rng.integers(1, 14))))
        if is_sql and mql_d is not None:
            sql_d = min(snap, mql_d + timedelta(days=int(rng.integers(2, 18))))

        days_old = (snap - l_created).days
        if is_sql:
            status = "SQL" if days_old < 45 else "Disqualified"
        elif is_mql:
            status = "MQL" if days_old < 30 else ("Nurture" if i % 2 == 0 else "Disqualified")
        else:
            if days_old < 14:
                status = "New" if i % 3 == 0 else "Working"
            elif days_old < 45:
                status = "Working" if i % 4 == 0 else "Nurture"
            else:
                status = "Disqualified" if i % 3 != 0 else "Nurture"

        disq_reason = (
            DISQUALIFIED_REASONS[i % len(DISQUALIFIED_REASONS)]
            if status == "Disqualified"
            else None
        )

        fn = first_pool[i % len(first_pool)]
        ln = last_pool[(i * 7 + 3) % len(last_pool)]
        est_locs = 1 if seg == "SMB" else (int(rng.integers(3, 18)) if seg == "Mid-Market" else int(rng.integers(26, 120)))
        owner_id = (
            inactive_bdrs[i % len(inactive_bdrs)]
            if (inactive_bdrs and (i % 25 == 0))
            else bdrs[i % len(bdrs)]
        )

        lead_rows.append(
            {
                "lead_id": id_gen.next_id("lead"),
                "first_name": fn,
                "last_name": ln,
                "email": f"{fn.lower()}.{ln.lower()}.{i}@restaurant-prospect.com",
                "company_name": f"{ln}'s {cuisine} Co",
                "title": "Owner / GM" if seg == "SMB" else "VP Operations",
                "segment": seg,
                "cuisine_type": cuisine,
                "estimated_locations": est_locs,
                "region": region,
                "state": state,
                "lead_source": src,
                "status": status,
                "is_mql": is_mql,
                "is_sql": is_sql,
                "is_converted": False,
                "disqualified_reason": disq_reason,
                "owner_id": owner_id,
                "created_date": l_created,
                "mql_date": mql_d,
                "sql_date": sql_d,
                "converted_date": None,
                "converted_account_id": None,
                "converted_contact_id": None,
                "converted_opportunity_id": None,
            }
        )

    return pd.DataFrame(lead_rows)
