"""TableStack-branded SVG charts, WeasyPrint Executive PDF, and multi-tab Excel (.xlsx) generator.

Consumes a `RevOpsAnalysisBundle` produced purely from live `simple-salesforce` SOQL queries
and renders board-ready deliverables following `brand/BRAND_GUIDE.md`.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd

from synthetic_crm.salesforce.analytics import RevOpsAnalysisBundle

# TableStack Brand Palette (brand/BRAND_GUIDE.md)
EMBER = "#E85D2A"
TERRACOTTA = "#F29B74"
CAST_IRON = "#14191F"
LINEN = "#FAF8F5"
PORCELAIN = "#FFFFFF"
PARCHMENT = "#E6E0D6"
PEWTER = "#5F6B7A"
SAGE = "#1F8A65"
SAGE_BG = "#E8F5F0"
CAYENNE = "#C93B3B"
CAYENNE_BG = "#FDECEC"
SAFFRON = "#D98A1C"
SAFFRON_BG = "#FEF5E7"
STEEL = "#3B526B"
STEEL_BG = "#EEF2F6"


def fmt_currency_short(val: float) -> str:
    """Format currency for headlines & chart labels ($18.5M, $642K, $9.4K)."""
    sign = "-" if val < 0 else ""
    av = abs(val)
    if av >= 1_000_000:
        return f"{sign}${av / 1_000_000:.2f}M"
    if av >= 1_000:
        return f"{sign}${av / 1_000:.1f}K"
    return f"{sign}${av:,.0f}"


def fmt_currency_full(val: float) -> str:
    sign = "-" if val < 0 else ""
    return f"{sign}${abs(val):,.0f}"


def fmt_signed_currency_short(val: float) -> str:
    if val >= 0:
        return f"+{fmt_currency_short(val)}"
    return fmt_currency_short(val)


# ---------------------------------------------------------------------------
# Branded Inline SVG Charts (used in HTML/PDF AND Jupyter Notebooks)
# ---------------------------------------------------------------------------


def svg_quarterly_arr_bars(qtr_df: pd.DataFrame, width: int = 580, height: int = 215) -> str:
    """Vertical column chart of quarterly Closed-Won ARR with peak quarter in Ember Orange."""
    if qtr_df.empty:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="580" height="80"><text x="12" y="40">No quarterly data</text></svg>'

    df = qtr_df.tail(12).reset_index(drop=True)
    max_val = max(1.0, float(df["Total_Won_ARR"].max()))
    peak_idx = int(df["Total_Won_ARR"].idxmax())

    pad_l, pad_r, pad_t, pad_b = 54, 14, 28, 36
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    n = len(df)
    step = plot_w / max(1, n)
    bar_w = max(14.0, step * 0.62)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'style="font-family: Inter, -apple-system, sans-serif;">'
    ]
    # Horizontal gridlines
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = pad_t + plot_h * (1.0 - frac)
        lbl = fmt_currency_short(max_val * frac)
        parts.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" '
            f'stroke="{PARCHMENT}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{pad_l - 6}" y="{y + 3:.1f}" text-anchor="end" '
            f'font-size="8.5" fill="{PEWTER}" font-family="JetBrains Mono, monospace">{lbl}</text>'
        )

    for i, r in df.iterrows():
        val = float(r["Total_Won_ARR"])
        bh = (val / max_val) * plot_h
        x = pad_l + i * step + (step - bar_w) / 2.0
        y = pad_t + plot_h - bh
        color = EMBER if i == peak_idx else STEEL
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(2.0, bh):.1f}" '
            f'rx="3" fill="{color}"/>'
        )
        parts.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{y - 5:.1f}" text-anchor="middle" '
            f'font-size="8" font-weight="700" fill="{CAST_IRON if i == peak_idx else PEWTER}" '
            f'font-family="JetBrains Mono, monospace">{fmt_currency_short(val)}</text>'
        )
        parts.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{height - 14}" text-anchor="middle" '
            f'font-size="8.2" fill="{PEWTER}">{escape(str(r["Quarter"]))}</text>'
        )

    parts.append("</svg>")
    return "".join(parts)


def svg_horizontal_bars(
    labels: list[str],
    values: list[float],
    colors: list[str],
    annotations: list[str] | None = None,
    width: int = 560,
    row_h: int = 30,
    label_w: int = 165,
) -> str:
    """Clean horizontal bar chart with right-aligned value + optional badge annotations."""
    if not labels:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="560" height="60"><text x="12" y="30">No data</text></svg>'

    max_val = max(1.0, max(values))
    pad_t, pad_b, pad_r = 10, 10, 165
    height = pad_t + pad_b + len(labels) * row_h
    bar_area = max(120, width - label_w - pad_r)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'style="font-family: Inter, -apple-system, sans-serif;">'
    ]
    for idx, (lbl, val, col) in enumerate(zip(labels, values, colors)):
        y_mid = pad_t + idx * row_h + row_h / 2.0
        bw = max(3.0, (val / max_val) * bar_area)
        bar_y = y_mid - 9
        parts.append(
            f'<text x="{label_w - 8}" y="{y_mid + 3.5:.1f}" text-anchor="end" '
            f'font-size="9.2" font-weight="600" fill="{CAST_IRON}">{escape(lbl[:26])}</text>'
        )
        parts.append(
            f'<rect x="{label_w}" y="{bar_y:.1f}" width="{bar_area}" height="18" rx="4" fill="{LINEN}"/>'
        )
        parts.append(
            f'<rect x="{label_w}" y="{bar_y:.1f}" width="{bw:.1f}" height="18" rx="4" fill="{col}"/>'
        )
        extra = f" · {annotations[idx]}" if annotations and annotations[idx] else ""
        parts.append(
            f'<text x="{label_w + bw + 6:.1f}" y="{y_mid + 3.5:.1f}" text-anchor="start" '
            f'font-size="8.8" font-weight="700" fill="{CAST_IRON}" '
            f'font-family="JetBrains Mono, monospace">{fmt_currency_short(val)}{escape(extra)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def svg_pillar_mix_bars(pillar_df: pd.DataFrame) -> str:
    if pillar_df.empty:
        return ""
    labels = pillar_df["Product_Pillar"].astype(str).tolist()
    vals = pillar_df["Won_ARR"].astype(float).tolist()
    colors = [EMBER if i == 0 else STEEL for i in range(len(labels))]
    ann = [f"{r:.0f}% attach" for r in pillar_df["Attach_Rate_Pct"].tolist()]
    return svg_horizontal_bars(labels, vals, colors, annotations=ann, width=540, row_h=28, label_w=160)


def svg_velocity_bars(vel_df: pd.DataFrame) -> str:
    if vel_df.empty:
        return ""
    labels = vel_df["Segment"].astype(str).tolist()
    vals = vel_df["Velocity_ARR_Per_Quarter"].astype(float).tolist()
    colors = [EMBER, STEEL, SAGE][: len(labels)]
    ann = [f"{r:.0f}d cycle" for r in vel_df["Avg_Cycle_Days"].tolist()]
    return svg_horizontal_bars(labels, vals, colors, annotations=ann, width=520, row_h=34, label_w=100)


def svg_hygiene_risk_bars(hygiene_sum: pd.DataFrame) -> str:
    if hygiene_sum.empty:
        return ""
    color_map = {"At Risk": CAYENNE, "Watch": SAFFRON, "Clean": SAGE}
    labels = hygiene_sum["Risk_Tier"].astype(str).tolist()
    vals = hygiene_sum["Open_ARR"].astype(float).tolist()
    colors = [color_map.get(lbl, STEEL) for lbl in labels]
    ann = [
        f"{int(d)} deals ({p:.1f}%)"
        for d, p in zip(hygiene_sum["Deal_Count"], hygiene_sum["Share_of_Open_ARR_Pct"])
    ]
    return svg_horizontal_bars(labels, vals, colors, annotations=ann, width=520, row_h=34, label_w=80)


# ---------------------------------------------------------------------------
# Branded Multi-Page HTML & WeasyPrint PDF Executive Pack
# ---------------------------------------------------------------------------


def _load_logo_svg() -> str:
    logo_path = Path(__file__).resolve().parents[3] / "brand" / "assets" / "tablestack-logo-dark.svg"
    if logo_path.exists():
        svg = logo_path.read_text(encoding="utf-8")
        return svg.replace('width="280" height="64"', 'width="184" height="42"', 1)
    return '<span style="font-weight:800;font-size:18px;color:#FAF8F5;">Table<span style="color:#E85D2A;">Stack</span></span>'


def _html_table(df: pd.DataFrame, col_specs: list[tuple[str, str, str]]) -> str:
    """Render a compact HTML table from DataFrame using (col_name, header_label, fmt)."""
    headers = "".join(
        f'<th class="{"num" if fmt != "text" else ""}">{escape(lbl)}</th>'
        for _, lbl, fmt in col_specs
    )
    body_rows: list[str] = []
    for _, r in df.iterrows():
        cells = []
        for col, _, fmt in col_specs:
            v = r.get(col)
            if fmt == "currency":
                txt = fmt_currency_full(float(v or 0.0))
                cls = "num"
            elif fmt == "signed_currency":
                fv = float(v or 0.0)
                txt = f"+{fmt_currency_full(fv)}" if fv >= 0 else fmt_currency_full(fv)
                cls = f'num {"pos" if fv >= 0 else "neg"}'
            elif fmt == "pct":
                txt = f"{float(v or 0.0):.1f}%"
                cls = "num"
            elif fmt == "int":
                txt = f"{int(v or 0):,}"
                cls = "num"
            elif fmt == "risk_pill":
                sv = str(v or "")
                pcls = "pill-neg" if sv == "At Risk" else ("pill-warn" if sv == "Watch" else "pill-pos")
                txt = f'<span class="pill {pcls}">{escape(sv)}</span>'
                cls = ""
                cells.append(f"<td>{txt}</td>")
                continue
            else:
                txt = escape(str(v if v is not None and not pd.isna(v) else "-"))
                cls = ""
            cells.append(f'<td class="{cls}">{txt}</td>')
        body_rows.append(f"<tr>{''.join(cells)}</tr>")
    return f"<table><thead><tr>{headers}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>"


def build_revops_html(bundle: RevOpsAnalysisBundle) -> str:
    """Build a 3-page landscape TableStack-branded HTML executive report."""
    k = bundle.kpis
    rec = bundle.reconciliation
    tie_badge = (
        f"✓ Tie-Out PASS (ARR Δ ${rec['arr_component_variance']:.2f} · TCV Δ ${rec['opp_vs_oli_tcv_variance']:.2f})"
        if rec["all_passed"]
        else f"⚠ Variance Detected (ARR Δ ${rec['arr_component_variance']:.2f})"
    )
    tie_cls = "pill-pos" if rec["all_passed"] else "pill-neg"

    # Key diagnostic callouts derived dynamically from the live Salesforce data
    top_pillar = (
        f"{bundle.product_pillar_mix.iloc[0]['Product_Pillar']} "
        f"({fmt_currency_short(float(bundle.product_pillar_mix.iloc[0]['Won_ARR']))}, "
        f"{float(bundle.product_pillar_mix.iloc[0]['Attach_Rate_Pct']):.1f}% attach)"
        if not bundle.product_pillar_mix.empty
        else "N/A"
    )
    top_ws_pillar = (
        f"{bundle.whitespace_by_pillar.iloc[0]['Product_Pillar']} "
        f"({fmt_currency_short(float(bundle.whitespace_by_pillar.iloc[0]['Est_Whitespace_TAM']))} TAM across "
        f"{int(bundle.whitespace_by_pillar.iloc[0]['Whitespace_Accounts'])} customers)"
        if not bundle.whitespace_by_pillar.empty
        else "N/A"
    )
    top_vel_seg = (
        f"{bundle.pipeline_velocity.sort_values('Velocity_ARR_Per_Quarter', ascending=False).iloc[0]['Segment']} "
        f"({fmt_currency_short(float(bundle.pipeline_velocity['Velocity_ARR_Per_Quarter'].max()))}/qtr)"
        if not bundle.pipeline_velocity.empty
        else "N/A"
    )
    tot_wr_lever = (
        float(bundle.velocity_levers["Lever_WinRate_Plus_3pts"].sum())
        if not bundle.velocity_levers.empty
        else 0.0
    )
    tot_cyc_lever = (
        float(bundle.velocity_levers["Lever_Cycle_Minus_10pct"].sum())
        if not bundle.velocity_levers.empty
        else 0.0
    )

    logo_svg = _load_logo_svg()
    qtr_svg = svg_quarterly_arr_bars(bundle.bookings_by_quarter)
    vel_svg = svg_velocity_bars(bundle.pipeline_velocity)
    hyg_svg = svg_hygiene_risk_bars(bundle.hygiene_summary)
    pil_svg = svg_pillar_mix_bars(bundle.product_pillar_mix)

    seg_table = _html_table(
        bundle.arr_by_segment_type,
        [
            ("Segment", "Segment", "text"),
            ("Opportunity_Type", "Type", "text"),
            ("Won_Deals", "Won", "int"),
            ("Win_Rate_Pct", "Win %", "pct"),
            ("New_ARR", "New ARR", "currency"),
            ("Expansion_ARR", "Exp ARR", "currency"),
            ("Renewal_ARR", "Ren ARR", "currency"),
            ("Total_Won_ARR", "Total ARR", "currency"),
            ("ASP_ARR", "ASP ARR", "currency"),
        ],
    )

    vel_table = _html_table(
        bundle.pipeline_velocity,
        [
            ("Segment", "Segment", "text"),
            ("Open_Opps", "Open Opps", "int"),
            ("Open_Pipe_ARR", "Open ARR", "currency"),
            ("Weighted_Pipe_ARR", "Weighted ARR", "currency"),
            ("Historical_Win_Rate_Pct", "Win %", "pct"),
            ("Historical_ASP_ARR", "ASP ARR", "currency"),
            ("Avg_Cycle_Days", "Cycle (d)", "int"),
            ("Velocity_ARR_Per_Day", "ARR / Day", "currency"),
            ("Velocity_ARR_Per_Quarter", "ARR / Quarter", "currency"),
        ],
    )

    lever_table = _html_table(
        bundle.velocity_levers,
        [
            ("Segment", "Segment", "text"),
            ("Baseline_Qtr_Velocity", "Baseline Qtr Velocity", "currency"),
            ("Lever_WinRate_Plus_3pts", "+3 pts Win Rate", "signed_currency"),
            ("Lever_Cycle_Minus_10pct", "-10% Cycle Days", "signed_currency"),
            ("Lever_ASP_Plus_10pct", "+10% ASP ARR", "signed_currency"),
        ],
    )

    watchlist_df = bundle.open_pipeline_hygiene[bundle.open_pipeline_hygiene["Risk_Tier"] != "Clean"].head(9)
    watchlist_table = _html_table(
        watchlist_df,
        [
            ("Opportunity_Name", "Opportunity", "text"),
            ("Segment", "Seg", "text"),
            ("StageName", "Stage", "text"),
            ("CloseDate", "Close Date", "text"),
            ("Total_ARR", "Open ARR", "currency"),
            ("Push_Count", "Pushes", "int"),
            ("Risk_Tier", "Risk", "risk_pill"),
        ],
    )

    franchise_table = _html_table(
        bundle.franchise_rollup.head(8),
        [
            ("Franchise_Parent", "Franchise Parent", "text"),
            ("Segment", "Segment", "text"),
            ("Child_Accounts", "Child Accts", "int"),
            ("Total_Locations", "Locations", "int"),
            ("Active_Contract_ARR", "Active Contract ARR", "currency"),
            ("Historical_Won_ARR", "Won ARR", "currency"),
            ("Open_Pipeline_ARR", "Open Pipe ARR", "currency"),
        ],
    )

    ws_table = _html_table(
        bundle.whitespace_targets.head(10),
        [
            ("Account_Name", "Target Account", "text"),
            ("Segment", "Seg", "text"),
            ("Locations", "Locs", "int"),
            ("Current_Won_ARR", "Current ARR", "currency"),
            ("Missing_Pillars", "Whitespace Pillars", "text"),
            ("Est_Cross_Sell_TAM", "Est. TAM", "currency"),
            ("Primary_Contact", "Primary Buyer", "text"),
        ],
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>TableStack — Live Salesforce SOQL + Python RevOps Executive Pack</title>
<style>
  :root {{
    --ember: {EMBER}; --terracotta: {TERRACOTTA}; --cast-iron: {CAST_IRON};
    --linen: {LINEN}; --porcelain: {PORCELAIN}; --parchment: {PARCHMENT};
    --pewter: {PEWTER}; --sage: {SAGE}; --sage-bg: {SAGE_BG};
    --cayenne: {CAYENNE}; --cayenne-bg: {CAYENNE_BG};
    --saffron: {SAFFRON}; --saffron-bg: {SAFFRON_BG}; --steel: {STEEL}; --steel-bg: {STEEL_BG};
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 0; background: var(--linen); color: var(--cast-iron);
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    line-height: 1.35; font-size: 10px;
  }}
  .banner {{
    background: var(--cast-iron); color: var(--linen);
    border-bottom: 4px solid var(--ember); padding: 12px 24px;
    display: flex; justify-content: space-between; align-items: center;
  }}
  .banner-right {{ text-align: right; }}
  .eyebrow {{
    font-size: 8.5px; font-weight: 700; letter-spacing: 0.12em;
    text-transform: uppercase; color: var(--terracotta);
  }}
  h1 {{ font-size: 17px; font-weight: 800; letter-spacing: -0.02em; margin: 2px 0; color: var(--linen); }}
  .subline {{ font-size: 9.5px; color: #C7CFD9; margin: 0; }}
  .page {{ padding: 12px 22px 16px; }}
  .page-break {{ page-break-before: always; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; margin-bottom: 10px; }}
  .kpi-card {{
    background: var(--porcelain); border: 1px solid var(--parchment);
    border-top: 3px solid var(--ember); border-radius: 8px; padding: 9px 11px;
  }}
  .kpi-lbl {{ font-size: 8.2px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: var(--pewter); }}
  .kpi-val {{
    font-size: 17px; font-weight: 800; font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums; margin: 2px 0;
  }}
  .kpi-sub {{ font-size: 8.8px; color: var(--pewter); }}
  .grid-2 {{ display: grid; grid-template-columns: 1.05fr 0.95fr; gap: 11px; margin-bottom: 10px; }}
  .card {{
    background: var(--porcelain); border: 1px solid var(--parchment);
    border-radius: 9px; padding: 10px 12px;
  }}
  .sec-tag {{
    font-size: 8px; font-weight: 700; letter-spacing: 0.11em;
    text-transform: uppercase; color: var(--ember); margin-bottom: 2px;
  }}
  h2 {{ font-size: 12.5px; font-weight: 800; margin: 0 0 6px; letter-spacing: -0.01em; }}
  .callout {{
    background: var(--linen); border-left: 4px solid var(--ember);
    border-radius: 0 6px 6px 0; padding: 7px 10px; margin-top: 6px; font-size: 9.4px;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 8.7px; }}
  th {{
    text-align: left; padding: 4px 5px; background: var(--linen); color: var(--pewter);
    font-size: 7.6px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    border-bottom: 2px solid var(--parchment); white-space: nowrap;
  }}
  th.num, td.num {{
    text-align: right; font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums; white-space: nowrap;
  }}
  td {{ padding: 4px 5px; border-bottom: 1px solid var(--parchment); }}
  .pos {{ color: var(--sage); font-weight: 700; }}
  .neg {{ color: var(--cayenne); font-weight: 700; }}
  .pill {{
    display: inline-block; padding: 1.5px 7px; border-radius: 999px;
    font-size: 8px; font-weight: 700; font-family: 'JetBrains Mono', monospace;
  }}
  .pill-pos {{ background: var(--sage-bg); color: var(--sage); }}
  .pill-neg {{ background: var(--cayenne-bg); color: var(--cayenne); }}
  .pill-warn {{ background: var(--saffron-bg); color: var(--saffron); }}
  .chart-box svg {{ width: 100%; height: auto; display: block; }}
  @page {{
    size: letter landscape;
    margin: 0.22in 0.26in 0.34in 0.26in;
    @bottom-left {{
      content: "TableStack Revenue Operations · Live Salesforce SOQL + Python Intelligence · As of {bundle.as_of_date.isoformat()}";
      font-family: 'JetBrains Mono', monospace; font-size: 7.2pt; color: #5F6B7A;
    }}
    @bottom-right {{
      content: "Page " counter(page) " of " counter(pages);
      font-family: 'JetBrains Mono', monospace; font-size: 7.2pt; color: #5F6B7A;
    }}
  }}
</style>
</head>
<body>

<div class="banner">
  <div>{logo_svg}</div>
  <div class="banner-right">
    <div class="eyebrow">TableStack Revenue Operations · Live Salesforce SOQL + Python Pack</div>
    <h1>Bookings, Pipeline Velocity &amp; Cross-Sell Whitespace Executive Brief</h1>
    <p class="subline">Source: {escape(bundle.instance_url)} ({bundle.api_calls} chained SOQL calls via simple-salesforce) &nbsp;·&nbsp; <span class="pill {tie_cls}">{escape(tie_badge)}</span></p>
  </div>
</div>

<!-- PAGE 1: KPIs + Quarterly Bookings + Segment x Type ARR -->
<div class="page">
  <div class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-lbl">Closed-Won ARR</div>
      <div class="kpi-val">{fmt_currency_short(k['total_won_arr'])}</div>
      <div class="kpi-sub">{k['won_deals']} won deals · {k['blended_win_rate_pct']:.1f}% win rate</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Open Pipeline ARR</div>
      <div class="kpi-val">{fmt_currency_short(k['open_pipeline_arr'])}</div>
      <div class="kpi-sub">{k['open_deals']} open deals · {fmt_currency_short(k['weighted_pipeline_arr'])} weighted</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Qtr Pipeline Velocity</div>
      <div class="kpi-val">{fmt_currency_short(k['quarterly_velocity_arr'])}</div>
      <div class="kpi-sub">Opps × Win % × ASP / Cycle × 90d</div>
    </div>
    <div class="kpi-card" style="border-top-color:{CAYENNE};">
      <div class="kpi-lbl">At-Risk Open ARR</div>
      <div class="kpi-val" style="color:{CAYENNE};">{fmt_currency_short(k['at_risk_pipeline_arr'])}</div>
      <div class="kpi-sub">{k['at_risk_pipeline_pct']:.1f}% of open pipe flagged At Risk</div>
    </div>
    <div class="kpi-card" style="border-top-color:{SAGE};">
      <div class="kpi-lbl">Cross-Sell Whitespace</div>
      <div class="kpi-val" style="color:{SAGE};">{fmt_currency_short(k['cross_sell_whitespace_tam'])}</div>
      <div class="kpi-sub">{k['customer_accounts']} target accounts · {k['franchise_groups']} franchises</div>
    </div>
  </div>

  <div class="grid-2">
    <div class="card">
      <div class="sec-tag">01 · Bookings Trajectory (SOQL CloseDate + Pandas Resample)</div>
      <h2>Quarterly Closed-Won ARR (Peak Quarter Highlighted)</h2>
      <div class="chart-box">{qtr_svg}</div>
      <div class="callout">
        <strong>Executive Readout:</strong> Top revenue pillar is <strong>{escape(top_pillar)}</strong>.
        Chaining Salesforce <code>Opportunity</code> + <code>OpportunityLineItem</code> in Python unlocks exact New/Expansion/Renewal ARR attribution and zero-variance TCV tie-out (<code>${rec['opp_vs_oli_tcv_variance']:.2f}</code>).
      </div>
    </div>
    <div class="card">
      <div class="sec-tag">02 · ARR Composition &amp; Win Rate Matrix</div>
      <h2>Closed-Won ARR by Segment × Opportunity Type</h2>
      {seg_table}
    </div>
  </div>
</div>

<!-- PAGE 2: Pipeline Velocity + What-If Levers + CRM Hygiene Watchlist -->
<div class="page page-break">
  <div class="grid-2">
    <div class="card">
      <div class="sec-tag">03 · Pipeline Velocity Engine (Chained Closed + Open SOQL)</div>
      <h2>Quarterly ARR Velocity Run-Rate by Segment</h2>
      <div class="chart-box">{vel_svg}</div>
      {vel_table}
    </div>
    <div class="card">
      <div class="sec-tag">04 · Python What-If Sensitivity Modeling</div>
      <h2>Operational Lever Impact on Quarterly Velocity</h2>
      {lever_table}
      <div class="callout">
        <strong>Lever Diagnostic:</strong> Highest velocity engine is <strong>{escape(top_vel_seg)}</strong>.
        Lifting blended Win Rate by <strong>+3 pts</strong> adds <strong>{fmt_signed_currency_short(tot_wr_lever)}/qtr</strong>; compressing cycle length by <strong>-10%</strong> adds <strong>{fmt_signed_currency_short(tot_cyc_lever)}/qtr</strong>.
      </div>
      <div style="margin-top:8px;">
        <div class="sec-tag">05 · Open Pipeline Risk Distribution</div>
        <div class="chart-box">{hyg_svg}</div>
      </div>
    </div>
  </div>

  <div class="card">
    <div class="sec-tag">06 · Actionable CRM Hygiene Watchlist (Past-Due, Missing NextStep, Pushes ≥ 3)</div>
    <h2>Top Open Deals Requiring Immediate Manager Inspection</h2>
    {watchlist_table}
  </div>
</div>

<!-- PAGE 3: Product Pillar Mix + Franchise Hierarchy + Cross-Sell Whitespace -->
<div class="page page-break">
  <div class="grid-2">
    <div class="card">
      <div class="sec-tag">07 · Multi-Hop OLI → Product2 Pillar Traversal</div>
      <h2>Won ARR &amp; Customer Attach Rate by Product Pillar</h2>
      <div class="chart-box">{pil_svg}</div>
    </div>
    <div class="card">
      <div class="sec-tag">08 · Account Self-Join Hierarchy (ParentId Rollup)</div>
      <h2>Multi-Unit Franchise Group ARR &amp; Pipeline Rollup</h2>
      {franchise_table}
    </div>
  </div>

  <div class="card">
    <div class="sec-tag">09 · Account × Pillar Whitespace Engine + Primary Buyer Contact Subquery</div>
    <h2>Top 10 Cross-Sell Expansion Targets (Highest Gap: {escape(top_ws_pillar)})</h2>
    {ws_table}
  </div>
</div>

</body>
</html>
"""


