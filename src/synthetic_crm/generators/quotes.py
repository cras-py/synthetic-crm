"""Generator for Salesforce CPQ Quotes and Quote Lines with realistic hygiene defects."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from synthetic_crm.config import SimulationConfig
from synthetic_crm.utils.ids import SalesforceIdGenerator


def generate_quotes_and_lines(
    cfg: SimulationConfig,
    opportunities_df: pd.DataFrame,
    olis_df: pd.DataFrame,
    rng: np.random.Generator,
    id_gen: SalesforceIdGenerator,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Generate CPQ Quotes & Quote Lines and backfill primary_quote_id / quote_line_id."""
    opps_df = opportunities_df.copy()
    olis_out = olis_df.copy()
    snap = cfg.dates.snapshot_date

    # Group OLIs by opportunity_id for fast lookup
    oli_groups: dict[str, list[dict]] = {}
    for idx, row in olis_out.iterrows():
        rec = row.to_dict()
        rec["_idx"] = idx
        oli_groups.setdefault(row["opportunity_id"], []).append(rec)

    quote_rows: list[dict] = []
    qline_rows: list[dict] = []
    opp_primary_quote: dict[str, str] = {}
    oli_to_qline: dict[int, str] = {}

    for _, opp in opps_df.iterrows():
        opp_id = opp["opportunity_id"]
        stage = opp["stage_name"]
        is_closed = bool(opp["is_closed"])
        is_won = bool(opp["is_won"])
        opp_olis = oli_groups.get(opp_id, [])

        # Decide how many quotes this opp has (injecting realistic stage-2/3 no-quote hygiene!)
        if len(opp_olis) == 0:
            n_quotes = 0
        elif stage == "1-Prospecting":
            n_quotes = 1 if rng.random() < 0.12 else 0
        elif stage == "2-Discovery":
            # ~52% of Stage 2 opps have NO quote
            n_quotes = 0 if rng.random() < cfg.hygiene.stage2_no_quote_rate else 1
        elif stage == "3-Validation":
            # ~18% of Stage 3 opps have NO quote
            if rng.random() < cfg.hygiene.stage3_no_quote_rate:
                n_quotes = 0
            else:
                n_quotes = int(rng.choice([1, 2], p=[0.72, 0.28]))
        elif stage in ("4-Proposal/Quote", "5-Negotiation"):
            n_quotes = int(rng.choice([1, 2], p=[0.65, 0.35]))
        elif is_won:
            n_quotes = int(rng.choice([1, 2, 3], p=[0.56, 0.34, 0.10]))
        else:
            # Closed Lost: ~42% lost before ever quoting
            if rng.random() < 0.42:
                n_quotes = 0
            else:
                n_quotes = int(rng.choice([1, 2], p=[0.74, 0.26]))

        if n_quotes == 0:
            continue

        # Decide whether one of the quotes is marked Primary (inject no-primary-quote defect!)
        has_primary = True
        if is_won:
            if rng.random() < cfg.hygiene.closed_won_no_primary_quote_rate:
                has_primary = False
        elif not is_closed and stage in ("3-Validation", "4-Proposal/Quote", "5-Negotiation"):
            if rng.random() < cfg.hygiene.no_primary_quote_stage3plus_rate:
                has_primary = False
        elif not is_closed and stage in ("1-Prospecting", "2-Discovery"):
            if rng.random() < 0.25:
                has_primary = False

        # Intentional Quote <-> OLI sync drift on ~5% of open opps
        sync_drift = (not is_closed) and has_primary and (rng.random() < cfg.hygiene.quote_oli_sync_drift_rate)
        drift_mult = float(rng.uniform(0.91, 1.12)) if sync_drift else 1.0

        created_base = opp["created_date"]
        end_bound = min(opp["close_date"], snap) if is_closed else snap
        span = max(1, (end_bound - created_base).days)

        for v in range(1, n_quotes + 1):
            qid = id_gen.next_id("quote")
            is_final_ver = v == n_quotes
            is_primary = has_primary and is_final_ver

            # Version timestamp progresses from created_base toward end_bound
            frac = min(0.95, 0.18 + 0.72 * (v / n_quotes))
            q_created = created_base + timedelta(days=int(span * frac))
            q_exp = q_created + timedelta(days=30)

            # Quote status
            if is_won and is_primary:
                q_status = "Approved"
            elif is_closed and not is_won:
                q_status = "Rejected" if is_final_ver else "Superseded"
            elif not is_final_ver:
                q_status = "Superseded"
            elif stage == "5-Negotiation":
                q_status = "In Review" if rng.random() < 0.45 else "Presented"
            elif stage == "4-Proposal/Quote":
                q_status = "Presented"
            else:
                q_status = "Draft"

            # Earlier draft versions typically had smaller discounts (higher prices) before negotiation
            ver_price_mult = 1.0 + 0.045 * (n_quotes - v) if not is_final_ver else drift_mult

            q_net_arr = 0.0
            q_ot = 0.0
            q_tcv = 0.0
            q_list_total = 0.0

            for line_num, oli in enumerate(opp_olis, start=1):
                ql_id = id_gen.next_id("quote_line")
                qty = int(oli["quantity"])
                lp = float(oli["list_price"])
                term_m = int(oli["term_months"])
                # Adjust discount cleanly for non-final or sync-drift quotes
                if is_final_ver and not sync_drift:
                    disc = float(oli["discount_pct"])
                    net_u = float(oli["unit_price"])
                    line_arr = float(oli["total_arr"])
                    line_ot = float(oli["one_time_amount"])
                    line_tcv = float(oli["total_price_tcv"])
                else:
                    raw_disc = float(oli["discount_pct"]) - (0.04 * (n_quotes - v))
                    disc = round(float(np.clip(raw_disc, 0.0, 0.50)), 4)
                    net_u = round(float(oli["unit_price"]) * ver_price_mult, 2)
                    if float(oli["total_arr"]) > 0:
                        line_arr = round(net_u * qty, 2)
                        line_ot = 0.0
                        line_tcv = round(line_arr * (max(12, term_m) / 12.0), 2)
                    else:
                        line_arr = 0.0
                        line_ot = round(net_u * qty, 2)
                        line_tcv = line_ot

                q_net_arr += line_arr
                q_ot += line_ot
                q_tcv += line_tcv
                q_list_total += round(lp * qty, 2)

                qline_rows.append(
                    {
                        "quote_line_id": ql_id,
                        "quote_id": qid,
                        "opportunity_id": opp_id,
                        "product_id": oli["product_id"],
                        "line_number": line_num,
                        "quantity": qty,
                        "list_price": lp,
                        "discount_pct": disc,
                        "net_unit_price": net_u,
                        "subscription_term_months": term_m,
                        "prorate_multiplier": round(term_m / 12.0, 4) if term_m > 0 else 1.0,
                        "net_arr": line_arr,
                        "one_time_amount": line_ot,
                        "net_total_tcv": line_tcv,
                    }
                )
                if is_primary:
                    oli_to_qline[oli["_idx"]] = ql_id

            quote_rows.append(
                {
                    "quote_id": qid,
                    "quote_number": f"Q-{len(quote_rows) + 100001}",
                    "opportunity_id": opp_id,
                    "account_id": opp["account_id"],
                    "owner_id": opp["owner_id"],
                    "version_number": v,
                    "is_primary": is_primary,
                    "status": q_status,
                    "created_date": q_created,
                    "expiration_date": q_exp,
                    "subscription_term_months": int(opp["term_months"]),
                    "list_amount": round(q_list_total, 2),
                    "net_arr": round(q_net_arr, 2),
                    "one_time_amount": round(q_ot, 2),
                    "net_amount_tcv": round(q_tcv, 2),
                    "avg_discount_pct": round(
                        float(np.clip(1.0 - (q_net_arr + q_ot) / max(1.0, q_list_total), 0.0, 0.65)), 4
                    ),
                }
            )
            if is_primary:
                opp_primary_quote[opp_id] = qid

    # Backfill primary_quote_id on opportunities and quote_line_id on OLIs
    opps_df["primary_quote_id"] = opps_df["opportunity_id"].map(opp_primary_quote)
    if oli_to_qline:
        olis_out.loc[list(oli_to_qline.keys()), "quote_line_id"] = list(oli_to_qline.values())

    return pd.DataFrame(quote_rows), pd.DataFrame(qline_rows), opps_df, olis_out
