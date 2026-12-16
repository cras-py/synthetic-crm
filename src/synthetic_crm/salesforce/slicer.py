"""Developer-Edition-safe referentially-intact slicer and CSV exporter.

Free Salesforce Developer Edition orgs enforce strict limits:
  - Data Storage: 5 MB total (~2 KB per record => ~2,560 records max across all objects,
    including pre-seeded sample records)
  - User Licenses: 2 Salesforce licenses (so all synthetic owner_ids map to the target
    org's active user while preserving rep names in Description / custom fields)
  - Standard Price Book required before inserting OpportunityLineItem records
  - Standard Opportunity StageName & Lead Status picklists unless customized

This module extracts a stratified, 100% referentially-intact subset from
``synthetic_crm.duckdb`` that stays strictly inside the chosen org profile budget.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

# Salesforce counts standard/custom records at 2 KB each toward Data Storage.
SF_BYTES_PER_RECORD = 2048

# Mapping from synthetic-crm stages -> built-in Salesforce Developer Edition stages.
# Using built-in stages guarantees IsClosed and IsWon work accurately in SOQL on
# an untouched Developer Edition org.
STANDARD_STAGE_MAP: dict[str, str] = {
    "1-Prospecting": "Prospecting",
    "2-Discovery": "Qualification",
    "3-Validation": "Value Proposition",
    "4-Proposal/Quote": "Proposal/Price Quote",
    "5-Negotiation": "Negotiation/Review",
    "6-Closed Won": "Closed Won",
    "6-Closed Lost": "Closed Lost",
}

STANDARD_LEAD_STATUS_MAP: dict[str, str] = {
    "New": "Open - Not Contacted",
    "MQL": "Working - Contacted",
    "SQL": "Working - Contacted",
    "Working": "Working - Contacted",
    "Nurture": "Working - Contacted",
    "Disqualified": "Closed - Not Converted",
    "Converted": "Working - Contacted",
}

STANDARD_ACCOUNT_TYPE_MAP: dict[str, str] = {
    "Customer": "Customer - Direct",
    "Prospect": "Prospect",
    "Churned": "Other",
}


@dataclass(frozen=True)
class OrgLimitsProfile:
    """Storage and license limits for a target Salesforce org edition."""

    name: str
    description: str
    storage_limit_mb: float
    max_total_records: int
    max_leads: int
    include_contracts: bool = True
    bytes_per_record: int = SF_BYTES_PER_RECORD

    @property
    def theoretical_max_records(self) -> int:
        return int((self.storage_limit_mb * 1024 * 1024) // self.bytes_per_record)


ORG_PROFILES: dict[str, OrgLimitsProfile] = {
    "dev-edition": OrgLimitsProfile(
        name="dev-edition",
        description="Free Salesforce Developer Edition (5 MB limit; capped at 2,000 rows / ~3.9 MB for headroom)",
        storage_limit_mb=5.0,
        max_total_records=2000,
        max_leads=180,
        include_contracts=True,
    ),
    "dev-edition-tight": OrgLimitsProfile(
        name="dev-edition-tight",
        description="Free Developer Edition with existing data (capped at 1,200 rows / ~2.3 MB)",
        storage_limit_mb=5.0,
        max_total_records=1200,
        max_leads=100,
        include_contracts=True,
    ),
    "scratch-org": OrgLimitsProfile(
        name="scratch-org",
        description="Salesforce Scratch Org (200 MB limit; capped at 25,000 rows / ~48.8 MB)",
        storage_limit_mb=200.0,
        max_total_records=25000,
        max_leads=2500,
        include_contracts=True,
    ),
}


@dataclass
class SalesforceSlice:
    """Referentially-intact Salesforce-mapped DataFrames ready for CSV export or API load."""

    profile: OrgLimitsProfile
    seed: int
    use_standard_picklists: bool
    tables: dict[str, pd.DataFrame]
    summary: dict[str, Any]

    @property
    def total_records(self) -> int:
        return sum(len(df) for df in self.tables.values())

    @property
    def estimated_storage_mb(self) -> float:
        return round((self.total_records * self.profile.bytes_per_record) / (1024 * 1024), 2)

    @property
    def storage_utilization_pct(self) -> float:
        return round(100.0 * self.estimated_storage_mb / self.profile.storage_limit_mb, 1)


def _clean_str(val: Any, max_len: int | None = None) -> str | None:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() == "nan" or s.lower() == "none":
        return None
    if max_len is not None and len(s) > max_len:
        return s[:max_len]
    return s


def _fmt_date(val: Any) -> str | None:
    if val is None or pd.isna(val):
        return None
    ts = pd.Timestamp(val)
    return ts.strftime("%Y-%m-%d")


def _fmt_datetime(val: Any) -> str | None:
    if val is None or pd.isna(val):
        return None
    ts = pd.Timestamp(val)
    return ts.strftime("%Y-%m-%dT00:00:00.000Z")


def _round_float(val: Any, digits: int = 2) -> float | None:
    if val is None or pd.isna(val):
        return None
    return round(float(val), digits)


def _select_account_families(
    con: duckdb.DuckDBPyConnection,
    max_total_records: int,
    lead_budget: int,
    include_contracts: bool,
    seed: int,
) -> tuple[set[str], set[str]]:
    """Select whole parent-child account trees that fit strictly inside the record budget.

    Guarantees:
      - Parent-child account integrity (if a child is included, its parent is too)
      - Stratified coverage across Enterprise, Mid-Market, and SMB
      - Representation of franchise hierarchies, open pipeline, and CRM hygiene defects
      - Exact total record count (including Product2 + PricebookEntry + Leads) <= max_total_records
    """
    accts_df = con.execute(
        """
        SELECT
            a.account_id,
            a.parent_account_id,
            COALESCE(a.parent_account_id, a.account_id) AS root_id,
            a.segment,
            a.account_status,
            COALESCE(c.cnt, 0) AS contact_cnt,
            COALESCE(o.cnt, 0) AS opp_cnt,
            COALESCE(o.open_cnt, 0) AS open_opp_cnt,
            COALESCE(oli.cnt, 0) AS oli_cnt,
            COALESCE(ct.cnt, 0) AS contract_cnt,
            COALESCE(h.hygiene_cnt, 0) AS hygiene_cnt
        FROM accounts a
        LEFT JOIN (SELECT account_id, COUNT(*) AS cnt FROM contacts GROUP BY 1) c
            ON c.account_id = a.account_id
        LEFT JOIN (
            SELECT
                account_id,
                COUNT(*) AS cnt,
                SUM(CASE WHEN NOT is_closed THEN 1 ELSE 0 END) AS open_cnt
            FROM opportunities
            GROUP BY 1
        ) o ON o.account_id = a.account_id
        LEFT JOIN (SELECT account_id, COUNT(*) AS cnt FROM opportunity_line_items GROUP BY 1) oli
            ON oli.account_id = a.account_id
        LEFT JOIN (SELECT account_id, COUNT(*) AS cnt FROM contracts GROUP BY 1) ct
            ON ct.account_id = a.account_id
        LEFT JOIN (
            SELECT
                o2.account_id,
                COUNT(*) AS hygiene_cnt
            FROM vw_crm_hygiene_audit h2
            JOIN opportunities o2 ON o2.opportunity_id = h2.opportunity_id
            WHERE h2.flag_past_due_close_date
               OR h2.flag_missing_or_stale_next_step
               OR h2.flag_excessive_pushes
            GROUP BY 1
        ) h ON h.account_id = a.account_id
        """
    ).fetchdf()

    # Pre-fetch distinct product_ids used by each account's OLIs so we know marginal product cost
    acct_prods_df = con.execute(
        "SELECT DISTINCT account_id, product_id FROM opportunity_line_items"
    ).fetchdf()
    acct_to_prods: dict[str, set[str]] = {}
    for aid, pid in zip(acct_prods_df["account_id"], acct_prods_df["product_id"]):
        acct_to_prods.setdefault(aid, set()).add(pid)

    # Group into atomic root families (a parent + all its children, or a standalone account)
    families: list[dict[str, Any]] = []
    for root_id, grp in accts_df.groupby("root_id", sort=True):
        acct_ids = set(grp["account_id"].tolist())
        prods: set[str] = set()
        for aid in acct_ids:
            prods.update(acct_to_prods.get(aid, set()))

        base_rows = (
            len(acct_ids)
            + int(grp["contact_cnt"].sum())
            + int(grp["opp_cnt"].sum())
            + int(grp["oli_cnt"].sum())
            + (int(grp["contract_cnt"].sum()) if include_contracts else 0)
        )
        # Pick the root account's segment as the family's segment
        root_rows = grp[grp["account_id"] == root_id]
        segment = str(root_rows.iloc[0]["segment"]) if len(root_rows) else str(grp.iloc[0]["segment"])

        families.append(
            {
                "root_id": str(root_id),
                "account_ids": acct_ids,
                "segment": segment,
                "is_hierarchy": len(acct_ids) > 1,
                "has_open_opp": int(grp["open_opp_cnt"].sum()) > 0,
                "has_hygiene": int(grp["hygiene_cnt"].sum()) > 0,
                "base_rows": base_rows,
                "products": prods,
            }
        )

    rng = np.random.default_rng(seed)

    # Priority buckets so the sample is immediately compelling for SOQL demos:
    # 1. Small/medium franchise hierarchies (<= 220 rows) so ParentId self-joins have data
    # 2. Accounts with open pipeline + CRM hygiene issues across all 3 segments
    # 3. Remaining accounts stratified across Enterprise / Mid-Market / SMB
    max_single_family = max(120, int(max_total_records * 0.12))

    selected_accounts: set[str] = set()
    selected_products: set[str] = set()
    used_rows = lead_budget  # reserve lead slots up front

    def _can_fit(fam: dict[str, Any]) -> bool:
        new_prods = len(fam["products"] - selected_products)
        # Each product adds 1 Product2 + 1 PricebookEntry = 2 records
        marginal = fam["base_rows"] + (2 * new_prods)
        return (used_rows + marginal) <= max_total_records

    def _add_family(fam: dict[str, Any]) -> bool:
        nonlocal used_rows
        if fam["root_id"] in picked_roots or not _can_fit(fam):
            return False
        new_prods = len(fam["products"] - selected_products)
        used_rows += fam["base_rows"] + (2 * new_prods)
        selected_accounts.update(fam["account_ids"])
        selected_products.update(fam["products"])
        picked_roots.add(fam["root_id"])
        return True

    picked_roots: set[str] = set()

    # Pass 1: Include 2–4 compact franchise hierarchies (great for Parent.Name SOQL demos)
    hier_fams = [f for f in families if f["is_hierarchy"] and f["base_rows"] <= max_single_family]
    rng.shuffle(hier_fams)
    hier_target = 3 if max_total_records <= 2500 else 15
    hier_added = 0
    for fam in hier_fams:
        if hier_added >= hier_target:
            break
        if _add_family(fam):
            hier_added += 1

    # Pass 2: Round-robin stratified selection across segments, prioritizing open pipeline + hygiene
    # Target segment mix: ~25% Enterprise, ~35% Mid-Market, ~40% SMB (richer Enterprise/MM mix for demos)
    seg_cycle = ["Enterprise", "Mid-Market", "SMB", "Mid-Market", "SMB", "Enterprise", "SMB"]
    by_seg: dict[str, list[dict[str, Any]]] = {"Enterprise": [], "Mid-Market": [], "SMB": []}
    for fam in families:
        if fam["root_id"] in picked_roots or fam["base_rows"] > max_single_family:
            continue
        by_seg.setdefault(fam["segment"], []).append(fam)

    for seg, flist in by_seg.items():
        # Sort into priority tiers with deterministic shuffle inside each tier
        tier1 = [f for f in flist if f["has_open_opp"] and f["has_hygiene"]]
        tier2 = [f for f in flist if f["has_open_opp"] and not f["has_hygiene"]]
        tier3 = [f for f in flist if not f["has_open_opp"]]
        for t in (tier1, tier2, tier3):
            rng.shuffle(t)
        by_seg[seg] = tier1 + tier2 + tier3

    seg_idx = {s: 0 for s in by_seg}
    stalled_rounds = 0
    cycle_pos = 0
    while stalled_rounds < len(seg_cycle):
        seg = seg_cycle[cycle_pos % len(seg_cycle)]
        cycle_pos += 1
        flist = by_seg.get(seg, [])
        added = False
        while seg_idx[seg] < len(flist):
            fam = flist[seg_idx[seg]]
            seg_idx[seg] += 1
            if _add_family(fam):
                added = True
                break
        if added:
            stalled_rounds = 0
        else:
            stalled_rounds += 1

    return selected_accounts, selected_products


def slice_for_salesforce(
    duckdb_path: str | Path,
    profile_name: str = "dev-edition",
    max_records: int | None = None,
    max_leads: int | None = None,
    include_contracts: bool | None = None,
    use_standard_picklists: bool = True,
    seed: int = 42,
) -> SalesforceSlice:
    """Extract a referentially-intact, Salesforce-ready slice from DuckDB."""
    if profile_name not in ORG_PROFILES:
        valid = ", ".join(sorted(ORG_PROFILES))
        raise ValueError(f"Unknown Salesforce profile '{profile_name}'. Choose from: {valid}")

    base = ORG_PROFILES[profile_name]
    profile = OrgLimitsProfile(
        name=base.name,
        description=base.description,
        storage_limit_mb=base.storage_limit_mb,
        max_total_records=max_records if max_records is not None else base.max_total_records,
        max_leads=max_leads if max_leads is not None else base.max_leads,
        include_contracts=include_contracts if include_contracts is not None else base.include_contracts,
        bytes_per_record=base.bytes_per_record,
    )

    if profile.max_total_records < 50:
        raise ValueError("max_records must be at least 50 to hold a coherent relational slice.")

    lead_budget = min(profile.max_leads, max(10, int(profile.max_total_records * 0.12)))

    con = duckdb.connect(str(duckdb_path), read_only=True)
    try:
        # Load users lookup so we can preserve synthetic rep names in Description / custom fields
        users_df = con.execute("SELECT user_id, full_name, role, is_active FROM users").fetchdf()
        user_name_map = dict(zip(users_df["user_id"], users_df["full_name"]))

        acct_ids, prod_ids = _select_account_families(
            con=con,
            max_total_records=profile.max_total_records,
            lead_budget=lead_budget,
            include_contracts=profile.include_contracts,
            seed=seed,
        )

        # Register selected IDs as temp tables for clean SQL filtering
        con.register("_sel_accounts", pd.DataFrame({"account_id": sorted(acct_ids)}))
        con.register("_sel_products", pd.DataFrame({"product_id": sorted(prod_ids)}))

        raw_products = con.execute(
            "SELECT p.* FROM products p JOIN _sel_products s USING (product_id) ORDER BY p.product_code"
        ).fetchdf()
        raw_accounts = con.execute(
            "SELECT a.* FROM accounts a JOIN _sel_accounts s USING (account_id) ORDER BY a.account_id"
        ).fetchdf()
        raw_contacts = con.execute(
            "SELECT c.* FROM contacts c JOIN _sel_accounts s USING (account_id) ORDER BY c.contact_id"
        ).fetchdf()
        raw_opps = con.execute(
            "SELECT o.* FROM opportunities o JOIN _sel_accounts s USING (account_id) ORDER BY o.close_date, o.opportunity_id"
        ).fetchdf()
        raw_olis = con.execute(
            """
            SELECT oli.*
            FROM opportunity_line_items oli
            JOIN _sel_accounts s USING (account_id)
            ORDER BY oli.opportunity_id, oli.opportunity_line_item_id
            """
        ).fetchdf()
        raw_contracts = (
            con.execute(
                "SELECT ct.* FROM contracts ct JOIN _sel_accounts s USING (account_id) ORDER BY ct.start_date, ct.contract_id"
            ).fetchdf()
            if profile.include_contracts
            else pd.DataFrame()
        )

        # Calculate exact remaining lead capacity so total records never exceeds profile.max_total_records
        non_lead_rows = (
            len(raw_products) * 2  # Product2 + PricebookEntry
            + len(raw_accounts)
            + len(raw_contacts)
            + len(raw_opps)
            + len(raw_olis)
            + len(raw_contracts)
        )
        actual_lead_limit = max(0, min(profile.max_leads, profile.max_total_records - non_lead_rows))

        # Sample unconverted leads stratified across lead_source & status
        if actual_lead_limit > 0:
            raw_leads = con.execute(
                f"""
                SELECT *
                FROM leads
                WHERE is_converted = FALSE
                ORDER BY hash(lead_id || '{seed}')
                LIMIT {actual_lead_limit}
                """
            ).fetchdf()
        else:
            raw_leads = pd.DataFrame()
    finally:
        con.close()

    # Build Salesforce-mapped DataFrames (standard fields + optional custom fields)
    sf_products = pd.DataFrame(
        [
            {
                "Synthetic_Id__c": r["product_id"],
                "Name": _clean_str(r["product_name"], 255),
                "ProductCode": _clean_str(r["product_code"], 255),
                "Family": _clean_str(r["product_pillar"], 40),
                "IsActive": bool(r["is_active"]),
                "Description": _clean_str(
                    f"{r['product_family']} > {r['product_subfamily']} | {r['revenue_type']} | {r['pricing_model']}",
                    4000,
                ),
                "Product_Pillar__c": _clean_str(r["product_pillar"], 80),
                "Product_Subfamily__c": _clean_str(r["product_subfamily"], 80),
                "Revenue_Type__c": _clean_str(r["revenue_type"], 80),
                "Is_Recurring__c": bool(r["is_recurring"]),
                "Pricing_Model__c": _clean_str(r["pricing_model"], 80),
            }
            for _, r in raw_products.iterrows()
        ]
    )

    sf_pricebook_entries = pd.DataFrame(
        [
            {
                "Product2_Synthetic_Id": r["product_id"],
                "ProductCode": _clean_str(r["product_code"], 255),
                "UnitPrice": _round_float(r["list_price"], 2),
                "IsActive": True,
                "UseStandardPrice": False,
            }
            for _, r in raw_products.iterrows()
        ]
    )

    sf_accounts = pd.DataFrame(
        [
            {
                "Synthetic_Id__c": r["account_id"],
                "Parent_Synthetic_Id": _clean_str(r["parent_account_id"]),
                "Name": _clean_str(r["account_name"], 255),
                "Type": (
                    STANDARD_ACCOUNT_TYPE_MAP.get(str(r["account_status"]), "Other")
                    if use_standard_picklists
                    else _clean_str(r["account_status"], 40)
                ),
                "Industry": "Hospitality",
                "BillingCity": _clean_str(r["billing_city"], 40),
                "BillingState": _clean_str(r["billing_state"], 80),
                "BillingCountry": "US",
                "Website": _clean_str(r["website"], 255),
                "NumberOfEmployees": int(r["employee_count"]) if pd.notna(r["employee_count"]) else None,
                "AnnualRevenue": _round_float(r["estimated_annual_gmv"], 2),
                "Description": _clean_str(
                    f"Segment: {r['segment']} | Cuisine: {r['cuisine_type']} | "
                    f"Locations: {int(r['location_count'])} | Status: {r['account_status']} | "
                    f"Owner: {user_name_map.get(r['owner_id'], r['owner_id'])}",
                    32000,
                ),
                "CreatedDate": _fmt_datetime(r["created_date"]),
                "Segment__c": _clean_str(r["segment"], 40),
                "Cuisine_Type__c": _clean_str(r["cuisine_type"], 80),
                "Location_Count__c": int(r["location_count"]) if pd.notna(r["location_count"]) else None,
                "Account_Status__c": _clean_str(r["account_status"], 40),
                "Billing_Region__c": _clean_str(r["billing_region"], 40),
                "Synthetic_Owner_Name__c": _clean_str(user_name_map.get(r["owner_id"]), 80),
            }
            for _, r in raw_accounts.iterrows()
        ]
    )

    sf_contacts = pd.DataFrame(
        [
            {
                "Synthetic_Id__c": r["contact_id"],
                "Account_Synthetic_Id": r["account_id"],
                "FirstName": _clean_str(r["first_name"], 40),
                "LastName": _clean_str(r["last_name"], 80) or "Unknown",
                "Email": _clean_str(r["email"], 80),
                "Phone": _clean_str(r["phone"], 40),
                "Title": _clean_str(r["title"], 128),
                "Description": _clean_str(
                    f"Buying Role: {r['buying_role']} | Primary: {'Yes' if r['is_primary_contact'] else 'No'} | "
                    f"Owner: {user_name_map.get(r['owner_id'], r['owner_id'])}",
                    32000,
                ),
                "CreatedDate": _fmt_datetime(r["created_date"]),
                "Buying_Role__c": _clean_str(r["buying_role"], 80),
                "Is_Primary_Contact__c": bool(r["is_primary_contact"]),
                "Synthetic_Owner_Name__c": _clean_str(user_name_map.get(r["owner_id"]), 80),
            }
            for _, r in raw_contacts.iterrows()
        ]
    )

    sf_leads = pd.DataFrame(
        [
            {
                "Synthetic_Id__c": r["lead_id"],
                "FirstName": _clean_str(r["first_name"], 40),
                "LastName": _clean_str(r["last_name"], 80) or "Unknown",
                "Email": _clean_str(r["email"], 80),
                "Company": _clean_str(r["company_name"], 255) or "Unknown Restaurant",
                "Title": _clean_str(r["title"], 128),
                "State": _clean_str(r["state"], 80),
                "Country": "US",
                "Industry": "Hospitality",
                "LeadSource": _clean_str(r["lead_source"], 40),
                "Status": (
                    STANDARD_LEAD_STATUS_MAP.get(str(r["status"]), "Working - Contacted")
                    if use_standard_picklists
                    else _clean_str(r["status"], 40)
                ),
                "Description": _clean_str(
                    f"Segment: {r['segment']} | Cuisine: {r['cuisine_type']} | "
                    f"Est. Locations: {int(r['estimated_locations'])} | "
                    f"Synthetic Status: {r['status']} | MQL: {bool(r['is_mql'])} | SQL: {bool(r['is_sql'])}",
                    32000,
                ),
                "CreatedDate": _fmt_datetime(r["created_date"]),
                "Segment__c": _clean_str(r["segment"], 40),
                "Cuisine_Type__c": _clean_str(r["cuisine_type"], 80),
                "Estimated_Locations__c": (
                    int(r["estimated_locations"]) if pd.notna(r["estimated_locations"]) else None
                ),
                "Synthetic_Status__c": _clean_str(r["status"], 40),
                "Is_MQL__c": bool(r["is_mql"]),
                "Is_SQL__c": bool(r["is_sql"]),
                "Synthetic_Owner_Name__c": _clean_str(user_name_map.get(r["owner_id"]), 80),
            }
            for _, r in raw_leads.iterrows()
        ]
    )

    sf_opportunities = pd.DataFrame(
        [
            {
                "Synthetic_Id__c": r["opportunity_id"],
                "Account_Synthetic_Id": r["account_id"],
                "Name": _clean_str(r["opportunity_name"], 120),
                "Type": _clean_str(r["opportunity_type"], 40),
                "StageName": (
                    STANDARD_STAGE_MAP.get(str(r["stage_name"]), str(r["stage_name"]))
                    if use_standard_picklists
                    else _clean_str(r["stage_name"], 40)
                ),
                "CloseDate": _fmt_date(r["close_date"]),
                "Amount": _round_float(r["amount_tcv"], 2),
                "Probability": int(r["probability"]) if pd.notna(r["probability"]) else None,
                "LeadSource": _clean_str(r["lead_source"], 40),
                "NextStep": _clean_str(r["next_step"], 255),
                "Description": _clean_str(
                    f"Segment: {r['segment']} | Raw Stage: {r['stage_name']} | "
                    f"Total ARR: ${float(r['total_arr']):,.2f} "
                    f"(New: ${float(r['new_arr']):,.2f}, Exp: ${float(r['expansion_arr']):,.2f}, "
                    f"Ren: ${float(r['renewal_arr']):,.2f}) | "
                    f"Pushes: {int(r['push_count'])} | Term: {int(r['term_months'])}m | "
                    f"Owner: {user_name_map.get(r['owner_id'], r['owner_id'])}",
                    32000,
                ),
                "CreatedDate": _fmt_datetime(r["created_date"]),
                "Segment__c": _clean_str(r["segment"], 40),
                "New_ARR__c": _round_float(r["new_arr"], 2),
                "Expansion_ARR__c": _round_float(r["expansion_arr"], 2),
                "Renewal_ARR__c": _round_float(r["renewal_arr"], 2),
                "Contraction_ARR__c": _round_float(r["contraction_arr"], 2),
                "Total_ARR__c": _round_float(r["total_arr"], 2),
                "One_Time_Revenue__c": _round_float(r["one_time_revenue"], 2),
                "Term_Months__c": int(r["term_months"]) if pd.notna(r["term_months"]) else None,
                "Push_Count__c": int(r["push_count"]) if pd.notna(r["push_count"]) else 0,
                "Discount_Pct__c": _round_float(float(r["discount_pct"]) * 100.0, 2)
                if pd.notna(r["discount_pct"])
                else None,
                "Closed_Lost_Reason__c": _clean_str(r["closed_lost_reason"], 80),
                "Synthetic_Owner_Name__c": _clean_str(user_name_map.get(r["owner_id"]), 80),
            }
            for _, r in raw_opps.iterrows()
        ]
    )

    # Note: We populate Quantity + TotalPrice (NOT UnitPrice or Discount) so Salesforce
    # computes UnitPrice automatically and Opportunity.Amount rolls up to exact amount_tcv.
    sf_olis = pd.DataFrame(
        [
            {
                "Synthetic_Id__c": r["opportunity_line_item_id"],
                "Opportunity_Synthetic_Id": r["opportunity_id"],
                "Product2_Synthetic_Id": r["product_id"],
                "Quantity": int(r["quantity"]),
                "TotalPrice": _round_float(r["total_price_tcv"], 2),
                "Description": _clean_str(
                    f"Term: {int(r['term_months'])}m | ARR: ${float(r['total_arr']):,.2f} | "
                    f"One-Time: ${float(r['one_time_amount']):,.2f} | "
                    f"Discount: {float(r['discount_pct']) * 100:.1f}%",
                    255,
                ),
                "New_ARR__c": _round_float(r["new_arr"], 2),
                "Expansion_ARR__c": _round_float(r["expansion_arr"], 2),
                "Renewal_ARR__c": _round_float(r["renewal_arr"], 2),
                "Total_ARR__c": _round_float(r["total_arr"], 2),
                "One_Time_Amount__c": _round_float(r["one_time_amount"], 2),
                "Term_Months__c": int(r["term_months"]) if pd.notna(r["term_months"]) else None,
                "Discount_Pct__c": _round_float(float(r["discount_pct"]) * 100.0, 2)
                if pd.notna(r["discount_pct"])
                else None,
            }
            for _, r in raw_olis.iterrows()
        ]
    )

    sf_contracts = pd.DataFrame(
        [
            {
                "Synthetic_Id__c": r["contract_id"],
                "Account_Synthetic_Id": r["account_id"],
                "StartDate": _fmt_date(r["start_date"]),
                "ContractTerm": max(1, int(r["contract_term_months"])),
                # Salesforce requires inserting Contracts in 'Draft' status first.
                "Status": "Draft",
                "Target_Status": str(r["status"]),
                "Description": _clean_str(
                    f"Contract ARR: ${float(r['contract_arr']):,.2f} | "
                    f"Status: {r['status']} | Auto-Renew: {bool(r['auto_renew'])} | "
                    f"Uplift: {float(r['annual_uplift_pct']) * 100:.1f}% | "
                    f"Owner: {user_name_map.get(r['owner_id'], r['owner_id'])}",
                    32000,
                ),
                "Contract_ARR__c": _round_float(r["contract_arr"], 2),
                "Auto_Renew__c": bool(r["auto_renew"]),
                "Annual_Uplift_Pct__c": _round_float(float(r["annual_uplift_pct"]) * 100.0, 2)
                if pd.notna(r["annual_uplift_pct"])
                else None,
                "Synthetic_Status__c": _clean_str(r["status"], 40),
                "Synthetic_Owner_Name__c": _clean_str(user_name_map.get(r["owner_id"]), 80),
            }
            for _, r in raw_contracts.iterrows()
        ]
    )

    tables: dict[str, pd.DataFrame] = {
        "Product2": sf_products,
        "PricebookEntry": sf_pricebook_entries,
        "Account": sf_accounts,
        "Contact": sf_contacts,
        "Lead": sf_leads,
        "Opportunity": sf_opportunities,
        "OpportunityLineItem": sf_olis,
    }
    if profile.include_contracts:
        tables["Contract"] = sf_contracts

    counts = {name: len(df) for name, df in tables.items()}
    total_records = sum(counts.values())
    est_mb = round((total_records * profile.bytes_per_record) / (1024 * 1024), 2)

    seg_counts = (
        raw_accounts["segment"].value_counts().to_dict() if len(raw_accounts) else {}
    )
    open_opps = int((~raw_opps["is_closed"]).sum()) if len(raw_opps) else 0
    won_opps = int(raw_opps["is_won"].sum()) if len(raw_opps) else 0
    child_accounts = int(raw_accounts["parent_account_id"].notna().sum()) if len(raw_accounts) else 0

    summary = {
        "profile": asdict(profile),
        "seed": seed,
        "use_standard_picklists": use_standard_picklists,
        "counts": counts,
        "total_records": total_records,
        "estimated_storage_mb": est_mb,
        "storage_utilization_pct": round(100.0 * est_mb / profile.storage_limit_mb, 1),
        "remaining_headroom_records": max(0, profile.theoretical_max_records - total_records),
        "account_segments": seg_counts,
        "child_franchise_accounts": child_accounts,
        "open_opportunities": open_opps,
        "closed_won_opportunities": won_opps,
        "stage_mapping": STANDARD_STAGE_MAP if use_standard_picklists else "raw",
    }

    return SalesforceSlice(
        profile=profile,
        seed=seed,
        use_standard_picklists=use_standard_picklists,
        tables=tables,
        summary=summary,
    )


EXPORT_FILENAMES: dict[str, str] = {
    "Product2": "01_Product2.csv",
    "PricebookEntry": "02_PricebookEntry.csv",
    "Account": "03_Account.csv",
    "Contact": "04_Contact.csv",
    "Lead": "05_Lead.csv",
    "Opportunity": "06_Opportunity.csv",
    "OpportunityLineItem": "07_OpportunityLineItem.csv",
    "Contract": "08_Contract.csv",
}


def export_salesforce_csvs(
    sf_slice: SalesforceSlice,
    output_dir: str | Path,
) -> Path:
    """Write dependency-ordered Salesforce CSVs and manifest.json to output_dir."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    written_files: dict[str, str] = {}
    for obj_name, df in sf_slice.tables.items():
        fname = EXPORT_FILENAMES.get(obj_name, f"{obj_name}.csv")
        fpath = out / fname
        df.to_csv(fpath, index=False)
        written_files[obj_name] = fname

    manifest = {
        **sf_slice.summary,
        "load_order": list(sf_slice.tables.keys()),
        "files": written_files,
        "notes": [
            "All synthetic owner_ids map to the target org user (Dev Edition has only 2 User licenses).",
            "Account ParentId requires a 2-pass load (insert Accounts first, then update ParentId).",
            "PricebookEntry requires querying the Standard Price Book (SELECT Id FROM Pricebook2 WHERE IsStandard = true).",
            "Contract must be inserted with Status='Draft' before activating.",
        ],
    }
    manifest_path = out / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest_path
