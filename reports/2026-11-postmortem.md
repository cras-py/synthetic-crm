![TableStack Logo](../brand/assets/tablestack-logo.svg)

# TableStack — November 2026 Monthly RevOps Postmortem

> **Reporting Period:** `2026-11-01` – `2026-11-30` · **LTM Window:** `2025-11-30` → `2026-11-30` · **DB Snapshot:** `2026-12-05` · **Reconciliation:** `✓ PASS ($0.00)`

---

## 1. Executive Scorecard

| Ending ARR | Monthly Bookings (New + Exp) | LTM GRR (Pillar) | LTM NRR (Pillar) | Active Logos | Avg ARR / Logo |
|---:|---:|---:|---:|---:|---:|
| **$491.42M** (+16.1% YoY / +1.52% MoM) | **$9.80M** (+32.4% MoM) | **92.79%** | **102.50%** | **4,662** | **$105.4K** |

**What Worked:**
- Ending ARR hit $491.42M (+16.1% YoY, +1.52% MoM) across 4,662 active accounts.
- November 2026 Bookings surged +$2.40M (+32.4% MoM) to $9.80M, anchored by Enterprise (13 -> 20 wins).
- Add-on pillars delivered 113%-118% NRR, led by Back-of-House & Ops (118.2% NRR) and strong Next-Quarter pipe ($121.66M).

**Watch Items & Risks:**
- Win rates fell in both Mid-Market (39.8% -> 35.6%) and SMB (35.6% -> 30.8%), masked at the headline level by Enterprise mix.
- $15.50M of Q4 pipeline slipped out of quarter while top-of-funnel leads dropped -11.0% MoM (1,792 -> 1,594).
- CRM hygiene drag: 33.0% missing/stale next steps, 12.6% pushed >=3x, and 27.6% missing a primary CPQ quote.

> **CRO Bottom Line ("So What?"):** Bookings jumped +$2.40M (+32.4% MoM) even though we closed 6 fewer total deals (138 -> 132). Why? Enterprise carried the month (+$1.83M), pulling blended ASP up +$20.6K (+$19.1K from upmarket mix shift alone). The warning sign underneath the headline: BOTH Mid-Market (-4.2 pts) and SMB (-4.8 pts) lost win rate — we cannot rely on Enterprise volume spikes alone to hit Q4.

---

## 2. MoM Bookings Metric Decomposition (October 2026 → November 2026)

> **How to Read This Table:** Bookings = Closed Opps x Win Rate x ASP. The three effect columns isolate each lever's exact dollar contribution to the MoM change using Shapley attribution, so Opp Volume + Win Rate + ASP always sums exactly to MoM Delta ($0.00 error).

| Segment | October 2026 | November 2026 | MoM Delta | Opp Vol Effect | Win Rate Effect | ASP Effect | Deals | Win Rate | ASP |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Enterprise** | $4,413,382 | $6,247,798 | **+$1,834,416** | +$1,179,840 | +$1,098,355 | -$443,779 | 13 → 20 | 36.1% → 44.4% | $339.5K → $312.4K |
| **Mid-Market** | $2,212,930 | $2,769,414 | **+$556,485** | +$338,418 | -$279,722 | +$497,789 | 41 → 42 | 39.8% → 35.6% | $54.0K → $65.9K |
| **SMB** | $778,777 | $786,030 | **+$7,253** | -$30,571 | -$112,790 | +$150,614 | 84 → 70 | 35.6% → 30.8% | $9.3K → $11.2K |
| **Total** | **$7,405,088** | **$9,803,242** | **+$2,398,154** | **+$1,487,687** | **+$705,843** | **+$204,624** | **138 → 132** | **36.8% → 33.8%** | **$53.7K → $74.3K** |

### Plain-English Segment Breakdown & "So What?"
- **Enterprise (+$1.83M):** Enterprise bookings grew +$1.83M ($4.41M -> $6.25M). Closed opps moved 36 -> 45 (+$1.18M), win rate moved 36.1% -> 44.4% (+$1.10M), and ASP moved $339.5K -> $312.4K (-$443.8K). Won mix: New Biz 3 -> 8, Expansion 10 -> 12; avg discount 18.9% -> 20.5%. **So What:** Strong deal conversion (13 -> 20 wins), but discounting widened 18.9% -> 20.5%, costing $443.8K in ASP. Close the loop: Deal Desk to review every >20% ENT discount before quarter-end.
- **Mid-Market (+$556.5K):** Mid-Market bookings grew +$556.5K ($2.21M -> $2.77M). Closed opps moved 103 -> 118 (+$338.4K), win rate moved 39.8% -> 35.6% (-$279.7K), and ASP moved $54.0K -> $65.9K (+$497.8K). Won mix: New Biz 15 -> 16, Expansion 26 -> 26; avg discount 11.8% -> 14.1%. **So What:** Reps had MORE at-bats (103 -> 118 opps) and larger deal sizes ($54.0K -> $65.9K), but win rate dropped -4.2 pts (-$279.7K). Close the loop: Audit Nov Mid-Market Closed-Lost reasons (price vs. competitor vs. no-decision).
- **SMB (+$7.3K):** SMB bookings grew +$7.3K ($778.8K -> $786.0K). Closed opps moved 236 -> 227 (-$30.6K), win rate moved 35.6% -> 30.8% (-$112.8K), and ASP moved $9.3K -> $11.2K (+$150.6K). Won mix: New Biz 40 -> 38, Expansion 44 -> 32; avg discount 8.9% -> 7.9%. **So What:** SMB stayed flat only because higher ASP ($9.3K -> $11.2K, tighter discounting 8.9% -> 7.9%) masked a -14 deal drop (35.6% -> 30.8% win rate). Close the loop: Diagnose why SMB conversion dipped despite steady opp volume — check BDR lead quality & speed-to-lead.
- **Blended ASP Mix vs. Rate:** Blended ASP moved **$53.7K → $74.3K** (+$20.6K): **+$19.1K** from segment mix shift and **+$1.5K** from within-segment rate changes.

