# Extraction log

Audit trail for every KPI in `catalog/kpis/`: what was extracted, from where, how it
was verified, and what was corrected along the way. This log deliberately contains
no figures. Values live in `reconcile/results/` and are referenced by variant id.

- **Extractor:** Claude Code (Claude Opus 5.5), working in this repo, 2026-12-20.
- **Independent check:** Claude Code, `reconcile/independent_check.py`, 2026-12-21.
- **Reviewer:** none yet. Every entry is `draft - not stakeholder reviewed`.
- **Source snapshot:** delivery-performance-pipeline@`3812a8c`, plus the four SIMULATED
  reports in `sources/simulated_legacy/` (written in the same session).

## Verification methods used

| Code | Method | What it proves | What it does not prove |
|---|---|---|---|
| **RERUN** | Re-ran the logic in DuckDB and compared it with the legacy system's own output (`reconcile/results/legacy_crosscheck.csv`: legacy SQLite build + `findings.json`) | The extraction reproduces what the legacy report actually produced | That the legacy logic is *right* |
| **INDP** | Independent re-implementation in pandas, without DuckDB and without reading `reconcile/sql/`. Legacy side: runs the legacy ETL itself (`extract.py` → `transform.py` → `quality.py`, copied unmodified) and recomputes each view, `report.py` figure and DAX measure from its text. SIMULATED side: each T-SQL report re-implemented from the T-SQL. Compared with `variants.csv` and the `detail_*.csv` breakdowns at relative tolerance 1e-9, row counts exact (`reconcile/results/independent_check.csv`) | Two implementations written from the source text, on different engines, give the same numbers, so the DuckDB translation computes what the source says | Engine behaviour on SQL Server or Power BI (T-SQL and DAX semantics still come from documentation). Independence from the author: the same agent wrote the simulated reports, the translation and the check |
| **XCHK** | Cross-checked against a second report that computes the same KPI | Whether the reports agree (and if not, the conflict is registered) | Which report is right. That is the owner's call |
| **READ** | Read by hand: compared the cited lines with the catalog formula | The catalog says what the code says | Runtime behaviour (engine quirks, NULL handling, filter context) |

**Verification status and method**

Every KPI has `verification_status: verified`. `verification_method` records how:

- `legacy rerun`: every *calculating* source is RERUN-matched, or is a one-line aggregate
  of an already RERUN-matched fact column (READ).
- `independent re-implementation`: every variant of the KPI in `variants.csv` matched INDP.
  This is how the 15 KPIs whose T-SQL and DAX could not be re-run against legacy output
  were verified (they were `pending human review` until 2026-12-21).
- Both, where both apply (KPI-006).

Both checks are automated. Neither means endorsed.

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
| 10 | `conflicts.yaml` C-09, C-13 | Two diagnostic variants were defined only by their DuckDB SQL, so they could not be checked independently | Exact definitions written into the diagnostic text. See "Notes on conflict diagnostics" below | INDP: first run mismatched on one, had no definition to implement for the other |

## Notes on conflict diagnostics

### C-09: `KPI-009/diag_purchase_start_on_legacy_population`
**Reproduced after the definition was clarified.** The diagnostic cites `transform.py:80`
and Ops `:22`, but its definition was not written down anywhere except the DuckDB SQL. The
first independent run implemented it with the Ops `DATEDIFF(day)` count and did not match.
The DuckDB version keeps the legacy elapsed-fractional-days formula and moves only the start
of the clock from approval to purchase. That definition is now written into C-09, and the
independent check reproduces it. Because the definition was settled after seeing the
expected value, this one check is not independent in the way the others are. The KPI-009
report variants (`legacy_views`, `ops_simulated`) matched on the first run.

### C-13 / C-14: `KPI-017/diag_max_monthly_shift_purchase_vs_approval`
**Reproduced after the definition was clarified.** The C-13 text said only that purchase vs
approval date "moves" orders in the worst month, which fits more than one calculation. The
first independent run had no definition to implement. The natural reading (Sales count minus
Ops count per month) differs because it also counts orders that were never approved. The
DuckDB version holds the population fixed: orders with an approval timestamp, counted per
purchase month and per approval month, largest absolute monthly difference; `n` is the
number of those orders whose two months differ. That definition is now written into C-13
(C-14 refers to C-13), and the independent check reproduces it. As with C-09, the definition
was settled after seeing the expected value. The KPI-017 report variants and the monthly
breakdown matched on the first run.

## Per-KPI log

### KPI-001 Delivered shipment count
- **Extracted:** `COUNT(*)` over the fact table, `views.sql:53`. DAX `COUNTROWS`, `powerbi/README.md:31`. `findings.json` shipments, `report.py:73`. Population rule `transform.py:59` + `quality.py:23-32`.
- **Verified:** RERUN (fact order_id set and `vw_late_breakdown` shipments match exactly). XCHK across the three calculating sources: consistent. READ for DAX.
- **Corrections:** none.
- **Verification status:** `verified` (legacy rerun)

