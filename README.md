# `synthetic-crm`

Repeatable, mathematically coherent **Salesforce + CPQ synthetic dataset generator** modeling a **~$500M ARR restaurant SaaS & FinTech business** ("TableStack" — Toast/Upserve-inspired) selling **100 products** across a 4-level product hierarchy to single-location restaurants, multi-unit groups, and national chains.

Designed specifically as a realistic sandbox for **RevOps dashboards, BI portfolios, and analytical articles**:
- **Retention (GRR & NRR)** across trailing 12M & 24M cohorts
- **Pipeline Velocity** (`Opps × Win Rate × ASP / Cycle Length`)
- **Pipeline Inspection / Waterfall Bridges** using SCD Type 2 `opportunity_line_item_history` to answer *"Why did open pipeline for Period X change from A to B between Date C and Date D?"*
- **Metric Decomposition** (*"Bookings are up $200k MoM — why?"* via Volume, Win Rate, and ASP effects)
- **SaaS ARR Cohort Layer Cake & Temporal Subscription Ledger**
- **Whitespace (Cross-Sell TAM) & Greenfield TAM**
- **Realistic CRM Hygiene Defects** (past-due close dates, missing/stale next steps, excessive push counts, missing primary quotes, Stage 2 opps with no quote, Quote ↔ OLI sync drift, stage skipping, inactive owners)

---

## Quick Start

```bash
# Install dependencies (requires Python 3.11+ and uv)
uv sync --extra dev

# Generate all 12 Salesforce objects to data/parquet/*.parquet and data/synthetic_crm.duckdb
uv run synthetic-crm generate

# Print KPI & reconciliation scorecard at any time
uv run synthetic-crm validate

# Run an ad-hoc Pipeline Inspection Bridge for any target close period & observation dates
uv run synthetic-crm bridge \
  --period-start 2026-10-01 --period-end 2026-12-31 \
  --from-date 2026-10-01 --to-date 2026-12-05

# Run an LTM ARR & Retention Bridge at Account x Product Pillar grain (any period)
uv run synthetic-crm retention --start-date 2025-11-30 --end-date 2026-11-30

# Run automated reconciliation & integrity test suite
uv run pytest
```

---

## Generated Objects (`snake_case` columns, 18-char Salesforce IDs)

All 12 objects are written to `data/parquet/<object>.parquet` and loaded into `data/synthetic_crm.duckdb`:

| Object | Prefix | Description |
|---|---|---|
| `users` | `005` | GTM hierarchy (CRO → VP → RVP → Manager → AE/AM/CSM/BDR/SE), territories, quotas, ramp, performance multipliers, ~15% inactive reps |
| `products` | `01t` | 100 restaurant SaaS/FinTech/Hardware/PS products across 6 pillars × families × subfamilies |
| `accounts` | `001` | ~8,000 restaurants & multi-unit groups with `parent_account_id` franchise hierarchy, `segment`, `cuisine_type`, `location_count`, `estimated_annual_gmv` |
| `contacts` | `003` | ~22,000 contacts (Owners, GMs, VP Ops, CFOs, IT Directors) with buying roles |
| `leads` | `00Q` | ~52,000 leads calibrated to channel funnel benchmarks (Lead → MQL → SQL → Converted → Won) |
| `opportunities` | `006` | ~23,000 New Business, Expansion, and Renewal opps across FY24–FY26 + open pipeline through 1H 2027 |
| `opportunity_line_items` | `00k` | ~45,000 line items splitting `new_arr`, `expansion_arr`, `renewal_arr`, `total_arr`, and `one_time_amount` |
| `opportunity_line_item_history` | `a0H` | SCD Type 2 event log (`valid_from`, `valid_to`, `change_type`) tracking Stage, CloseDate, Push Count, and ARR changes |
| `quotes` | `a0Q` | Salesforce CPQ quotes (`is_primary`, version history, status, discounts) including realistic missing-quote/primary defects |
| `quote_lines` | `a0L` | CPQ quote line items with prorate multipliers and versioned pricing |
| `contracts` | `800` | Legacy + Closed-Won contracts tracking term, auto-renew, uplift, and renewal chain (`previous_contract_id`, `renewal_opportunity_id`) |
| `subscriptions` | `a0S` | Recurring revenue ledger linked to Contracts, Accounts, Products, and Originating OLIs |

