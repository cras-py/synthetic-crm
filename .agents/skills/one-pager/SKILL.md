---
name: one-pager
description: >-
  Create a TableStack-branded, strictly single-page executive brief (PDF + HTML
  + Markdown) answering any specific RevOps or GTM question from
  synthetic_crm.duckdb. Use this skill when the user invokes "one-pager" or asks
  for a 1-page brief, executive memo, or single-page summary on a question.
---

# TableStack Executive One-Pager Skill

Answer any specific RevOps / GTM question with a **strictly single-page**,
CRO-ready executive brief (`PDF` + `HTML` + `Markdown`) styled per
[`brand/BRAND_GUIDE.md`](../../../brand/BRAND_GUIDE.md).

## Mandatory Standards

1. **Strictly 1 Page:** The PDF MUST render onto **exactly 1 Landscape Letter
   page** — never spilling onto page 2, and never sparse (`>= 65%` vertical fill).
2. **Zero Spill / Zero Sign-Wrap:** Every table fits cleanly inside its card
   with `white-space: nowrap` on numeric cells and `.table-wrap` containment.
3. **Answer the Question + "So What?" + Close the Loop:**
   - Lead with the direct answer in the 3–4 Hero KPI cards and plain-English
     findings.
   - Include a 1-sentence **"How to Read"** orientation if the chart/table uses
     attribution, cohort, or bridge math.
   - Proactively answer **"So What?"** for executive leadership.
   - Whenever CRM data alone cannot answer *why*, log a named **Close-the-Loop
     Action Item** with owner and next step.

## Workflow

1. **Query `data/synthetic_crm.duckdb`** via DuckDB Python to gather exact,
   reconciled numbers answering the user's question (never estimate or
   hand-calculate).
2. **Write a structured brief JSON spec** (either in `/tmp/<slug>.json` or
   passed via `--spec-json`) with:
   - `slug`, `eyebrow`, `title`, `question`, `as_of`, `status_pill`
   - `kpis` (3–4 cards: `label`, `value`, `delta`, `tone`: `pos|neg|warn|neutral`)
   - `chart` (reuses `quick-chart`'s branded SVG renderer: `title`, `chart_type`,
     `highlight`, `highlight_color`, `base_color`, `value_format`, `items`)
   - `table` (`title`, `columns`, `numeric_cols`, `rows`)
   - `how_to_read` (optional), `findings` (3–4 concise bullets), `so_what`,
     `actions` (2–3 prioritized close-the-loop items: `priority`, `owner`, `action`)
3. **Render PDF + HTML + Markdown:**
   ```bash
   uv run python .agents/skills/one-pager/scripts/render_one_pager.py --spec /tmp/<slug>.json
   ```
   Outputs:
   - `reports/one-pagers/<slug>.pdf`
   - `reports/one-pagers/<slug>.html`
   - `reports/one-pagers/<slug>.md`
4. **Run the Strict 1-Page QA Gate (MANDATORY):**
   ```bash
   uv run python .agents/skills/one-pager/scripts/qa_one_pager.py --slug <slug>
   ```
   - Verifies **`pages == 1`**, **`overflows == 0`**, **`split_signs == 0`**,
     **`vertical_fill >= 65%`**, and presence of `"So What?"` + `"Action"`.
   - If the brief overflows onto 2 pages, tighten bullet length or row count
     (max ~6–8 table rows), re-render, and re-run `qa_one_pager.py` until PASS.
5. **Visually Inspect the 1-Page PDF** via `read_file` to confirm clean visual
   hierarchy and zero clipping, then present the executive summary and file links.
