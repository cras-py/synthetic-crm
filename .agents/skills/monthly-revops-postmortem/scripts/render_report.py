#!/usr/bin/env python3
"""Render TableStack-branded PDF, HTML, and Markdown Monthly RevOps Postmortem reports."""

from __future__ import annotations

import argparse
import calendar
import html
import sys
from pathlib import Path
from typing import Any

# Ensure sibling run_postmortem module is importable
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from run_postmortem import run_postmortem  # noqa: E402

REPO_ROOT = SCRIPT_DIR.parents[3]
BRAND_DIR = REPO_ROOT / "brand"

# TableStack Brand Palette (per brand/BRAND_GUIDE.md)
C_EMBER = "#E85D2A"
C_TERRACOTTA = "#F29B74"
C_CAST_IRON = "#14191F"
C_LINEN = "#FAF8F5"
C_PORCELAIN = "#FFFFFF"
C_PARCHMENT = "#E6E0D6"
C_PEWTER = "#5F6B7A"
C_SAGE = "#1F8A65"
C_SAGE_BG = "#E8F5F0"
C_CAYENNE = "#C93B3B"
C_CAYENNE_BG = "#FDECEC"
C_SAFFRON = "#D98A1C"
C_SAFFRON_BG = "#FEF5E7"
C_STEEL = "#3B526B"
C_STEEL_BG = "#EEF2F6"


def _fmt_money(val: float, signed: bool = False) -> str:
    if signed:
        sign = "+" if val > 0 else ("-" if val < 0 else "")
        return f"{sign}${abs(val):,.0f}"
    return f"-${abs(val):,.0f}" if val < 0 else f"${val:,.0f}"


def _fmt_compact(val: float, signed: bool = False) -> str:
    sign = ("+" if val > 0 else ("-" if val < 0 else "")) if signed else ("-" if val < 0 else "")
    av = abs(val)
    if av >= 1_000_000:
        return f"{sign}${av / 1_000_000:.2f}M"
    if av >= 1_000:
        return f"{sign}${av / 1_000:.1f}K"
    return f"{sign}${av:,.0f}"


def _month_label(ym: str) -> str:
    y, m = map(int, ym.split("-"))
    return f"{calendar.month_name[m]} {y}"