---

## Pre-Built DuckDB RevOps Views & Macros

Connect directly to `data/synthetic_crm.duckdb` in DuckDB CLI, Python, Hex, Evidence, Metabase, or Tableau:

```sql
-- 1. Executive Monthly ARR Rollforward
SELECT * FROM vw_arr_monthly_waterfall;

-- 2. SaaS ARR Cohort Layer Cake
SELECT * FROM vw_arr_cohort_layer_cake;

-- 3. Trailing 12M & 24M GRR / NRR by Segment + Parameterized Account x Pillar LTM Bridge
SELECT * FROM vw_retention_trailing;
SELECT * FROM ltm_arr_bridge_summary(DATE '2025-11-30', DATE '2026-11-30');
SELECT * FROM ltm_arr_bridge_account_pillar(DATE '2025-11-30', DATE '2026-11-30') LIMIT 25;

-- 4. Pipeline Inspection Bridge (penny-accurate for ANY period & observation window)
SELECT * FROM pipeline_bridge(DATE '2026-10-01', DATE '2026-12-31', DATE '2026-10-01', DATE '2026-12-05');

-- 5. Monthly Bookings Metric Decomposition (Volume vs Win Rate vs ASP)
SELECT * FROM vw_bookings_monthly_decomposition;

-- 6. Pipeline Velocity by Quarter & Segment
SELECT * FROM vw_pipeline_velocity;

-- 7. Funnel Conversion by Lead Source
SELECT * FROM vw_funnel_conversion;

-- 8. Whitespace (Cross-Sell TAM) & Greenfield TAM
SELECT product_pillar, whitespace_status, COUNT(*) AS pairs, ROUND(SUM(estimated_arr_potential), 0) AS arr_tam
FROM vw_account_whitespace
GROUP BY 1, 2;

SELECT segment, has_active_opportunity, COUNT(*) AS prospects, ROUND(SUM(estimated_greenfield_arr), 0) AS tam
FROM vw_greenfield_tam
GROUP BY 1, 2;

-- 9. Open Pipeline CRM Hygiene Audit
SELECT * FROM vw_crm_hygiene_audit WHERE flag_past_due_close_date OR flag_excessive_pushes;
```

---

## Configuration

All simulation parameters (random seed, date anchors, segment win rates/cycles/churn, and CRM hygiene defect rates) live in `config/default.yaml`. Passing the same `seed` produces identical datasets every run.

---

## Loading into a Free Salesforce Developer Edition Org (`simple-salesforce` SOQL Demo)

Free Salesforce Developer Edition orgs cap Data Storage at **5 MB (~2,560 records)** and **2 User licenses**. Use the built-in Salesforce pipeline to extract a referentially-intact **~2,000-row (~3.9 MB)** slice, load it in ~20 Composite API calls via `simple-salesforce`, and run a live SOQL demo:

```bash
# Install simple-salesforce extra
uv sync --extra salesforce

# Export Dev-Edition-sized CSVs + manifest.json (no Salesforce login required)
uv run synthetic-crm sf-export

# Authenticate via Salesforce CLI (MFA-friendly) and load directly into your Dev org
sf org login web --alias my-dev
uv run synthetic-crm sf-load --target-org my-dev --dry-run
uv run synthetic-crm sf-load --target-org my-dev

# Run the curated simple-salesforce SOQL showcase
uv run synthetic-crm sf-demo --target-org my-dev

# Roll back / delete all records created by the last load anytime
uv run synthetic-crm sf-clean --target-org my-dev
```

See `salesforce/README.md` for optional SFDX custom field deployment (`ARR`, `Segment__c`, `Push_Count__c`, `Synthetic_Id__c`) and environment-variable auth options.
