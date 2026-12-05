#!/usr/bin/env python3
"""TableStack-branded standalone chart renderer (SVG + Retina PNG + ASCII preview)."""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import duckdb

REPO_ROOT = Path(__file__).resolve().parents[4]

# TableStack Brand Color Aliases (per brand/BRAND_GUIDE.md)
COLOR_MAP: dict[str, str] = {
    "ember": "#E85D2A",
    "orange": "#E85D2A",
    "terracotta": "#F29B74",
    "cast-iron": "#14191F",
    "dark": "#14191F",
    "black": "#14191F",
    "sage": "#1F8A65",
    "green": "#1F8A65",
    "cayenne": "#C93B3B",
    "red": "#C93B3B",
    "saffron": "#D98A1C",
    "amber": "#D98A1C",
    "yellow": "#D98A1C",
    "steel": "#3B526B",
    "slate": "#3B526B",
    "blue": "#3B526B",
    "grey": "#BFC7D1",
    "gray": "#BFC7D1",
    "pewter": "#5F6B7A",
}

C_CAST_IRON = "#14191F"
C_EMBER = "#E85D2A"
C_LINEN = "#FAF8F5"
C_PORCELAIN = "#FFFFFF"
C_PARCHMENT = "#E6E0D6"
C_PEWTER = "#5F6B7A"
C_SAGE = "#1F8A65"
C_CAYENNE = "#C93B3B"
C_STEEL = "#3B526B"


def resolve_color(name_or_hex: str) -> str:
    key = name_or_hex.strip().lower()
    if key in COLOR_MAP:
        return COLOR_MAP[key]
    if re.fullmatch(r"#[0-9a-fA-F]{6}", key):
        return key
    raise ValueError(f"Unknown color '{name_or_hex}'. Use a brand name ({', '.join(sorted(COLOR_MAP))}) or #RRGGBB.")


def fmt_val(v: float, fmt: str, signed: bool = False) -> str:
    sign = ("+" if v > 0 else ("-" if v < 0 else "")) if signed else ("-" if v < 0 else "")
    av = abs(v)
    if fmt == "currency_compact":
        if av >= 1_000_000_000:
            return f"{sign}${av / 1_000_000_000:.2f}B"
        if av >= 1_000_000:
            return f"{sign}${av / 1_000_000:.2f}M"
        if av >= 1_000:
            return f"{sign}${av / 1_000:.1f}K"
        return f"{sign}${av:,.0f}"
    if fmt == "currency":
        return f"{sign}${av:,.0f}"
    if fmt == "percent":
        return f"{sign}{av:.1f}%"
    if fmt == "integer":
        return f"{sign}{av:,.0f}"
    return f"{sign}{av:,.2f}"


def compute_highlights(items: list[dict[str, Any]], rule: str) -> list[bool]:
    if not items or rule.lower() == "none":
        return [False] * len(items)
    vals = [float(x["value"]) for x in items]
    r = rule.strip().lower()
    if r == "max":
        m = max(vals)
        return [v == m for v in vals]
    if r == "min":
        m = min(vals)
        return [v == m for v in vals]
    if r == "last":
        return [i == len(items) - 1 for i in range(len(items))]
    if r == "first":
        return [i == 0 for i in range(len(items))]
    if r == "positive":
        return [v > 0 for v in vals]
    if r == "negative":
        return [v < 0 for v in vals]
    targets = {t.strip().lower() for t in rule.split(",") if t.strip()}
    return [str(x["label"]).strip().lower() in targets for x in items]