def export_revops_pdf(
    bundle: RevOpsAnalysisBundle,
    pdf_path: str | Path,
    html_path: str | Path | None = None,
) -> tuple[Path, Path]:
    """Render the TableStack-branded HTML + PDF executive pack via WeasyPrint."""
    import weasyprint

    pdf_out = Path(pdf_path)
    pdf_out.parent.mkdir(parents=True, exist_ok=True)
    html_out = Path(html_path) if html_path is not None else pdf_out.with_suffix(".html")

    html_str = build_revops_html(bundle)
    html_out.write_text(html_str, encoding="utf-8")
    weasyprint.HTML(string=html_str).write_pdf(str(pdf_out))
    return pdf_out, html_out


# ---------------------------------------------------------------------------
# TableStack-Branded Multi-Tab Excel Workbook (.xlsx) with Live Formulas
# ---------------------------------------------------------------------------


def _style_sheet_table(
    ws: Any,
    df: pd.DataFrame,
    start_row: int,
    currency_cols: set[str],
    pct_cols: set[str],
    int_cols: set[str],
    risk_col: str | None = None,
    add_total_row: bool = True,
) -> int:
    """Write a DataFrame to an openpyxl worksheet with TableStack styling & optional SUM totals."""
    header_fill = PatternFill("solid", fgColor="14191F")
    header_font = Font(name="Calibri", size=10, bold=True, color="FAF8F5")
    zebra_fill = PatternFill("solid", fgColor="FAF8F5")
    total_fill = PatternFill("solid", fgColor="EEF2F6")
    total_font = Font(name="Calibri", size=10, bold=True, color="14191F")
    body_font = Font(name="Calibri", size=10, color="14191F")
    thin_side = Side(style="thin", color="E6E0D6")
    top_thick = Side(style="medium", color="14191F")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    risk_styles = {
        "At Risk": (PatternFill("solid", fgColor="FDECEC"), Font(name="Calibri", size=10, bold=True, color="C93B3B")),
        "Watch": (PatternFill("solid", fgColor="FEF5E7"), Font(name="Calibri", size=10, bold=True, color="D98A1C")),
        "Clean": (PatternFill("solid", fgColor="E8F5F0"), Font(name="Calibri", size=10, bold=True, color="1F8A65")),
    }

    cols = list(df.columns)
    for c_idx, col_name in enumerate(cols, start=1):
        cell = ws.cell(row=start_row, column=c_idx, value=col_name.replace("_", " "))
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(
            horizontal="right" if col_name in (currency_cols | pct_cols | int_cols) else "left",
            vertical="center",
            wrap_text=True,
        )
        cell.border = cell_border
    ws.row_dimensions[start_row].height = 24

    for r_offset, (_, row) in enumerate(df.iterrows(), start=1):
        r_num = start_row + r_offset
        for c_idx, col_name in enumerate(cols, start=1):
            raw_val = row[col_name]
            val = None if (raw_val is None or (isinstance(raw_val, float) and pd.isna(raw_val))) else raw_val
            if col_name in pct_cols and val is not None:
                val = float(val) / 100.0
            cell = ws.cell(row=r_num, column=c_idx, value=val)
            cell.font = body_font
            cell.border = cell_border
            if r_offset % 2 == 0:
                cell.fill = zebra_fill

            if col_name in currency_cols:
                cell.number_format = "$#,##0;($#,##0);\"-\""
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif col_name in pct_cols:
                cell.number_format = "0.0%"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif col_name in int_cols:
                cell.number_format = "#,##0"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

            if risk_col and col_name == risk_col and str(val) in risk_styles:
                rfill, rfont = risk_styles[str(val)]
                cell.fill = rfill
                cell.font = rfont
                cell.alignment = Alignment(horizontal="center", vertical="center")

    end_data_row = start_row + len(df)
    last_row = end_data_row

    if add_total_row and len(df) > 0:
        last_row = end_data_row + 1
        ws.cell(row=last_row, column=1, value="TOTAL").font = total_font
        for c_idx, col_name in enumerate(cols, start=1):
            cell = ws.cell(row=last_row, column=c_idx)
            cell.fill = total_fill
            cell.font = total_font
            cell.border = Border(left=thin_side, right=thin_side, top=top_thick, bottom=top_thick)
            col_ltr = get_column_letter(c_idx)
            if col_name in currency_cols and "ASP" not in col_name and "QoQ" not in col_name:
                cell.value = f"=SUM({col_ltr}{start_row + 1}:{col_ltr}{end_data_row})"
                cell.number_format = "$#,##0;($#,##0);\"-\""
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif col_name in int_cols and "Cycle" not in col_name and "Pillars" not in col_name:
                cell.value = f"=SUM({col_ltr}{start_row + 1}:{col_ltr}{end_data_row})"
                cell.number_format = "#,##0"
                cell.alignment = Alignment(horizontal="right", vertical="center")

    # Auto-fit column widths
    for c_idx, col_name in enumerate(cols, start=1):
        col_ltr = get_column_letter(c_idx)
        max_len = max(
            len(col_name) + 2,
            *(len(str(v)) for v in df[col_name].head(50).tolist()),
        ) if len(df) else len(col_name) + 2
        ws.column_dimensions[col_ltr].width = min(42, max(12, max_len + 3))

    ws.freeze_panes = f"A{start_row + 1}"
    ws.sheet_view.showGridLines = True
    return last_row