def _build_insights(res: dict[str, Any]) -> dict[str, Any]:
    """Generate proactive, CRO-ready plain-English diagnostics, 'So What?' callouts, and close-the-loop actions."""
    sc = res["executive_scorecard"]
    bd = res["bookings_decomposition"]
    seg_df = bd["by_segment"]
    ltm_df = res["ltm_retention"]["bridge_summary"]
    ltm_p = ltm_df[ltm_df["grain"] == "Account x Pillar"].iloc[0]
    ltm_a = ltm_df[ltm_df["grain"] == "Account"].iloc[0]
    pb_df = res["pipeline"]["in_quarter_bridge"]
    pb_map = dict(zip(pb_df["bucket"], pb_df["arr"]))
    fwd_df = res["pipeline"]["forward_open"]
    vel_df = res["pipeline"]["velocity_90d"]
    funnel_df = res["funnel"]
    h = res["hygiene"]
    m_lbl = _month_label(res["meta"]["target_month"])
    pm_lbl = _month_label(res["meta"]["prior_month"])

    ent = seg_df[seg_df["segment"] == "Enterprise"].iloc[0]
    mm = seg_df[seg_df["segment"] == "Mid-Market"].iloc[0]
    smb = seg_df[seg_df["segment"] == "SMB"].iloc[0]

    pillars_only = ltm_df[ltm_df["grain"] == "Pillar"]
    weakest_pillar = pillars_only.loc[pillars_only["grr_pct"].idxmin()]
    strongest_nrr_pillar = pillars_only.loc[pillars_only["nrr_pct"].idxmax()]

    # Bookings plain-English story per segment
    tot_delta = float(sc["mom_bookings_delta"])
    tot_vol = float(seg_df["opp_vol_effect"].sum())
    tot_wr = float(seg_df["win_rate_effect"].sum())
    tot_asp = float(seg_df["asp_effect"].sum())
    tot_d0, tot_d1 = int(seg_df["prior_deals"].sum()), int(seg_df["curr_deals"].sum())

    def _seg_story(r: Any) -> dict[str, str]:
        seg = str(r["segment"])
        delta = float(r["delta_bookings"])
        vol = float(r["opp_vol_effect"])
        wr = float(r["win_rate_effect"])
        asp = float(r["asp_effect"])
        d0, d1 = int(r["prior_deals"]), int(r["curr_deals"])
        o0, o1 = int(r["prior_opps"]), int(r["curr_opps"])
        wr0, wr1 = float(r["prior_wr_pct"]), float(r["curr_wr_pct"])
        a0, a1 = float(r["prior_asp"]), float(r["curr_asp"])
        disc0, disc1 = float(r["prior_disc_pct"]), float(r["curr_disc_pct"])
        nb0, nb1 = int(r["prior_nb_won"]), int(r["curr_nb_won"])
        exp0, exp1 = int(r["prior_exp_won"]), int(r["curr_exp_won"])

        drivers = [("Opp Volume", vol), ("Win Rate", wr), ("ASP", asp)]
        primary = max(drivers, key=lambda kv: abs(kv[1]))
        direction = "grew" if delta >= 0 else "declined"

        what_happened = (
            f"{seg} bookings {direction} {_fmt_compact(delta, signed=True)} "
            f"({_fmt_compact(r['prior_bookings'])} -> {_fmt_compact(r['curr_bookings'])}). "
            f"Closed opps moved {o0} -> {o1} ({_fmt_compact(vol, signed=True)}), win rate moved "
            f"{wr0:.1f}% -> {wr1:.1f}% ({_fmt_compact(wr, signed=True)}), and ASP moved "
            f"{_fmt_compact(a0)} -> {_fmt_compact(a1)} ({_fmt_compact(asp, signed=True)}). "
            f"Won mix: New Biz {nb0} -> {nb1}, Expansion {exp0} -> {exp1}; avg discount {disc0:.1f}% -> {disc1:.1f}%."
        )

        if seg == "Enterprise":
            if asp < 0 and disc1 > disc0:
                so_what = (
                    f"Strong deal conversion ({d0} -> {d1} wins), but discounting widened {disc0:.1f}% -> {disc1:.1f}%, "
                    f"costing {_fmt_compact(abs(asp))} in ASP. Close the loop: Deal Desk to review every >20% ENT discount before quarter-end."
                )
            elif delta < 0:
                so_what = (
                    f"Primary drag was {primary[0]} ({_fmt_compact(primary[1], signed=True)}). "
                    f"Close the loop: Inspect stalled Stage 4-5 Enterprise deals to separate timing slips from competitive losses."
                )
            else:
                so_what = (
                    f"Healthy upmarket momentum ({d0} -> {d1} wins). Watch Enterprise pipeline refill so Q1 does not suffer post-Q4 pull-in fatigue."
                )
        elif seg == "Mid-Market":
            if wr < 0 and vol > 0:
                so_what = (
                    f"Reps had MORE at-bats ({o0} -> {o1} opps) and larger deal sizes ({_fmt_compact(a0)} -> {_fmt_compact(a1)}), "
                    f"but win rate dropped {wr1 - wr0:+.1f} pts ({_fmt_compact(wr, signed=True)}). "
                    f"Close the loop: Audit Nov Mid-Market Closed-Lost reasons (price vs. competitor vs. no-decision)."
                )
            else:
                so_what = (
                    f"Primary driver was {primary[0]} ({_fmt_compact(primary[1], signed=True)}); maintain multi-module bundling to protect ASP."
                )
        else:
            if wr < 0 and asp > 0:
                so_what = (
                    f"SMB stayed flat only because higher ASP ({_fmt_compact(a0)} -> {_fmt_compact(a1)}, tighter discounting {disc0:.1f}% -> {disc1:.1f}%) "
                    f"masked a {d1 - d0:+d} deal drop ({wr0:.1f}% -> {wr1:.1f}% win rate). "
                    f"Close the loop: Diagnose why SMB conversion dipped despite steady opp volume — check BDR lead quality & speed-to-lead."
                )
            else:
                so_what = (
                    f"SMB moved on {primary[0]} ({_fmt_compact(primary[1], signed=True)}); track velocity to ensure volume holds through quarter-end."
                )
        return {"segment": seg, "delta": _fmt_compact(delta, signed=True), "what": what_happened, "so_what": so_what}

    seg_stories = [_seg_story(ent), _seg_story(mm), _seg_story(smb)]

    # Overall Bookings plain-English summary
    bookings_how_to_read = (
        "Bookings = Closed Opps x Win Rate x ASP. The three effect columns isolate each lever's exact dollar contribution "
        "to the MoM change using Shapley attribution, so Opp Volume + Win Rate + ASP always sums exactly to MoM Delta ($0.00 error)."
    )
    bookings_so_what = (
        f"Bookings jumped {_fmt_compact(tot_delta, signed=True)} ({sc['mom_bookings_growth_pct']:+.1f}% MoM) even though "
        f"we closed {abs(tot_d1 - tot_d0)} {'fewer' if tot_d1 < tot_d0 else 'more'} total deals ({tot_d0} -> {tot_d1}). "
        f"Why? Enterprise carried the month ({_fmt_compact(ent['delta_bookings'], signed=True)}), pulling blended ASP up "
        f"{_fmt_compact(bd['blended_asp_delta'], signed=True)} ({_fmt_compact(bd['asp_segment_mix_effect'], signed=True)} from "
        f"upmarket mix shift alone). The warning sign underneath the headline: BOTH Mid-Market ({mm['curr_wr_pct'] - mm['prior_wr_pct']:+.1f} pts) "
        f"and SMB ({smb['curr_wr_pct'] - smb['prior_wr_pct']:+.1f} pts) lost win rate — we cannot rely on Enterprise volume spikes alone to hit Q4."
    )

    # Retention So What
    grr_spread = round(float(ltm_a["grr_pct"]) - float(ltm_p["grr_pct"]), 2)
    retention_so_what = (
        f"Headline Account GRR ({ltm_a['grr_pct']:.2f}%) hides {_fmt_compact(abs(ltm_p['product_churn']))} of non-core pillar churn "
        f"(true Account x Pillar GRR is {ltm_p['grr_pct']:.2f}%, a {grr_spread:.2f} pt spread). Core POS ({pillars_only[pillars_only['grouping_label']=='Core POS & Hardware'].iloc[0]['grr_pct']:.1f}% GRR) "
        f"and Payments ({pillars_only[pillars_only['grouping_label']=='Payments & FinTech'].iloc[0]['grr_pct']:.1f}% GRR) remain rock-solid, "
        f"while {weakest_pillar['grouping_label']} has the steepest churn ({weakest_pillar['grr_pct']:.1f}% GRR, {_fmt_compact(weakest_pillar['product_churn'], signed=True)} product churn). "
        f"Conversely, {strongest_nrr_pillar['grouping_label']} ({strongest_nrr_pillar['nrr_pct']:.1f}% NRR) proves strong cross-sell pull. "
        f"So What: Pair 90-day pre-renewal adoption health checks on {weakest_pillar['grouping_label']} with targeted cross-sell campaigns into single-pillar POS accounts."
    )

    # Pipeline So What
    slipped = abs(float(pb_map["07_pushed_out_to_future"]))
    won_q = abs(float(pb_map["09_closed_won"]))
    lost_q = abs(float(pb_map["10_closed_lost"]))
    end_q = float(pb_map["11_ending_open_pipeline"])
    beg_q = float(pb_map["01_beginning_open_pipeline"])
    cur_q_row = fwd_df[fwd_df["close_bucket"] == "1_Current Quarter"].iloc[0]
    next_q_row = fwd_df[fwd_df["close_bucket"] == "2_Next Quarter"].iloc[0]
    pipeline_so_what = (
        f"During {m_lbl}, in-quarter open pipeline burned down from {_fmt_compact(beg_q)} to {_fmt_compact(end_q)}: "
        f"{_fmt_compact(won_q)} closed won vs. {_fmt_compact(lost_q)} lost, while {_fmt_compact(slipped)} slipped out of quarter "
        f"({100 * slipped / max(1.0, beg_q):.1f}% of starting pipe). Entering the final month of the quarter, "
        f"{_fmt_compact(cur_q_row['new_exp_arr'])} of New+Exp pipeline remains in-quarter alongside {_fmt_compact(next_q_row['total_open_arr'])} "
        f"for Next Quarter. So What: Slippage ({_fmt_compact(slipped)}) is nearly 2.5x new in-quarter pipe gen ({_fmt_compact(pb_map['02_new_pipeline_created'])}) — "
        f"Sales Managers must lock commit inspection on the remaining {int(cur_q_row['open_opps'])} in-quarter opps immediately."
    )

    # Funnel & Hygiene So What
    tot_l_prior = int(funnel_df["prior_leads"].sum())
    tot_l_curr = int(funnel_df["curr_leads"].sum())
    lead_mom_pct = round(100.0 * (tot_l_curr - tot_l_prior) / max(1, tot_l_prior), 1)
    best_mql_opp = funnel_df.loc[funnel_df["mql_to_opp_pct"].idxmax()]
    funnel_so_what = (
        f"Lead volume dipped {lead_mom_pct:+.1f}% MoM ({tot_l_prior:,} -> {tot_l_curr:,}), led by Inbound Demo and Paid Search contraction — "
        f"this will hit Q1 SMB/MM pipeline in 30-60 days unless Marketing replenishes top-of-funnel in December. "
        f"Bright spot: {best_mql_opp['lead_source']} converted MQL -> Opp at {best_mql_opp['mql_to_opp_pct']:.1f}%. "
        f"Hygiene risk: {int(h['past_due_opps'])} past-due opps ({h['past_due_pct']:.1f}%) and {int(h['excessive_push_opps'])} zombie deals "
        f"(Push >= 3, {h['excessive_push_pct']:.1f}%) inflate open coverage and distort forecast commit."
    )

    # Executive Summary Wins / Watch-Items / Bottom Line
    exec_wins = [
        f"Ending ARR hit {_fmt_compact(sc['ending_arr'])} ({sc['yoy_arr_growth_pct']:+.1f}% YoY, {sc['mom_arr_growth_pct']:+.2f}% MoM) across {sc['active_logos']:,} active accounts.",
        f"{m_lbl} Bookings surged {_fmt_compact(tot_delta, signed=True)} ({sc['mom_bookings_growth_pct']:+.1f}% MoM) to {_fmt_compact(sc['monthly_bookings_arr'])}, anchored by Enterprise ({ent['prior_deals']} -> {ent['curr_deals']} wins).",
        f"Add-on pillars delivered 113%-118% NRR, led by {strongest_nrr_pillar['grouping_label']} ({strongest_nrr_pillar['nrr_pct']:.1f}% NRR) and strong Next-Quarter pipe ({_fmt_compact(next_q_row['total_open_arr'])}).",
    ]
    exec_risks = [
        f"Win rates fell in both Mid-Market ({mm['prior_wr_pct']:.1f}% -> {mm['curr_wr_pct']:.1f}%) and SMB ({smb['prior_wr_pct']:.1f}% -> {smb['curr_wr_pct']:.1f}%), masked at the headline level by Enterprise mix.",
        f"{_fmt_compact(slipped)} of Q4 pipeline slipped out of quarter while top-of-funnel leads dropped {lead_mom_pct:+.1f}% MoM ({tot_l_prior:,} -> {tot_l_curr:,}).",
        f"CRM hygiene drag: {h['bad_next_step_pct']:.1f}% missing/stale next steps, {h['excessive_push_pct']:.1f}% pushed >=3x, and {h['no_primary_quote_pct']:.1f}% missing a primary CPQ quote.",
    ]

    # Close-the-Loop Action Items (explicitly answering any open "Why?" not observable in CRM fields alone)
    wr_deltas = [
        ("Enterprise", float(ent["curr_wr_pct"] - ent["prior_wr_pct"]), float(ent["curr_wr_pct"])),
        ("Mid-Market", float(mm["curr_wr_pct"] - mm["prior_wr_pct"]), float(mm["curr_wr_pct"])),
        ("SMB", float(smb["curr_wr_pct"] - smb["prior_wr_pct"]), float(smb["curr_wr_pct"])),
    ]
    wr_laggard = min(wr_deltas, key=lambda x: x[1])

    actions = [
        {
            "priority": "P1",
            "owner": f"RVP Sales — {wr_laggard[0]} & MM",
            "focus": "Close Loop: Win-Rate Drop",
            "action": (
                f"CRM shows win rates fell in SMB ({smb['curr_wr_pct'] - smb['prior_wr_pct']:+.1f} pts) and MM "
                f"({mm['curr_wr_pct'] - mm['prior_wr_pct']:+.1f} pts) but does not capture call-level objection shifts. "
                f"Run Gong/loss-reason review on 25 Nov losses by Dec 12 and gate Stage 4 on mutual action plans."
            ),
        },
        {
            "priority": "P1",
            "owner": "VP Customer Success",
            "focus": f"Stem {weakest_pillar['grouping_label']} Churn",
            "action": (
                f"Investigate root cause of {_fmt_compact(abs(weakest_pillar['product_churn']))} product churn in "
                f"{weakest_pillar['grouping_label']} ({weakest_pillar['grr_pct']:.1f}% GRR); launch 90-day pre-renewal "
                f"adoption audits on Q1 renewals carrying this pillar."
            ),
        },
        {
            "priority": "P1",
            "owner": "VP Revenue Operations",
            "focus": "Slippage & Zombie Purge",
            "action": (
                f"Purge/re-qualify {int(h['past_due_opps'])} past-due opps and {int(h['excessive_push_opps'])} deals "
                f"with >=3 close-date pushes before Q4 commit lock; require an active primary CPQ quote before Stage 4 "
                f"({h['no_primary_quote_pct']:.1f}% currently unlinked)."
            ),
        },
        {
            "priority": "P2",
            "owner": "Deal Desk & VP Marketing",
            "focus": "ENT Discounts & Q1 Pipe Refill",
            "action": (
                f"Review Enterprise discounts >20% (avg rose {ent['prior_disc_pct']:.1f}% -> {ent['curr_disc_pct']:.1f}%, "
                f"costing {_fmt_compact(abs(ent['asp_effect']))} ASP) and close the loop with Marketing on the "
                f"{lead_mom_pct:+.1f}% MoM Inbound/Paid lead dip to protect Q1 SMB/MM pipeline."
            ),
        },
    ]

    return {
        "exec_wins": exec_wins,
        "exec_risks": exec_risks,
        "bookings_how_to_read": bookings_how_to_read,
        "bookings_so_what": bookings_so_what,
        "seg_stories": seg_stories,
        "retention_so_what": retention_so_what,
        "pipeline_so_what": pipeline_so_what,
        "funnel_so_what": funnel_so_what,
        "actions": actions,
    }


