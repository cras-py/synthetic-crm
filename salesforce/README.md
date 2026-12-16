# Loading `synthetic-crm` into a Free Salesforce Developer Edition Org

This directory contains everything needed to load a **referentially-intact, storage-safe slice** of `synthetic_crm.duckdb` into a **free Salesforce Developer Edition org** and demo running **SOQL in `simple-salesforce`**.

---

## Developer Edition Limits Handled Automatically

| Limit | Free Dev Edition Cap | How `synthetic-crm` Handles It |
|---|---|---|
| **Data Storage** | **5 MB** (~2 KB/record ≈ 2,560 rows total, incl. pre-seeded sample data) | Default `dev-edition` profile slices a stratified, referentially-intact subset capped at **2,000 rows (~3.9 MB)**, leaving ~560 rows of headroom. Pre-flight check also inspects live `sf.limits()["DataStorageMB"]`. |
| **User Licenses** | **2 Salesforce Users** | All synthetic `owner_id`s map to your Dev org user; original rep names are preserved in `Description` and `Synthetic_Owner_Name__c`. |
| **Standard Price Book** | Required for `OpportunityLineItem` | Automatically queries `Pricebook2 WHERE IsStandard = true`, reuses/creates `Product2` + `PricebookEntry`, and populates `Quantity` + `TotalPrice` so `Opportunity.Amount` matches `amount_tcv` to the penny. |
| **Opportunity Stages & Lead Status** | Built-in picklists drive `IsClosed` / `IsWon` | Maps `1-Prospecting`..`6-Closed Won` to built-in Dev Edition stages (`Prospecting`..`Closed Won`/`Closed Lost`) so SOQL `WHERE IsWon = true` and `WHERE IsClosed = false` work out of the box. |
| **Account Hierarchy** | `ParentId` requires existing parent | Keeps parent + child franchise trees intact and loads `Account` in 2 passes (insert, then `PATCH ParentId`). |
| **Daily API Requests** | **15,000 / 24h** | Uses Composite SObject Collections API (200 rows/request) — a full 2,000-row load takes **~20 API calls** (~0.1% of daily quota). |

---

## Fast Path: Zero-Setup Load + `simple-salesforce` SOQL Demo

Works on a **brand-new untouched Developer Edition org** (uses 100% standard Salesforce fields automatically):

### 1. Install the `salesforce` extra (`simple-salesforce`)
```bash
uv sync --extra salesforce
```

### 2. Authenticate your Free Developer Edition org
**Option A — Salesforce CLI (recommended; works with MFA, no security token needed):**
```bash
sf org login web --alias my-dev
```

**Option B — Environment variables (if not using Salesforce CLI):**
```bash
# Direct access token:
export SF_INSTANCE_URL="https://your-domain.develop.my.salesforce.com"
export SF_ACCESS_TOKEN="00D..."

# OR legacy username + password + security token:
export SF_USERNAME="you@example.com"
export SF_PASSWORD="your-password"
export SF_SECURITY_TOKEN="your-token"
```

### 3. Dry-run & Load
```bash
# Preview live org storage headroom and field detection without writing anything
uv run synthetic-crm sf-load --target-org my-dev --dry-run

# Load ~2,000 rows in dependency order (~5 seconds, ~20 API calls)
uv run synthetic-crm sf-load --target-org my-dev
```

### 4. Demo SOQL in `simple-salesforce` & Curate Executive PDF + Excel Deliverables
```bash
# Run all 7 standard RevOps SOQL queries (plus 2 bonus ARR queries if custom fields are deployed)
uv run synthetic-crm sf-demo --target-org my-dev

# Chain live SOQL + Python RevOps analytics and curate TableStack PDF + 7-tab Excel (.xlsx)
uv run synthetic-crm sf-report --target-org my-dev
# (or run the standalone script: uv run python examples/run_revops_pack.py --target-org my-dev)
```

### Interactive Educational Notebooks (`notebooks/`)
Three pre-executed Jupyter notebooks walk progressively through combining SOQL and Python (`simple-salesforce` + `pandas`):
1. `notebooks/01_soql_foundations_and_arr_analytics.ipynb` — Server-side `GROUP BY`, granular `query_all()`, ARR composition, zero-variance TCV tie-out, and multi-hop `OpportunityLineItem -> Product2` attach rates.
2. `notebooks/02_pipeline_velocity_and_hygiene_risk.ipynb` — Chaining closed-deal win rates & ASP with open pipeline to compute Pipeline Velocity (`Opps × Win Rate × ASP / Cycle`), What-If Sensitivity Levers, and CRM Hygiene Risk scoring.
3. `notebooks/03_whitespace_franchise_and_exec_pack.ipynb` — Parent-to-child nested subqueries (`Contacts`, `Contracts`), self-join franchise rollups (`ParentId`), `Account × Pillar` Cross-Sell Whitespace TAM, and publishing PDF + XLSX executive packs.

### 5. Clean Reset Anytime
Every `sf-load` writes `data/salesforce_export/sf_load_receipt.json`. To delete only the records created by that load (without touching pre-seeded org records):
```bash
uv run synthetic-crm sf-clean --target-org my-dev
```

---

## Optional: Deploy RevOps Custom Fields (`ARR`, `Segment`, `Push Count`, `External IDs`)

If you want to run SOQL over `New_ARR__c`, `Expansion_ARR__c`, `Renewal_ARR__c`, `Total_ARR__c`, `Segment__c`, `Cuisine_Type__c`, `Push_Count__c`, and `Synthetic_Id__c`:

```bash
# 1. Deploy custom fields + Synthetic_CRM_Admin permission set
sf project deploy start --source-dir salesforce/force-app --target-org my-dev

# 2. Assign the Permission Set to your user so fields are queryable in SOQL
sf org assign permset --name Synthetic_CRM_Admin --target-org my-dev

# 3. Load data (loader automatically detects the deployed custom fields via describe())
uv run synthetic-crm sf-load --target-org my-dev

# 4. Re-run the SOQL demo — now includes Segment x ARR and Push_Count__c hygiene queries!
uv run synthetic-crm sf-demo --target-org my-dev
```

---

## Optional: CSV-Only Export (Data Loader / Inspector Reloaded / Scratch Orgs)

```bash
# Export Dev-Edition-sized CSVs + manifest.json to data/salesforce_export/
uv run synthetic-crm sf-export

# Tighter budget if your Dev org already has data in it (1,200 rows / ~2.3 MB)
uv run synthetic-crm sf-export --profile dev-edition-tight

# Larger Scratch Org (200 MB storage => 25,000 rows / ~48.8 MB)
uv run synthetic-crm sf-export --profile scratch-org
```