def _add_sheet_banner(ws: Any, title: str, subtitle: str, max_col: int = 8) -> None:
    end_ltr = get_column_letter(max(4, max_col))
    ws.merge_cells(f"A1:{end_ltr}1")
    ws.merge_cells(f"A2:{end_ltr}2")
    c1 = ws["A1"]
    c1.value = f"◈ TABLESTACK  |  {title}"
    c1.fill = PatternFill("solid", fgColor="14191F")
    c1.font = Font(name="Calibri", size=14, bold=True, color="FAF8F5")
    c1.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    c2 = ws["A2"]
    c2.value = subtitle
    c2.fill = PatternFill("solid", fgColor="E85D2A")
    c2.font = Font(name="Calibri", size=9.5, bold=True, color="FFFFFF")
    c2.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 19


def _write_raw_sheet(ws: Any, df: pd.DataFrame, currency_cols: set[str], pct_cols: set[str], date_cols: set[str]) -> int:
    """Write a clean, filterable raw Salesforce data tab backing live SUMIFS/COUNTIFS formulas."""
    header_fill = PatternFill("solid", fgColor="3B526B")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=9.5, color="14191F")
    thin_side = Side(style="thin", color="E6E0D6")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    cols = list(df.columns)
    for c_idx, col_name in enumerate(cols, start=1):
        c = ws.cell(row=1, column=c_idx, value=col_name)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="left", vertical="center")
        c.border = border
    ws.row_dimensions[1].height = 22

    for r_idx, (_, row) in enumerate(df.iterrows(), start=2):
        for c_idx, col_name in enumerate(cols, start=1):
            val = row[col_name]
            if val is None or (isinstance(val, float) and pd.isna(val)):
                val = None
            c = ws.cell(row=r_idx, column=c_idx, value=val)
            c.font = body_font
            c.border = border
            if col_name in currency_cols:
                c.number_format = "$#,##0.00"
            elif col_name in pct_cols:
                c.number_format = "0.0%"
            elif col_name in date_cols:
                c.number_format = "yyyy-mm-dd"

    end_row = max(2, len(df) + 1)
    for c_idx, col_name in enumerate(cols, start=1):
        col_ltr = get_column_letter(c_idx)
        ws.column_dimensions[col_ltr].width = min(34, max(12, len(col_name) + 4))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{end_row}"
    return end_row


