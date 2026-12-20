# Extraction log

Audit trail for every KPI in `catalog/kpis/`: what was extracted, from where, how it
was verified, and what was corrected along the way. This log deliberately contains
no figures. Values live in `reconcile/results/` and are referenced by variant id.

- **Extractor:** Claude Code (Claude Opus 5.5), working in this repo, 2026-12-20.
- **Reviewer:** none yet. Every entry is `draft - not stakeholder reviewed`.
- **Source snapshot:** delivery-performance-pipeline@`3812a8c`, plus the four SIMULATED
  reports in `sources/simulated_legacy/` (written in the same session).

## Verification methods used

| Code | Method | What it proves | What it does not prove |
|---|---|---|---|
| **RERUN** | Re-ran the logic in DuckDB and compared it with the legacy system's own output (`reconcile/results/legacy_crosscheck.csv`: legacy SQLite build + `findings.json`) | The extraction reproduces what the legacy report actually produced | That the legacy logic is *right* |
| **XCHK** | Cross-checked against a second report that computes the same KPI | Whether the reports agree (and if not, the conflict is registered) | Which report is right. That is the owner's call |
| **READ** | Read by hand: compared the cited lines with the catalog formula | The catalog says what the code says | Runtime behaviour (engine quirks, NULL handling, filter context) |

**Why some items stay `pending human review`:**
1. **SIMULATED sources:** the agent wrote both the report and its DuckDB translation,
   so agreement between them is circular. A human must read the T-SQL and the translation side by side.
2. **T-SQL was never run on SQL Server**, and **DAX was never run in Power BI**. Engine
   semantics (`DATEDIFF`, `DATEADD` week buckets, DAX filter context) were translated from
   documentation (`reconcile/TRANSLATIONS.md`), not observed.
3. **Constructed comparisons:** where a variant applies one report's definition to
   another's statistic (KPI-008 `legacy_definition`), the construction itself needs review.

`agent-verified` means every *calculating* source is either RERUN-matched or a one-line
aggregate of an already RERUN-matched fact column (READ). It does not mean endorsed.

## Corrections made during extraction

| # | Where | What was wrong | Correction | Found by |
|---|---|---|---|---|
| 1 | `conflicts.yaml` C-01 | The draft said the population gap was "the 51 orders quality.py rejects". The Ops filter also drops undelivered rows, so only the transit > 120-day rejects are in Ops but not legacy | Replaced with `{ndiff:...}`, which the build fills from the variants' row counts | Comparing `n` of `legacy_views` vs `ops_simulated` |
| 2 | `conflicts.yaml` C-07 | Hand-typed "about 7%" for the late share | Replaced with a placeholder filled from `KPI-003/legacy_views` | Self-review against the "no hand-typed figures" rule |
| 3 | `conflicts.yaml` C-05 | Claimed overdue undelivered orders were "a large share" of the CS late count, with no measurement | Added variant `KPI-004/diag_cs_delivered_late_part`. The text now states the measured split | Ad-hoc DuckDB query, then made permanent as a variant |
| 4 | `conflicts.yaml` C-09 | Said purchase-vs-approval start explained "most" of the gap. The diagnostic shows it explains all of it | Wording changed to match the diagnostic | Reading the generated register |
| 5 | `conflicts.yaml` C-02 | Claimed the legacy README's headline came from the filtered figure, which can't be proven from the code | Removed. The text now says both versions round to the same one-decimal value | Self-review |
| 6 | `conflicts.yaml` C-17 | Draft reasoning referred to the wrong review bucket | Rewritten to cite the bucket same-day deliveries fall in, with the detail file | Self-review |
| 7 | `reconcile/reconcile.py` | Parallel DuckDB aggregation changed the last digits of floats between runs, so regenerated files differed | `SET threads = 1`. Sub-tolerance cross-check differences are printed as `<1e-9` | Running reconcile twice and diffing `results/` |
| 8 | `01_fact_shipment.sql` | Risk caught up front: DuckDB reads zip prefixes as VARCHAR, pandas as int, so a naive join would miss leading-zero prefixes | Both sides cast to INTEGER | RERUN: `missing_location` count matches legacy |
| 9 | `KPI-002` YAML | Line range written as `33-33` | Normalised to `33` | Reading the generated YAML |

## Per-KPI log

### KPI-001 Delivered shipment count
- **Extracted:** `COUNT(*)` over the fact table, `views.sql:53`. DAX `COUNTROWS`, `powerbi/README.md:31`. `findings.json` shipments, `report.py:73`. Population rule `transform.py:59` + `quality.py:23-32`.
- **Verified:** RERUN (fact order_id set and `vw_late_breakdown` shipments match exactly). XCHK across the three calculating sources: consistent. READ for DAX.
- **Corrections:** none.
- **Verification status:** `agent-verified`

