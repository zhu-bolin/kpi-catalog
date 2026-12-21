# Translations to DuckDB SQL

Every legacy calculation was rewritten as DuckDB SQL so that all variants run on
one engine over the same raw Olist CSVs. This file records each translation and
how it was checked. The queries themselves are in `reconcile/sql/`. Each
`@variant` block names the source `file:lines` it translates.

**How each translation was checked**

| Source | Engine it was written for | How the DuckDB version was checked |
|---|---|---|
| `views.sql`, `transform.py`, `quality.py`, `report.py` | SQL Server/SQLite + pandas | **Re-ran and compared:** `crosscheck_legacy.py` compares the DuckDB output with the legacy pipeline's own SQLite build and `findings.json`. 31/31 checks match (`results/legacy_crosscheck.csv`). |
| `powerbi/README.md` (DAX) | Power BI | **Independent pandas re-implementation.** Power BI was not run. Each measure is a one-line aggregate of a fact column, and its SQL equivalent is listed below. `independent_check.py` recomputes each measure from the DAX text in pandas, over the fact table built by the legacy ETL itself, and matches (`results/independent_check.csv`). |
| `simulated_legacy/*.sql` (T-SQL) | SQL Server | **Independent pandas re-implementation.** No SQL Server instance was available. T-SQL semantics were translated from documented behaviour (below). `independent_check.py` re-implements each report from the T-SQL alone, without reading `reconcile/sql/`, and matches. The same agent wrote the simulated reports, this translation and the re-implementation, and both implementations rely on the same reading of the T-SQL documentation, so engine behaviour is still not observed. |

## transform.py / quality.py → `01_fact_shipment.sql`

| Legacy (pandas) | DuckDB | Note |
|---|---|---|
| `orders[orders["order_status"] == "delivered"]` (transform.py:59) | `WHERE o.order_status = 'delivered'` | |
| `(later - earlier).dt.total_seconds() / 86400` (transform.py:52-53) | `(epoch(later) - epoch(earlier)) / 86400.0` | Elapsed fractional days. Olist timestamps have whole seconds, so nothing is lost. |
| `(delivered.dt.normalize() - estimated.dt.normalize()).dt.days` (transform.py:84) | `date_diff('day', CAST(est AS DATE), CAST(del AS DATE))` | Calendar-day difference. |
| `df["days_late"] > 0` (transform.py:85) | `days_late > 0` | |
| `groupby("order_id").agg(seller_id=("seller_id","first"))` after `sort_values(["order_id","order_item_id"])` (transform.py:40-44) | `arg_min(seller_id, order_item_id)` | Same "seller of the first item" rule. |
| `weight_kg=("product_weight_g", lambda w: w.sum(min_count=1) / 1000)` (transform.py:48) | `SUM(product_weight_g) / 1000.0` | SQL `SUM` of all-NULL is NULL, the same as `min_count=1`. |
| `raw["reviews"].groupby("order_id")["review_score"].mean()` (transform.py:87) | `AVG(review_score) ... GROUP BY order_id` | |
| `cent.reindex(df["seller_zip_code_prefix"])` (transform.py:69-71) | `LEFT JOIN zip_with_centroid ON zip = CAST(prefix AS INTEGER)` | DuckDB reads zip prefixes as VARCHAR and pandas reads them as int, so both sides are cast to INTEGER. Only centroid existence is needed (for the `missing_location` rule). |
| `rule(df).fillna(False)` (quality.py:58) | `COALESCE(<condition>, FALSE)` | A comparison involving NULL passes the rule in both. |
| Rules evaluated on original values, then reject/null applied (quality.py:57-74) | `dq_issues` built from `shipments` before any change; `fact_shipment` then drops rejects and NULLs stages | Same order of operations. |

## views.sql → `02_legacy_views.sql`

| Legacy | DuckDB | Note |
|---|---|---|
| `JOIN dim_date d ON d.date_key = f.purchase_date_key` → `d.year, d.month` | `year(order_purchase_timestamp), month(...)` | dim_date is a 1:1 calendar lookup (transform.py:115-126). |
| `JOIN dim_route r ...` / `JOIN dim_seller s ...` | grouped by `route_id` / `seller_id` directly | 1:1 lookups. Descriptive columns are not compared. |
| `CASE WHEN f.is_late = 1 THEN ...` | `CASE WHEN f.is_late THEN ...` | SQL Server/SQLite store BOOLEAN as 0/1. DuckDB has a real BOOLEAN. |
| `avg_distance_km` (views.sql:28) | omitted | No catalogued KPI uses it. |