def export_revops_xlsx(
    bundle: RevOpsAnalysisBundle,
    xlsx_path: str | Path,
) -> Path:
    """Create a 9-tab (7 executive + 2 raw Salesforce API) formula-driven Excel workbook."""
    out = Path(xlsx_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()

    # Shared finance-standard fonts & fills (Blue = editable input, Green = cross-sheet link)
    input_font = Font(name="Calibri", size=10, bold=True, color="0B57D0")
    input_fill = PatternFill("solid", fgColor="FFF8E7")
    link_font = Font(name="Calibri", size=11, bold=True, color="1F8A65")
    bold_dark = Font(name="Calibri", size=10, bold=True, color="14191F")
    total_fill = PatternFill("solid", fgColor="EEF2F6")
    header_fill = PatternFill("solid", fgColor="14191F")
    header_font = Font(name="Calibri", size=10, bold=True, color="FAF8F5")
    thin_side = Side(style="thin", color="E6E0D6")
    top_thick = Side(style="medium", color="14191F")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    total_border = Border(left=thin_side, right=thin_side, top=top_thick, bottom=top_thick)

    # Create executive tabs in presentation order first, raw tabs at the end
    ws_exec = wb.active
    ws_exec.title = "Executive Summary"
    ws_arr = wb.create_sheet("ARR by Segment & Type")
    ws_qtr = wb.create_sheet("Quarterly Bookings")
    ws_pil = wb.create_sheet("Product Pillar Mix")
    ws_vel = wb.create_sheet("Pipeline Velocity & Levers")
    ws_hyg = wb.create_sheet("Open Pipeline Hygiene")
    ws_ws = wb.create_sheet("Franchise & Whitespace")
    ws_raw_opps = wb.create_sheet("Raw_Opportunities")
    ws_raw_olis = wb.create_sheet("Raw_Won_OLIs")

    def _num(df: pd.DataFrame, col: str, default: float = 0.0) -> pd.Series:
        s = df[col] if col in df.columns else pd.Series(default, index=df.index)
        return pd.to_numeric(s, errors="coerce").fillna(default)

    # ------------------------------------------------------------------
    # Tab 8: Raw_Opportunities (Live Salesforce Opportunity Pull)
    # ------------------------------------------------------------------
    opps_src = bundle.raw_opportunities.copy()
    close_dt = pd.to_datetime(opps_src["CloseDate"], errors="coerce")
    raw_opps_df = pd.DataFrame(
        {
            "Id": opps_src["Id"].astype(str),
            "Name": opps_src["Name"].fillna("").astype(str),
            "Account_Name": opps_src.get("Account.Name", pd.Series("", index=opps_src.index)).fillna("").astype(str),
            "Opportunity_Type": opps_src.get("Type", pd.Series("Other", index=opps_src.index)).fillna("Other").astype(str),
            "StageName": opps_src.get("StageName", pd.Series("", index=opps_src.index)).fillna("").astype(str),
            "CloseDate": [d.date() if pd.notna(d) else None for d in close_dt],
            "Close_Quarter": [str(d.to_period("Q")) if pd.notna(d) else "" for d in close_dt],
            "IsClosed": opps_src["IsClosed"].fillna(False).astype(bool),
            "IsWon": opps_src["IsWon"].fillna(False).astype(bool),
            "Segment": opps_src.get("Segment__c", pd.Series("Unassigned", index=opps_src.index)).fillna("Unassigned").astype(str),
            "Probability": _num(opps_src, "Probability", 0.0) / 100.0,
            "New_ARR": _num(opps_src, "New_ARR__c", 0.0).round(2),
            "Expansion_ARR": _num(opps_src, "Expansion_ARR__c", 0.0).round(2),
            "Renewal_ARR": _num(opps_src, "Renewal_ARR__c", 0.0).round(2),
            "Total_ARR": _num(opps_src, "Total_ARR__c", 0.0).round(2),
            "Amount_TCV": _num(opps_src, "Amount", 0.0).round(2),
            "Weighted_ARR": 0.0,  # overwritten with =O{r}*K{r} formula below
            "Discount_Pct": _num(opps_src, "Discount_Pct__c", 0.0) / 100.0,
            "Push_Count": _num(opps_src, "Push_Count__c", 0).astype(int),
            "NextStep": opps_src.get("NextStep", pd.Series("", index=opps_src.index)).fillna("").astype(str),
            "Owner": opps_src.get("Synthetic_Owner_Name__c", pd.Series("", index=opps_src.index)).fillna("").astype(str),
        }
    )
    opp_end = _write_raw_sheet(
        ws_raw_opps,
        raw_opps_df,
        currency_cols={"New_ARR", "Expansion_ARR", "Renewal_ARR", "Total_ARR", "Amount_TCV", "Weighted_ARR"},
        pct_cols={"Probability", "Discount_Pct"},
        date_cols={"CloseDate"},
    )
    for r in range(2, opp_end + 1):
        ws_raw_opps[f"Q{r}"] = f"=O{r}*K{r}"
        ws_raw_opps[f"Q{r}"].number_format = "$#,##0.00"

    # ------------------------------------------------------------------
    # Tab 9: Raw_Won_OLIs (Live Salesforce Won OpportunityLineItem Pull)
    # ------------------------------------------------------------------
    olis_src = bundle.raw_won_olis.copy()
    raw_olis_df = pd.DataFrame(
        {
            "OpportunityId": olis_src.get("OpportunityId", pd.Series("", index=olis_src.index)).fillna("").astype(str),
            "AccountId": olis_src.get("Opportunity.AccountId", pd.Series("", index=olis_src.index)).fillna("").astype(str),
            "Account_Name": olis_src.get("Opportunity.Account.Name", pd.Series("", index=olis_src.index)).fillna("").astype(str),
            "Segment": olis_src.get("Opportunity.Segment__c", pd.Series("", index=olis_src.index)).fillna("").astype(str),
            "Product_Pillar": olis_src.get("Product2.Product_Pillar__c", pd.Series("Unassigned", index=olis_src.index)).fillna("Unassigned").astype(str),
            "Product_Name": olis_src.get("Product2.Name", pd.Series("", index=olis_src.index)).fillna("").astype(str),
            "Quantity": _num(olis_src, "Quantity", 0).astype(int),
            "Total_ARR": _num(olis_src, "Total_ARR__c", 0.0).round(2),
            "One_Time_Amount": _num(olis_src, "One_Time_Amount__c", 0.0).round(2),
            "TotalPrice_TCV": _num(olis_src, "TotalPrice", 0.0).round(2),
            "Discount_Pct": _num(olis_src, "Discount_Pct__c", 0.0) / 100.0,
        }
    )
    oli_end = _write_raw_sheet(
        ws_raw_olis,
        raw_olis_df,
        currency_cols={"Total_ARR", "One_Time_Amount", "TotalPrice_TCV"},
        pct_cols={"Discount_Pct"},
        date_cols=set(),
    )

    # ------------------------------------------------------------------
    # Tab 2: ARR by Segment & Type (100% Live COUNTIFS / SUMIFS / AVERAGEIFS)
    # ------------------------------------------------------------------
    _add_sheet_banner(
        ws_arr,
        "CLOSED-WON ARR & WIN RATE BY SEGMENT × TYPE",
        "100% live COUNTIFS / SUMIFS / AVERAGEIFS / IFERROR formulas backed by Raw_Opportunities.",
        max_col=12,
    )
    last_arr = _style_sheet_table(
        ws_arr,
        bundle.arr_by_segment_type,
        start_row=4,
        currency_cols={"New_ARR", "Expansion_ARR", "Renewal_ARR", "Total_Won_ARR", "Total_Won_TCV", "ASP_ARR"},
        pct_cols={"Win_Rate_Pct", "Avg_Discount_Pct"},
        int_cols={"Won_Deals", "Lost_Deals"},
        add_total_row=True,
    )
    seg_rng = f"Raw_Opportunities!$J$2:$J${opp_end}"
    type_rng = f"Raw_Opportunities!$D$2:$D${opp_end}"
    closed_rng = f"Raw_Opportunities!$H$2:$H${opp_end}"
    won_rng = f"Raw_Opportunities!$I$2:$I${opp_end}"

    for r in range(5, last_arr):
        ws_arr[f"C{r}"] = f"=COUNTIFS({seg_rng},A{r},{type_rng},B{r},{won_rng},TRUE)"
        ws_arr[f"D{r}"] = f"=COUNTIFS({seg_rng},A{r},{type_rng},B{r},{closed_rng},TRUE,{won_rng},FALSE)"
        ws_arr[f"E{r}"] = f"=IFERROR(C{r}/(C{r}+D{r}),0)"
        ws_arr[f"F{r}"] = f"=SUMIFS(Raw_Opportunities!$L$2:$L${opp_end},{seg_rng},A{r},{type_rng},B{r},{won_rng},TRUE)"
        ws_arr[f"G{r}"] = f"=SUMIFS(Raw_Opportunities!$M$2:$M${opp_end},{seg_rng},A{r},{type_rng},B{r},{won_rng},TRUE)"
        ws_arr[f"H{r}"] = f"=SUMIFS(Raw_Opportunities!$N$2:$N${opp_end},{seg_rng},A{r},{type_rng},B{r},{won_rng},TRUE)"
        ws_arr[f"I{r}"] = f"=SUMIFS(Raw_Opportunities!$O$2:$O${opp_end},{seg_rng},A{r},{type_rng},B{r},{won_rng},TRUE)"
        ws_arr[f"J{r}"] = f"=SUMIFS(Raw_Opportunities!$P$2:$P${opp_end},{seg_rng},A{r},{type_rng},B{r},{won_rng},TRUE)"
        ws_arr[f"K{r}"] = f"=IFERROR(I{r}/C{r},0)"
        ws_arr[f"L{r}"] = f"=IFERROR(AVERAGEIFS(Raw_Opportunities!$R$2:$R${opp_end},{seg_rng},A{r},{type_rng},B{r},{won_rng},TRUE),0)"
    if last_arr > 5:
        ws_arr[f"E{last_arr}"] = f"=IFERROR(C{last_arr}/(C{last_arr}+D{last_arr}),0)"
        ws_arr[f"E{last_arr}"].number_format = "0.0%"
        ws_arr[f"K{last_arr}"] = f"=IFERROR(I{last_arr}/C{last_arr},0)"
        ws_arr[f"K{last_arr}"].number_format = "$#,##0"
        ws_arr[f"L{last_arr}"] = f"=IFERROR(AVERAGEIF({won_rng},TRUE,Raw_Opportunities!$R$2:$R${opp_end}),0)"
        ws_arr[f"L{last_arr}"].number_format = "0.0%"

    # ------------------------------------------------------------------
    # Tab 3: Quarterly Bookings (100% Live SUMIFS + QoQ Delta & Growth %)
    # ------------------------------------------------------------------
    _add_sheet_banner(
        ws_qtr,
        "QUARTERLY CLOSED-WON ARR TRAJECTORY",
        "100% live COUNTIFS / SUMIFS / QoQ growth formulas backed by Raw_Opportunities.",
        max_col=12,
    )
    last_qtr = _style_sheet_table(
        ws_qtr,
        bundle.bookings_by_quarter,
        start_row=4,
        currency_cols={"New_ARR", "Expansion_ARR", "Renewal_ARR", "Total_Won_ARR", "Total_Won_TCV", "ASP_ARR", "QoQ_ARR_Delta"},
        pct_cols={"Win_Rate_Pct", "QoQ_ARR_Pct"},
        int_cols={"Closed_Deals", "Won_Deals"},
        add_total_row=True,
    )
    qtr_rng = f"Raw_Opportunities!$G$2:$G${opp_end}"
    for r in range(5, last_qtr):
        ws_qtr[f"B{r}"] = f"=COUNTIFS({qtr_rng},A{r},{closed_rng},TRUE)"
        ws_qtr[f"C{r}"] = f"=COUNTIFS({qtr_rng},A{r},{won_rng},TRUE)"
        ws_qtr[f"D{r}"] = f"=IFERROR(C{r}/B{r},0)"
        ws_qtr[f"E{r}"] = f"=SUMIFS(Raw_Opportunities!$L$2:$L${opp_end},{qtr_rng},A{r},{won_rng},TRUE)"
        ws_qtr[f"F{r}"] = f"=SUMIFS(Raw_Opportunities!$M$2:$M${opp_end},{qtr_rng},A{r},{won_rng},TRUE)"
        ws_qtr[f"G{r}"] = f"=SUMIFS(Raw_Opportunities!$N$2:$N${opp_end},{qtr_rng},A{r},{won_rng},TRUE)"
        ws_qtr[f"H{r}"] = f"=SUMIFS(Raw_Opportunities!$O$2:$O${opp_end},{qtr_rng},A{r},{won_rng},TRUE)"
        ws_qtr[f"I{r}"] = f"=SUMIFS(Raw_Opportunities!$P$2:$P${opp_end},{qtr_rng},A{r},{won_rng},TRUE)"
        ws_qtr[f"J{r}"] = f"=IFERROR(H{r}/C{r},0)"
        if r == 5:
            ws_qtr[f"K{r}"] = None
            ws_qtr[f"L{r}"] = None
        else:
            ws_qtr[f"K{r}"] = f"=H{r}-H{r - 1}"
            ws_qtr[f"L{r}"] = f"=IFERROR((H{r}-H{r - 1})/H{r - 1},0)"
    if last_qtr > 5:
        ws_qtr[f"D{last_qtr}"] = f"=IFERROR(C{last_qtr}/B{last_qtr},0)"
        ws_qtr[f"D{last_qtr}"].number_format = "0.0%"
        ws_qtr[f"J{last_qtr}"] = f"=IFERROR(H{last_qtr}/C{last_qtr},0)"
        ws_qtr[f"J{last_qtr}"].number_format = "$#,##0"

    if len(bundle.bookings_by_quarter) > 0:
        chart = BarChart()
        chart.type = "col"
        chart.title = "Quarterly Closed-Won ARR"
        chart.y_axis.title = "Won ARR ($)"
        chart.x_axis.title = "Quarter"
        data_ref = Reference(ws_qtr, min_col=8, min_row=4, max_row=last_qtr - 1)
        cats_ref = Reference(ws_qtr, min_col=1, min_row=5, max_row=last_qtr - 1)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.legend = None
        chart.width = 18
        chart.height = 9
        ws_qtr.add_chart(chart, f"A{last_qtr + 2}")

    # ------------------------------------------------------------------
    # Tab 4: Product Pillar Mix (Live COUNTIF / SUMIF / AVERAGEIF off Raw_Won_OLIs)
    # ------------------------------------------------------------------
    _add_sheet_banner(
        ws_pil,
        "PRODUCT PILLAR ARR & CUSTOMER ATTACH RATES",
        "Live COUNTIF / SUMIF / AVERAGEIF / Share % formulas backed by Raw_Won_OLIs.",
        max_col=9,
    )
    total_won_accts = max(1, int(raw_olis_df["AccountId"].nunique())) if len(raw_olis_df) else 1
    ws_pil["A3"] = "Total Distinct Won Customer Accounts (Denominator for Attach %):"
    ws_pil["A3"].font = bold_dark
    ws_pil["D3"] = total_won_accts
    ws_pil["D3"].font = input_font
    ws_pil["D3"].number_format = "#,##0"

    last_pil = _style_sheet_table(
        ws_pil,
        bundle.product_pillar_mix,
        start_row=4,
        currency_cols={"Won_ARR", "One_Time_Revenue", "Total_TCV"},
        pct_cols={"Attach_Rate_Pct", "ARR_Share_Pct", "Avg_Discount_Pct"},
        int_cols={"Line_Items", "Customer_Accounts"},
        add_total_row=True,
    )
    pil_rng = f"Raw_Won_OLIs!$E$2:$E${oli_end}"
    for r in range(5, last_pil):
        ws_pil[f"B{r}"] = f"=COUNTIF({pil_rng},A{r})"
        ws_pil[f"D{r}"] = f"=IFERROR(C{r}/$D$3,0)"
        ws_pil[f"E{r}"] = f"=SUMIF({pil_rng},A{r},Raw_Won_OLIs!$H$2:$H${oli_end})"
        ws_pil[f"F{r}"] = f"=IFERROR(E{r}/$E${last_pil},0)"
        ws_pil[f"G{r}"] = f"=SUMIF({pil_rng},A{r},Raw_Won_OLIs!$I$2:$I${oli_end})"
        ws_pil[f"H{r}"] = f"=SUMIF({pil_rng},A{r},Raw_Won_OLIs!$J$2:$J${oli_end})"
        ws_pil[f"I{r}"] = f"=IFERROR(AVERAGEIF({pil_rng},A{r},Raw_Won_OLIs!$K$2:$K${oli_end}),0)"
    if last_pil > 5:
        ws_pil[f"C{last_pil}"] = "=$D$3"
        ws_pil[f"D{last_pil}"] = "=1"
        ws_pil[f"D{last_pil}"].number_format = "0.0%"
        ws_pil[f"F{last_pil}"] = f"=SUM(F5:F{last_pil - 1})"
        ws_pil[f"F{last_pil}"].number_format = "0.0%"
        ws_pil[f"I{last_pil}"] = f"=IFERROR(AVERAGE(Raw_Won_OLIs!$K$2:$K${oli_end}),0)"
        ws_pil[f"I{last_pil}"].number_format = "0.0%"

    # ------------------------------------------------------------------
    # Tab 5: Pipeline Velocity & Interactive What-If Lever Model
    # ------------------------------------------------------------------
    _add_sheet_banner(
        ws_vel,
        "PIPELINE VELOCITY ENGINE & INTERACTIVE WHAT-IF LEVER MODEL",
        "Blue cells (Cycle Days & Lever Assumptions) are editable — entire Velocity & What-If model recalculates live!",
        max_col=10,
    )
    last_vel = _style_sheet_table(
        ws_vel,
        bundle.pipeline_velocity,
        start_row=4,
        currency_cols={"Open_Pipe_ARR", "Weighted_Pipe_ARR", "Historical_ASP_ARR", "Velocity_ARR_Per_Day", "Velocity_ARR_Per_Quarter"},
        pct_cols={"Historical_Win_Rate_Pct"},
        int_cols={"Open_Opps", "Avg_Cycle_Days"},
        add_total_row=True,
    )
    for r in range(5, last_vel):
        ws_vel[f"B{r}"] = f"=COUNTIFS({seg_rng},A{r},{closed_rng},FALSE)"
        ws_vel[f"C{r}"] = f"=SUMIFS(Raw_Opportunities!$O$2:$O${opp_end},{seg_rng},A{r},{closed_rng},FALSE)"
        ws_vel[f"D{r}"] = f"=SUMIFS(Raw_Opportunities!$Q$2:$Q${opp_end},{seg_rng},A{r},{closed_rng},FALSE)"
        ws_vel[f"E{r}"] = f"=IFERROR(COUNTIFS({seg_rng},A{r},{won_rng},TRUE)/COUNTIFS({seg_rng},A{r},{closed_rng},TRUE),0)"
        ws_vel[f"F{r}"] = f"=IFERROR(AVERAGEIFS(Raw_Opportunities!$O$2:$O${opp_end},{seg_rng},A{r},{won_rng},TRUE),0)"
        ws_vel[f"G{r}"].font = input_font
        ws_vel[f"G{r}"].fill = input_fill
        ws_vel[f"I{r}"] = f"=IFERROR((B{r}*E{r}*F{r})/G{r},0)"
        ws_vel[f"I{r}"].number_format = "$#,##0"
        ws_vel[f"J{r}"] = f"=I{r}*90"
        ws_vel[f"J{r}"].number_format = "$#,##0"
    if last_vel > 5:
        ws_vel[f"E{last_vel}"] = f"=IFERROR(COUNTIF({won_rng},TRUE)/COUNTIF({closed_rng},TRUE),0)"
        ws_vel[f"E{last_vel}"].number_format = "0.0%"
        ws_vel[f"F{last_vel}"] = f"=IFERROR(AVERAGEIF({won_rng},TRUE,Raw_Opportunities!$O$2:$O${opp_end}),0)"
        ws_vel[f"F{last_vel}"].number_format = "$#,##0"

    # Editable What-If Assumption Inputs (Blue font + Cream highlight)
    assump_row = last_vel + 2
    ws_vel.cell(row=assump_row, column=1, value="EDITABLE WHAT-IF LEVER ASSUMPTIONS:").font = Font(
        name="Calibri", size=10, bold=True, color="E85D2A"
    )
    assump_specs = [
        (3, "Win Rate Lift", 0.03, "+0.0%;-0.0%"),
        (4, "Cycle Compression", -0.10, "+0.0%;-0.0%"),
        (5, "ASP Lift", 0.10, "+0.0%;-0.0%"),
    ]
    for col_i, lbl, default_v, nfmt in assump_specs:
        lbl_cell = ws_vel.cell(row=assump_row, column=col_i, value=lbl)
        lbl_cell.font = Font(name="Calibri", size=9, bold=True, color="5F6B7A")
        lbl_cell.alignment = Alignment(horizontal="right")
        val_cell = ws_vel.cell(row=assump_row + 1, column=col_i, value=default_v)
        val_cell.font = input_font
        val_cell.fill = input_fill
        val_cell.number_format = nfmt
        val_cell.border = cell_border
        val_cell.alignment = Alignment(horizontal="right")
    ws_vel.cell(row=assump_row + 1, column=1, value="Change blue cells to test scenarios →").font = Font(
        name="Calibri", size=9, italic=True, color="5F6B7A"
    )

    lever_start = assump_row + 3
    last_lev = _style_sheet_table(
        ws_vel,
        bundle.velocity_levers,
        start_row=lever_start,
        currency_cols={
            "Baseline_Qtr_Velocity",
            "Lever_WinRate_Plus_3pts",
            "Lever_Cycle_Minus_10pct",
            "Lever_ASP_Plus_10pct",
        },
        pct_cols=set(),
        int_cols=set(),
        add_total_row=True,
    )
    inp_r = assump_row + 1
    for idx, lr in enumerate(range(lever_start + 1, last_lev)):
        sr = 5 + idx  # matching segment row in top Velocity table
        ws_vel[f"B{lr}"] = f"=J{sr}"
        ws_vel[f"C{lr}"] = f"=IFERROR((B{sr}*MIN(0.98,E{sr}+$C${inp_r})*F{sr})/G{sr}*90,0)-B{lr}"
        ws_vel[f"D{lr}"] = f"=IFERROR((B{sr}*E{sr}*F{sr})/(G{sr}*(1+$D${inp_r}))*90,0)-B{lr}"
        ws_vel[f"E{lr}"] = f"=IFERROR((B{sr}*E{sr}*(F{sr}*(1+$E${inp_r})))/G{sr}*90,0)-B{lr}"
        for col_ltr in ("C", "D", "E"):
            ws_vel[f"{col_ltr}{lr}"].number_format = "+$#,##0;($#,##0);\"-\""
    for col_ltr in ("C", "D", "E"):
        ws_vel[f"{col_ltr}{last_lev}"].number_format = "+$#,##0;($#,##0);\"-\""

    # ------------------------------------------------------------------
    # Tab 6: Open Pipeline Hygiene (100% Live Row-Level Risk Scoring + Summary)
    # ------------------------------------------------------------------
    _add_sheet_banner(
        ws_hyg,
        "OPEN PIPELINE CRM HYGIENE & RISK WATCHLIST",
        "Edit As-Of Date (B3), High-Value Threshold (D3), or Push Limit (F3) — every risk flag & tier recalculates live!",
        max_col=17,
    )
    ws_hyg["A3"] = "As-Of Date:"
    ws_hyg["A3"].font = bold_dark
    ws_hyg["B3"] = bundle.as_of_date
    ws_hyg["B3"].font = input_font
    ws_hyg["B3"].fill = input_fill
    ws_hyg["B3"].number_format = "yyyy-mm-dd"
    ws_hyg["C3"] = "High-ARR Past-Due Cutoff:"
    ws_hyg["C3"].font = bold_dark
    ws_hyg["D3"] = 50000
    ws_hyg["D3"].font = input_font
    ws_hyg["D3"].fill = input_fill
    ws_hyg["D3"].number_format = "$#,##0"
    ws_hyg["E3"] = "Excessive Push Cutoff:"
    ws_hyg["E3"].font = bold_dark
    ws_hyg["F3"] = 3
    ws_hyg["F3"].font = input_font
    ws_hyg["F3"].fill = input_fill
    ws_hyg["F3"].number_format = "#,##0"

    # Build deal table with real Excel date & Probability so Weighted ARR & Flags are live formulas
    open_opps_raw = bundle.raw_opportunities[bundle.raw_opportunities["IsClosed"] == False].copy()  # noqa: E712
    prob_by_name = dict(
        zip(
            open_opps_raw["Name"].astype(str),
            pd.to_numeric(open_opps_raw.get("Probability", 0.0), errors="coerce").fillna(0.0),
        )
    )
    hyg_df = bundle.open_pipeline_hygiene.copy()
    hyg_close_dates = pd.to_datetime(hyg_df["CloseDate"], errors="coerce")
    hyg_export_df = pd.DataFrame(
        {
            "Opportunity_Name": hyg_df["Opportunity_Name"],
            "Account_Name": hyg_df["Account_Name"],
            "Segment": hyg_df["Segment"],
            "Type": hyg_df["Type"],
            "StageName": hyg_df["StageName"],
            "CloseDate": [d.date() if pd.notna(d) else None for d in hyg_close_dates],
            "Probability_Pct": [prob_by_name.get(str(n), 0.0) for n in hyg_df["Opportunity_Name"]],
            "Total_ARR": hyg_df["Total_ARR"],
            "Weighted_ARR": hyg_df["Weighted_ARR"],
            "Push_Count": hyg_df["Push_Count"],
            "NextStep": hyg_df["NextStep"],
            "Owner": hyg_df["Owner"],
            "Flag_Past_Due": hyg_df["Flag_Past_Due"],
            "Flag_Missing_NextStep": hyg_df["Flag_Missing_NextStep"],
            "Flag_Excessive_Pushes": hyg_df["Flag_Excessive_Pushes"],
            "Defect_Count": hyg_df["Defect_Count"],
            "Risk_Tier": hyg_df["Risk_Tier"],
        }
    )

    deal_header_row = 10
    last_hyg = _style_sheet_table(
        ws_hyg,
        hyg_export_df,
        start_row=deal_header_row,
        currency_cols={"Total_ARR", "Weighted_ARR"},
        pct_cols={"Probability_Pct"},
        int_cols={"Push_Count", "Defect_Count"},
        risk_col="Risk_Tier",
        add_total_row=True,
    )
    deal_first = deal_header_row + 1
    deal_last = max(deal_first, last_hyg - 1)
    for r in range(deal_first, last_hyg):
        ws_hyg[f"F{r}"].number_format = "yyyy-mm-dd"
        ws_hyg[f"I{r}"] = f"=H{r}*G{r}"
        ws_hyg[f"I{r}"].number_format = "$#,##0"
        ws_hyg[f"M{r}"] = f"=F{r}<$B$3"
        ws_hyg[f"N{r}"] = f"=LEN(TRIM(K{r}))=0"
        ws_hyg[f"O{r}"] = f"=J{r}>=$F$3"
        ws_hyg[f"P{r}"] = f"=IF(M{r},1,0)+IF(N{r},1,0)+IF(O{r},1,0)"
        ws_hyg[f"Q{r}"] = f'=IF(OR(P{r}>=2,AND(M{r},H{r}>=$D$3)),"At Risk",IF(P{r}=1,"Watch","Clean"))'

    # Dynamic conditional formatting on Risk_Tier column Q
    risk_range = f"Q{deal_first}:Q{deal_last}"
    ws_hyg.conditional_formatting.add(
        risk_range,
        CellIsRule(
            operator="equal",
            formula=['"At Risk"'],
            fill=PatternFill("solid", fgColor="FDECEC"),
            font=Font(name="Calibri", size=10, bold=True, color="C93B3B"),
        ),
    )
    ws_hyg.conditional_formatting.add(
        risk_range,
        CellIsRule(
            operator="equal",
            formula=['"Watch"'],
            fill=PatternFill("solid", fgColor="FEF5E7"),
            font=Font(name="Calibri", size=10, bold=True, color="D98A1C"),
        ),
    )
    ws_hyg.conditional_formatting.add(
        risk_range,
        CellIsRule(
            operator="equal",
            formula=['"Clean"'],
            fill=PatternFill("solid", fgColor="E8F5F0"),
            font=Font(name="Calibri", size=10, bold=True, color="1F8A65"),
        ),
    )
    ws_hyg.auto_filter.ref = f"A{deal_header_row}:Q{deal_last}"

    # Live Risk Tier Summary Mini-Table (Rows 4..8) using COUNTIF / SUMIF
    for col_i, h in enumerate(["Risk Tier Summary", "Deals", "Open ARR", "% of Open ARR", "Weighted ARR"], start=1):
        c = ws_hyg.cell(row=4, column=col_i, value=h)
        c.fill = header_fill
        c.font = header_font
        c.border = cell_border
    for idx, tier in enumerate(["At Risk", "Watch", "Clean"], start=5):
        ws_hyg.cell(row=idx, column=1, value=tier).font = bold_dark
        ws_hyg.cell(row=idx, column=2, value=f'=COUNTIF($Q${deal_first}:$Q${deal_last},A{idx})').number_format = "#,##0"
        ws_hyg.cell(row=idx, column=3, value=f'=SUMIF($Q${deal_first}:$Q${deal_last},A{idx},$H${deal_first}:$H${deal_last})').number_format = "$#,##0"
        ws_hyg.cell(row=idx, column=4, value=f"=IFERROR(C{idx}/$C$8,0)").number_format = "0.0%"
        ws_hyg.cell(row=idx, column=5, value=f'=SUMIF($Q${deal_first}:$Q${deal_last},A{idx},$I${deal_first}:$I${deal_last})').number_format = "$#,##0"
        for c_i in range(1, 6):
            ws_hyg.cell(row=idx, column=c_i).border = cell_border
    ws_hyg.cell(row=8, column=1, value="TOTAL").font = bold_dark
    ws_hyg.cell(row=8, column=2, value="=SUM(B5:B7)").number_format = "#,##0"
    ws_hyg.cell(row=8, column=3, value="=SUM(C5:C7)").number_format = "$#,##0"
    ws_hyg.cell(row=8, column=4, value="=SUM(D5:D7)").number_format = "0.0%"
    ws_hyg.cell(row=8, column=5, value="=SUM(E5:E7)").number_format = "$#,##0"
    for c_i in range(1, 6):
        c = ws_hyg.cell(row=8, column=c_i)
        c.fill = total_fill
        c.font = bold_dark
        c.border = total_border
    ws_hyg.freeze_panes = f"A{deal_first}"

    # ------------------------------------------------------------------
    # Tab 7: Franchise Hierarchy & Cross-Sell Whitespace (With Live Ratios)
    # ------------------------------------------------------------------
    _add_sheet_banner(
        ws_ws,
        "FRANCHISE HIERARCHY ROLLUP & CROSS-SELL WHITESPACE TARGETS",
        "Includes live ARR/Location efficiency formulas and % of Whitespace TAM share formulas.",
        max_col=12,
    )
    ws_ws.cell(row=4, column=1, value="1. MULTI-UNIT FRANCHISE ACCOUNT ROLLUP").font = Font(
        name="Calibri", size=10.5, bold=True, color="E85D2A"
    )
    fr_df = bundle.franchise_rollup.copy()
    fr_df["ARR_Per_Location"] = 0.0
    last_fr = _style_sheet_table(
        ws_ws,
        fr_df,
        start_row=5,
        currency_cols={"Active_Contract_ARR", "Historical_Won_ARR", "Open_Pipeline_ARR", "ARR_Per_Location"},
        pct_cols=set(),
        int_cols={"Child_Accounts", "Total_Locations"},
        add_total_row=True,
    )
    for r in range(6, last_fr):
        ws_ws[f"I{r}"] = f"=IFERROR(F{r}/E{r},0)"
        ws_ws[f"I{r}"].number_format = "$#,##0"
    if last_fr > 6:
        ws_ws[f"I{last_fr}"] = f"=IFERROR(F{last_fr}/E{last_fr},0)"
        ws_ws[f"I{last_fr}"].number_format = "$#,##0"

    ws_start = last_fr + 3
    ws_ws.cell(row=ws_start - 1, column=1, value="2. TOP CROSS-SELL WHITESPACE TARGET ACCOUNTS (WITH PRIMARY BUYER)").font = Font(
        name="Calibri", size=10.5, bold=True, color="E85D2A"
    )
    ws_top = bundle.whitespace_targets.copy()
    ws_top["Share_of_TAM_Pct"] = 0.0
    last_ws = _style_sheet_table(
        ws_ws,
        ws_top,
        start_row=ws_start,
        currency_cols={"Current_Won_ARR", "Est_Cross_Sell_TAM"},
        pct_cols={"Share_of_TAM_Pct"},
        int_cols={"Locations", "Pillars_Owned"},
        add_total_row=True,
    )
    ws_first = ws_start + 1
    for r in range(ws_first, last_ws):
        ws_ws[f"L{r}"] = f"=IFERROR(H{r}/$H${last_ws},0)"
        ws_ws[f"L{r}"].number_format = "0.0%"
    if last_ws > ws_first:
        ws_ws[f"L{last_ws}"] = f"=SUM(L{ws_first}:L{last_ws - 1})"
        ws_ws[f"L{last_ws}"].number_format = "0.0%"

    # ------------------------------------------------------------------
    # Tab 1: Executive Summary (100% Live Cross-Sheet Formulas & Tie-Outs!)
    # ------------------------------------------------------------------
    _add_sheet_banner(
        ws_exec,
        "LIVE SALESFORCE REVOPS EXECUTIVE SUMMARY",
        f"100% live cross-sheet formulas · Source: {bundle.instance_url} · As of {bundle.as_of_date.isoformat()}",
        max_col=9,
    )

    kpi_formula_rows = [
        ("Closed-Won ARR", f"='ARR by Segment & Type'!I{last_arr}", "$#,##0", "Live link to ARR by Segment & Type (SUMIFS off Raw_Opportunities)"),
        ("Blended Historical Win Rate", f"='ARR by Segment & Type'!E{last_arr}", "0.0%", "Won Deals / (Won + Lost Deals) across all closed opps"),
        ("Open Pipeline ARR", f"='Pipeline Velocity & Levers'!C{last_vel}", "$#,##0", "Live SUMIFS across open Salesforce Opportunities"),
        ("Stage-Weighted Open Pipeline ARR", f"='Pipeline Velocity & Levers'!D{last_vel}", "$#,##0", "SUM(Open ARR × Stage Probability)"),
        ("Quarterly Pipeline Velocity", f"='Pipeline Velocity & Levers'!J{last_vel}", "$#,##0", "SUM((Open Opps × Win % × ASP / Cycle Days) × 90)"),
        ("At-Risk Open Pipeline ARR", "='Open Pipeline Hygiene'!C5", "$#,##0", "Live SUMIF of deals flagged At Risk on Hygiene tab"),
        ("At-Risk % of Open Pipeline", "=IFERROR(B10/B7,0)", "0.0%", "At-Risk Open Pipeline ARR / Total Open Pipeline ARR"),
        ("Cross-Sell Whitespace TAM", f"='Franchise & Whitespace'!H{last_ws}", "$#,##0", "Live SUM across all active customer pillar gaps"),
        ("Multi-Unit Franchise Groups", f"=COUNTA('Franchise & Whitespace'!A6:A{max(6, last_fr - 1)})", "#,##0", "Corporate parent trees rolled up via Account.ParentId"),
    ]

    for col_i, h in enumerate(["Executive Metric", "Live Formula Value", "Formula Audit Trail"], start=1):
        cell = ws_exec.cell(row=4, column=col_i, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.border = cell_border
    ws_exec.row_dimensions[4].height = 22

    for idx, (metric, formula_str, num_fmt, note) in enumerate(kpi_formula_rows, start=5):
        c1 = ws_exec.cell(row=idx, column=1, value=metric)
        c1.font = bold_dark
        c1.border = cell_border
        vc = ws_exec.cell(row=idx, column=2, value=formula_str)
        vc.number_format = num_fmt
        vc.font = Font(name="Calibri", size=11, bold=True, color="E85D2A" if idx == 5 else "1F8A65")
        vc.alignment = Alignment(horizontal="right")
        vc.border = cell_border
        c3 = ws_exec.cell(row=idx, column=3, value=note)
        c3.font = Font(name="Calibri", size=9.5, color="5F6B7A")
        c3.border = cell_border

    # Live Formula Reconciliation Tie-Out Box (Rows 15..17)
    for col_i, h in enumerate(["Live Financial Tie-Out Check", "Formula Variance", "Auto Status"], start=1):
        c = ws_exec.cell(row=15, column=col_i, value=h)
        c.fill = header_fill
        c.font = header_font
        c.border = cell_border

    tie_specs = [
        (
            "New + Expansion + Renewal ARR vs Total Won ARR",
            f"=('ARR by Segment & Type'!F{last_arr}+'ARR by Segment & Type'!G{last_arr}+'ARR by Segment & Type'!H{last_arr})-'ARR by Segment & Type'!I{last_arr}",
        ),
        (
            "Won Opportunity TCV vs SUM(Won OLI TotalPrice)",
            f"='ARR by Segment & Type'!J{last_arr}-'Product Pillar Mix'!H{last_pil}",
        ),
    ]
    for r_i, (lbl, var_formula) in enumerate(tie_specs, start=16):
        c1 = ws_exec.cell(row=r_i, column=1, value=lbl)
        c1.font = bold_dark
        c1.border = cell_border
        vc = ws_exec.cell(row=r_i, column=2, value=var_formula)
        vc.number_format = "$#,##0.00"
        vc.alignment = Alignment(horizontal="right")
        vc.border = cell_border
        sc = ws_exec.cell(row=r_i, column=3, value=f'=IF(ABS(B{r_i})<1,"PASS","CHECK")')
        sc.alignment = Alignment(horizontal="center")
        sc.border = cell_border

    ws_exec.conditional_formatting.add(
        "C16:C17",
        CellIsRule(
            operator="equal",
            formula=['"PASS"'],
            fill=PatternFill("solid", fgColor="E8F5F0"),
            font=Font(name="Calibri", size=10, bold=True, color="1F8A65"),
        ),
    )
    ws_exec.conditional_formatting.add(
        "C16:C17",
        CellIsRule(
            operator="equal",
            formula=['"CHECK"'],
            fill=PatternFill("solid", fgColor="FDECEC"),
            font=Font(name="Calibri", size=10, bold=True, color="C93B3B"),
        ),
    )

    ws_exec["A19"] = "Modeling Color Legend:"
    ws_exec["A19"].font = bold_dark
    ws_exec["B19"] = "Blue / Cream = Editable Inputs"
    ws_exec["B19"].font = input_font
    ws_exec["B19"].fill = input_fill
    ws_exec["C19"] = "Green = Cross-Sheet Links | Black = Same-Sheet Formulas | Raw_* tabs = Live Salesforce API Data"
    ws_exec["C19"].font = Font(name="Calibri", size=9.5, color="5F6B7A")

    ws_exec.column_dimensions["A"].width = 44
    ws_exec.column_dimensions["B"].width = 24
    ws_exec.column_dimensions["C"].width = 62
    ws_exec.freeze_panes = "A5"

    # Native Product Pillar BarChart on Executive Summary
    if len(bundle.product_pillar_mix) > 0:
        pchart = BarChart()
        pchart.type = "bar"
        pchart.title = "Closed-Won ARR by Product Pillar"
        pchart.x_axis.title = "Won ARR ($)"
        pdata = Reference(ws_pil, min_col=5, min_row=4, max_row=last_pil - 1)
        pcats = Reference(ws_pil, min_col=1, min_row=5, max_row=last_pil - 1)
        pchart.add_data(pdata, titles_from_data=True)
        pchart.set_categories(pcats)
        pchart.legend = None
        pchart.width = 16
        pchart.height = 10
        ws_exec.add_chart(pchart, "E4")

    # Landscape print setup on every sheet
    for ws in wb.worksheets:
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True

    wb.save(out)
    return out
