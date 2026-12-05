#!/usr/bin/env python3
"""Render a strictly single-page TableStack-branded Executive One-Pager (PDF + HTML + MD)."""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[4]
BRAND_DIR = REPO_ROOT / "brand"
QUICK_CHART_SCRIPTS = REPO_ROOT / ".agents" / "skills" / "quick-chart" / "scripts"
if str(QUICK_CHART_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(QUICK_CHART_SCRIPTS))

from render_chart import build_chart_svg  # noqa: E402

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


def _tone_pill(tone: str, text: str) -> str:
    cls = {
        "pos": "pill-pos",
        "neg": "pill-neg",
        "warn": "pill-warn",
        "neutral": "pill-neutral",
    }.get(tone, "pill-neutral")
    return f'<span class="pill {cls}">{html.escape(text)}</span>'


def render_html(spec: dict[str, Any]) -> str:
    dark_logo = (BRAND_DIR / "assets" / "tablestack-logo-dark.svg").read_text(encoding="utf-8")

    # Render embedded vector chart reusing quick-chart engine
    ch = spec["chart"]
    chart_svg = build_chart_svg(
        items=ch["items"],
        chart_type=ch.get("chart_type", "bar"),
        title=ch.get("title", ""),
        highlight=ch.get("highlight", "none"),
        highlight_color=ch.get("highlight_color", "green"),
        base_color=ch.get("base_color", "ember"),
        value_format=ch.get("value_format", "currency_compact"),
        embed_mode=True,
        width=560,
        height=190,
    )

    kpis = spec.get("kpis", [])
    n_kpis = max(1, len(kpis))
    kpi_html = "".join(
        f'<div class="kpi-card">'
        f'<div class="kpi-lbl">{html.escape(str(k["label"]))}</div>'
        f'<div class="kpi-val">{html.escape(str(k["value"]))}</div>'
        f'<div class="kpi-sub">{_tone_pill(str(k.get("tone", "neutral")), str(k.get("delta", "")))} '
        f'{html.escape(str(k.get("note", "")))}</div>'
        f"</div>"
        for k in kpis
    )

    tbl = spec["table"]
    num_cols = set(tbl.get("numeric_cols", []))
    ths = "".join(
        f'<th class="{"num" if i in num_cols else ""}">{html.escape(str(c))}</th>'
        for i, c in enumerate(tbl["columns"])
    )
    trs = []
    for row in tbl["rows"]:
        is_tot = isinstance(row, dict) and row.get("is_total", False)
        cells = row["cells"] if isinstance(row, dict) else row
        tds = []
        for i, val in enumerate(cells):
            s = str(val)
            cls = "num" if i in num_cols else ""
            if i == 0:
                cls += " bold"
            if i in num_cols:
                if s.startswith("+"):
                    cls += " pos"
                elif s.startswith("-"):
                    cls += " neg"
            tds.append(f'<td class="{cls.strip()}">{html.escape(s)}</td>')
        trs.append(f'<tr class="{"total-row" if is_tot else ""}">{"".join(tds)}</tr>')

    findings_html = "".join(f"<li>{html.escape(str(f))}</li>" for f in spec.get("findings", []))
    actions_html = "".join(
        f'<tr><td>{_tone_pill("neg" if a.get("priority") == "P1" else "warn", str(a.get("priority", "P1")))}</td>'
        f'<td class="bold">{html.escape(str(a["owner"]))}</td>'
        f'<td>{html.escape(str(a["action"]))}</td></tr>'
        for a in spec.get("actions", [])
    )

    how_html = (
        f'<div class="how-to-read"><strong>How to Read:</strong> {html.escape(str(spec["how_to_read"]))}</div>'
        if spec.get("how_to_read")
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>TableStack One-Pager — {html.escape(str(spec['title']))}</title>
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
    line-height: 1.38; -webkit-font-smoothing: antialiased;
  }}
  .banner {{
    background: var(--cast-iron); color: var(--linen);
    border-bottom: 4px solid var(--ember); padding: 14px 28px;
  }}
  .banner-inner {{
    max-width: 1200px; margin: 0 auto; display: flex; justify-content: space-between;
    align-items: center; gap: 16px;
  }}
  .banner-right {{ text-align: right; max-width: 68%; }}
  .eyebrow {{
    font-size: 9.5px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase;
    color: var(--terracotta); margin-bottom: 2px;
  }}
  h1 {{ font-size: 19px; font-weight: 800; letter-spacing: -0.02em; margin: 0 0 3px; color: var(--linen); }}
  .question-line {{ font-size: 11px; color: #C7CFD9; margin: 0; }}
  .status-pill {{
    display: inline-block; margin-top: 5px; padding: 2px 9px; border-radius: 999px;
    font-size: 9.5px; font-weight: 700; font-family: 'JetBrains Mono', monospace;
    background: var(--sage-bg); color: var(--sage);
  }}
  .container {{ max-width: 1200px; margin: 0 auto; padding: 14px 28px 20px; }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat({n_kpis}, 1fr); gap: 12px; margin-bottom: 12px;
  }}
  .kpi-card {{
    background: var(--porcelain); border: 1px solid var(--parchment); border-top: 3px solid var(--ember);
    border-radius: 9px; padding: 10px 13px;
  }}
  .kpi-lbl {{ font-size: 9.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: var(--pewter); }}
  .kpi-val {{
    font-size: 20px; font-weight: 800; font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums; margin: 3px 0 4px;
  }}
  .kpi-sub {{ font-size: 10px; color: var(--pewter); white-space: nowrap; }}
  .pill {{
    display: inline-block; padding: 1.5px 7px; border-radius: 999px; font-size: 9.5px;
    font-weight: 700; font-family: 'JetBrains Mono', monospace; white-space: nowrap;
  }}
  .pill-pos {{ background: var(--sage-bg); color: var(--sage); }}
  .pill-neg {{ background: var(--cayenne-bg); color: var(--cayenne); }}
  .pill-warn {{ background: var(--saffron-bg); color: var(--saffron); }}
  .pill-neutral {{ background: var(--steel-bg); color: var(--steel); }}
  .main-grid {{ display: grid; grid-template-columns: 1.12fr 0.88fr; gap: 12px; margin-bottom: 10px; }}
  .card {{
    background: var(--porcelain); border: 1px solid var(--parchment); border-radius: 10px;
    padding: 12px 14px; overflow: hidden;
  }}
  .sec-tag {{
    font-size: 9px; font-weight: 700; letter-spacing: 0.11em; text-transform: uppercase;
    color: var(--ember); margin-bottom: 2px;
  }}
  h2 {{ font-size: 13.5px; font-weight: 800; margin: 0 0 7px; letter-spacing: -0.01em; }}
  .how-to-read {{
    background: var(--steel-bg); border-left: 3px solid var(--steel); border-radius: 0 6px 6px 0;
    padding: 5px 9px; margin-bottom: 7px; font-size: 9.8px; color: var(--cast-iron);
  }}
  .chart-box svg {{ width: 100%; height: auto; display: block; }}
  .table-wrap {{ width: 100%; overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 9.8px; }}
  th {{
    text-align: left; padding: 5px 5px; background: var(--linen); color: var(--pewter);
    font-size: 8.4px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    border-bottom: 2px solid var(--parchment); white-space: nowrap;
  }}
  th.num, td.num {{
    text-align: right; font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums; white-space: nowrap;
  }}
  td {{ padding: 4.5px 5px; border-bottom: 1px solid var(--parchment); }}
  tr.total-row td {{ background: #F5F2EC; font-weight: 700; border-top: 1.5px solid var(--cast-iron); }}
  .bold {{ font-weight: 700; }}
  .pos {{ color: var(--sage); }}
  .neg {{ color: var(--cayenne); }}
  .findings-list {{ margin: 4px 0 8px; padding-left: 16px; font-size: 10.2px; }}
  .findings-list li {{ margin-bottom: 4px; }}
  .so-what {{
    background: var(--linen); border-left: 4px solid var(--ember); border-radius: 0 7px 7px 0;
    padding: 8px 11px; font-size: 10.3px; margin-top: 6px;
  }}
  .bottom-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .footer {{
    margin-top: 12px; padding-top: 8px; border-top: 1px solid var(--parchment);
    display: flex; justify-content: space-between; font-size: 9.5px; color: var(--pewter);
    font-family: 'JetBrains Mono', monospace;
  }}
  @page {{
    size: letter landscape;
    margin: 0.28in 0.34in 0.36in 0.34in;
    @bottom-left {{
      content: "TableStack Revenue Operations · Executive One-Pager · As of {html.escape(str(spec.get('as_of', '')))}";
      font-family: 'JetBrains Mono', monospace;
      font-size: 7.5pt;
      color: {C_PEWTER};
    }}
    @bottom-right {{
      content: "Page " counter(page) " of " counter(pages);
      font-family: 'JetBrains Mono', monospace;
      font-size: 7.5pt;
      color: {C_PEWTER};
    }}
  }}
  @page :first {{ margin-top: 0; }}
  @media print {{
    body {{ background: #fff; font-size: 9.2px; line-height: 1.32; }}
    .banner {{ padding: 8px 22px; }}
    h1 {{ font-size: 17.5px; }}
    .container {{ max-width: 100%; padding: 8px 0 0; }}
    .kpi-grid {{ gap: 8px; margin-bottom: 8px; }}
    .kpi-card {{ padding: 6px 9px; }}
    .kpi-val {{ font-size: 16.5px; margin: 2px 0 3px; }}
    .main-grid, .bottom-grid {{ gap: 8px; margin-bottom: 8px; }}
    .card {{ padding: 8px 11px; }}
    h2 {{ font-size: 12.5px; margin-bottom: 5px; }}
    .findings-list {{ font-size: 9.5px; margin: 2px 0 5px; }}
    .findings-list li {{ margin-bottom: 3px; }}
    .so-what {{ padding: 6px 9px; font-size: 9.5px; margin-top: 4px; }}
    .footer {{ display: none; }}
  }}
</style>
</head>
<body>
  <header class="banner">
    <div class="banner-inner">
      <div>{dark_logo}</div>
      <div class="banner-right">
        <div class="eyebrow">{html.escape(str(spec.get('eyebrow', 'EXECUTIVE ONE-PAGER · REVOPS BRIEF')))}</div>
        <h1>{html.escape(str(spec['title']))}</h1>
        <p class="question-line">Question: &ldquo;{html.escape(str(spec['question']))}&rdquo;</p>
        <span class="status-pill">{html.escape(str(spec.get('status_pill', '✓ DATA VERIFIED')))}</span>
      </div>
    </div>
  </header>

  <main class="container">
    <section class="kpi-grid">{kpi_html}</section>

    <section class="main-grid">
      <div class="card">
        <div class="sec-tag">01 &middot; Visual Evidence</div>
        <h2>{html.escape(str(ch.get('title', 'Key Trend')))}</h2>
        {how_html}
        <div class="chart-box">{chart_svg}</div>
      </div>
      <div class="card">
        <div class="sec-tag">02 &middot; Supporting Data</div>
        <h2>{html.escape(str(tbl.get('title', 'Breakdown')))}</h2>
        <div class="table-wrap">
          <table>
            <thead><tr>{ths}</tr></thead>
            <tbody>{"".join(trs)}</tbody>
          </table>
        </div>
      </div>
    </section>

    <section class="bottom-grid">
      <div class="card">
        <div class="sec-tag">03 &middot; Plain-English Readout &amp; So What?</div>
        <h2>What Is Happening &amp; Why It Matters</h2>
        <ul class="findings-list">{findings_html}</ul>
        <div class="so-what"><strong>So What?:</strong> {html.escape(str(spec['so_what']))}</div>
      </div>
      <div class="card">
        <div class="sec-tag">04 &middot; Close-the-Loop Action Plan</div>
        <h2>Recommended Next Steps</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Pri</th><th>Owner</th><th>Action &amp; Open Question</th></tr></thead>
            <tbody>{actions_html}</tbody>
          </table>
        </div>
      </div>
    </section>

    <footer class="footer">
      <div>TableStack Revenue Operations &middot; Executive One-Pager</div>
      <div>Source: synthetic_crm.duckdb &middot; As of {html.escape(str(spec.get('as_of', '')))}</div>
    </footer>
  </main>
</body>
</html>
"""


def render_markdown(spec: dict[str, Any]) -> str:
    lines = [
        "![TableStack Logo](../../brand/assets/tablestack-logo.svg)",
        "",
        f"# TableStack One-Pager — {spec['title']}",
        "",
        f"> **Question:** *\"{spec['question']}\"* · **As of:** `{spec.get('as_of', '')}` · **Status:** `{spec.get('status_pill', '✓ DATA VERIFIED')}`",
        "",
        "---",
        "",
        "## Key Metrics",
        "",
        "| " + " | ".join(str(k["label"]) for k in spec.get("kpis", [])) + " |",
        "|" + "|".join("---:" for _ in spec.get("kpis", [])) + "|",
        "| " + " | ".join(f"**{k['value']}** ({k.get('delta', '')})" for k in spec.get("kpis", [])) + " |",
        "",
        f"## {spec['table'].get('title', 'Supporting Data')}",
        "",
    ]
    if spec.get("how_to_read"):
        lines.extend([f"> **How to Read:** {spec['how_to_read']}", ""])
    cols = spec["table"]["columns"]
    num_cols = set(spec["table"].get("numeric_cols", []))
    lines.append("| " + " | ".join(str(c) for c in cols) + " |")
    lines.append("|" + "|".join("---:" if i in num_cols else "---" for i in range(len(cols))) + "|")
    for row in spec["table"]["rows"]:
        cells = row["cells"] if isinstance(row, dict) else row
        is_tot = isinstance(row, dict) and row.get("is_total", False)
        fmt_cells = [f"**{c}**" if is_tot else str(c) for c in cells]
        lines.append("| " + " | ".join(fmt_cells) + " |")

    lines.extend([
        "",
        "## What Is Happening & \"So What?\"",
        "",
        *[f"- {f}" for f in spec.get("findings", [])],
        "",
        f"> **So What?:** {spec['so_what']}",
        "",
        "## Close-the-Loop Actions",
        "",
        "| Priority | Owner | Action & Open Question |",
        "|---|---|---|",
    ])
    for a in spec.get("actions", []):
        lines.append(f"| **{a.get('priority', 'P1')}** | {a['owner']} | {a['action']} |")
    lines.extend(["", "---", f"*TableStack Revenue Operations · Executive One-Pager · Source: `synthetic_crm.duckdb`*", ""])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a TableStack-branded 1-page executive brief (PDF + HTML + MD).")
    parser.add_argument("--spec", default=None, help="Path to JSON spec file")
    parser.add_argument("--spec-json", default=None, help="Inline JSON spec string")
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "reports" / "one-pagers"))
    args = parser.parse_args()

    if args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    elif args.spec_json:
        spec = json.loads(args.spec_json)
    else:
        raise SystemExit("Provide either --spec <path> or --spec-json <json>.")

    slug = spec["slug"]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    html_content = render_html(spec)
    html_path = out_dir / f"{slug}.html"
    md_path = out_dir / f"{slug}.md"
    pdf_path = out_dir / f"{slug}.pdf"

    html_path.write_text(html_content, encoding="utf-8")
    md_path.write_text(render_markdown(spec), encoding="utf-8")

    from weasyprint import HTML

    HTML(string=html_content, base_url=str(REPO_ROOT)).write_pdf(str(pdf_path))

    print(f"Rendered TableStack One-Pager ({slug}):")
    print(f"  PDF:  {pdf_path}")
    print(f"  HTML: {html_path}")
    print(f"  MD:   {md_path}")


if __name__ == "__main__":
    main()