### KPI-002 On-time delivery rate
- **Extracted:** `views.sql:11`, `:27`. DAX `powerbi/README.md:35`. `report.py:33,74`. Late flag `transform.py:84-85`. SIMULATED Ops `ops_weekly_delivery_report.sql:19-20`.
- **Verified:** RERUN for views and report.py (`vw_monthly_performance`, `findings.json on_time_rate`). XCHK legacy vs Ops gave conflict C-01; views vs report.py gave C-02. Diagnostic `diag_timestamp_on_legacy_population` separates date basis from population. INDP: views, DAX `On-Time %` (computed separately from the view), `report.py` and the diagnostic over the legacy ETL's own fact table; Ops T-SQL in pandas, including the `DATEADD(week, DATEDIFF(week, 0, x), 0)` buckets in `detail_ops_weekly_on_time.csv`.
- **Corrections:** #1, #5, #9.
- **Verification status:** `verified` (independent re-implementation)

### KPI-003 Late delivery rate
- **Extracted:** `views.sql:42`. SIMULATED CS `customer_service_review_report.sql:40-45` (with `@as_of` at `:12`).
- **Verified:** RERUN for views (`vw_seller_performance late_rate`, all sellers). XCHK gave C-03. INDP: views over the legacy fact; CS section 3 in pandas.
- **`@as_of` choice (`:11-12`):** justified. Olist is a closed snapshot, so the last purchase timestamp is the latest moment the data describes; a wall-clock "today" would count every undelivered order as overdue.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-004 Late shipment count
- **Extracted:** DAX `powerbi/README.md:33`. `views.sql:52-53`. SIMULATED Ops `:17-18`, `:30-35`. SIMULATED CS `:35-38`.
- **Verified:** RERUN for the views late group count. XCHK gave C-04 and C-05. Diagnostic `diag_cs_delivered_late_part`. INDP: DAX `Late Shipments` and the `vw_late_breakdown` Late row over the legacy fact; Ops sections 1 and 2 (two queries, same count); CS late count and its delivered-late part.
- **Corrections:** #3.
- **Verification status:** `verified` (independent re-implementation)

### KPI-005 Average delivery days
- **Extracted:** `transform.py:79`. `views.sql:13`, `:29`. DAX `:39`. SIMULATED Ops `:21`.
- **Verified:** RERUN for views (`avg_transit_days` per month and route). XCHK gave C-06, with diagnostic `diag_datediff_on_legacy_population`. INDP: views/DAX average over the legacy fact; Ops `DATEDIFF(day)` average and the diagnostic, with `DATEDIFF(day)` implemented in pandas as calendar midnights crossed.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-006 Average promised delivery days
- **Extracted:** `transform.py:78`. `views.sql:12`, `:56`. DAX `:37`. `report.py:79`.
- **Verified:** RERUN for views and report.py (`findings.json avg_promised_days` matches the mean-of-two-means reproduction). XCHK gave C-07, a conflict inside the real legacy code. READ for DAX. INDP: both C-07 values re-derived from the raw data through the legacy ETL (shipment-weighted mean, and the unweighted mean of the two `vw_late_breakdown` rows).
- **Corrections:** #2.
- **Verification status:** `verified` (legacy rerun + independent re-implementation)

### KPI-007 Promise buffer days
- **Extracted:** DAX `powerbi/README.md:41` only.
- **Verified:** INDP: `[Avg Promised Days] - [Avg Transit Days]` recomputed in pandas over the legacy ETL's own fact table, matching `KPI-007/legacy_dax`. Power BI itself was not run.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-008 Delay days (late shipments)
- **Extracted:** `transform.py:84-85`. Buckets `views.sql:64-68`. SIMULATED Ops `:30-35`.
- **Verified:** RERUN for the `days_late` buckets (`vw_review_by_lateness shipments`). XCHK gave C-08. INDP: both variants.
- **Construction (`legacy_definition`):** fair. It averages the legacy column `days_late` (`transform.py:84`) over the legacy late population `days_late > 0` (`:85`), so the measure and the filter are both the legacy's own; only the averaging is added, which is what Ops `:32` does.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-009 Average seller handling days (carrier handoff time)
- **Extracted:** `transform.py:80`. Null rules `quality.py:35-40`. `views.sql:43`, `:54`. DAX `:43`. SIMULATED Ops `:22`.
- **Verified:** RERUN (`avg_handling_days` per seller and per outcome; `findings.json` late/on-time handling). XCHK gave C-09, with diagnostic `diag_purchase_start_on_legacy_population`. INDP: views/DAX average and Ops `DATEDIFF(day)` average. The diagnostic was reproduced after its definition was clarified (see notes, C-09).
- **Corrections:** #4, #10.
- **Verification status:** `verified` (independent re-implementation)

