"""Generator for Salesforce Users (GTM org hierarchy, quotas, ramp, performance)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from faker import Faker

from synthetic_crm.config import SimulationConfig
from synthetic_crm.utils.ids import SalesforceIdGenerator

REGIONS = ["Northeast", "Southeast", "Midwest", "Southwest", "West"]


def generate_users(
    cfg: SimulationConfig,
    rng: np.random.Generator,
    fake: Faker,
    id_gen: SalesforceIdGenerator,
) -> pd.DataFrame:
    """Generate ~220 Salesforce users across CRO -> VP -> RVP -> Manager -> IC hierarchy."""
    rows: list[dict] = []
    domain = cfg.company_name.lower().replace(" ", "") + ".com"
    snap = cfg.dates.snapshot_date
    start = cfg.dates.start_date

    def _add_user(
        role: str,
        department: str,
        segment: str,
        region: str,
        manager_id: str | None,
        annual_quota: float,
        hire_date: date,
        is_active: bool,
        term_date: date | None,
        perf_mult: float,
    ) -> str:
        uid = id_gen.next_id("user")
        first = fake.first_name()
        last = fake.last_name()
        email = f"{first.lower()}.{last.lower()}.{uid[-4:].lower()}@{domain}"
        ramp_months = {"SMB": 3, "Mid-Market": 4, "Enterprise": 6}.get(segment, 3)
        ramp_end = hire_date + timedelta(days=ramp_months * 30)
        rows.append(
            {
                "user_id": uid,
                "first_name": first,
                "last_name": last,
                "full_name": f"{first} {last}",
                "email": email,
                "role": role,
                "department": department,
                "segment": segment,
                "region": region,
                "manager_id": manager_id,
                "annual_quota": round(float(annual_quota), 2),
                "hire_date": hire_date,
                "ramp_end_date": ramp_end,
                "is_active": is_active,
                "termination_date": term_date,
                "performance_multiplier": round(float(perf_mult), 3),
            }
        )
        return uid

    # Executive leadership
    cro_id = _add_user(
        "Chief Revenue Officer", "Sales", "All", "National", None, 0.0,
        date(2020, 2, 1), True, None, 1.0,
    )
    vp_sales_id = _add_user(
        "VP of Sales", "Sales", "All", "National", cro_id, 0.0,
        date(2020, 6, 15), True, None, 1.0,
    )
    vp_cs_id = _add_user(
        "VP of Customer Success", "Customer Success", "All", "National", cro_id, 0.0,
        date(2020, 8, 1), True, None, 1.0,
    )
    vp_mktg_id = _add_user(
        "VP of Revenue Operations", "RevOps", "All", "National", cro_id, 0.0,
        date(2021, 1, 10), True, None, 1.0,
    )

    # RVPs per segment
    rvp_by_seg: dict[str, str] = {}
    for seg in ["SMB", "Mid-Market", "Enterprise"]:
        rvp_by_seg[seg] = _add_user(
            f"RVP Sales - {seg}", "Sales", seg, "National", vp_sales_id, 0.0,
            date(2021, int(rng.integers(1, 10)), 1), True, None, 1.0,
        )

    # Sales Managers per segment & region
    mgr_by_seg_reg: dict[tuple[str, str], str] = {}
    mgr_counts = {"SMB": 5, "Mid-Market": 5, "Enterprise": 3}
    for seg, count in mgr_counts.items():
        for i in range(count):
            reg = REGIONS[i % len(REGIONS)]
            mgr_id = _add_user(
                f"Sales Manager - {seg}", "Sales", seg, reg, rvp_by_seg[seg], 0.0,
                date(2021, int(rng.integers(1, 12)), 1), True, None, 1.0,
            )
            mgr_by_seg_reg[(seg, reg)] = mgr_id

    # Account Executives (Pareto performance distribution, ~15% departed over 3 yrs)
    ae_counts = {"SMB": 44, "Mid-Market": 38, "Enterprise": 24}
    ae_quotas = {"SMB": 750_000.0, "Mid-Market": 1_350_000.0, "Enterprise": 2_200_000.0}
    for seg, count in ae_counts.items():
        # Log-normal performance multipliers so top 20% outperform strongly
        raw_perf = rng.lognormal(mean=-0.05, sigma=0.38, size=count)
        raw_perf = np.clip(raw_perf, 0.45, 2.15)
        for i in range(count):
            reg = REGIONS[i % len(REGIONS)]
            mgr_id = mgr_by_seg_reg.get((seg, reg), mgr_by_seg_reg[(seg, REGIONS[0])])
            # 60% tenured before start_date, 40% hired during 2023-2025
            if rng.random() < 0.60:
                hire_d = date(2021, 1, 1) + timedelta(days=int(rng.integers(0, 720)))
            else:
                hire_d = start + timedelta(days=int(rng.integers(0, (snap - start).days - 60)))
            is_departed = rng.random() < 0.16
            term_d = None
            if is_departed:
                min_term = max(hire_d + timedelta(days=150), start + timedelta(days=60))
                if min_term < snap - timedelta(days=15):
                    term_d = min_term + timedelta(days=int(rng.integers(0, (snap - min_term).days)))
                else:
                    is_departed = False
            _add_user(
                "Account Executive",
                "Sales",
                seg,
                reg,
                mgr_id,
                ae_quotas[seg],
                hire_d,
                not is_departed,
                term_d,
                float(raw_perf[i]),
            )

    # Account Managers / Renewal & Expansion Reps
    am_counts = {"SMB": 12, "Mid-Market": 12, "Enterprise": 8}
    am_quotas = {"SMB": 1_200_000.0, "Mid-Market": 2_400_000.0, "Enterprise": 4_500_000.0}
    for seg, count in am_counts.items():
        raw_perf = np.clip(rng.lognormal(mean=0.0, sigma=0.25, size=count), 0.60, 1.70)
        for i in range(count):
            reg = REGIONS[i % len(REGIONS)]
            hire_d = date(2021, 1, 1) + timedelta(days=int(rng.integers(0, 1100)))
            is_departed = rng.random() < 0.12
            term_d = None
            if is_departed:
                min_term = max(hire_d + timedelta(days=180), start + timedelta(days=90))
                if min_term < snap - timedelta(days=20):
                    term_d = min_term + timedelta(days=int(rng.integers(0, (snap - min_term).days)))
                else:
                    is_departed = False
            _add_user(
                "Account Manager",
                "Customer Success",
                seg,
                reg,
                vp_cs_id,
                am_quotas[seg],
                hire_d,
                not is_departed,
                term_d,
                float(raw_perf[i]),
            )

    # CSMs (Customer Success Managers)
    for i in range(24):
        seg = ["SMB", "Mid-Market", "Enterprise"][i % 3]
        reg = REGIONS[i % len(REGIONS)]
        hire_d = date(2021, 1, 1) + timedelta(days=int(rng.integers(0, 1200)))
        _add_user(
            "Customer Success Manager", "Customer Success", seg, reg, vp_cs_id, 0.0,
            hire_d, rng.random() > 0.10, None, 1.0,
        )

    # BDRs / SDRs
    bdr_mgr_id = _add_user(
        "BDR Manager", "Sales Development", "All", "National", vp_sales_id, 0.0,
        date(2021, 6, 1), True, None, 1.0,
    )
    for i in range(26):
        seg = ["SMB", "Mid-Market", "Enterprise"][0 if i < 12 else (1 if i < 21 else 2)]
        reg = REGIONS[i % len(REGIONS)]
        hire_d = date(2022, 1, 1) + timedelta(days=int(rng.integers(0, 1150)))
        is_departed = rng.random() < 0.20
        term_d = None
        if is_departed and hire_d + timedelta(days=150) < snap:
            term_d = hire_d + timedelta(days=int(rng.integers(150, max(151, (snap - hire_d).days))))
        else:
            is_departed = False
        _add_user(
            "BDR", "Sales Development", seg, reg, bdr_mgr_id, 0.0,
            hire_d, not is_departed, term_d, float(np.clip(rng.normal(1.0, 0.25), 0.5, 1.6)),
        )

    # Solutions Engineers & RevOps Admins
    for i in range(10):
        seg = "Enterprise" if i < 4 else "Mid-Market"
        reg = REGIONS[i % len(REGIONS)]
        _add_user(
            "Solutions Engineer", "Sales Engineering", seg, reg, vp_sales_id, 0.0,
            date(2021, 6, 1) + timedelta(days=int(rng.integers(0, 900))), True, None, 1.0,
        )
    for i in range(4):
        _add_user(
            "RevOps Admin", "RevOps", "All", "National", vp_mktg_id, 0.0,
            date(2021, 3, 1), True, None, 1.0,
        )

    return pd.DataFrame(rows)