### KPI-002 On-time delivery rate
- **Extracted:** `views.sql:11`, `:27`. DAX `powerbi/README.md:35`. `report.py:33,74`. Late flag `transform.py:84-85`. SIMULATED Ops `ops_weekly_delivery_report.sql:19-20`.
- **Verified:** RERUN for views and report.py (`vw_monthly_performance`, `findings.json on_time_rate`). XCHK legacy vs Ops gave conflict C-01; views vs report.py gave C-02. Diagnostic `diag_timestamp_on_legacy_population` separates date basis from population. READ for DAX and T-SQL.
- **Corrections:** #1, #5, #9.
- **Verification status:** `pending human review`. Check the T-SQL translation, and confirm DAX On-Time % with no slicer equals the views figure.

### KPI-003 Late delivery rate
- **Extracted:** `views.sql:42`. SIMULATED CS `customer_service_review_report.sql:40-45` (with `@as_of` at `:12`).
- **Verified:** RERUN for views (`vw_seller_performance late_rate`, all sellers). XCHK gave C-03. READ for T-SQL.
- **Corrections:** none.
- **Verification status:** `pending human review`. The `@as_of` choice (last purchase timestamp) is the agent's. A human should confirm it is a sensible "today" for a snapshot.

### KPI-004 Late shipment count
- **Extracted:** DAX `powerbi/README.md:33`. `views.sql:52-53`. SIMULATED Ops `:17-18`, `:30-35`. SIMULATED CS `:35-38`.
- **Verified:** RERUN for the views late group count. XCHK gave C-04 and C-05. Diagnostic `diag_cs_delivered_late_part`. READ for DAX and T-SQL.
- **Corrections:** #3.
- **Verification status:** `pending human review`

### KPI-005 Average delivery days
- **Extracted:** `transform.py:79`. `views.sql:13`, `:29`. DAX `:39`. SIMULATED Ops `:21`.
- **Verified:** RERUN for views (`avg_transit_days` per month and route). XCHK gave C-06, with diagnostic `diag_datediff_on_legacy_population`. READ for DAX and T-SQL.
- **Corrections:** none.
- **Verification status:** `pending human review`. Confirm the `DATEDIFF(day)` → `date_diff` on DATE casts mapping on a real SQL Server.

### KPI-006 Average promised delivery days
- **Extracted:** `transform.py:78`. `views.sql:12`, `:56`. DAX `:37`. `report.py:79`.
- **Verified:** RERUN for views and report.py (`findings.json avg_promised_days` matches the mean-of-two-means reproduction). XCHK gave C-07, a conflict inside the real legacy code. READ for DAX.
- **Corrections:** #2.
- **Verification status:** `agent-verified`

### KPI-007 Promise buffer days
- **Extracted:** DAX `powerbi/README.md:41` only.
- **Verified:** READ only. The DuckDB value (`KPI-007/legacy_dax`) is built from two RERUN-matched columns, but the DAX itself was never executed.
- **Corrections:** none.
- **Verification status:** `pending human review`. Open the Power BI model and compare the card value with `variants.csv`.

### KPI-008 Delay days (late shipments)
- **Extracted:** `transform.py:84-85`. Buckets `views.sql:64-68`. SIMULATED Ops `:30-35`.
- **Verified:** RERUN for the `days_late` buckets (`vw_review_by_lateness shipments`). XCHK gave C-08. READ for T-SQL.
- **Corrections:** none.
- **Verification status:** `pending human review`. The `legacy_definition` variant is a constructed comparison, because legacy never averages `days_late`. Confirm the construction is fair.

### KPI-009 Average seller handling days (carrier handoff time)
- **Extracted:** `transform.py:80`. Null rules `quality.py:35-40`. `views.sql:43`, `:54`. DAX `:43`. SIMULATED Ops `:22`.
- **Verified:** RERUN (`avg_handling_days` per seller and per outcome; `findings.json` late/on-time handling). XCHK gave C-09, with diagnostic `diag_purchase_start_on_legacy_population`. READ for DAX and T-SQL.
- **Corrections:** #4.
- **Verification status:** `pending human review`

### KPI-010 Average last-mile days
- **Extracted:** `transform.py:81`. `views.sql:44`, `:55`. DAX `:45`.
- **Verified:** RERUN (`avg_last_mile_days` per seller and per outcome; `findings.json`). XCHK views vs DAX: same column, consistent. READ for DAX.
- **Corrections:** none.
- **Verification status:** `agent-verified`

### KPI-011 Seller dispatch SLA rate
- **Extracted:** SIMULATED Ops `ops_weekly_delivery_report.sql:42-46` only.
- **Verified:** READ only. There is no second source, and the source is agent-written.
- **Corrections:** none.
- **Verification status:** `pending human review`. Check the grain choice (order-level handoff date judged per item).

