"""Generator for restaurant Accounts (with franchise hierarchy) and Contacts."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from faker import Faker

from synthetic_crm.config import SimulationConfig
from synthetic_crm.utils.ids import SalesforceIdGenerator

CUISINES = [
    "Full Service",
    "Fast Casual",
    "QSR",
    "Bar & Nightlife",
    "Bakery & Cafe",
    "Fine Dining",
]
CUISINE_WEIGHTS_BY_SEG = {
    "SMB": [0.34, 0.20, 0.14, 0.14, 0.12, 0.06],
    "Mid-Market": [0.30, 0.28, 0.20, 0.09, 0.08, 0.05],
    "Enterprise": [0.22, 0.30, 0.34, 0.05, 0.07, 0.02],
}

REGION_STATES = {
    "Northeast": [("NY", "New York"), ("MA", "Boston"), ("PA", "Philadelphia"), ("NJ", "Newark"), ("CT", "Hartford")],
    "Southeast": [("FL", "Miami"), ("GA", "Atlanta"), ("NC", "Charlotte"), ("TN", "Nashville"), ("VA", "Richmond")],
    "Midwest": [("IL", "Chicago"), ("OH", "Columbus"), ("MI", "Detroit"), ("MN", "Minneapolis"), ("MO", "Kansas City")],
    "Southwest": [("TX", "Austin"), ("TX", "Dallas"), ("AZ", "Phoenix"), ("CO", "Denver"), ("NV", "Las Vegas")],
    "West": [("CA", "Los Angeles"), ("CA", "San Francisco"), ("WA", "Seattle"), ("OR", "Portland"), ("CA", "San Diego")],
}

ADJECTIVES = [
    "Red", "Blue", "Golden", "Silver", "Copper", "Iron", "Wild", "Urban", "Rustic",
    "Coastal", "Harbor", "Summit", "Canyon", "Cedar", "Maple", "Oak", "Pine", "Sage",
    "Ember", "Bramble", "Velvet", "Saffron", "Olive", "Juniper", "Bistro", "Craft",
    "Heritage", "Beacon", "Union", "Foundry", "Market", "Sunbelt", "Pacific", "Atlantic",
    "Midtown", "Southside", "Northstar", "Highland", "Riverfront", "Cornerstone",
]
NOUNS_BY_CUISINE = {
    "Full Service": ["Tavern", "Kitchen", "Grill", "Table", "House", "Eatery", "Smokehouse", "Steakhouse", "Trattoria", "Brasserie"],
    "Fast Casual": ["Bowls", "Tacos", "Greens", "Noodle Co", "Pita & Co", "Burgers", "Provisions", "Fresh Kitchen", "Wrap House", "Poke Co"],
    "QSR": ["Express", "Drive-In", "Chicken Co", "Burger Barn", "Wings", "Subs", "Pizza Co", "Fries & Shakes", "Hot Chicken", "Sliders"],
    "Bar & Nightlife": ["Taproom", "Brewing Co", "Cocktail Club", "Saloon", "Public House", "Lounge", "Cask & Barrel", "Social Club", "Ale House", "Speakeasy"],
    "Bakery & Cafe": ["Roasters", "Coffee Co", "Bakery", "Patisserie", "Bagel Works", "Espresso Bar", "Bread Co", "Donut Shop", "Tea House", "Bakehouse"],
    "Fine Dining": ["Osteria", "Chophouse", "Bistro", "Supper Club", "Cellar", "Dining Room", "Prime", "Raw Bar", "Atelier", "Bouchon"],
}
GROUP_SUFFIXES = [
    "Hospitality Group", "Restaurant Group", "Dining Collective", "Brands",
    "Concepts", "Food Group", "Franchise Partners", "Kitchens",
]

CONTACT_TITLES_BY_SEG = {
    "SMB": [
        ("Owner / Founder", "Decision Maker"),
        ("General Manager", "Champion"),
        ("Managing Partner", "Decision Maker"),
        ("Kitchen Manager", "Influencer"),
        ("Bookkeeper / Office Manager", "Evaluator"),
    ],
    "Mid-Market": [
        ("CEO / Founder", "Executive Sponsor"),
        ("VP of Operations", "Decision Maker"),
        ("Director of Finance / Controller", "Economic Buyer"),
        ("Director of IT & Systems", "Technical Evaluator"),
        ("Regional General Manager", "Champion"),
        ("Director of Marketing", "Influencer"),
    ],
    "Enterprise": [
        ("Chief Operating Officer", "Executive Sponsor"),
        ("Chief Financial Officer", "Economic Buyer"),
        ("Chief Information Officer", "Technical Decision Maker"),
        ("VP of Restaurant Technology", "Champion"),
        ("VP of Franchise Operations", "Decision Maker"),
        ("Director of POS & Payments", "Technical Evaluator"),
        ("VP of Supply Chain", "Influencer"),
    ],
}


def _sample_locations(rng: np.random.Generator, seg: str) -> int:
    if seg == "SMB":
        return int(rng.choice([1, 2], p=[0.76, 0.24]))
    if seg == "Mid-Market":
        # Log-normal clamped to 3..25 with mean ~8.5
        val = int(round(np.exp(rng.normal(2.02, 0.55))))
        return int(np.clip(val, 3, 25))
    # Enterprise: 26..220 with mean ~58
    val = int(round(np.exp(rng.normal(3.96, 0.48))))
    return int(np.clip(val, 26, 220))


def generate_accounts_and_contacts(
    cfg: SimulationConfig,
    users_df: pd.DataFrame,
    rng: np.random.Generator,
    fake: Faker,
    id_gen: SalesforceIdGenerator,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generate ~8,000 restaurant Accounts and ~22,000 Contacts."""
    n_accounts = cfg.scale.total_accounts
    segs = list(cfg.segments.keys())
    seg_probs = [cfg.segments[s].account_share for s in segs]
    assigned_segs = rng.choice(segs, size=n_accounts, p=seg_probs)

    # Lookup user pools by role & segment
    active_aes: dict[str, list[str]] = {}
    inactive_aes: dict[str, list[str]] = {}
    active_csms: dict[str, list[str]] = {}
    for seg in segs:
        ae_mask = (users_df["role"] == "Account Executive") & (users_df["segment"] == seg)
        active_aes[seg] = users_df.loc[ae_mask & users_df["is_active"], "user_id"].tolist()
        inactive_aes[seg] = users_df.loc[ae_mask & (~users_df["is_active"]), "user_id"].tolist()
        csm_mask = (users_df["role"] == "Customer Success Manager") & (users_df["segment"] == seg) & users_df["is_active"]
        active_csms[seg] = users_df.loc[csm_mask, "user_id"].tolist()
        if not active_csms[seg]:
            active_csms[seg] = users_df.loc[users_df["role"] == "Customer Success Manager", "user_id"].tolist()

    regions = list(REGION_STATES.keys())
    region_probs = [0.23, 0.22, 0.17, 0.18, 0.20]

    account_rows: list[dict] = []
    used_names: set[str] = set()

    # Pre-create ~120 parent holding / franchise brands among Enterprise & Mid-Market
    ent_indices = [i for i, s in enumerate(assigned_segs) if s == "Enterprise"]
    parent_candidates: list[str] = []

    for i in range(n_accounts):
        seg = str(assigned_segs[i])
        cuisine = str(rng.choice(CUISINES, p=CUISINE_WEIGHTS_BY_SEG[seg]))
        region = str(rng.choice(regions, p=region_probs))
        state, city = REGION_STATES[region][int(rng.integers(0, len(REGION_STATES[region])))]
        locs = _sample_locations(rng, seg)

        # Generate distinct restaurant name
        for _ in range(10):
            adj = ADJECTIVES[int(rng.integers(0, len(ADJECTIVES)))]
            noun = NOUNS_BY_CUISINE[cuisine][int(rng.integers(0, len(NOUNS_BY_CUISINE[cuisine])))]
            if seg == "SMB":
                candidate = f"{adj} {noun}"
                if rng.random() < 0.25:
                    candidate = f"{fake.last_name()}'s {noun}"
            elif seg == "Mid-Market":
                if rng.random() < 0.55:
                    candidate = f"{adj} {noun} {GROUP_SUFFIXES[int(rng.integers(0, 4))]}"
                else:
                    candidate = f"{fake.last_name()} {GROUP_SUFFIXES[int(rng.integers(0, 5))]}"
            else:
                candidate = f"{adj} {fake.last_name()} {GROUP_SUFFIXES[int(rng.integers(0, len(GROUP_SUFFIXES)))]}"
            if candidate not in used_names:
                used_names.add(candidate)
                break
        else:
            candidate = f"{adj} {noun} #{i + 1}"

        # Realistic per-location metrics
        emp_per_loc = {
            "QSR": 18, "Fast Casual": 20, "Bakery & Cafe": 14,
            "Bar & Nightlife": 22, "Full Service": 32, "Fine Dining": 38,
        }[cuisine]
        employees = max(4, int(locs * emp_per_loc * rng.uniform(0.75, 1.35)))

        gmv_per_loc = {
            "QSR": 1_350_000, "Fast Casual": 1_550_000, "Bakery & Cafe": 850_000,
            "Bar & Nightlife": 1_450_000, "Full Service": 2_100_000, "Fine Dining": 3_200_000,
        }[cuisine]
        est_gmv = round(float(locs * gmv_per_loc * rng.uniform(0.70, 1.40)), 2)

        # Owner assignment (inject small inactive-owner hygiene rate)
        if inactive_aes[seg] and rng.random() < cfg.hygiene.inactive_owner_rate:
            owner_id = inactive_aes[seg][int(rng.integers(0, len(inactive_aes[seg])))]
        else:
            owner_id = active_aes[seg][int(rng.integers(0, len(active_aes[seg])))]

        csm_id = active_csms[seg][int(rng.integers(0, len(active_csms[seg])))]

        acc_id = id_gen.next_id("account")
        if seg == "Enterprise" and len(parent_candidates) < 85:
            parent_candidates.append(acc_id)

        # Legacy accounts created 2020-2022, prospect accounts spread 2022-2025
        created_d = cfg.dates.legacy_earliest_date + timedelta(
            days=int(rng.integers(0, (cfg.dates.snapshot_date - cfg.dates.legacy_earliest_date).days))
        )

        slug = "".join(ch.lower() for ch in candidate if ch.isalnum())[:24]
        account_rows.append(
            {
                "account_id": acc_id,
                "account_name": candidate,
                "parent_account_id": None,
                "segment": seg,
                "cuisine_type": cuisine,
                "location_count": locs,
                "initial_location_count": locs,
                "employee_count": employees,
                "estimated_annual_gmv": est_gmv,
                "billing_region": region,
                "billing_state": state,
                "billing_city": city,
                "website": f"https://www.{slug}.com",
                "account_status": "Prospect",  # Updated by lifecycle engine
                "initial_customer_date": None,  # Updated by lifecycle engine
                "owner_id": owner_id,
                "csm_owner_id": csm_id,
                "created_date": created_d,
            }
        )

    # Link ~12% of Mid-Market & ~25% of non-parent Enterprise accounts as subsidiaries/franchisees
    parent_set = set(parent_candidates)
    for row in account_rows:
        if row["account_id"] in parent_set:
            continue
        if row["segment"] == "Enterprise" and rng.random() < 0.25 and parent_candidates:
            row["parent_account_id"] = parent_candidates[int(rng.integers(0, len(parent_candidates)))]
        elif row["segment"] == "Mid-Market" and rng.random() < 0.14 and parent_candidates:
            row["parent_account_id"] = parent_candidates[int(rng.integers(0, len(parent_candidates)))]

    accounts_df = pd.DataFrame(account_rows)

    # Generate Contacts (2-4 per account -> ~22,000 contacts)
    contact_rows: list[dict] = []
    for row in account_rows:
        seg = row["segment"]
        n_contacts = {
            "SMB": int(rng.choice([2, 3], p=[0.65, 0.35])),
            "Mid-Market": int(rng.choice([3, 4], p=[0.60, 0.40])),
            "Enterprise": int(rng.choice([4, 5, 6], p=[0.45, 0.35, 0.20])),
        }[seg]
        titles_pool = CONTACT_TITLES_BY_SEG[seg]
        domain = row["website"].replace("https://www.", "")
        for c_idx in range(n_contacts):
            first = fake.first_name()
            last = fake.last_name()
            title, buying_role = titles_pool[c_idx % len(titles_pool)]
            cid = id_gen.next_id("contact")
            c_created = min(
                cfg.dates.snapshot_date,
                row["created_date"] + timedelta(days=int(rng.integers(0, 60))),
            )
            # Minor realistic phone format messiness
            phone_fmt = int(rng.integers(0, 4))
            d1, d2, d3 = int(rng.integers(200, 999)), int(rng.integers(200, 999)), int(rng.integers(1000, 9999))
            if phone_fmt == 0:
                phone = f"({d1}) {d2}-{d3}"
            elif phone_fmt == 1:
                phone = f"{d1}-{d2}-{d3}"
            elif phone_fmt == 2:
                phone = f"+1{d1}{d2}{d3}"
            else:
                phone = None  # ~25% missing phone
            contact_rows.append(
                {
                    "contact_id": cid,
                    "account_id": row["account_id"],
                    "first_name": first,
                    "last_name": last,
                    "full_name": f"{first} {last}",
                    "email": f"{first.lower()}.{last.lower()}@{domain}",
                    "phone": phone,
                    "title": title,
                    "buying_role": buying_role,
                    "is_primary_contact": c_idx == 0,
                    "owner_id": row["owner_id"],
                    "created_date": c_created,
                }
            )

    contacts_df = pd.DataFrame(contact_rows)
    return accounts_df, contacts_df