def build_chart_svg(
    items: list[dict[str, Any]],
    chart_type: str,
    title: str,
    subtitle: str = "",
    highlight: str = "none",
    highlight_color: str = "green",
    base_color: str = "ember",
    value_format: str = "currency_compact",
    footnote: str = "Source: synthetic_crm.duckdb · TableStack Revenue Operations",
    embed_mode: bool = False,
    width: int = 920,
    height: int = 440,
) -> str:
    """Build a crisp TableStack-branded SVG chart (standalone card or embeddable inside one-pager)."""
    hi_hex = resolve_color(highlight_color)
    base_hex = resolve_color(base_color)
    hi_flags = compute_highlights(items, highlight)

    w = width
    h = height
    hdr_h = 0 if embed_mode else 84
    ftr_h = 0 if embed_mode else 30

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{html.escape(title)}">',
        f'<rect width="{w}" height="{h}" rx="{"8" if embed_mode else "12"}" fill="{C_PORCELAIN}" stroke="{C_PARCHMENT}" stroke-width="1"/>',
    ]

    if not embed_mode:
        # TableStack brand header bar (subtle Linen Cream with Ember Orange accent strip)
        parts.append(f'<rect x="0" y="0" width="{w}" height="5" rx="2" fill="{C_EMBER}"/>')
        # Mini TableStack stacked mark in top-right
        mx = w - 58
        parts.append(
            f'<g transform="translate({mx}, 20)">'
            f'<rect width="34" height="34" rx="8" fill="{C_CAST_IRON}"/>'
            f'<path d="M8 23 L17 27.5 L26 23 L23.5 21.8 L17 25 L10.5 21.8 Z" fill="#F29B74"/>'
            f'<path d="M8 18 L17 22.5 L26 18 L23.5 16.8 L17 20 L10.5 16.8 Z" fill="{C_EMBER}"/>'
            f'<polygon points="17,8 26,12.5 17,17 8,12.5" fill="{C_EMBER}"/>'
            f'</g>'
        )
        parts.append(
            f'<text x="28" y="29" font-family="Inter, -apple-system, sans-serif" font-size="10" font-weight="700" '
            f'letter-spacing="1.2" fill="{C_EMBER}">TABLESTACK REVENUE OPERATIONS</text>'
        )
        parts.append(
            f'<text x="28" y="53" font-family="Inter, -apple-system, sans-serif" font-size="20" font-weight="800" '
            f'letter-spacing="-0.4" fill="{C_CAST_IRON}">{html.escape(title)}</text>'
        )
        if subtitle:
            parts.append(
                f'<text x="28" y="72" font-family="Inter, -apple-system, sans-serif" font-size="12" font-weight="500" '
                f'fill="{C_PEWTER}">{html.escape(subtitle)}</text>'
            )
        parts.append(f'<line x1="28" y1="{hdr_h}" x2="{w - 28}" y2="{hdr_h}" stroke="{C_PARCHMENT}" stroke-width="1"/>')

    vals = [float(x["value"]) for x in items]
    labels = [str(x["label"]) for x in items]
    n = len(items)

    if chart_type == "bar":
        pad_l, pad_r = 74, 34
        pad_t = hdr_h + 30
        pad_b = ftr_h + 44
        plot_w = w - pad_l - pad_r
        plot_h = h - pad_t - pad_b

        y_min = min(0.0, min(vals) * 1.15)
        y_max = max(0.0, max(vals) * 1.18)
        if y_max == y_min:
            y_max = y_min + 1.0

        def y_px(v: float) -> float:
            return pad_t + plot_h * (1.0 - (v - y_min) / (y_max - y_min))

        # Horizontal gridlines
        for step_i in range(5):
            gv = y_min + (y_max - y_min) * (step_i / 4.0)
            gy = y_px(gv)
            is_zero = abs(gv) < 1e-9
            parts.append(
                f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" '
                f'stroke="{C_CAST_IRON if is_zero else C_PARCHMENT}" stroke-width="{1.2 if is_zero else 1}"/>'
            )
            parts.append(
                f'<text x="{pad_l - 10}" y="{gy + 3.5:.1f}" text-anchor="end" '
                f'font-family="JetBrains Mono, monospace" font-size="10.5" fill="{C_PEWTER}">'
                f'{html.escape(fmt_val(gv, value_format))}</text>'
            )

        slot_w = plot_w / max(1, n)
        bar_w = min(84.0, slot_w * 0.56)
        zero_y = y_px(0.0)

        for i, (lbl, val, is_hi) in enumerate(zip(labels, vals, hi_flags)):
            cx = pad_l + (i + 0.5) * slot_w
            bx = cx - bar_w / 2.0
            vy = y_px(val)
            by = min(vy, zero_y)
            bh = max(3.0, abs(zero_y - vy))
            fill = hi_hex if is_hi else base_hex
            lbl_color = hi_hex if is_hi else C_CAST_IRON

            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="5" fill="{fill}"/>')
            val_y = (by - 9) if val >= 0 else (by + bh + 15)
            parts.append(
                f'<text x="{cx:.1f}" y="{val_y:.1f}" text-anchor="middle" '
                f'font-family="JetBrains Mono, monospace" font-size="12" font-weight="{"800" if is_hi else "700"}" '
                f'fill="{lbl_color}">{html.escape(fmt_val(val, value_format))}</text>'
            )
            # Optional peak/highlight badge dot
            for li, ln in enumerate(lbl.split("\n")):
                parts.append(
                    f'<text x="{cx:.1f}" y="{pad_t + plot_h + 22 + li * 13:.1f}" text-anchor="middle" '
                    f'font-family="Inter, sans-serif" font-size="11.5" font-weight="{"800" if is_hi else "600"}" '
                    f'fill="{lbl_color if is_hi else C_CAST_IRON}">{html.escape(ln)}</text>'
                )

    elif chart_type == "hbar":
        max_lbl_len = max((len(l) for l in labels), default=10)
        pad_l = min(220, max(110, max_lbl_len * 7 + 20))
        pad_r = 90
        pad_t = hdr_h + 20
        pad_b = ftr_h + 24
        plot_w = w - pad_l - pad_r
        plot_h = h - pad_t - pad_b

        x_min = min(0.0, min(vals) * 1.12)
        x_max = max(0.0, max(vals) * 1.14)
        if x_max == x_min:
            x_max = x_min + 1.0

        def x_px(v: float) -> float:
            return pad_l + plot_w * ((v - x_min) / (x_max - x_min))

        zero_x = x_px(0.0)
        parts.append(
            f'<line x1="{zero_x:.1f}" y1="{pad_t - 4}" x2="{zero_x:.1f}" y2="{pad_t + plot_h + 4}" '
            f'stroke="{C_CAST_IRON}" stroke-width="1.2"/>'
        )
        row_h = plot_h / max(1, n)
        bh = min(26.0, row_h * 0.62)

        for i, (lbl, val, is_hi) in enumerate(zip(labels, vals, hi_flags)):
            cy = pad_t + (i + 0.5) * row_h
            vx = x_px(val)
            bx = min(zero_x, vx)
            bw = max(3.0, abs(vx - zero_x))
            fill = hi_hex if is_hi else base_hex
            parts.append(
                f'<text x="{pad_l - 10}" y="{cy + 4:.1f}" text-anchor="end" '
                f'font-family="Inter, sans-serif" font-size="11" font-weight="{"800" if is_hi else "600"}" '
                f'fill="{hi_hex if is_hi else C_CAST_IRON}">{html.escape(lbl)}</text>'
            )
            parts.append(f'<rect x="{bx:.1f}" y="{cy - bh/2:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="4" fill="{fill}"/>')
            tx = (bx + bw + 8) if val >= 0 else (bx - 8)
            anchor = "start" if val >= 0 else "end"
            parts.append(
                f'<text x="{tx:.1f}" y="{cy + 4:.1f}" text-anchor="{anchor}" '
                f'font-family="JetBrains Mono, monospace" font-size="11" font-weight="700" '
                f'fill="{hi_hex if is_hi else C_CAST_IRON}">{html.escape(fmt_val(val, value_format))}</text>'
            )

    elif chart_type == "line":
        pad_l, pad_r = 74, 42
        pad_t = hdr_h + 30
        pad_b = ftr_h + 44
        plot_w = w - pad_l - pad_r
        plot_h = h - pad_t - pad_b

        lo_v = min(vals)
        hi_v = max(vals)
        span = max(hi_v - lo_v, abs(hi_v) * 0.2, 1.0)
        y_min = max(0.0, lo_v - span * 0.25) if lo_v >= 0 else lo_v - span * 0.2
        y_max = hi_v + span * 0.22

        def y_px(v: float) -> float:
            return pad_t + plot_h * (1.0 - (v - y_min) / (y_max - y_min))

        for step_i in range(5):
            gv = y_min + (y_max - y_min) * (step_i / 4.0)
            gy = y_px(gv)
            parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="{C_PARCHMENT}" stroke-width="1"/>')
            parts.append(
                f'<text x="{pad_l - 10}" y="{gy + 3.5:.1f}" text-anchor="end" '
                f'font-family="JetBrains Mono, monospace" font-size="10.5" fill="{C_PEWTER}">'
                f'{html.escape(fmt_val(gv, value_format))}</text>'
            )

        pts = []
        for i, val in enumerate(vals):
            px = pad_l + (plot_w * i / max(1, n - 1)) if n > 1 else pad_l + plot_w / 2.0
            py = y_px(val)
            pts.append((px, py))

        poly_pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        # Subtle area fill under line
        area_pts = f"{pts[0][0]:.1f},{pad_t + plot_h:.1f} {poly_pts} {pts[-1][0]:.1f},{pad_t + plot_h:.1f}"
        parts.append(f'<polygon points="{area_pts}" fill="{base_hex}" opacity="0.10"/>')
        parts.append(f'<polyline points="{poly_pts}" fill="none" stroke="{base_hex}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>')

        for i, ((px, py), lbl, val, is_hi) in enumerate(zip(pts, labels, vals, hi_flags)):
            fill = hi_hex if is_hi else base_hex
            r_dot = 6.5 if is_hi else 4.5
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r_dot}" fill="{fill}" stroke="{C_PORCELAIN}" stroke-width="2"/>')
            parts.append(
                f'<text x="{px:.1f}" y="{py - 12:.1f}" text-anchor="middle" '
                f'font-family="JetBrains Mono, monospace" font-size="11" font-weight="{"800" if is_hi else "700"}" '
                f'fill="{fill if is_hi else C_CAST_IRON}">{html.escape(fmt_val(val, value_format))}</text>'
            )
            parts.append(
                f'<text x="{px:.1f}" y="{pad_t + plot_h + 22:.1f}" text-anchor="middle" '
                f'font-family="Inter, sans-serif" font-size="11" font-weight="{"800" if is_hi else "600"}" '
                f'fill="{fill if is_hi else C_CAST_IRON}">{html.escape(lbl)}</text>'
            )

    elif chart_type == "waterfall":
        pad_l, pad_r = 74, 28
        pad_t = hdr_h + 30
        pad_b = ftr_h + 50
        plot_w = w - pad_l - pad_r
        plot_h = h - pad_t - pad_b

        running = 0.0
        bars = []
        for idx, it in enumerate(items):
            v = float(it["value"])
            kind = str(it.get("kind", "base" if idx == 0 else ("total" if idx == n - 1 else ("pos" if v >= 0 else "neg"))))
            if kind in ("base", "total"):
                lo, hi_b = 0.0, v
                running = v
            else:
                lo, hi_b = min(running, running + v), max(running, running + v)
                running += v
            bars.append((str(it["label"]), v, kind, lo, hi_b, running))

        y_max = max(max(b[4] for b in bars), 1.0) * 1.16

        def y_px(v: float) -> float:
            return pad_t + plot_h * (1.0 - max(0.0, v) / y_max)

        for step_i in range(5):
            gv = y_max * (step_i / 4.0)
            gy = y_px(gv)
            parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="{C_PARCHMENT}" stroke-width="1"/>')
            parts.append(
                f'<text x="{pad_l - 10}" y="{gy + 3.5:.1f}" text-anchor="end" '
                f'font-family="JetBrains Mono, monospace" font-size="10.5" fill="{C_PEWTER}">'
                f'{html.escape(fmt_val(gv, value_format))}</text>'
            )

        kind_colors = {"base": C_STEEL, "total": C_CAST_IRON, "pos": C_SAGE, "neg": C_CAYENNE, "won": C_EMBER}
        slot_w = plot_w / max(1, n)
        bar_w = min(68.0, slot_w * 0.60)
        prev_end = None
        for i, (lbl, v, kind, lo, hi_b, run_after) in enumerate(bars):
            cx = pad_l + (i + 0.5) * slot_w
            bx = cx - bar_w / 2.0
            yt = y_px(hi_b)
            yb = y_px(lo)
            bh = max(3.0, yb - yt)
            fill = kind_colors.get(kind, base_hex)
            if prev_end is not None and kind != "base":
                cy = y_px(prev_end[1])
                parts.append(
                    f'<line x1="{prev_end[0]:.1f}" y1="{cy:.1f}" x2="{bx:.1f}" y2="{cy:.1f}" '
                    f'stroke="{C_PEWTER}" stroke-width="1" stroke-dasharray="3,3" opacity="0.55"/>'
                )
            parts.append(f'<rect x="{bx:.1f}" y="{yt:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="4" fill="{fill}"/>')
            signed = kind not in ("base", "total")
            parts.append(
                f'<text x="{cx:.1f}" y="{yt - 7:.1f}" text-anchor="middle" '
                f'font-family="JetBrains Mono, monospace" font-size="11" font-weight="700" fill="{fill}">'
                f'{html.escape(fmt_val(v, value_format, signed=signed))}</text>'
            )
            for li, ln in enumerate(lbl.split("\n")):
                parts.append(
                    f'<text x="{cx:.1f}" y="{pad_t + plot_h + 18 + li * 13:.1f}" text-anchor="middle" '
                    f'font-family="Inter, sans-serif" font-size="10.5" font-weight="600" fill="{C_CAST_IRON}">'
                    f'{html.escape(ln)}</text>'
                )
            prev_end = (bx + bar_w, run_after)
    else:
        raise ValueError(f"Unsupported chart type: {chart_type}")

    if not embed_mode:
        parts.append(
            f'<text x="28" y="{h - 10}" font-family="JetBrains Mono, monospace" font-size="9.5" fill="{C_PEWTER}">'
            f'{html.escape(footnote)}</text>'
        )

    parts.append("</svg>")
    return "".join(parts)