### KPI-012 Freight cost per kg
- **Extracted:** `views.sql:31`. DAX `:47`.
- **Verified:** RERUN (`freight_per_kg`, all routes). XCHK views vs DAX: same formula, consistent. READ for DAX.
- **Corrections:** none.
- **Verification status:** `agent-verified`

### KPI-013 Freight ratio
- **Extracted:** SIMULATED Finance `:18`. SIMULATED Sales `:26`.
- **Verified:** XCHK gave C-10, with diagnostic `diag_sales_formula_on_finance_population`. READ for T-SQL. No RERUN is possible (no legacy output).
- **Corrections:** none.
- **Verification status:** `pending human review`

### KPI-014 Freight total
- **Extracted:** `views.sql:14`.
- **Verified:** RERUN (`vw_monthly_performance freight_total`, all months).
- **Corrections:** none.
- **Verification status:** `agent-verified`

### KPI-015 Gross merchandise value (GMV)
- **Extracted:** SIMULATED Finance `:16`. SIMULATED Sales `:24`. Checked that the real legacy source has `price_total` in the fact table but never aggregates it, so no real GMV KPI exists.
- **Verified:** XCHK gave C-11, with diagnostic `diag_price_only_on_finance_population`. READ for T-SQL.
- **Corrections:** none.
- **Verification status:** `pending human review`

### KPI-016 Average order value (AOV)
- **Extracted:** SIMULATED Finance `:17`. SIMULATED Sales `:25`.
- **Verified:** XCHK gave C-12, with diagnostic `diag_order_grain_on_finance_population`. READ for T-SQL.
- **Corrections:** none.
- **Verification status:** `pending human review`

### KPI-017 Order volume
- **Extracted:** SIMULATED Sales `:15`. SIMULATED Finance `:15`. SIMULATED Ops `:51-53`.
- **Verified:** XCHK gave C-13 and C-14, with diagnostic `diag_max_monthly_shift_purchase_vs_approval` and `detail_order_volume_by_month.csv`. READ for T-SQL.
- **Corrections:** none.
- **Verification status:** `pending human review`

### KPI-018 Cancellation rate
- **Extracted:** SIMULATED Finance `:30`. SIMULATED CS `:50`.
- **Verified:** XCHK gave C-15. READ for T-SQL.
- **Corrections:** none.
- **Verification status:** `pending human review`. Whether 'unavailable' counts as a cancellation is a business decision. Flag it to the owner.

### KPI-019 Average review score
- **Extracted:** `transform.py:87-88`. DAX `:49`. SIMULATED CS `:17-18`.
- **Verified:** RERUN for the per-order review mean (`vw_review_by_lateness avg_review_score`, all buckets). XCHK gave C-16, with diagnostic `diag_review_rows_delivered_only`. READ for DAX and T-SQL.
- **Corrections:** none.
- **Verification status:** `pending human review`

### KPI-020 Review score by delivery lateness
- **Extracted:** `views.sql:61-81`. `report.py:87-88`. SIMULATED CS `:22-25`.
- **Verified:** RERUN (all five buckets; `findings.json review_early / review_8plus_late`). XCHK gave C-17. READ for T-SQL.
- **Corrections:** #6.
- **Verification status:** `pending human review`. The Late figure pools legacy buckets 3-5, which is a construction. Confirm pooling by shipment weight is how the owner would read it.

### KPI-021 Data-quality issues by rule
- **Extracted:** `views.sql:84-87`. Rules `quality.py:21-46`.
- **Verified:** RERUN (`vw_dq_summary`, every rule that fires).
- **Corrections:** #8.
- **Verification status:** `agent-verified`

## Your hand-verification checklist

Work through these before calling any `pending human review` entry verified. Then set
`verification_status` and add your name and date under the KPI above.

- [ ] Read each SIMULATED `.sql` next to its `@variant` block in `reconcile/sql/` and confirm the translation (items 1-2 above).
- [ ] Check `DATEDIFF(day)` and the `DATEADD(week, DATEDIFF(week, 0, x), 0)` mapping against Microsoft's documentation, or run both on SQL Server Express.
- [ ] Open the Power BI model (or rebuild it from `powerbi/README.md`) and compare the On-Time %, Late Shipments, Avg Review and Promise Buffer cards with `variants.csv`.
- [ ] Re-derive one conflict by hand end to end (suggested: C-07, which is small and inside the real code).
- [ ] Confirm the two constructed comparisons: KPI-008 `legacy_definition` and KPI-020 pooled buckets.
- [ ] Confirm the `@as_of` choice in the CS report.