## report.py → variants `legacy_report_py`

| Legacy (pandas) | DuckDB |
|---|---|
| `monthly[monthly["shipments"] >= 500]` then `(on_time_rate * shipments).sum() / total` (report.py:33, 71-74) | `SUM(on_time_rate * shipments) / SUM(shipments) FROM dk_monthly_performance WHERE shipments >= 500` |
| `breakdown["avg_promised_days"].mean()` over the two rows of vw_late_breakdown (report.py:68, 79) | `AVG(avg_promised_days) FROM dk_late_breakdown` (an unweighted mean of two group means) |

## DAX (powerbi/README.md) → SQL

| DAX | SQL equivalent used |
|---|---|
| `Shipments = COUNTROWS ( fact_shipment )` (:31) | `COUNT(*) FROM fact_shipment` |
| `Late Shipments = CALCULATE ( [Shipments], fact_shipment[is_late] = TRUE () )` (:33) | `COUNT(*) FILTER (WHERE is_late)` |
| `On-Time % = DIVIDE ( [Shipments] - [Late Shipments], [Shipments] )` (:35) | `AVG(CASE WHEN is_late THEN 0.0 ELSE 1.0 END)` |
| `AVERAGE ( fact_shipment[x] )` (:37-49) | `AVG(x)`. Both ignore blanks/NULLs. |
| `Promise Buffer Days = [Avg Promised Days] - [Avg Transit Days]` (:41) | `AVG(promised_days) - AVG(transit_days)` |
| `DIVIDE ( SUM ( freight ), SUM ( weight ) )` (:47) | `SUM(freight_total) / NULLIF(SUM(weight_kg), 0)`. DAX DIVIDE returns BLANK on zero, SQL returns NULL. |

These assume no slicer or filter context is applied, which matches a card visual
on an unfiltered page.

## T-SQL (simulated_legacy) → DuckDB

| T-SQL | DuckDB | Note |
|---|---|---|
| `DATEDIFF(day, a, b)` | `date_diff('day', CAST(a AS DATE), CAST(b AS DATE))` | T-SQL counts **midnight boundaries crossed**, not elapsed 24-hour periods. 23:59 → 00:01 the next day is 1. The explicit DATE casts make the DuckDB version count boundaries the same way. |
| `DATEADD(week, DATEDIFF(week, 0, x), 0)` | `date_trunc('week', x + INTERVAL 1 DAY)` | Day 0 is Monday 1900-01-01, and `DATEDIFF(week)` counts **Sunday** boundaries whatever `DATEFIRST` is set to. Monday-Saturday therefore map to that week's Monday, and **Sunday maps to the following Monday**. Adding one day before ISO truncation reproduces this. Used only in `detail_ops_weekly_on_time.csv`. |
| `CAST(x AS FLOAT)` | `CAST(x AS DOUBLE)` | T-SQL FLOAT is 8-byte by default. |
| `AVG(CAST(int AS FLOAT))` | `AVG(CAST(int AS DOUBLE))` | Without the cast, T-SQL `AVG` of an INT returns an INT. The simulated reports cast explicitly, so no truncation is reproduced. |
| `DECLARE @as_of DATETIME = (SELECT MAX(...))` | inline scalar subquery `(SELECT MAX(order_purchase_timestamp) FROM olist_orders_dataset)` | DuckDB has no session variables in plain SQL. |
| `YEAR(x)`, `MONTH(x)` | `year(x)`, `month(x)` | |
| `NULLIF(a, 0)`, `COUNT(DISTINCT ...)`, `NOT IN (...)` | unchanged | `order_status` has no NULLs, so the `NOT IN` NULL pitfall does not apply. |
| `dbo.olist_orders_dataset` etc. | views of the same name over the CSVs (`00_load.sql`) | |
| per-week / per-month output | whole-period recomputation of the same formula | KPI totals are compared over the full period. Monthly breakdowns are kept in `results/detail_*.csv`. |

**DATETIME vs TIMESTAMP:** the comparison `delivered <= estimated` behaves the
same in both. Neither engine truncates the time part, which is exactly why the
timestamp-based variants differ from the calendar-date legacy rule.
