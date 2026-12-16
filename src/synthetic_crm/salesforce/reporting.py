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


def export_revops_xlsx(
    bundle: RevOpsAnalysisBundle,
    xlsx_path: str | Path,
) -> Path:
    """Create a 7-tab TableStack-branded Excel workbook with live formulas and native charts."""
    out = Path(xlsx_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()

    # ------------------------------------------------------------------
    # Tab 1: Executive Summary
    # ------------------------------------------------------------------
    ws_exec = wb.active
    ws_exec.title = "Executive Summary"
    _add_sheet_banner(
        ws_exec,
        "LIVE SALESFORCE REVOPS EXECUTIVE SUMMARY",
        f"Source: {bundle.instance_url} · Chained SOQL + Python ({bundle.api_calls} queries) · As of {bundle.as_of_date.isoformat()}",
        max_col=7,
    )

    k = bundle.kpis
    rec = bundle.reconciliation
    kpi_rows = [
        ("Closed-Won ARR", k["total_won_arr"], "$#,##0", f"{k['won_deals']} won deals ({k['blended_win_rate_pct']:.1f}% blended win rate)"),
        ("Open Pipeline ARR", k["open_pipeline_arr"], "$#,##0", f"{k['open_deals']} open deals ({fmt_currency_short(k['weighted_pipeline_arr'])} stage-weighted)"),
        ("Quarterly Pipeline Velocity", k["quarterly_velocity_arr"], "$#,##0", "Opps × Win Rate × ASP / Cycle Days × 90"),
        ("At-Risk Open Pipeline ARR", k["at_risk_pipeline_arr"], "$#,##0", f"{k['at_risk_pipeline_pct']:.1f}% of open pipeline has ≥2 hygiene flags or past-due ≥$50K"),
        ("Cross-Sell Whitespace TAM", k["cross_sell_whitespace_tam"], "$#,##0", f"{k['customer_accounts']} active customer accounts with missing product pillars"),
        ("Multi-Unit Franchise Groups", k["franchise_groups"], "#,##0", "Parent-child Account hierarchies rolled up via ParentId"),
    ]

    for col_i, h in enumerate(["Executive Metric", "Value", "Context / Formula"], start=1):
        cell = ws_exec.cell(row=4, column=col_i, value=h)
        cell.fill = PatternFill("solid", fgColor="14191F")
        cell.font = Font(name="Calibri", size=10, bold=True, color="FAF8F5")
    ws_exec.row_dimensions[4].height = 22

    for idx, (metric, val, num_fmt, note) in enumerate(kpi_rows, start=5):
        ws_exec.cell(row=idx, column=1, value=metric).font = Font(name="Calibri", size=10, bold=True, color="14191F")
        vc = ws_exec.cell(row=idx, column=2, value=val)
        vc.number_format = num_fmt
        vc.font = Font(name="Calibri", size=11, bold=True, color="E85D2A" if idx == 5 else "14191F")
        vc.alignment = Alignment(horizontal="right")
        ws_exec.cell(row=idx, column=3, value=note).font = Font(name="Calibri", size=9.5, color="5F6B7A")

    # Reconciliation Tie-Out Box
    ws_exec.cell(row=12, column=1, value="Reconciliation Tie-Out Check").font = Font(name="Calibri", size=10, bold=True)
    ws_exec.cell(row=12, column=2, value="Variance").font = Font(name="Calibri", size=10, bold=True)
    ws_exec.cell(row=12, column=3, value="Status").font = Font(name="Calibri", size=10, bold=True)
    for r_i, (lbl, var) in enumerate(
        [
            ("New + Expansion + Renewal ARR vs Total_ARR__c", rec["arr_component_variance"]),
            ("Won Opportunity Amount vs SUM(OpportunityLineItem.TotalPrice)", rec["opp_vs_oli_tcv_variance"]),
        ],
        start=13,
    ):
        ws_exec.cell(row=r_i, column=1, value=lbl)
        vc = ws_exec.cell(row=r_i, column=2, value=var)
        vc.number_format = "$#,##0.00"
        sc = ws_exec.cell(row=r_i, column=3, value="PASS" if abs(var) < 1.0 else "CHECK")
        sc.fill = PatternFill("solid", fgColor="E8F5F0" if abs(var) < 1.0 else "FDECEC")
        sc.font = Font(name="Calibri", size=10, bold=True, color="1F8A65" if abs(var) < 1.0 else "C93B3B")
        sc.alignment = Alignment(horizontal="center")

    ws_exec.column_dimensions["A"].width = 44
    ws_exec.column_dimensions["B"].width = 20
    ws_exec.column_dimensions["C"].width = 58
    ws_exec.freeze_panes = "A5"

    # ------------------------------------------------------------------
    # Tab 2: ARR by Segment & Type (with live Excel Win Rate & ASP formulas)
    # ------------------------------------------------------------------
    ws_arr = wb.create_sheet("ARR by Segment & Type")
    _add_sheet_banner(
        ws_arr,
        "CLOSED-WON ARR & WIN RATE BY SEGMENT × TYPE",
        "Win Rate (Col E) and ASP ARR (Col K) are live Excel formulas referencing Won/Lost Deals and Total Won ARR.",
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
    # Replace Win_Rate_Pct (col E) and ASP_ARR (col K) with live Excel formulas
    for r in range(5, last_arr):
        ws_arr[f"E{r}"] = f"=IFERROR(C{r}/(C{r}+D{r}),0)"
        ws_arr[f"E{r}"].number_format = "0.0%"
        ws_arr[f"K{r}"] = f"=IFERROR(I{r}/C{r},0)"
        ws_arr[f"K{r}"].number_format = "$#,##0"
    if last_arr > 5:
        ws_arr[f"E{last_arr}"] = f"=IFERROR(C{last_arr}/(C{last_arr}+D{last_arr}),0)"
        ws_arr[f"E{last_arr}"].number_format = "0.0%"
        ws_arr[f"K{last_arr}"] = f"=IFERROR(I{last_arr}/C{last_arr},0)"
        ws_arr[f"K{last_arr}"].number_format = "$#,##0"

    # ------------------------------------------------------------------
    # Tab 3: Quarterly Bookings + Native Column Chart
    # ------------------------------------------------------------------
    ws_qtr = wb.create_sheet("Quarterly Bookings")
    _add_sheet_banner(
        ws_qtr,
        "QUARTERLY CLOSED-WON ARR TRAJECTORY",
        "Aggregated from live Salesforce Opportunity CloseDate in Python.",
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
    # Tab 4: Product Pillar Mix + Native Horizontal Bar Chart on Exec Summary
    # ------------------------------------------------------------------
    ws_pil = wb.create_sheet("Product Pillar Mix")
    _add_sheet_banner(
        ws_pil,
        "PRODUCT PILLAR ARR & CUSTOMER ATTACH RATES",
        "Multi-hop SOQL traversal: OpportunityLineItem -> Opportunity -> Account & Product2.",
        max_col=9,
    )
    last_pil = _style_sheet_table(
        ws_pil,
        bundle.product_pillar_mix,
        start_row=4,
        currency_cols={"Won_ARR", "One_Time_Revenue", "Total_TCV"},
        pct_cols={"Attach_Rate_Pct", "ARR_Share_Pct", "Avg_Discount_Pct"},
        int_cols={"Line_Items", "Customer_Accounts"},
        add_total_row=True,
    )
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
        pchart.height = 9
        ws_exec.add_chart(pchart, "E4")

    # ------------------------------------------------------------------
    # Tab 5: Pipeline Velocity & What-If Levers (Live Excel Formulas!)
    # ------------------------------------------------------------------
    ws_vel = wb.create_sheet("Pipeline Velocity & Levers")
    _add_sheet_banner(
        ws_vel,
        "PIPELINE VELOCITY ENGINE & OPERATIONAL LEVER MODEL",
        "Edit Open Opps, Win %, ASP, or Cycle Days in rows 5-7 — Daily & Quarterly Velocity recalculate live!",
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
    # Put live Velocity formulas in Col I (ARR/Day) and Col J (ARR/Quarter)
    for r in range(5, last_vel):
        ws_vel[f"I{r}"] = f"=IFERROR((B{r}*E{r}*F{r})/G{r},0)"
        ws_vel[f"I{r}"].number_format = "$#,##0"
        ws_vel[f"J{r}"] = f"=I{r}*90"
        ws_vel[f"J{r}"].number_format = "$#,##0"

    lever_start = last_vel + 3
    ws_vel.cell(row=lever_start - 1, column=1, value="WHAT-IF QUARTERLY VELOCITY UPLIFT BY LEVER").font = Font(
        name="Calibri", size=11, bold=True, color="E85D2A"
    )
    _style_sheet_table(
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

    # ------------------------------------------------------------------
    # Tab 6: Open Pipeline Hygiene Watchlist
    # ------------------------------------------------------------------
    ws_hyg = wb.create_sheet("Open Pipeline Hygiene")
    _add_sheet_banner(
        ws_hyg,
        "OPEN PIPELINE CRM HYGIENE & RISK WATCHLIST",
        "Scored in Python from live Open Opportunities (Past-Due CloseDate, Missing NextStep, Push_Count__c >= 3).",
        max_col=16,
    )
    last_hyg = _style_sheet_table(
        ws_hyg,
        bundle.open_pipeline_hygiene,
        start_row=4,
        currency_cols={"Total_ARR", "Weighted_ARR"},
        pct_cols=set(),
        int_cols={"Push_Count", "Defect_Count"},
        risk_col="Risk_Tier",
        add_total_row=True,
    )
    ws_hyg.auto_filter.ref = f"A4:P{max(5, last_hyg - 1)}"

    # ------------------------------------------------------------------
    # Tab 7: Franchise Hierarchy & Cross-Sell Whitespace
    # ------------------------------------------------------------------
    ws_ws = wb.create_sheet("Franchise & Whitespace")
    _add_sheet_banner(
        ws_ws,
        "FRANCHISE HIERARCHY ROLLUP & CROSS-SELL WHITESPACE TARGETS",
        "Built by chaining Account ParentId self-joins, Contact subqueries, and Account x Product Pillar ownership gaps.",
        max_col=11,
    )
    ws_ws.cell(row=4, column=1, value="1. MULTI-UNIT FRANCHISE ACCOUNT ROLLUP").font = Font(
        name="Calibri", size=10.5, bold=True, color="E85D2A"
    )
    last_fr = _style_sheet_table(
        ws_ws,
        bundle.franchise_rollup,
        start_row=5,
        currency_cols={"Active_Contract_ARR", "Historical_Won_ARR", "Open_Pipeline_ARR"},
        pct_cols=set(),
        int_cols={"Child_Accounts", "Total_Locations"},
        add_total_row=True,
    )

    ws_start = last_fr + 3
    ws_ws.cell(row=ws_start - 1, column=1, value="2. TOP CROSS-SELL WHITESPACE TARGET ACCOUNTS (WITH PRIMARY BUYER)").font = Font(
        name="Calibri", size=10.5, bold=True, color="E85D2A"
    )
    _style_sheet_table(
        ws_ws,
        bundle.whitespace_targets.head(35),
        start_row=ws_start,
        currency_cols={"Current_Won_ARR", "Est_Cross_Sell_TAM"},
        pct_cols=set(),
        int_cols={"Locations", "Pillars_Owned"},
        add_total_row=True,
    )

    # Landscape print setup on every sheet
    for ws in wb.worksheets:
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True

    wb.save(out)
    return out
