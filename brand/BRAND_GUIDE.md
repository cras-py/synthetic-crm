# TableStack — Brand & Reporting Style Guide

![TableStack Logo](./assets/tablestack-logo.svg)

> **"The Operating System for Modern Hospitality."**
> Warm culinary craft paired with institutional financial rigor.

---

## 1. Brand Identity

* **Brand Name:** **TableStack** (`Table` in Cast Iron Slate, `Stack` in Ember Orange)
* **Tagline:** *The Operating System for Modern Hospitality*
* **Reporting Imprint:** `TableStack Revenue Operations · Executive Intelligence`
* **Logo Assets:**
  * Light Background Lockup: [`brand/assets/tablestack-logo.svg`](./assets/tablestack-logo.svg)
  * Dark Background Lockup: [`brand/assets/tablestack-logo-dark.svg`](./assets/tablestack-logo-dark.svg)
  * App / Favicon Mark: [`brand/assets/tablestack-mark.svg`](./assets/tablestack-mark.svg)
* **Terminal / Plaintext Header Lockup:**
  ```text
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  ◈ TABLESTACK  |  REVENUE OPERATIONS  ·  EXECUTIVE REPORT
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  ```
* **Clearspace & Usage Rules:**
  * Maintain minimum clearspace equal to half the icon height around all sides of the lockup.
  * Never stretch, skew, outline, or recolor the mark outside the approved palette.
  * Use the dark lockup on `#14191F` (Cast Iron Slate) banners and the light lockup on `#FFFFFF` or `#FAF8F5` (Linen Cream) surfaces.

---

## 2. Color Palette

### Core Brand Colors

| Role | Name | Hex | Usage |
|---|---|---|---|
| **Primary Accent** | **Ember Orange** | `#E85D2A` | Brand signature, primary chart bars, active borders, section tags, key callouts |
| **Primary Soft** | **Terracotta Glow** | `#F29B74` | Stacked highlight accents, secondary brand gradients |
| **Primary Anchor** | **Cast Iron Slate** | `#14191F` | Dark report banner, primary headlines, total/subtotal waterfall bars, high-contrast text |
| **Page Surface** | **Linen Cream** | `#FAF8F5` | Warm editorial canvas background for HTML/PDF reports |
| **Card Surface** | **Pure Porcelain** | `#FFFFFF` | KPI cards, chart containers, data tables |
| **Hairline Border** | **Parchment** | `#E6E0D6` | Subtle table rules, card outlines, section dividers |
| **Muted Text** | **Pewter** | `#5F6B7A` | Subtitles, footnotes, axis labels, metadata stamps |

### Semantic Data & Chart Colors (Mandatory Across All Reports)

| Meaning | Name | Hex | Soft Tint (Badge BG) | Usage |
|---|---|---|---|---|
| **Positive / Growth** | **Sage Basil** | `#1F8A65` | `#E8F5F0` | Expansion, Cross-sell, Upsell, New Logos, positive MoM/YoY deltas, `PASS` tie-outs |
| **Negative / Loss** | **Cayenne Red** | `#C93B3B` | `#FDECEC` | Logo Churn, Product Churn, Downsell, Closed Lost, hygiene red flags, `FAIL` alerts |
| **Watch / Caution** | **Saffron Amber** | `#D98A1C` | `#FEF5E7` | Pushed pipeline, past-due close dates, missing next steps, watch items |
| **Neutral / Baseline** | **Steel Slate** | `#3B526B` | `#EEF2F6` | Prior ARR, Beginning Pipeline, neutral benchmarks, renewal baselines |

---

## 3. Typography & Numeric Conventions

### Fonts (HTML / PDF / BI Dashboards)
* **Headings & UI:** `'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif` (Headings `700–800`, tight tracking `-0.02em`; Eyebrow labels `600`, uppercase, `+0.10em` tracking)
* **Financial Figures & Monospace:** `'JetBrains Mono', 'SFMono-Regular', Consolas, monospace` with `font-variant-numeric: tabular-nums` on **every** table cell and KPI tile.

### Strict Number Formatting Rules (All Outputs: Markdown, Terminal, HTML)
1. **Currency Scaling:**
   * Headline KPIs & Charts: `$491.4M`, `$9.80M`, `$74.3K` (3–4 significant digits).
   * Executive Tables: Full whole dollars with commas (`$491,418,992`) for exact bridge reconciliation; pennies (`$0.00`) strictly on tie-out verification lines.
2. **Signed Deltas:** Always prefix deltas with `+` or `-` (`+$2,398,154`, `-$737,956`, `+32.4%`, `-4.2 pts`). Never use bare numbers for changes.
3. **Percentages:** One decimal place in executive prose and tables (`92.8%`, `102.5%`), two decimals when highlighting narrow spreads (`92.79%` vs. `92.96%`).
4. **Dates & Periods:** ISO dates (`2026-11-30`) in metadata/SQL; human-readable labels (`November 2026`, `LTM Nov 2025 → Nov 2026`, `Q4 2026`) in prose and titles.
5. **Zero-Variance Tie-Out Standard:** Every financial bridge (ARR, Bookings Decomposition, Pipeline Movement) MUST carry an explicit **Reconciliation Badge** (`✓ Tie-Out: $0.00`) at the footer of the section or report.

---

## 4. Voice, Tone & Structure

* **Audience:** CRO, CFO, VP Sales, VP Customer Success, and Board observers.
* **Voice:** Direct, diagnostic, action-oriented. Lead with the headline number and primary causal driver (*"Bookings rose +$2.40M (+32.4%) MoM — 76% driven by Enterprise volume and win-rate recovery"*), never bury the lead.
* **No Filler:** Every bullet must cite a verified figure from DuckDB and connect to a clear business cause or next-month action.
* **Mandatory Report Anatomy:**
  1. **Branded Cover / Header Bar** (Logo, Report Title, Reporting Period, Data Snapshot Date, Reconciliation Status Pill)
  2. **Executive KPI Strip** (4–5 hero cards: Ending ARR, Monthly Bookings, LTM GRR, LTM NRR, Active Logos)
  3. **Diagnostic Deep-Dives** (Tables + Visual Charts/Waterfalls using semantic palette)
  4. **CRM Hygiene & Risk Watchlist** (Amber/Red severity badges)
  5. **Prioritized Action Plan** (Owner · Target Metric · Specific Action)
  6. **Branded Footer** (`TableStack Revenue Operations · Generated from synthetic_crm.duckdb · Seed & Tie-Out Stamp`)

---

## 5. Chart & Waterfall Standards

* **ARR & Pipeline Waterfalls:**
  * Totals / Subtotals (`Prior ARR`, `Retained Gross`, `Net Retained`, `Ending ARR`): **Cast Iron Slate** `#14191F` (or **Steel Slate** `#3B526B` for starting baseline)
  * Positive Drivers (`Cross-sell`, `Upsell`, `New Logos`, `Pipe Created`, `Pulled In`): **Sage Basil** `#1F8A65`
  * Negative Drivers (`Logo Churn`, `Product Churn`, `Downsell`, `Pushed Out`, `Closed Lost`): **Cayenne Red** `#C93B3B`
  * Closed Won Conversion (in Pipeline Bridge): **Ember Orange** `#E85D2A` (brand signature!)
* **Terminal / Markdown Waterfalls:** Use aligned monospace blocks with `█` (Totals), `▓` (Positive inflows), and `░` (Negative outflows) on a clearly labeled shared x-axis.