---

## 3. LTM ARR & Retention Bridge — Account × Product Pillar Grain (2025-11-30 → 2026-11-30)

```text
                     0M       110M      220M      330M      440M     550M
                     ├─────────┼─────────┼─────────┼─────────┼─────────┤
Prior ARR           │██████████████████████████████████████            │ $423.08M
Logo Churn          │                                    ░░            │  -25.52M  (-6.0%)
Product Churn       │                                    ░             │   -0.74M  (-0.2%)
Downsell            │                                    ░             │   -4.23M  (-1.0%)
= Retained (GRR)    │████████████████████████████████████              │ $392.58M  [GRR 92.79%]
Cross-sell          │                                    ▓             │   +4.30M  (+1.0%)
Upsell              │                                    ▓▓▓           │  +36.75M  (+8.7%)
= Net Ret. (NRR)    │███████████████████████████████████████           │ $433.64M  [NRR 102.50%]
New Logos           │                                       ▓▓▓▓▓▓     │  +57.78M  (+13.7%)
Ending ARR          │█████████████████████████████████████████████     │ $491.42M  [+16.2% YoY]
```

| Pillar / Grain | Prior ARR | Logo Churn | Product Churn | Downsell | GRR | Cross-sell | Upsell | NRR | New Logos | Ending ARR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Back-of-House & Ops | $6,990,312 | -$368,000 | -$132,100 | -$86,066 | 91.61% | +$1,469,815 | +$389,712 | 118.22% | +$930,862 | $9,194,536 |
| Digital Ordering & Guest | $6,865,573 | -$387,265 | -$248,386 | -$76,613 | 89.63% | +$1,276,183 | +$417,918 | 114.30% | +$834,398 | $8,681,808 |
| Team & Payroll | $4,919,494 | -$178,411 | -$156,124 | -$45,942 | 92.27% | +$914,152 | +$211,729 | 115.15% | +$796,805 | $6,461,702 |
| Payments & FinTech | $280,604,302 | -$18,004,684 | $0 | -$2,708,645 | 92.62% | +$55,127 | +$24,682,167 | 101.43% | +$38,364,089 | $322,992,357 |
| Analytics, API & Services | $3,667,833 | -$50,972 | -$201,346 | -$73,089 | 91.13% | +$583,844 | +$221,314 | 113.08% | +$650,555 | $4,798,139 |
| Core POS & Hardware | $120,029,086 | -$6,535,332 | $0 | -$1,239,176 | 93.52% | $0 | +$10,829,432 | 102.55% | +$16,206,439 | $139,290,450 |
| **TOTAL (Account x Pillar Grain)** | $423,076,600 | -$25,524,663 | -$737,956 | -$4,229,531 | **92.79%** | +$4,299,121 | +$36,752,273 | **102.50%** | +$57,783,148 | **$491,418,992** |
| **TOTAL (Account Grain)** | $423,076,600 | -$25,524,663 | $0 | -$4,264,244 | **92.96%** | $0 | +$40,348,151 | **102.50%** | +$57,783,148 | **$491,418,992** |

> **So What?:** Headline Account GRR (92.96%) hides $738.0K of non-core pillar churn (true Account x Pillar GRR is 92.79%, a 0.17 pt spread). Core POS (93.5% GRR) and Payments (92.6% GRR) remain rock-solid, while Digital Ordering & Guest has the steepest churn (89.6% GRR, -$248.4K product churn). Conversely, Back-of-House & Ops (118.2% NRR) proves strong cross-sell pull. So What: Pair 90-day pre-renewal adoption health checks on Digital Ordering & Guest with targeted cross-sell campaigns into single-pillar POS accounts.

---

## 4. Pipeline Inspection & Velocity (`2026-10-01..2026-12-31`)

### In-Quarter Pipeline Bridge (`October 2026-End` → `2026-11-30` | Tie-Out Diff: `$0.00`)

