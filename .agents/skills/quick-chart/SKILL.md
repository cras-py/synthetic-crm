---
name: quick-chart
description: >-
  Generate fast, TableStack-branded standalone charts (SVG + Retina PNG +
  terminal ASCII preview) from DuckDB queries against synthetic_crm.duckdb. Use
  this skill whenever the user asks for a quick chart, plot, bar chart, line
  chart, horizontal bar, stacked bar, or waterfall with custom bar highlighting
  or color rules (e.g., "highlight the largest bar green and make others grey").
---

# TableStack Quick-Chart Skill

Rapidly query `data/synthetic_crm.duckdb` and render publication-ready,
TableStack-branded charts (`SVG` + `PNG`) following
[`brand/BRAND_GUIDE.md`](../../../brand/BRAND_GUIDE.md).

## Supported Chart Types & Highlight Rules

Invoke [render_chart.py](./scripts/render_chart.py):

```bash
uv run python .agents/skills/quick-chart/scripts/render_chart.py \
  --title "Bookings by Quarter (Last 5 Calendar Quarters)" \
  --subtitle "New Business + Expansion ARR · Highlighting Peak Quarter" \
  --chart-type bar \
  --sql "SELECT ..." \
  --highlight max \
  --highlight-color green \
  --base-color grey \
  --value-format currency_compact \
  --slug bookings-last-5-quarters
```

### Arguments Reference
- `--chart-type`: `bar` (vertical), `hbar` (horizontal), `line`, `waterfall`
- `--sql`: DuckDB SQL query returning columns `(label, value)` — or `(label, value, kind)` for `waterfall` (`base`, `pos`, `neg`, `won`, `total`)
- `--data-json`: Alternative inline JSON array `[{"label": "Q4 2025", "value": 24100000}, ...]`
- `--highlight`: Which bar(s)/point(s) to highlight:
  - `none` (default), `max`, `min`, `last`, `first`, `positive`, `negative`, or comma-separated labels (e.g. `"2026-Q3,2026-Q4"`)
- `--highlight-color` & `--base-color`: Brand color names (`green`/`sage`, `orange`/`ember`, `red`/`cayenne`, `amber`/`saffron`, `slate`/`steel`, `dark`/`cast-iron`, `grey`/`gray`) or any `#RRGGBB` hex
- `--value-format`: `currency_compact` (`$24.1M`), `currency` (`$24,100,000`), `percent` (`92.8%`), `integer` (`4,662`), `float` (`12.4`)
- `--footnote`: Custom source/note text (defaults to `Source: synthetic_crm.duckdb · TableStack Revenue Operations`)
- `--slug`: Output filename stem (writes `reports/charts/<slug>.svg` and `reports/charts/<slug>.png`)

## Workflow

1. **Translate the user's request into a clean DuckDB SQL query** against
   `data/synthetic_crm.duckdb` returning `(label, value)` in the exact display order.
2. **Choose semantic brand colors** matching the user's explicit request (e.g.,
   `--highlight max --highlight-color green --base-color grey`) or defaulting to
   `brand/BRAND_GUIDE.md` (`ember` `#E85D2A`, `sage` `#1F8A65`, `cayenne` `#C93B3B`,
   `steel` `#3B526B`, `grey` `#C2C9D2`).
3. **Run `render_chart.py`** to produce `reports/charts/<slug>.svg` and
   `reports/charts/<slug>.png` plus a terminal ASCII bar preview.
4. **Visually inspect `reports/charts/<slug>.png`** via `read_file` to verify zero
   clipped labels, legible numbers, and clean brand styling.
5. **Deliver the chart** with clickable file links, the concise data table, and
   a 1–2 sentence takeaway ("what stands out & why").