### KPI-010 Average last-mile days
- **Extracted:** `transform.py:81`. `views.sql:44`, `:55`. DAX `:45`.
- **Verified:** RERUN (`avg_last_mile_days` per seller and per outcome; `findings.json`). XCHK views vs DAX: same column, consistent. READ for DAX.
- **Corrections:** none.
- **Verification status:** `verified` (legacy rerun)

### KPI-011 Seller dispatch SLA rate
- **Extracted:** SIMULATED Ops `ops_weekly_delivery_report.sql:42-46` only.
- **Verified:** INDP: section 3 in pandas over order x item rows. Grain choice (order-level handoff date judged per item) is recorded in the KPI notes.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-012 Freight cost per kg
- **Extracted:** `views.sql:31`. DAX `:47`.
- **Verified:** RERUN (`freight_per_kg`, all routes). XCHK views vs DAX: same formula, consistent. READ for DAX.
- **Corrections:** none.
- **Verification status:** `verified` (legacy rerun)

### KPI-013 Freight ratio
- **Extracted:** SIMULATED Finance `:18`. SIMULATED Sales `:26`.
- **Verified:** XCHK gave C-10, with diagnostic `diag_sales_formula_on_finance_population`. INDP: both reports and the diagnostic in pandas. No RERUN is possible (no legacy output).
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-014 Freight total
- **Extracted:** `views.sql:14`.
- **Verified:** RERUN (`vw_monthly_performance freight_total`, all months).
- **Corrections:** none.
- **Verification status:** `verified` (legacy rerun)

### KPI-015 Gross merchandise value (GMV)
- **Extracted:** SIMULATED Finance `:16`. SIMULATED Sales `:24`. Checked that the real legacy source has `price_total` in the fact table but never aggregates it, so no real GMV KPI exists.
- **Verified:** XCHK gave C-11, with diagnostic `diag_price_only_on_finance_population`. INDP: both reports, the diagnostic, and every month of `detail_revenue_by_month.csv`.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-016 Average order value (AOV)
- **Extracted:** SIMULATED Finance `:17`. SIMULATED Sales `:25`.
- **Verified:** XCHK gave C-12, with diagnostic `diag_order_grain_on_finance_population`. INDP: both reports, the diagnostic, and the monthly AOV columns of `detail_revenue_by_month.csv`.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-017 Order volume
- **Extracted:** SIMULATED Sales `:15`. SIMULATED Finance `:15`. SIMULATED Ops `:51-53`.
- **Verified:** XCHK gave C-13 and C-14, with diagnostic `diag_max_monthly_shift_purchase_vs_approval` and `detail_order_volume_by_month.csv`. INDP: all three counts and every month of the breakdown. The diagnostic was reproduced after its definition was clarified (see notes, C-13 / C-14).
- **Corrections:** #10.
- **Verification status:** `verified` (independent re-implementation)

### KPI-018 Cancellation rate
- **Extracted:** SIMULATED Finance `:30`. SIMULATED CS `:50`.
- **Verified:** XCHK gave C-15. INDP: both reports.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation). Whether 'unavailable' counts as a cancellation is still a business decision for the owner (C-15).

### KPI-019 Average review score
- **Extracted:** `transform.py:87-88`. DAX `:49`. SIMULATED CS `:17-18`.
- **Verified:** RERUN for the per-order review mean (`vw_review_by_lateness avg_review_score`, all buckets). XCHK gave C-16, with diagnostic `diag_review_rows_delivered_only`. INDP: DAX `Avg Review` over the legacy fact, CS section 1, and the diagnostic.
- **Corrections:** none.
- **Verification status:** `verified` (independent re-implementation)

### KPI-020 Review score by delivery lateness
- **Extracted:** `views.sql:61-81`. `report.py:87-88`. SIMULATED CS `:22-25`.
- **Verified:** RERUN (all five buckets; `findings.json review_early / review_8plus_late`). XCHK gave C-17. INDP: legacy Late and On-time figures computed two ways (directly over the rows, and by pooling the view's buckets), CS section 2, and every bucket of `detail_review_by_lateness_buckets.csv`.
- **Construction (pooled buckets):** fair. Buckets 3-5 (`views.sql:66-68`) are exactly `days_late > 0` and buckets 1-2 exactly `days_late <= 0`, so pooling them by shipment weight equals the per-order mean over those rows; both computations agree in `independent_check.csv`.
- **Corrections:** #6.
- **Verification status:** `verified` (independent re-implementation)

### KPI-021 Data-quality issues by rule
- **Extracted:** `views.sql:84-87`. Rules `quality.py:21-46`.
- **Verified:** RERUN (`vw_dq_summary`, every rule that fires). INDP: `detail_dq_summary.csv` reproduced by the legacy `quality.py` itself.
- **Corrections:** #8.
- **Verification status:** `verified` (legacy rerun)