| Movement Bucket | ARR |
|---|---:|
| `01_beginning_open_pipeline` | **$130,314,771** |
| `02_new_pipeline_created` | +$6,281,953 |
| `03_pulled_in_from_future` | +$2,409,429 |
| `04_pushed_in_from_prior` | +$401,326 |
| `05_value_expanded` | +$577,667 |
| `06_value_contracted` | -$913,822 |
| `07_pushed_out_to_future` | -$15,502,161 |
| `08_pulled_earlier` | $0 |
| `09_closed_won` | -$24,805,085 |
| `10_closed_lost` | -$21,954,134 |
| `11_ending_open_pipeline` | **$76,809,944** |

### Trailing 90-Day Pipeline Velocity (New Business + Expansion)

| Segment | Won / Closed (90d) | Win Rate | ASP | Avg Cycle | Velocity / Day |
|---|---:|---:|---:|---:|---:|
| **Enterprise** | 69 / 148 | 46.6% | $283,341 | 129.6d | **$150,860/day** |
| **Mid-Market** | 167 / 351 | 47.6% | $57,919 | 68.1d | **$141,954/day** |
| **SMB** | 259 / 716 | 36.2% | $10,195 | 39.3d | **$67,194/day** |

> **So What?:** During November 2026, in-quarter open pipeline burned down from $130.31M to $76.81M: $24.81M closed won vs. $21.95M lost, while $15.50M slipped out of quarter (11.9% of starting pipe). Entering the final month of the quarter, $27.23M of New+Exp pipeline remains in-quarter alongside $121.66M for Next Quarter. So What: Slippage ($15.50M) is nearly 2.5x new in-quarter pipe gen ($6.28M) — Sales Managers must lock commit inspection on the remaining 654 in-quarter opps immediately.

---

## 5. Top-of-Funnel Conversion (October 2026 vs November 2026)

| Lead Source | October 2026 Leads | November 2026 Leads | MQLs | Converted Opps | Lead → MQL | MQL → Opp |
|---|---:|---:|---:|---:|---:|---:|
| Inbound Demo | 383 | **313** | 132 | 18 | 42.2% | 13.6% |
| Outbound BDR | 295 | **284** | 60 | 22 | 21.1% | 36.7% |
| Organic Search | 254 | **220** | 88 | 13 | 40.0% | 14.8% |
| Paid Search | 258 | **193** | 66 | 12 | 34.2% | 18.2% |
| Trade Show (NRA) | 193 | **193** | 49 | 10 | 25.4% | 20.4% |
| Partner / Referral | 186 | **176** | 78 | 10 | 44.3% | 12.8% |
| Webinar / Content | 126 | **126** | 40 | 6 | 31.7% | 15.0% |
| (Missing) | 97 | **89** | 20 | 5 | 22.5% | 25.0% |

---

## 6. CRM Hygiene Watchlist (Live Open Pipeline: 1,822 Opps · $244.75M)

- **Past-Due Close Dates:** `8.9%` (162 open opps)
- **Missing / Stale Next Steps:** `33.0%`
- **Excessive Close-Date Pushes (`>= 3`):** `12.6%` (230 zombie opps)
- **Stage 2 Discovery With No Quote:** `48.2%`
- **Missing Primary Quote (All Open):** `27.6%`
- **Quote ↔ OLI Sync Drift:** `3.0%` | **Inactive Owners:** `4.3%`

> **So What?:** Lead volume dipped -11.0% MoM (1,792 -> 1,594), led by Inbound Demo and Paid Search contraction — this will hit Q1 SMB/MM pipeline in 30-60 days unless Marketing replenishes top-of-funnel in December. Bright spot: Outbound BDR converted MQL -> Opp at 36.7%. Hygiene risk: 162 past-due opps (8.9%) and 230 zombie deals (Push >= 3, 12.6%) inflate open coverage and distort forecast commit.

---

## 7. Prioritized Close-the-Loop Action Plan

| Priority | Owner | Focus Area | Action Item & Close-the-Loop Question |
|---|---|---|---|
| **P1** | RVP Sales — SMB & MM | Close Loop: Win-Rate Drop | CRM shows win rates fell in SMB (-4.8 pts) and MM (-4.2 pts) but does not capture call-level objection shifts. Run Gong/loss-reason review on 25 Nov losses by Dec 12 and gate Stage 4 on mutual action plans. |
| **P1** | VP Customer Success | Stem Digital Ordering & Guest Churn | Investigate root cause of $248.4K product churn in Digital Ordering & Guest (89.6% GRR); launch 90-day pre-renewal adoption audits on Q1 renewals carrying this pillar. |
| **P1** | VP Revenue Operations | Slippage & Zombie Purge | Purge/re-qualify 162 past-due opps and 230 deals with >=3 close-date pushes before Q4 commit lock; require an active primary CPQ quote before Stage 4 (27.6% currently unlinked). |
| **P2** | Deal Desk & VP Marketing | ENT Discounts & Q1 Pipe Refill | Review Enterprise discounts >20% (avg rose 18.9% -> 20.5%, costing $443.8K ASP) and close the loop with Marketing on the -11.0% MoM Inbound/Paid lead dip to protect Q1 SMB/MM pipeline. |

---
*TableStack Revenue Operations · Executive Intelligence · Source: `synthetic_crm.duckdb` · Tie-Outs: Bookings `$0.00` | LTM `$0.00` | Pipeline `$0.00`*