def svg_to_png(svg_content: str, png_path: Path, width: int, height: int) -> None:
    """Render SVG to crisp high-DPI PNG using WeasyPrint + pdftoppm."""
    from weasyprint import HTML

    # Convert px -> pt (72/96 = 0.75) for exact aspect-matched PDF page
    w_pt = width * 0.75
    h_pt = height * 0.75
    wrapper = (
        f"<!DOCTYPE html><html><head><style>"
        f"@page {{ size: {w_pt:.2f}pt {h_pt:.2f}pt; margin: 0; }}"
        f"html, body {{ margin: 0; padding: 0; width: {width}px; height: {height}px; overflow: hidden; }}"
        f"</style></head><body>{svg_content}</body></html>"
    )
    with tempfile.TemporaryDirectory() as td:
        tmp_pdf = Path(td) / "chart.pdf"
        HTML(string=wrapper).write_pdf(str(tmp_pdf))
        out_prefix = png_path.with_suffix("")
        subprocess.run(
            ["pdftoppm", "-png", "-r", "192", "-singlefile", str(tmp_pdf), str(out_prefix)],
            check=True,
            capture_output=True,
        )


def print_ascii_preview(items: list[dict[str, Any]], highlight: str, value_format: str) -> None:
    hi_flags = compute_highlights(items, highlight)
    vals = [float(x["value"]) for x in items]
    max_v = max((abs(v) for v in vals), default=1.0)
    bar_max = 38
    for item, is_hi in zip(items, hi_flags):
        v = float(item["value"])
        n_ch = max(1, int(round(abs(v) / max_v * bar_max)))
        bar = ("█" if is_hi else "▒") * n_ch
        tag = "  ◀ HIGHLIGHT" if is_hi else ""
        print(f"  {str(item['label']):<14} │ {bar:<{bar_max}} │ {fmt_val(v, value_format):>10}{tag}")


