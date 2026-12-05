"""Calendar, fiscal quarter, seasonality, and hockey-stick helpers."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

import numpy as np


def add_months(d: date, months: int) -> date:
    """Add calendar months while clamping day to end of target month."""
    month_idx = d.month - 1 + months
    year = d.year + month_idx // 12
    month = month_idx % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def quarter_end(d: date) -> date:
    q = (d.month - 1) // 3 + 1
    end_month = q * 3
    last_day = calendar.monthrange(d.year, end_month)[1]
    return date(d.year, end_month, last_day)


def quarter_start(d: date) -> date:
    q = (d.month - 1) // 3 + 1
    return date(d.year, (q - 1) * 3 + 1, 1)


def fiscal_quarter_label(d: date) -> str:
    q = (d.month - 1) // 3 + 1
    return f"FY{str(d.year)[2:]}-Q{q}"


def month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def month_end(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def clamp_date(d: date, low: date, high: date) -> date:
    if d < low:
        return low
    if d > high:
        return high
    return d


def monthly_pipeline_gen_weight(d: date) -> float:
    """Seasonal + event-driven weight for pipeline/lead creation on a given date.

    Captures:
    - Steady YoY growth across FY23 -> FY24 -> FY25
    - Q1 post-holiday ramp (Jan softer, Feb/Mar rebound)
    - Annual May Restaurant Trade Show (NRA Show) pipe-gen spike in May-Jun
    - Slight summer lull in Jul-Aug (except Q3 2025 product launch spike in Aug-Sep 2025)
    - Strong Q4 push in Oct-Nov, slight holiday slowdown late Dec
    """
    year_growth = {2023: 0.90, 2024: 1.00, 2025: 1.12, 2026: 1.16}.get(d.year, 1.0)
    month_season = {
        1: 0.82,   # Q1 refill starts slow after Q4 pull-in/cannibalization
        2: 0.96,
        3: 1.06,
        4: 1.04,
        5: 1.38,   # Annual NRA Restaurant Trade Show spike
        6: 1.16,   # Post-show follow-up pipe gen
        7: 0.90,   # Post-spike cannibalization / summer dip
        8: 0.92,
        9: 1.05,
        10: 1.15,
        11: 1.12,
        12: 0.88,
    }[d.month]

    # Storyline: Q3 2025 major AI & Back-of-House product launch surge
    event_boost = 1.0
    if d.year == 2025 and d.month in (8, 9):
        event_boost = 1.24
    # Storyline: Q1 2025 mild pipeline dip after aggressive Q4 2024 pull-ins
    if d.year == 2025 and d.month == 1:
        event_boost = 0.84

    # Weekday vs weekend weighting (B2B CRM activity mostly Mon-Fri)
    weekday_weight = 1.0 if d.weekday() < 5 else 0.14
    return year_growth * month_season * event_boost * weekday_weight


def sample_dates_weighted(
    rng: np.random.Generator,
    start: date,
    end: date,
    n: int,
) -> list[date]:
    """Sample n dates between start and end (inclusive) using B2B seasonality weights."""
    total_days = (end - start).days + 1
    all_dates = [start + timedelta(days=i) for i in range(total_days)]
    weights = np.array([monthly_pipeline_gen_weight(d) for d in all_dates], dtype=float)
    weights /= weights.sum()
    idx = rng.choice(total_days, size=n, p=weights)
    return [all_dates[int(i)] for i in idx]


def apply_hockey_stick_close_date(
    rng: np.random.Generator,
    raw_close: date,
    segment: str,
    is_won: bool,
    max_date: date,
) -> date:
    """Pull a realistic share of won deals toward month-end / quarter-end."""
    if not is_won:
        return min(raw_close, max_date)

    # Quarter-end pull stronger for Mid-Market and Enterprise
    qe_prob = {"SMB": 0.22, "Mid-Market": 0.38, "Enterprise": 0.50}[segment]
    me_prob = {"SMB": 0.30, "Mid-Market": 0.24, "Enterprise": 0.18}[segment]

    roll = rng.random()
    qe = quarter_end(raw_close)
    me = month_end(raw_close)

    if roll < qe_prob and qe <= max_date:
        # Within final 10 days of the quarter
        offset = int(rng.integers(0, 10))
        candidate = qe - timedelta(days=offset)
        if candidate >= raw_close - timedelta(days=20):
            return min(candidate, max_date)
    elif roll < qe_prob + me_prob and me <= max_date:
        offset = int(rng.integers(0, 6))
        candidate = me - timedelta(days=offset)
        if candidate >= raw_close - timedelta(days=12):
            return min(candidate, max_date)

    return min(raw_close, max_date)
