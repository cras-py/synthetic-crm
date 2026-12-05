---
name: monthly-revops-postmortem
description: >-
  Run a comprehensive, TableStack-branded monthly RevOps postmortem against the
  synthetic-crm DuckDB database. Use this skill when the user asks for a monthly
  postmortem, monthly business review (MBR), bookings attribution, LTM retention
  review, pipeline inspection, or GTM health report for a specific month (YYYY-MM).
---

# TableStack Monthly RevOps Postmortem

Produce an executive-ready, mathematically reconciled, **TableStack-branded**
Monthly Business Review (MBR) / RevOps Postmortem for any completed month in
`synthetic-crm`.

## Mandatory Brand & CRO Storytelling Standards

1. **Brand Compliance ([`brand/BRAND_GUIDE.md`](../../../brand/BRAND_GUIDE.md)):**
   - **Brand:** **TableStack** (`Table` Cast Iron `#14191F` · `Stack` Ember Orange `#E85D2A`)
   - **Palette:** Ember Orange `#E85D2A`, Cast Iron `#14191F`, Linen Cream `#FAF8F5`,
     Sage Basil `#1F8A65` (positive/PASS), Cayenne Red `#C93B3B` (churn/loss/FAIL),
     Saffron Amber `#D98A1C` (watch/hygiene), Steel Slate `#3B526B` (baselines)
   - **Formatting:** Tabular numerals, `white-space: nowrap` on currency/numeric
     cells, signed deltas (`+$2.40M`, `-$738K`, `+32.4%`), and explicit `$0.00`
     reconciliation stamps.

2. **Proactive CRO Narrative Rule ("How to Read → Plain English → So What? → Close the Loop"):**
   - **Never ship a bare table or chart.** Every analytical section MUST proactively
     answer the three questions a CRO will ask:
     1. **How do I read this?** (1-sentence plain-English orientation for complex
        matrices such as 3-factor Shapley bookings attribution or Account vs.
        Pillar retention bridges.)
     2. **What happened in plain English?** (Segment-by-segment / driver-level
        interpretation translating math into business reality — deals, win rates,
        mix shift, discounting, slippage.)
     3. **So what — and what do we do next?** (Concrete implication for quarter/year
        attainment. Whenever CRM data alone cannot prove *why* — e.g., call-level
        competitive objections or marketing lead-volume drops — explicitly log it
        as a **Close-the-Loop Action Item** with a named owner and due date.)

## Workflow

1. **Determine Target Month (`YYYY-MM`):**
   - Use the month requested by the user (e.g., `2026-11`).
   - If unspecified, let the script auto-select the latest completed calendar
     month before the DuckDB snapshot date.

2. **Verify Database Availability:**
   - Ensure `data/synthetic_crm.duckdb` exists. If missing, run
     `uv run synthetic-crm generate`.

3. **Generate Branded Postmortem Artifacts (PDF + HTML + Markdown):**
   - Execute [render_report.py](./scripts/render_report.py) (which invokes
     [run_postmortem.py](./scripts/run_postmortem.py) deterministically and
     enforces all `$0.00` tie-outs):
     ```bash
     uv run python .agents/skills/monthly-revops-postmortem/scripts/render_report.py --month YYYY-MM
     ```
   - Outputs:
     - `reports/<YYYY-MM>-postmortem.pdf` (dense 5-page Landscape Letter board deck)
     - `reports/<YYYY-MM>-postmortem.html` (self-contained web report with
       contained `.table-wrap` matrices and inline vector SVGs)
     - `reports/<YYYY-MM>-postmortem.md` (branded Markdown MBR)

4. **Run Automated Formatting, Spill & Density QA Gate (MANDATORY):**
   - Execute [qa_check.py](./scripts/qa_check.py):
     ```bash
     uv run python .agents/skills/monthly-revops-postmortem/scripts/qa_check.py --month YYYY-MM
     ```
   - Verifies:
     1. Zero HTML/PDF horizontal table spills or clipped columns
     2. Zero orphaned `+`/`-` signs split across lines from currency figures
     3. Balanced page density (no sparse/half-empty pages `< 55%` vertical fill,
        `<= 6` total pages)
     4. All required `"How to Read"`, `"So What?"`, `"Close-the-Loop"`, and
        `TIE-OUT PASS ($0.00)` blocks present in both HTML and Markdown
   - Visually inspect every page of `reports/<YYYY-MM>-postmortem.pdf` using
     `read_file` to confirm clean spacing, legible typography, and zero clipping.
   - If ANY check fails, fix the layout/CSS in `render_report.py`, re-render, and
     re-run `qa_check.py` until it passes cleanly before delivering to the user.

5. **Present the Branded Summary to the User:**
   - Use the TableStack terminal header lockup from `brand/BRAND_GUIDE.md`.
   - Deliver the concise CRO briefing emphasizing **what happened, so what, and
     close-the-loop actions**, and link directly to the verified PDF, HTML, and
     Markdown reports.