def load_items(db_path: Path, sql: str | None, data_json: str | None) -> list[dict[str, Any]]:
    if data_json:
        return json.loads(data_json)
    if not sql:
        raise ValueError("Provide either --sql or --data-json.")
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        df = con.execute(sql).fetchdf()
    finally:
        con.close()
    cols = list(df.columns)
    if len(cols) < 2:
        raise ValueError(f"SQL must return at least 2 columns (label, value); got {cols}")
    items = []
    for _, row in df.iterrows():
        rec: dict[str, Any] = {"label": str(row.iloc[0]), "value": float(row.iloc[1])}
        if len(cols) >= 3:
            rec["kind"] = str(row.iloc[2])
        items.append(rec)
    return items


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a TableStack-branded standalone chart (SVG + PNG).")
    parser.add_argument("--title", required=True, help="Chart headline title")
    parser.add_argument("--subtitle", default="", help="Optional subtitle")
    parser.add_argument("--chart-type", choices=["bar", "hbar", "line", "waterfall"], default="bar")
    parser.add_argument("--sql", default=None, help="DuckDB SQL returning (label, value[, kind])")
    parser.add_argument("--data-json", default=None, help="JSON list of {label, value[, kind]}")
    parser.add_argument("--db", default=str(REPO_ROOT / "data" / "synthetic_crm.duckdb"))
    parser.add_argument("--highlight", default="none", help="none|max|min|last|first|positive|negative|label1,label2")
    parser.add_argument("--highlight-color", default="green", help="Brand color name or #RRGGBB")
    parser.add_argument("--base-color", default="ember", help="Brand color name or #RRGGBB")
    parser.add_argument("--value-format", choices=["currency_compact", "currency", "percent", "integer", "float"], default="currency_compact")
    parser.add_argument("--footnote", default="Source: synthetic_crm.duckdb · TableStack Revenue Operations")
    parser.add_argument("--slug", default="quick-chart", help="Output filename stem")
    parser.add_argument("--out-dir", default=str(REPO_ROOT / "reports" / "charts"))
    parser.add_argument("--width", type=int, default=920)
    parser.add_argument("--height", type=int, default=440)
    args = parser.parse_args()

    items = load_items(Path(args.db), args.sql, args.data_json)
    svg = build_chart_svg(
        items=items,
        chart_type=args.chart_type,
        title=args.title,
        subtitle=args.subtitle,
        highlight=args.highlight,
        highlight_color=args.highlight_color,
        base_color=args.base_color,
        value_format=args.value_format,
        footnote=args.footnote,
        width=args.width,
        height=args.height,
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path = out_dir / f"{args.slug}.svg"
    png_path = out_dir / f"{args.slug}.png"
    svg_path.write_text(svg, encoding="utf-8")
    svg_to_png(svg, png_path, args.width, args.height)

    print(f"Rendered TableStack chart: {args.title}")
    print(f"  PNG: {png_path}")
    print(f"  SVG: {svg_path}\n")
    print_ascii_preview(items, args.highlight, args.value_format)


if __name__ == "__main__":
    main()