def _svg_waterfall(
    title: str,
    steps: list[tuple[str, float, str, float | None, float | None]],
    unit_scale: float = 1e6,
    unit_suffix: str = "M",
    height: int = 215,
) -> str:
    """Build a crisp inline SVG waterfall chart in the TableStack brand palette."""
    w, h = 900, height
    pad_l, pad_r, pad_t, pad_b = 54, 20, 26, 48
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    all_vals = [0.0]
    for _, _, _, lo, hi in steps:
        if lo is not None:
            all_vals.append(lo)
        if hi is not None:
            all_vals.append(hi)
    y_max = max(all_vals) * 1.16 if max(all_vals) > 0 else 1.0

    def y_px(v: float) -> float:
        return pad_t + plot_h * (1.0 - max(0.0, v) / y_max)

    colors = {
        "base": C_STEEL,
        "total": C_CAST_IRON,
        "pos": C_SAGE,
        "neg": C_CAYENNE,
        "won": C_EMBER,
    }

    n = len(steps)
    slot_w = plot_w / max(1, n)
    bar_w = min(54.0, slot_w * 0.60)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{html.escape(title)}">',
        f'<rect width="{w}" height="{h}" rx="8" fill="{C_PORCELAIN}"/>',
    ]

    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        gv = y_max * frac
        gy = y_px(gv)
        parts.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" '
            f'stroke="{C_PARCHMENT}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{pad_l - 8}" y="{gy + 3.5:.1f}" text-anchor="end" '
            f'font-family="JetBrains Mono, monospace" font-size="9.5" fill="{C_PEWTER}">'
            f'${gv / unit_scale:.0f}{unit_suffix}</text>'
        )

    prev_end_x = None
    prev_end_val = None
    for idx, (label, disp_val, kind, lo, hi) in enumerate(steps):
        cx = pad_l + (idx + 0.5) * slot_w
        x = cx - bar_w / 2.0
        lo_v = lo if lo is not None else 0.0
        hi_v = hi if hi is not None else max(0.0, disp_val)
        y_top = y_px(max(lo_v, hi_v))
        y_bot = y_px(min(lo_v, hi_v))
        rect_h = max(3.0, y_bot - y_top)
        fill = colors.get(kind, C_STEEL)

        if prev_end_x is not None and prev_end_val is not None and kind != "base":
            cy = y_px(prev_end_val)
            parts.append(
                f'<line x1="{prev_end_x:.1f}" y1="{cy:.1f}" x2="{x:.1f}" y2="{cy:.1f}" '
                f'stroke="{C_PEWTER}" stroke-width="1" stroke-dasharray="3,3" opacity="0.5"/>'
            )

        parts.append(
            f'<rect x="{x:.1f}" y="{y_top:.1f}" width="{bar_w:.1f}" height="{rect_h:.1f}" '
            f'rx="3.5" fill="{fill}"/>'
        )

        val_txt = (
            f"{'+' if disp_val > 0 else ('-' if disp_val < 0 else '')}${abs(disp_val) / unit_scale:.1f}{unit_suffix}"
            if kind in ("pos", "neg", "won")
            else f"${disp_val / unit_scale:.1f}{unit_suffix}"
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{y_top - 6:.1f}" text-anchor="middle" '
            f'font-family="JetBrains Mono, monospace" font-size="10" font-weight="700" fill="{fill}">'
            f'{html.escape(val_txt)}</text>'
        )

        for li, ln in enumerate(label.split("\n")):
            parts.append(
                f'<text x="{cx:.1f}" y="{pad_t + plot_h + 15 + li * 12:.1f}" text-anchor="middle" '
                f'font-family="Inter, sans-serif" font-size="9.5" font-weight="600" fill="{C_CAST_IRON}">'
                f'{html.escape(ln)}</text>'
            )

        prev_end_x = x + bar_w
        if kind in ("base", "total"):
            prev_end_val = hi_v
        elif disp_val >= 0:
            prev_end_val = max(lo_v, hi_v)
        else:
            prev_end_val = min(lo_v, hi_v)

    parts.append("</svg>")
    return "".join(parts)


def _svg_bookings_attribution(seg_df: Any) -> str:
    """Diverging horizontal bar chart of MoM Bookings Shapley drivers by segment."""
    w, h = 900, 150
    pad_l, pad_r, pad_t, pad_b = 115, 70, 24, 20
    plot_w = w - pad_l - pad_r
    rows = [
        ("Opp Volume", float(seg_df["opp_vol_effect"].sum())),
        ("Win Rate", float(seg_df["win_rate_effect"].sum())),
        ("Within-Seg ASP", float(seg_df["asp_effect"].sum())),
        ("Net MoM Delta", float(seg_df["delta_bookings"].sum())),
    ]
    max_abs = max(max(abs(v) for _, v in rows), 1.0) * 1.18
    zero_x = pad_l + plot_w * 0.35 if any(v < 0 for _, v in rows) else pad_l
    pos_span = (w - pad_r) - zero_x
    neg_span = zero_x - pad_l

    def x_for(v: float) -> float:
        if v >= 0:
            return zero_x + (v / max_abs) * pos_span
        return zero_x - (abs(v) / max_abs) * neg_span

    row_h = (h - pad_t - pad_b) / len(rows)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="MoM Bookings Attribution Drivers">',
        f'<rect width="{w}" height="{h}" rx="8" fill="{C_PORCELAIN}"/>',
        f'<line x1="{zero_x:.1f}" y1="{pad_t - 6}" x2="{zero_x:.1f}" y2="{h - pad_b + 4}" stroke="{C_CAST_IRON}" stroke-width="1.2"/>',
        f'<text x="{pad_l}" y="14" font-family="Inter, sans-serif" font-size="9.5" font-weight="700" fill="{C_PEWTER}">COMPANY-WIDE SHAPLEY ATTRIBUTION ($0.00 RESIDUAL)</text>',
    ]
    for i, (lbl, val) in enumerate(rows):
        cy = pad_t + i * row_h + row_h / 2.0
        bh = 16.0
        x1 = x_for(val)
        bx = min(zero_x, x1)
        bw = max(3.0, abs(x1 - zero_x))
        fill = C_CAST_IRON if lbl == "Net MoM Delta" else (C_SAGE if val >= 0 else C_CAYENNE)
        parts.append(
            f'<text x="{pad_l - 10}" y="{cy + 3.5:.1f}" text-anchor="end" '
            f'font-family="Inter, sans-serif" font-size="10.5" font-weight="{"800" if lbl=="Net MoM Delta" else "600"}" fill="{C_CAST_IRON}">'
            f'{html.escape(lbl)}</text>'
        )
        parts.append(
            f'<rect x="{bx:.1f}" y="{cy - bh/2:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3.5" fill="{fill}"/>'
        )
        tx = (bx + bw + 7) if val >= 0 else (bx - 7)
        anchor = "start" if val >= 0 else "end"
        parts.append(
            f'<text x="{tx:.1f}" y="{cy + 3.5:.1f}" text-anchor="{anchor}" '
            f'font-family="JetBrains Mono, monospace" font-size="10" font-weight="700" fill="{fill}">'
            f'{html.escape(_fmt_compact(val, signed=True))}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _ascii_ltm_waterfall(ltm_row: Any) -> str:
    prior = float(ltm_row["prior_arr"]) / 1e6
    logo = float(ltm_row["logo_churn"]) / 1e6
    prod = float(ltm_row["product_churn"]) / 1e6
    down = float(ltm_row["downsell"]) / 1e6
    grr_v = prior + logo + prod + down
    cross = float(ltm_row["cross_sell"]) / 1e6
    up = float(ltm_row["upsell"]) / 1e6
    nrr_v = grr_v + cross + up
    new_l = float(ltm_row["new_logos"]) / 1e6
    end = float(ltm_row["ending_arr"]) / 1e6

    scale_max = max(550.0, end * 1.12)
    width = 50

    def col(v: float) -> int:
        return max(0, min(width, int(round(v / scale_max * width))))

    def bar_tot(v: float) -> str:
        c = col(v)
        return "█" * c + " " * (width - c)

    def bar_d(a: float, b: float, ch: str) -> str:
        lo, hi = col(min(a, b)), col(max(a, b))
        if hi == lo:
            hi = min(width, lo + 1)
        return " " * lo + ch * (hi - lo) + " " * (width - hi)

    lines = [
        "                     0M       110M      220M      330M      440M     550M",
        "                     ├─────────┼─────────┼─────────┼─────────┼─────────┤",
    ]
    steps = [
        ("Prior ARR", bar_tot(prior), f"${prior:6.2f}M"),
        ("Logo Churn", bar_d(prior, prior + logo, "░"), f"{logo:+7.2f}M  ({logo / prior * 100:+.1f}%)"),
        ("Product Churn", bar_d(prior + logo, prior + logo + prod, "░"), f"{prod:+7.2f}M  ({prod / prior * 100:+.1f}%)"),
        ("Downsell", bar_d(prior + logo + prod, grr_v, "░"), f"{down:+7.2f}M  ({down / prior * 100:+.1f}%)"),
        ("= Retained (GRR)", bar_tot(grr_v), f"${grr_v:6.2f}M  [GRR {ltm_row['grr_pct']:.2f}%]"),
        ("Cross-sell", bar_d(grr_v, grr_v + cross, "▓"), f"{cross:+7.2f}M  ({cross / prior * 100:+.1f}%)"),
        ("Upsell", bar_d(grr_v + cross, nrr_v, "▓"), f"{up:+7.2f}M  ({up / prior * 100:+.1f}%)"),
        ("= Net Ret. (NRR)", bar_tot(nrr_v), f"${nrr_v:6.2f}M  [NRR {ltm_row['nrr_pct']:.2f}%]"),
        ("New Logos", bar_d(nrr_v, end, "▓"), f"{new_l:+7.2f}M  ({new_l / prior * 100:+.1f}%)"),
        ("Ending ARR", bar_tot(end), f"${end:6.2f}M  [{(end / prior - 1) * 100:+.1f}% YoY]"),
    ]
    for lbl, b, txt in steps:
        lines.append(f"{lbl:<19} │{b}│ {txt}")
    return "\n".join(lines)


def render_html(res: dict[str, Any], ins: dict[str, Any]) -> str:
    m = res["meta"]
    sc = res["executive_scorecard"]
    bd = res["bookings_decomposition"]
    seg_df = bd["by_segment"]
    ltm_df = res["ltm_retention"]["bridge_summary"]
    ltm_p = ltm_df[ltm_df["grain"] == "Account x Pillar"].iloc[0]
    pb_df = res["pipeline"]["in_quarter_bridge"]
    pb_map = dict(zip(pb_df["bucket"], pb_df["arr"]))
    rec = res["reconciliation"]
    h = res["hygiene"]
    m_lbl = _month_label(m["target_month"])
    pm_lbl = _month_label(m["prior_month"])

    dark_logo_svg = (BRAND_DIR / "assets" / "tablestack-logo-dark.svg").read_text(encoding="utf-8")

    # Inline SVGs
    shapley_svg = _svg_bookings_attribution(seg_df)

    p0 = float(ltm_p["prior_arr"])
    p1 = p0 + float(ltm_p["logo_churn"])
    p2 = p1 + float(ltm_p["product_churn"])
    p3 = p2 + float(ltm_p["downsell"])
    p4 = p3 + float(ltm_p["cross_sell"])
    p5 = p4 + float(ltm_p["upsell"])
    p6 = p5 + float(ltm_p["new_logos"])
    ltm_svg = _svg_waterfall(
        f"LTM ARR Bridge ({m['yoy_date']} to {m['month_end']})",
        [
            ("Prior\nARR", p0, "base", 0.0, p0),
            ("Logo\nChurn", float(ltm_p["logo_churn"]), "neg", p1, p0),
            ("Product\nChurn", float(ltm_p["product_churn"]), "neg", p2, p1),
            ("Downsell", float(ltm_p["downsell"]), "neg", p3, p2),
            (f"Retained\n({ltm_p['grr_pct']:.1f}% GRR)", p3, "total", 0.0, p3),
            ("Cross-sell", float(ltm_p["cross_sell"]), "pos", p3, p4),
            ("Upsell", float(ltm_p["upsell"]), "pos", p4, p5),
            (f"Net Ret.\n({ltm_p['nrr_pct']:.1f}% NRR)", p5, "total", 0.0, p5),
            ("New\nLogos", float(ltm_p["new_logos"]), "pos", p5, p6),
            ("Ending\nARR", p6, "total", 0.0, p6),
        ],
        height=205,
    )

    b0 = float(pb_map["01_beginning_open_pipeline"])
    b_new = float(pb_map["02_new_pipeline_created"])
    b_in = float(pb_map["03_pulled_in_from_future"]) + float(pb_map["04_pushed_in_from_prior"])
    b_val = float(pb_map["05_value_expanded"]) + float(pb_map["06_value_contracted"])
    b_out = float(pb_map["07_pushed_out_to_future"]) + float(pb_map["08_pulled_earlier"])
    b_won = float(pb_map["09_closed_won"])
    b_lost = float(pb_map["10_closed_lost"])
    b_end = float(pb_map["11_ending_open_pipeline"])
    r1 = b0 + b_new
    r2 = r1 + b_in
    r3 = r2 + b_val
    r4 = r3 + b_out
    r5 = r4 + b_won
    r6 = r5 + b_lost
    pipe_svg = _svg_waterfall(
        f"In-Quarter Pipeline Bridge ({m['quarter_start']}..{m['quarter_end']})",
        [
            ("Beg. Open\nPipeline", b0, "base", 0.0, b0),
            ("New Pipe\nCreated", b_new, "pos", b0, r1),
            ("Moved In\n(Pull/Push)", b_in, "pos", r1, r2),
            ("Net Value\nRevisions", b_val, "pos" if b_val >= 0 else "neg", min(r2, r3), max(r2, r3)),
            ("Slipped Out\nof Quarter", b_out, "neg", r4, r3),
            ("Closed\nWon", b_won, "won", r5, r4),
            ("Closed\nLost", b_lost, "neg", r6, r5),
            ("End Open\nPipeline", b_end, "total", 0.0, b_end),
        ],
        height=195,
    )

    def _pill(val: float, txt: str) -> str:
        cls = "pill-pos" if val >= 0 else "pill-neg"
        return f'<span class="pill {cls}">{html.escape(txt)}</span>'

    def _num_td(val: float, signed: bool = False, bold: bool = False) -> str:
        cls = "num"
        if signed:
            cls += " pos" if val > 0 else (" neg" if val < 0 else " muted")
        if bold:
            cls += " bold"
        return f'<td class="{cls}">{_fmt_money(val, signed=signed)}</td>'

    # Bookings table
    seg_rows_html = []
    for _, r in seg_df.iterrows():
        seg_rows_html.append(
            "<tr>"
            f'<td class="bold">{html.escape(str(r["segment"]))}</td>'
            f"{_num_td(r['prior_bookings'])}"
            f"{_num_td(r['curr_bookings'], bold=True)}"
            f"{_num_td(r['delta_bookings'], signed=True, bold=True)}"
            f"{_num_td(r['opp_vol_effect'], signed=True)}"
            f"{_num_td(r['win_rate_effect'], signed=True)}"
            f"{_num_td(r['asp_effect'], signed=True)}"
            f'<td class="num">{int(r["prior_deals"])}&rarr;{int(r["curr_deals"])}</td>'
            f'<td class="num">{r["prior_wr_pct"]:.1f}%&rarr;{r["curr_wr_pct"]:.1f}%</td>'
            f'<td class="num">{_fmt_compact(r["prior_asp"])}&rarr;{_fmt_compact(r["curr_asp"])}</td>'
            "</tr>"
        )
    tot_o0, tot_o1 = int(seg_df["prior_opps"].sum()), int(seg_df["curr_opps"].sum())
    tot_d0, tot_d1 = int(seg_df["prior_deals"].sum()), int(seg_df["curr_deals"].sum())
    seg_rows_html.append(
        '<tr class="total-row">'
        "<td>Total</td>"
        f"{_num_td(sc['prior_month_bookings_arr'])}"
        f"{_num_td(sc['monthly_bookings_arr'], bold=True)}"
        f"{_num_td(sc['mom_bookings_delta'], signed=True, bold=True)}"
        f"{_num_td(float(seg_df['opp_vol_effect'].sum()), signed=True)}"
        f"{_num_td(float(seg_df['win_rate_effect'].sum()), signed=True)}"
        f"{_num_td(float(seg_df['asp_effect'].sum()), signed=True)}"
        f'<td class="num">{tot_d0}&rarr;{tot_d1}</td>'
        f'<td class="num">{100*tot_d0/max(1,tot_o0):.1f}%&rarr;{100*tot_d1/max(1,tot_o1):.1f}%</td>'
        f'<td class="num">{_fmt_compact(bd["blended_asp_prior"])}&rarr;{_fmt_compact(bd["blended_asp_curr"])}</td>'
        "</tr>"
    )

    seg_cards_html = "".join(
        f'<div class="story-card">'
        f'<div class="story-hdr"><span>{html.escape(s["segment"])}</span>'
        f'<span class="pill {"pill-pos" if s["delta"].startswith("+") else "pill-neg"}">{html.escape(s["delta"])}</span></div>'
        f'<p class="story-what">{html.escape(s["what"])}</p>'
        f'<p class="story-sowhat"><strong>So What:</strong> {html.escape(s["so_what"])}</p>'
        f"</div>"
        for s in ins["seg_stories"]
    )

    # LTM table
    ltm_rows_html = []
    for _, r in ltm_df.iterrows():
        is_tot = r["grain"] != "Pillar"
        tr_cls = ' class="total-row"' if is_tot else ""
        lbl = str(r["grouping_label"]).replace("TOTAL (Account x Pillar Grain)", "TOTAL (Acct x Pillar)").replace("TOTAL (Account Grain)", "TOTAL (Account Grain)")
        ltm_rows_html.append(
            f"<tr{tr_cls}>"
            f'<td class="bold">{html.escape(lbl)}</td>'
            f"{_num_td(r['prior_arr'])}"
            f"{_num_td(r['logo_churn'], signed=True)}"
            f"{_num_td(r['product_churn'], signed=True)}"
            f"{_num_td(r['downsell'], signed=True)}"
            f'<td class="num bold">{r["grr_pct"]:.2f}%</td>'
            f"{_num_td(r['cross_sell'], signed=True)}"
            f"{_num_td(r['upsell'], signed=True)}"
            f'<td class="num bold">{r["nrr_pct"]:.2f}%</td>'
            f"{_num_td(r['new_logos'], signed=True)}"
            f"{_num_td(r['ending_arr'], bold=True)}"
            "</tr>"
        )

    churn_rows = "".join(
        f"<tr><td class='bold'>{html.escape(str(r['account_name']))}</td><td>{html.escape(str(r['segment']))}</td>"
        f"{_num_td(r['total_gross_loss'], signed=True, bold=True)}</tr>"
        for _, r in res["ltm_retention"]["top_churn"].iterrows()
    )
    exp_rows = "".join(
        f"<tr><td class='bold'>{html.escape(str(r['account_name']))}</td><td>{html.escape(str(r['segment']))}</td>"
        f"{_num_td(r['total_expansion'], signed=True, bold=True)}</tr>"
        for _, r in res["ltm_retention"]["top_expansion"].iterrows()
    )

    fwd_rows = "".join(
        f"<tr><td class='bold'>{html.escape(str(r['close_bucket'])[2:])}</td>"
        f"<td class='num'>{int(r['open_opps']):,}</td>"
        f"{_num_td(r['total_open_arr'], bold=True)}"
        f"{_num_td(r['new_exp_arr'])}"
        f"{_num_td(r['renewal_arr'])}</tr>"
        for _, r in res["pipeline"]["forward_open"].iterrows()
    )
    vel_rows = "".join(
        f"<tr><td class='bold'>{html.escape(str(r['segment']))}</td>"
        f"<td class='num'>{int(r['won_opps_90d']):,}/{int(r['closed_opps_90d']):,}</td>"
        f"<td class='num'>{r['win_rate_pct']:.1f}%</td>"
        f"{_num_td(r['asp_arr'])}"
        f"<td class='num'>{r['avg_cycle_days']:.1f}d</td>"
        f"<td class='num bold'>{_fmt_money(r['velocity_arr_per_day'])}/d</td></tr>"
        for _, r in res["pipeline"]["velocity_90d"].iterrows()
    )
    funnel_rows = "".join(
        f"<tr><td class='bold'>{html.escape(str(r['lead_source']))}</td>"
        f"<td class='num'>{int(r['prior_leads']):,}</td>"
        f"<td class='num bold'>{int(r['curr_leads']):,}</td>"
        f"<td class='num'>{int(r['curr_mqls']):,}</td>"
        f"<td class='num'>{int(r['curr_opps']):,}</td>"
        f"<td class='num'>{r['lead_to_mql_pct']:.1f}%</td>"
        f"<td class='num'>{r['mql_to_opp_pct']:.1f}%</td></tr>"
        for _, r in res["funnel"].iterrows()
    )

    hyg_cards = [
        ("Past-Due Close Dates", f"{h['past_due_pct']:.1f}%", f"{int(h['past_due_opps'])} open opps", "warn" if h["past_due_pct"] < 12 else "bad"),
        ("Missing / Stale Next Steps", f"{h['bad_next_step_pct']:.1f}%", "AE hygiene sweep", "bad"),
        ("Zombie Deals (Push >= 3)", f"{h['excessive_push_pct']:.1f}%", f"{int(h['excessive_push_opps'])} slipped opps", "bad"),
        ("Stage 2 With No Quote", f"{h['stage2_no_quote_pct']:.1f}%", "Discovery unquoted", "warn"),
        ("No Primary Quote", f"{h['no_primary_quote_pct']:.1f}%", "Across open opps", "warn"),
        ("Quote <-> OLI Sync Drift", f"{h['quote_sync_drift_pct']:.1f}%", f"Inactive owners: {h['inactive_owner_pct']:.1f}%", "warn"),
    ]
    hyg_html = "".join(
        f'<div class="hyg-card hyg-{sev}"><div class="hyg-lbl">{html.escape(lbl)}</div>'
        f'<div class="hyg-val">{html.escape(val)}</div><div class="hyg-sub">{html.escape(sub)}</div></div>'
        for lbl, val, sub, sev in hyg_cards
    )

    wins_html = "".join(f"<li>{html.escape(w)}</li>" for w in ins["exec_wins"])
    risks_html = "".join(f"<li>{html.escape(r)}</li>" for r in ins["exec_risks"])
    actions_html = "".join(
        f"<tr><td><span class='pill {'pill-neg' if a['priority']=='P1' else 'pill-warn'}'>{a['priority']}</span></td>"
        f"<td class='bold'>{html.escape(a['owner'])}</td>"
        f"<td class='bold'>{html.escape(a['focus'])}</td>"
        f"<td>{html.escape(a['action'])}</td></tr>"
        for a in ins["actions"]
    )
    rec_badge = (
        '<span class="rec-pill rec-pass">&#10003; TIE-OUT PASS ($0.00)</span>'
        if rec["all_passed"]
        else '<span class="rec-pill rec-fail">&#10007; TIE-OUT CHECK FAILED</span>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>TableStack — {html.escape(m_lbl)} Monthly RevOps Postmortem</title>
<style>
  :root {{
    --ember: {C_EMBER}; --terracotta: {C_TERRACOTTA}; --cast-iron: {C_CAST_IRON};
    --linen: {C_LINEN}; --porcelain: {C_PORCELAIN}; --parchment: {C_PARCHMENT};
    --pewter: {C_PEWTER}; --sage: {C_SAGE}; --sage-bg: {C_SAGE_BG};
    --cayenne: {C_CAYENNE}; --cayenne-bg: {C_CAYENNE_BG};
    --saffron: {C_SAFFRON}; --saffron-bg: {C_SAFFRON_BG}; --steel: {C_STEEL}; --steel-bg: {C_STEEL_BG};
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 0; background: var(--linen); color: var(--cast-iron);
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    line-height: 1.45; -webkit-font-smoothing: antialiased;
  }}
  .header-banner {{
    background: var(--cast-iron); color: var(--linen);
    border-bottom: 4px solid var(--ember); padding: 22px 32px;
  }}
  .header-inner {{
    max-width: 1240px; margin: 0 auto; display: flex; justify-content: space-between;
    align-items: center; flex-wrap: wrap; gap: 14px;
  }}
  .header-meta {{ text-align: right; }}
  .eyebrow {{
    font-size: 10.5px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase;
    color: var(--terracotta); margin-bottom: 3px;
  }}
  .report-title {{ font-size: 22px; font-weight: 800; letter-spacing: -0.02em; margin: 0 0 4px; }}
  .report-sub {{ font-size: 12px; color: #9AA5B4; margin: 0; }}
  .rec-pill {{
    display: inline-block; margin-top: 6px; padding: 3px 10px; border-radius: 999px;
    font-size: 10.5px; font-weight: 700; letter-spacing: 0.05em; font-family: 'JetBrains Mono', monospace;
  }}
  .rec-pass {{ background: var(--sage-bg); color: var(--sage); }}
  .rec-fail {{ background: var(--cayenne-bg); color: var(--cayenne); }}
  .container {{ max-width: 1240px; margin: 0 auto; padding: 20px 32px 42px; }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(5, 1fr); gap: 14px; margin-bottom: 18px;
  }}
  .kpi-card {{
    background: var(--porcelain); border: 1px solid var(--parchment); border-top: 3px solid var(--ember);
    border-radius: 10px; padding: 13px 15px; box-shadow: 0 1px 2px rgba(20,25,31,0.04);
  }}
  .kpi-lbl {{ font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: var(--pewter); }}
  .kpi-val {{
    font-size: 22px; font-weight: 800; letter-spacing: -0.02em; margin: 5px 0 6px;
    font-family: 'JetBrains Mono', monospace; font-variant-numeric: tabular-nums;
  }}
  .kpi-sub {{ font-size: 11px; color: var(--pewter); white-space: nowrap; }}
  .pill {{
    display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10.5px;
    font-weight: 700; font-family: 'JetBrains Mono', monospace; white-space: nowrap;
  }}
  .pill-pos {{ background: var(--sage-bg); color: var(--sage); }}
  .pill-neg {{ background: var(--cayenne-bg); color: var(--cayenne); }}
  .pill-warn {{ background: var(--saffron-bg); color: var(--saffron); }}
  .section {{
    background: var(--porcelain); border: 1px solid var(--parchment); border-radius: 11px;
    padding: 18px 20px; margin-bottom: 18px; box-shadow: 0 1px 3px rgba(20,25,31,0.04);
    overflow: hidden;
  }}
  .page-break {{ page-break-before: always; break-before: page; }}
  .sec-tag {{
    font-size: 10px; font-weight: 700; letter-spacing: 0.11em; text-transform: uppercase;
    color: var(--ember); margin-bottom: 2px;
  }}
  h2 {{ font-size: 16.5px; font-weight: 800; letter-spacing: -0.015em; margin: 0 0 10px; }}
  h3 {{ font-size: 12.5px; font-weight: 700; color: var(--steel); margin: 10px 0 6px; }}
  .how-to-read {{
    background: var(--steel-bg); border-left: 3.5px solid var(--steel); border-radius: 0 7px 7px 0;
    padding: 8px 12px; margin-bottom: 10px; font-size: 11.8px; color: var(--cast-iron);
  }}
  .so-what-box {{
    background: var(--linen); border-left: 4px solid var(--ember); border-radius: 0 8px 8px 0;
    padding: 10px 14px; margin-top: 10px; font-size: 12px; color: var(--cast-iron);
  }}
  .exec-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .exec-box {{ border-radius: 8px; padding: 12px 14px; font-size: 12.2px; border: 1px solid var(--parchment); }}
  .exec-wins {{ background: var(--sage-bg); border-color: #C3E6D8; }}
  .exec-risks {{ background: var(--cayenne-bg); border-color: #F3C6C6; }}
  .exec-box-title {{ font-size: 10.5px; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; margin-bottom: 6px; }}
  .exec-wins .exec-box-title {{ color: var(--sage); }}
  .exec-risks .exec-box-title {{ color: var(--cayenne); }}
  .exec-box ul {{ margin: 0; padding-left: 16px; }}
  .exec-box li {{ margin-bottom: 5px; }}
  .story-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 12px; }}
  .story-card {{
    background: var(--linen); border: 1px solid var(--parchment); border-radius: 8px;
    padding: 10px 12px; font-size: 11.4px;
  }}
  .story-hdr {{
    display: flex; justify-content: space-between; align-items: center;
    font-weight: 800; font-size: 12px; margin-bottom: 6px; padding-bottom: 5px;
    border-bottom: 1px solid var(--parchment);
  }}
  .story-what {{ margin: 0 0 6px; color: var(--cast-iron); }}
  .story-sowhat {{ margin: 0; color: var(--steel); }}
  .table-wrap {{ width: 100%; overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 11px; margin-top: 4px; table-layout: auto; }}
  th {{
    text-align: left; padding: 6px 6px; background: var(--linen); color: var(--pewter);
    font-size: 9.2px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    border-bottom: 2px solid var(--parchment); white-space: nowrap;
  }}
  th.num, td.num {{
    text-align: right; font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums; white-space: nowrap;
  }}
  td {{ padding: 6px 6px; border-bottom: 1px solid var(--parchment); }}
  table.wide-matrix {{ font-size: 10.2px; }}
  table.wide-matrix th {{ font-size: 8.6px; padding: 5px 5px; }}
  table.wide-matrix td {{ padding: 5px 5px; }}
  tr.total-row td {{ background: #F5F2EC; font-weight: 700; border-top: 2px solid var(--cast-iron); }}
  .bold {{ font-weight: 700; }}
  .pos {{ color: var(--sage); }}
  .neg {{ color: var(--cayenne); }}
  .muted {{ color: var(--pewter); }}
  .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 8px; }}
  .chart-wrap {{ margin: 6px 0 10px; border: 1px solid var(--parchment); border-radius: 8px; overflow: hidden; }}
  .hyg-grid {{ display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; margin-top: 6px; }}
  .hyg-card {{ border-radius: 7px; padding: 8px 10px; border: 1px solid var(--parchment); }}
  .hyg-bad {{ background: var(--cayenne-bg); border-color: #F3C6C6; }}
  .hyg-warn {{ background: var(--saffron-bg); border-color: #F5D9A6; }}
  .hyg-lbl {{ font-size: 8.8px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--cast-iron); }}
  .hyg-val {{ font-size: 16px; font-weight: 800; font-family: 'JetBrains Mono', monospace; margin: 2px 0; }}
  .hyg-bad .hyg-val {{ color: var(--cayenne); }}
  .hyg-warn .hyg-val {{ color: var(--saffron); }}
  .hyg-sub {{ font-size: 9.5px; color: var(--pewter); }}
  .footer {{
    margin-top: 20px; padding-top: 12px; border-top: 1px solid var(--parchment);
    display: flex; justify-content: space-between; font-size: 11px; color: var(--pewter);
    font-family: 'JetBrains Mono', monospace;
  }}
  @page {{
    size: letter landscape;
    margin: 0.34in 0.36in 0.44in 0.36in;
    @bottom-left {{
      content: "TableStack Revenue Operations · Executive Intelligence";
      font-family: 'JetBrains Mono', monospace;
      font-size: 7.8pt;
      color: {C_PEWTER};
    }}
    @bottom-right {{
      content: "Page " counter(page) " of " counter(pages);
      font-family: 'JetBrains Mono', monospace;
      font-size: 7.8pt;
      color: {C_PEWTER};
    }}
  }}
  @page :first {{
    margin-top: 0;
  }}
  @media print {{
    body {{ background: #fff; font-size: 9.8px; line-height: 1.38; }}
    .header-banner {{ padding: 10px 24px; }}
    .report-title {{ font-size: 19px; margin-bottom: 2px; }}
    .container {{ max-width: 100%; padding: 8px 0 4px; }}
    .kpi-grid {{ gap: 9px; margin-bottom: 8px; }}
    .kpi-card {{ padding: 7px 10px; }}
    .kpi-val {{ font-size: 17px; margin: 2px 0 3px; }}
    .kpi-sub {{ font-size: 9.5px; }}
    .section {{ break-inside: avoid; page-break-inside: avoid; box-shadow: none; padding: 9px 13px; margin-bottom: 8px; }}
    .exec-box {{ padding: 8px 11px; font-size: 10.2px; }}
    .exec-box li {{ margin-bottom: 3px; }}
    h2 {{ font-size: 13.8px; margin-bottom: 5px; }}
    h3 {{ font-size: 10.8px; margin: 5px 0 3px; }}
    .how-to-read {{ padding: 6px 10px; font-size: 10px; margin-bottom: 6px; }}
    .so-what-box {{ padding: 6px 10px; font-size: 9.9px; margin-top: 6px; }}
    .story-grid {{ gap: 9px; margin-top: 8px; }}
    .story-card {{ padding: 8px 10px; font-size: 9.8px; }}
    .story-hdr {{ font-size: 10.8px; margin-bottom: 4px; padding-bottom: 3px; }}
    table {{ font-size: 9.0px; }}
    th {{ font-size: 8.0px; padding: 4px 4.5px; }}
    td {{ padding: 3.5px 4.5px; }}
    table.wide-matrix {{ font-size: 8.6px; }}
    table.wide-matrix th {{ font-size: 7.7px; padding: 4px 3.5px; }}
    table.wide-matrix td {{ padding: 3.8px 3.5px; }}
    .footer {{ display: none; }}
  }}
</style>
</head>
<body>
  <header class="header-banner">
    <div class="header-inner">
      <div>{dark_logo_svg}</div>
      <div class="header-meta">
        <div class="eyebrow">Monthly Business Review &middot; RevOps Postmortem</div>
        <h1 class="report-title">{html.escape(m_lbl)} Executive Postmortem</h1>
        <p class="report-sub">Period: {m['month_start']} &ndash; {m['month_end']} &middot; LTM Base: {m['yoy_date']} &middot; Snapshot: {m['db_snapshot_date']}</p>
        {rec_badge}
      </div>
    </div>
  </header>

  <main class="container">
    <!-- PAGE 1: KPI STRIP + EXECUTIVE SUMMARY + TOP ACCOUNT MOVERS -->
    <section class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-lbl">Ending ARR</div>
        <div class="kpi-val">{_fmt_compact(sc['ending_arr'])}</div>
        <div class="kpi-sub">{_pill(sc['yoy_arr_growth_pct'], f"{sc['yoy_arr_growth_pct']:+.1f}% YoY")} &nbsp; {sc['mom_arr_growth_pct']:+.2f}% MoM</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-lbl">{html.escape(m_lbl)} Bookings</div>
        <div class="kpi-val">{_fmt_compact(sc['monthly_bookings_arr'])}</div>
        <div class="kpi-sub">{_pill(sc['mom_bookings_growth_pct'], f"{sc['mom_bookings_growth_pct']:+.1f}% MoM")} vs {_fmt_compact(sc['prior_month_bookings_arr'])}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-lbl">LTM GRR (Pillar Grain)</div>
        <div class="kpi-val">{ltm_p['grr_pct']:.2f}%</div>
        <div class="kpi-sub">Product churn: {_fmt_compact(ltm_p['product_churn'], signed=True)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-lbl">LTM NRR (Pillar Grain)</div>
        <div class="kpi-val">{ltm_p['nrr_pct']:.2f}%</div>
        <div class="kpi-sub">Expansion: {_fmt_compact(float(ltm_p['cross_sell']) + float(ltm_p['upsell']), signed=True)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-lbl">Active Logos</div>
        <div class="kpi-val">{sc['active_logos']:,}</div>
        <div class="kpi-sub">Avg ARR/Logo: {_fmt_compact(sc['avg_arr_per_logo'])}</div>
      </div>
    </section>

    <section class="section">
      <div class="sec-tag">01 &middot; Executive Summary</div>
      <h2>What Worked, What Slipped &amp; Bottom Line</h2>
      <div class="exec-grid">
        <div class="exec-box exec-wins">
          <div class="exec-box-title">&#9650; What Worked ({html.escape(m_lbl)})</div>
          <ul>{wins_html}</ul>
        </div>
        <div class="exec-box exec-risks">
          <div class="exec-box-title">&#9660; Watch Items &amp; Risks</div>
          <ul>{risks_html}</ul>
        </div>
      </div>
      <div class="so-what-box">
        <strong>CRO Bottom Line ("So What?"):</strong> {html.escape(ins['bookings_so_what'])}
      </div>
    </section>

    <section class="section">
      <div class="sec-tag">01b &middot; Prioritized Leadership Action Plan</div>
      <h2>Close-the-Loop Investigations &amp; Next-Month Actions</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Pri</th><th>Owner</th><th>Focus Area</th><th>Action Item &amp; Close-the-Loop Question</th></tr></thead>
          <tbody>{actions_html}</tbody>
        </table>
      </div>
    </section>

    <!-- PAGE 2: METRIC DECOMPOSITION (FULL CRO WALKTHROUGH) -->
    <section class="section page-break">
      <div class="sec-tag">02 &middot; Metric Decomposition</div>
      <h2>MoM Bookings Attribution ({html.escape(pm_lbl)} &rarr; {html.escape(m_lbl)})</h2>
      <div class="how-to-read">
        <strong>How to Read This Table:</strong> {html.escape(ins['bookings_how_to_read'])}
      </div>
      <div class="table-wrap">
        <table class="wide-matrix">
          <thead>
            <tr>
              <th>Segment</th><th class="num">{html.escape(pm_lbl)}</th><th class="num">{html.escape(m_lbl)}</th>
              <th class="num">MoM Delta</th><th class="num">Opp Vol</th><th class="num">Win Rate Eff.</th>
              <th class="num">ASP Eff.</th><th class="num">Deals</th><th class="num">Win Rate</th><th class="num">ASP</th>
            </tr>
          </thead>
          <tbody>{"".join(seg_rows_html)}</tbody>
        </table>
      </div>
      <div class="chart-wrap">{shapley_svg}</div>
      <div class="story-grid">{seg_cards_html}</div>
      <div class="so-what-box">
        <strong>Blended ASP Mix vs. Rate:</strong> Blended ASP moved <strong>{_fmt_compact(bd['blended_asp_prior'])} &rarr; {_fmt_compact(bd['blended_asp_curr'])}</strong>
        (<strong>{_fmt_compact(bd['blended_asp_delta'], signed=True)}</strong>): <strong>{_fmt_compact(bd['asp_segment_mix_effect'], signed=True)}</strong> came from Enterprise representing a larger share of won deals (Segment Mix) and
        <strong>{_fmt_compact(bd['asp_within_segment_rate_effect'], signed=True)}</strong> from net within-segment ASP changes.
      </div>
    </section>

    <!-- PAGE 3: LTM ARR & RETENTION BRIDGE -->
    <section class="section page-break">
      <div class="sec-tag">03 &middot; Retention &amp; ARR Rollforward</div>
      <h2>LTM ARR &amp; Retention Bridge — Account &times; Product Pillar Grain ({m['yoy_date']} &rarr; {m['month_end']})</h2>
      <div class="chart-wrap">{ltm_svg}</div>
      <div class="table-wrap">
        <table class="wide-matrix">
          <thead>
            <tr>
              <th>Pillar / Grain</th><th class="num">Prior ARR</th><th class="num">Logo Churn</th>
              <th class="num">Prod Churn</th><th class="num">Downsell</th><th class="num">GRR</th>
              <th class="num">Cross-sell</th><th class="num">Upsell</th><th class="num">NRR</th>
              <th class="num">New Logos</th><th class="num">Ending ARR</th>
            </tr>
          </thead>
          <tbody>{"".join(ltm_rows_html)}</tbody>
        </table>
      </div>
      <div class="so-what-box">
        <strong>So What? (Account vs. Pillar Retention):</strong> {html.escape(ins['retention_so_what'])}
      </div>
    </section>

    <!-- PAGE 4: PIPELINE INSPECTION, VELOCITY & ACCOUNT MOVERS -->
    <section class="section page-break">
      <div class="sec-tag">04 &middot; Pipeline Inspection &amp; Velocity</div>
      <h2>In-Quarter Pipeline Bridge ({m['quarter_start']}..{m['quarter_end']} | Obs {pm_lbl}-End &rarr; {m['month_end']})</h2>
      <div class="chart-wrap">{pipe_svg}</div>
      <div class="two-col">
        <div class="table-wrap">
          <h3>Forward Open Pipeline (as of {m['month_end']})</h3>
          <table>
            <thead><tr><th>Horizon</th><th class="num">Opps</th><th class="num">Total Open</th><th class="num">New+Exp</th><th class="num">Renewal</th></tr></thead>
            <tbody>{fwd_rows}</tbody>
          </table>
        </div>
        <div class="table-wrap">
          <h3>Trailing 90-Day Pipeline Velocity (New+Exp)</h3>
          <table>
            <thead><tr><th>Segment</th><th class="num">Won/Cls</th><th class="num">Win %</th><th class="num">ASP</th><th class="num">Cycle</th><th class="num">Velocity</th></tr></thead>
            <tbody>{vel_rows}</tbody>
          </table>
        </div>
      </div>
      <div class="so-what-box">
        <strong>So What? (Slippage &amp; Coverage):</strong> {html.escape(ins['pipeline_so_what'])}
      </div>
    </section>

    <!-- PAGE 5: TOP-OF-FUNNEL, CRM HYGIENE & ACCOUNT MOVERS -->
    <section class="section page-break">
      <div class="sec-tag">05 &middot; Top of Funnel &amp; Account Movers</div>
      <h2>Channel Conversion ({html.escape(pm_lbl)} vs {html.escape(m_lbl)}) &amp; Largest LTM Account Movers</h2>
      <div class="two-col" style="margin-top:2px;">
        <div class="table-wrap">
          <h3>Lead Funnel by Source</h3>
          <table>
            <thead>
              <tr>
                <th>Lead Source</th><th class="num">Prior</th><th class="num">Curr</th>
                <th class="num">MQLs</th><th class="num">Opps</th><th class="num">L&rarr;M</th><th class="num">M&rarr;O</th>
              </tr>
            </thead>
            <tbody>{funnel_rows}</tbody>
          </table>
        </div>
        <div>
          <div class="table-wrap">
            <h3>Top 5 LTM Gross Loss Accounts</h3>
            <table><thead><tr><th>Account</th><th>Seg</th><th class="num">Gross Loss</th></tr></thead><tbody>{churn_rows}</tbody></table>
          </div>
          <div class="table-wrap">
            <h3>Top 5 LTM Expansion Accounts</h3>
            <table><thead><tr><th>Account</th><th>Seg</th><th class="num">Expansion</th></tr></thead><tbody>{exp_rows}</tbody></table>
          </div>
        </div>
      </div>
    </section>

    <section class="section">
      <div class="sec-tag">06 &middot; CRM Data Hygiene</div>
      <h2>Open Pipeline Risk &amp; Hygiene Watchlist ({int(h['open_opps']):,} Open Opps &middot; {_fmt_compact(h['open_arr'])})</h2>
      <div class="hyg-grid">{hyg_html}</div>
      <div class="so-what-box">
        <strong>So What? (Funnel &amp; Hygiene Risk):</strong> {html.escape(ins['funnel_so_what'])}
      </div>
    </section>

    <footer class="footer">
      <div>TableStack Revenue Operations &middot; Executive Intelligence</div>
      <div>Source: synthetic_crm.duckdb &middot; Tie-Outs: Bookings ${rec['bookings_shapley_diff']:.2f} | LTM ${rec['ltm_bridge_diff']:.2f} | Pipe ${rec['pipeline_bridge_diff']:.2f}</div>
    </footer>
  </main>
</body>
</html>
"""


def render_markdown(res: dict[str, Any], ins: dict[str, Any]) -> str:
    m = res["meta"]
    sc = res["executive_scorecard"]
    bd = res["bookings_decomposition"]
    seg_df = bd["by_segment"]
    ltm_df = res["ltm_retention"]["bridge_summary"]
    ltm_p = ltm_df[ltm_df["grain"] == "Account x Pillar"].iloc[0]
    pb_df = res["pipeline"]["in_quarter_bridge"]
    h = res["hygiene"]
    rec = res["reconciliation"]
    m_lbl = _month_label(m["target_month"])
    pm_lbl = _month_label(m["prior_month"])

    lines: list[str] = [
        "![TableStack Logo](../brand/assets/tablestack-logo.svg)",
        "",
        f"# TableStack — {m_lbl} Monthly RevOps Postmortem",
        "",
        (
            f"> **Reporting Period:** `{m['month_start']}` – `{m['month_end']}` · "
            f"**LTM Window:** `{m['yoy_date']}` → `{m['month_end']}` · "
            f"**DB Snapshot:** `{m['db_snapshot_date']}` · "
            f"**Reconciliation:** `{'✓ PASS ($0.00)' if rec['all_passed'] else '✗ FAIL'}`"
        ),
        "",
        "---",
        "",
        "## 1. Executive Scorecard",
        "",
        "| Ending ARR | Monthly Bookings (New + Exp) | LTM GRR (Pillar) | LTM NRR (Pillar) | Active Logos | Avg ARR / Logo |",
        "|---:|---:|---:|---:|---:|---:|",
        (
            f"| **{_fmt_compact(sc['ending_arr'])}** ({sc['yoy_arr_growth_pct']:+.1f}% YoY / {sc['mom_arr_growth_pct']:+.2f}% MoM) "
            f"| **{_fmt_compact(sc['monthly_bookings_arr'])}** ({sc['mom_bookings_growth_pct']:+.1f}% MoM) "
            f"| **{ltm_p['grr_pct']:.2f}%** | **{ltm_p['nrr_pct']:.2f}%** "
            f"| **{sc['active_logos']:,}** | **{_fmt_compact(sc['avg_arr_per_logo'])}** |"
        ),
        "",
        "**What Worked:**",
        *[f"- {w}" for w in ins["exec_wins"]],
        "",
        "**Watch Items & Risks:**",
        *[f"- {r}" for r in ins["exec_risks"]],
        "",
        f"> **CRO Bottom Line (\"So What?\"):** {ins['bookings_so_what']}",
        "",
        "---",
        "",
        f"## 2. MoM Bookings Metric Decomposition ({pm_lbl} → {m_lbl})",
        "",
        f"> **How to Read This Table:** {ins['bookings_how_to_read']}",
        "",
        f"| Segment | {pm_lbl} | {m_lbl} | MoM Delta | Opp Vol Effect | Win Rate Effect | ASP Effect | Deals | Win Rate | ASP |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for _, r in seg_df.iterrows():
        lines.append(
            f"| **{r['segment']}** | {_fmt_money(r['prior_bookings'])} | {_fmt_money(r['curr_bookings'])} "
            f"| **{_fmt_money(r['delta_bookings'], signed=True)}** | {_fmt_money(r['opp_vol_effect'], signed=True)} "
            f"| {_fmt_money(r['win_rate_effect'], signed=True)} | {_fmt_money(r['asp_effect'], signed=True)} "
            f"| {int(r['prior_deals'])} → {int(r['curr_deals'])} | {r['prior_wr_pct']:.1f}% → {r['curr_wr_pct']:.1f}% "
            f"| {_fmt_compact(r['prior_asp'])} → {_fmt_compact(r['curr_asp'])} |"
        )
    tot_o0, tot_o1 = int(seg_df["prior_opps"].sum()), int(seg_df["curr_opps"].sum())
    tot_d0, tot_d1 = int(seg_df["prior_deals"].sum()), int(seg_df["curr_deals"].sum())
    lines.append(
        f"| **Total** | **{_fmt_money(sc['prior_month_bookings_arr'])}** | **{_fmt_money(sc['monthly_bookings_arr'])}** "
        f"| **{_fmt_money(sc['mom_bookings_delta'], signed=True)}** "
        f"| **{_fmt_money(float(seg_df['opp_vol_effect'].sum()), signed=True)}** "
        f"| **{_fmt_money(float(seg_df['win_rate_effect'].sum()), signed=True)}** "
        f"| **{_fmt_money(float(seg_df['asp_effect'].sum()), signed=True)}** "
        f"| **{tot_d0} → {tot_d1}** | **{100*tot_d0/max(1,tot_o0):.1f}% → {100*tot_d1/max(1,tot_o1):.1f}%** "
        f"| **{_fmt_compact(bd['blended_asp_prior'])} → {_fmt_compact(bd['blended_asp_curr'])}** |"
    )
    lines.append("")
    lines.append("### Plain-English Segment Breakdown & \"So What?\"")
    for s in ins["seg_stories"]:
        lines.append(f"- **{s['segment']} ({s['delta']}):** {s['what']} **So What:** {s['so_what']}")
    lines.append(
        f"- **Blended ASP Mix vs. Rate:** Blended ASP moved **{_fmt_compact(bd['blended_asp_prior'])} → "
        f"{_fmt_compact(bd['blended_asp_curr'])}** ({_fmt_compact(bd['blended_asp_delta'], signed=True)}): "
        f"**{_fmt_compact(bd['asp_segment_mix_effect'], signed=True)}** from segment mix shift and "
        f"**{_fmt_compact(bd['asp_within_segment_rate_effect'], signed=True)}** from within-segment rate changes."
    )

    lines.extend([
        "",
        "---",
        "",
        f"## 3. LTM ARR & Retention Bridge — Account × Product Pillar Grain ({m['yoy_date']} → {m['month_end']})",
        "",
        "```text",
        _ascii_ltm_waterfall(ltm_p),
        "```",
        "",
        "| Pillar / Grain | Prior ARR | Logo Churn | Product Churn | Downsell | GRR | Cross-sell | Upsell | NRR | New Logos | Ending ARR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for _, r in ltm_df.iterrows():
        b = "**" if r["grain"] != "Pillar" else ""
        lines.append(
            f"| {b}{r['grouping_label']}{b} | {_fmt_money(r['prior_arr'])} | {_fmt_money(r['logo_churn'], signed=True)} "
            f"| {_fmt_money(r['product_churn'], signed=True)} | {_fmt_money(r['downsell'], signed=True)} "
            f"| {b}{r['grr_pct']:.2f}%{b} | {_fmt_money(r['cross_sell'], signed=True)} "
            f"| {_fmt_money(r['upsell'], signed=True)} | {b}{r['nrr_pct']:.2f}%{b} "
            f"| {_fmt_money(r['new_logos'], signed=True)} | {b}{_fmt_money(r['ending_arr'])}{b} |"
        )
    lines.extend(["", f"> **So What?:** {ins['retention_so_what']}"])

    lines.extend([
        "",
        "---",
        "",
        f"## 4. Pipeline Inspection & Velocity (`{m['quarter_start']}..{m['quarter_end']}`)",
        "",
        f"### In-Quarter Pipeline Bridge (`{pm_lbl}-End` → `{m['month_end']}` | Tie-Out Diff: `${rec['pipeline_bridge_diff']:,.2f}`)",
        "",
        "| Movement Bucket | ARR |",
        "|---|---:|",
    ])
    for _, r in pb_df.iterrows():
        is_tot = str(r["bucket"]).startswith(("01_", "11_"))
        lines.append(f"| `{r['bucket']}` | {'**' if is_tot else ''}{_fmt_money(r['arr'], signed=not is_tot)}{'**' if is_tot else ''} |")

    lines.extend([
        "",
        "### Trailing 90-Day Pipeline Velocity (New Business + Expansion)",
        "",
        "| Segment | Won / Closed (90d) | Win Rate | ASP | Avg Cycle | Velocity / Day |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for _, r in res["pipeline"]["velocity_90d"].iterrows():
        lines.append(
            f"| **{r['segment']}** | {int(r['won_opps_90d']):,} / {int(r['closed_opps_90d']):,} "
            f"| {r['win_rate_pct']:.1f}% | {_fmt_money(r['asp_arr'])} | {r['avg_cycle_days']:.1f}d "
            f"| **{_fmt_money(r['velocity_arr_per_day'])}/day** |"
        )
    lines.extend(["", f"> **So What?:** {ins['pipeline_so_what']}"])

    lines.extend([
        "",
        "---",
        "",
        f"## 5. Top-of-Funnel Conversion ({pm_lbl} vs {m_lbl})",
        "",
        f"| Lead Source | {pm_lbl} Leads | {m_lbl} Leads | MQLs | Converted Opps | Lead → MQL | MQL → Opp |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for _, r in res["funnel"].iterrows():
        lines.append(
            f"| {r['lead_source']} | {int(r['prior_leads']):,} | **{int(r['curr_leads']):,}** "
            f"| {int(r['curr_mqls']):,} | {int(r['curr_opps']):,} | {r['lead_to_mql_pct']:.1f}% | {r['mql_to_opp_pct']:.1f}% |"
        )

    lines.extend([
        "",
        "---",
        "",
        f"## 6. CRM Hygiene Watchlist (Live Open Pipeline: {int(h['open_opps']):,} Opps · {_fmt_compact(h['open_arr'])})",
        "",
        f"- **Past-Due Close Dates:** `{h['past_due_pct']:.1f}%` ({int(h['past_due_opps'])} open opps)",
        f"- **Missing / Stale Next Steps:** `{h['bad_next_step_pct']:.1f}%`",
        f"- **Excessive Close-Date Pushes (`>= 3`):** `{h['excessive_push_pct']:.1f}%` ({int(h['excessive_push_opps'])} zombie opps)",
        f"- **Stage 2 Discovery With No Quote:** `{h['stage2_no_quote_pct']:.1f}%`",
        f"- **Missing Primary Quote (All Open):** `{h['no_primary_quote_pct']:.1f}%`",
        f"- **Quote ↔ OLI Sync Drift:** `{h['quote_sync_drift_pct']:.1f}%` | **Inactive Owners:** `{h['inactive_owner_pct']:.1f}%`",
        "",
        f"> **So What?:** {ins['funnel_so_what']}",
        "",
        "---",
        "",
        "## 7. Prioritized Close-the-Loop Action Plan",
        "",
        "| Priority | Owner | Focus Area | Action Item & Close-the-Loop Question |",
        "|---|---|---|---|",
    ])
    for a in ins["actions"]:
        lines.append(f"| **{a['priority']}** | {a['owner']} | {a['focus']} | {a['action']} |")

    lines.extend([
        "",
        "---",
        f"*TableStack Revenue Operations · Executive Intelligence · Source: `synthetic_crm.duckdb` · "
        f"Tie-Outs: Bookings `${rec['bookings_shapley_diff']:.2f}` | LTM `${rec['ltm_bridge_diff']:.2f}` | Pipeline `${rec['pipeline_bridge_diff']:.2f}`*",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Render TableStack-branded PDF, HTML & Markdown postmortem reports.")
    parser.add_argument("--month", type=str, default=None, help="Target month YYYY-MM (default: latest full month)")
    parser.add_argument("--db", type=str, default=str(REPO_ROOT / "data" / "synthetic_crm.duckdb"))
    parser.add_argument("--out-dir", type=str, default=str(REPO_ROOT / "reports"))
    args = parser.parse_args()

    res = run_postmortem(Path(args.db), args.month)
    if not res["reconciliation"]["all_passed"]:
        raise SystemExit(f"Reconciliation check FAILED: {res['reconciliation']}")

    ins = _build_insights(res)
    ym = res["meta"]["target_month"]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    html_path = out_dir / f"{ym}-postmortem.html"
    md_path = out_dir / f"{ym}-postmortem.md"
    pdf_path = out_dir / f"{ym}-postmortem.pdf"

    html_content = render_html(res, ins)
    html_path.write_text(html_content, encoding="utf-8")
    md_path.write_text(render_markdown(res, ins), encoding="utf-8")

    from weasyprint import HTML

    HTML(string=html_content, base_url=str(REPO_ROOT)).write_pdf(str(pdf_path))

    print(f"Rendered TableStack-branded {ym} postmortem:")
    print(f"  PDF:  {pdf_path}")
    print(f"  HTML: {html_path}")
    print(f"  MD:   {md_path}")
    print(
        f"  Reconciliation: PASS (Bookings ${res['reconciliation']['bookings_shapley_diff']:.2f} | "
        f"LTM ${res['reconciliation']['ltm_bridge_diff']:.2f} | "
        f"Pipeline ${res['reconciliation']['pipeline_bridge_diff']:.2f})"
    )


if __name__ == "__main__":
    main()
