-- Delivery KPI variants. Format read by reconcile.py:
--   -- @variant <KPI id> <variant id>
--   -- role: report | diagnostic   (report = what a source report shows; diagnostic = isolates one difference)
--   -- source: <file:lines>         (what the variant translates)
--   -- translation: <notes>         (optional, repeatable)
--   SELECT <value> AS value, <count> AS n ...;
-- `-- @detail <name>` blocks are saved to results/detail_<name>.csv instead.
-- Paths are relative to sources/. DPP = delivery-performance-pipeline, SIM = simulated_legacy.

-- ===================================================================== KPI-001
-- @variant KPI-001 legacy_views
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:53 ; delivery-performance-pipeline/powerbi/README.md:31
-- translation: COUNT(*) over the DuckDB fact_shipment (01_fact_shipment.sql).
SELECT COUNT(*) AS value, COUNT(*) AS n FROM fact_shipment;

-- ===================================================================== KPI-002 on-time rate
-- @variant KPI-002 legacy_views
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:11 ; delivery-performance-pipeline/powerbi/README.md:35
-- translation: views.sql `AVG(CASE WHEN f.is_late = 1 THEN 0.0 ELSE 1.0 END)` over all shipments (no month filter). DAX On-Time % with no slicer gives the same.
SELECT AVG(CASE WHEN is_late THEN 0.0 ELSE 1.0 END) AS value, COUNT(*) AS n FROM fact_shipment;

-- @variant KPI-002 legacy_report_py
-- role: report
-- source: delivery-performance-pipeline/src/dpp/report.py:32-33 ; delivery-performance-pipeline/src/dpp/report.py:71-74
-- translation: pandas filter `monthly["shipments"] >= 500` then shipment-weighted mean of monthly on_time_rate -> SQL weighted AVG over months with >= 500 shipments.
SELECT SUM(on_time_rate * shipments) / SUM(shipments) AS value, SUM(shipments) AS n
FROM dk_monthly_performance WHERE shipments >= 500;

-- @variant KPI-002 ops_simulated
-- role: report
-- source: simulated_legacy/ops_weekly_delivery_report.sql:19-25
-- translation: T-SQL `delivered <= estimated` compares DATETIME values; DuckDB TIMESTAMP comparison is identical. Weekly grouping dropped: the KPI is recomputed over all weeks (sum of on-time / sum of delivered).
SELECT AVG(CASE WHEN order_delivered_customer_date <= order_estimated_delivery_date THEN 1.0 ELSE 0.0 END) AS value, COUNT(*) AS n
FROM olist_orders_dataset
WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL;

-- @variant KPI-002 diag_timestamp_on_legacy_population
-- role: diagnostic
-- source: delivery-performance-pipeline/sql/views.sql:11 ; simulated_legacy/ops_weekly_delivery_report.sql:19-20
-- translation: Ops timestamp rule applied to the legacy (DQ-cleaned) fact rows, to separate the date-basis effect from the population effect.
SELECT AVG(CASE WHEN order_delivered_customer_date <= order_estimated_delivery_date THEN 1.0 ELSE 0.0 END) AS value, COUNT(*) AS n
FROM fact_shipment;

-- ===================================================================== KPI-003 late rate
-- @variant KPI-003 legacy_views
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:42
-- translation: views.sql computes late_rate per seller; this is the same expression with no seller grouping.
SELECT AVG(CASE WHEN is_late THEN 1.0 ELSE 0.0 END) AS value, COUNT(*) AS n FROM fact_shipment;

-- @variant KPI-003 cs_simulated
-- role: report
-- source: simulated_legacy/customer_service_review_report.sql:12 ; simulated_legacy/customer_service_review_report.sql:40-45
-- translation: T-SQL `DECLARE @as_of DATETIME = (SELECT MAX(...))` becomes a scalar subquery.
SELECT SUM(CASE WHEN order_delivered_customer_date > order_estimated_delivery_date THEN 1
                WHEN order_delivered_customer_date IS NULL
                     AND order_estimated_delivery_date < (SELECT MAX(order_purchase_timestamp) FROM olist_orders_dataset) THEN 1
                ELSE 0 END) * 1.0 / COUNT(*) AS value,
       COUNT(*) AS n
FROM olist_orders_dataset
WHERE order_status NOT IN ('canceled', 'unavailable');

-- ===================================================================== KPI-004 late count
-- @variant KPI-004 legacy_dax
-- role: report
-- source: delivery-performance-pipeline/powerbi/README.md:33 ; delivery-performance-pipeline/sql/views.sql:52-53
-- translation: DAX CALCULATE([Shipments], is_late = TRUE()) -> COUNT(*) WHERE is_late.
SELECT COUNT(*) FILTER (WHERE is_late) AS value, COUNT(*) AS n FROM fact_shipment;

-- @variant KPI-004 ops_simulated
-- role: report
-- source: simulated_legacy/ops_weekly_delivery_report.sql:17-18 ; simulated_legacy/ops_weekly_delivery_report.sql:30-35
-- translation: summed over all approval weeks.
SELECT COUNT(*) FILTER (WHERE order_delivered_customer_date > order_estimated_delivery_date) AS value, COUNT(*) AS n
FROM olist_orders_dataset
WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL;

-- @variant KPI-004 cs_simulated
-- role: report
-- source: simulated_legacy/customer_service_review_report.sql:12 ; simulated_legacy/customer_service_review_report.sql:35-38
-- translation: same scalar-subquery replacement for @as_of as KPI-003.
SELECT SUM(CASE WHEN order_delivered_customer_date > order_estimated_delivery_date THEN 1
                WHEN order_delivered_customer_date IS NULL
                     AND order_estimated_delivery_date < (SELECT MAX(order_purchase_timestamp) FROM olist_orders_dataset) THEN 1
                ELSE 0 END) AS value,
       COUNT(*) AS n
FROM olist_orders_dataset
WHERE order_status NOT IN ('canceled', 'unavailable');

-- @variant KPI-004 diag_cs_delivered_late_part
-- role: diagnostic
-- source: simulated_legacy/customer_service_review_report.sql:35 ; simulated_legacy/customer_service_review_report.sql:45
-- translation: only the first WHEN branch of the CS late count (delivered after the estimated timestamp), to split it from the overdue-undelivered branch.
SELECT COUNT(*) FILTER (WHERE order_delivered_customer_date > order_estimated_delivery_date) AS value, COUNT(*) AS n
FROM olist_orders_dataset
WHERE order_status NOT IN ('canceled', 'unavailable');

-- ===================================================================== KPI-005 average delivery days
-- @variant KPI-005 legacy_views
-- role: report
-- source: delivery-performance-pipeline/src/dpp/transform.py:79 ; delivery-performance-pipeline/powerbi/README.md:39
-- translation: pandas `.dt.total_seconds() / 86400` -> (epoch(b) - epoch(a)) / 86400.0, i.e. elapsed fractional days.
SELECT AVG(transit_days) AS value, COUNT(transit_days) AS n FROM fact_shipment;

-- @variant KPI-005 ops_simulated
-- role: report
-- source: simulated_legacy/ops_weekly_delivery_report.sql:21-25
-- translation: T-SQL DATEDIFF(day, a, b) counts midnight boundaries crossed = date_diff('day', CAST(a AS DATE), CAST(b AS DATE)).
SELECT AVG(CAST(date_diff('day', CAST(order_purchase_timestamp AS DATE), CAST(order_delivered_customer_date AS DATE)) AS DOUBLE)) AS value,
       COUNT(*) AS n
FROM olist_orders_dataset
WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL;

-- @variant KPI-005 diag_datediff_on_legacy_population
-- role: diagnostic
-- source: delivery-performance-pipeline/src/dpp/transform.py:79 ; simulated_legacy/ops_weekly_delivery_report.sql:21
-- translation: Ops whole-day DATEDIFF applied to the legacy fact rows, to separate rounding from population.
SELECT AVG(CAST(date_diff('day', CAST(order_purchase_timestamp AS DATE), CAST(order_delivered_customer_date AS DATE)) AS DOUBLE)) AS value,
       COUNT(*) AS n
FROM fact_shipment;

-- ===================================================================== KPI-006 average promised days
-- @variant KPI-006 legacy_views
-- role: report
-- source: delivery-performance-pipeline/powerbi/README.md:37 ; delivery-performance-pipeline/sql/views.sql:12
-- translation: AVG(promised_days) over every shipment (DAX card with no slicer).
SELECT AVG(promised_days) AS value, COUNT(promised_days) AS n FROM fact_shipment;

-- @variant KPI-006 legacy_report_py
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:56 ; delivery-performance-pipeline/src/dpp/report.py:79
-- translation: pandas `breakdown["avg_promised_days"].mean()` is an unweighted mean of the two rows of vw_late_breakdown (Late, On time).
SELECT AVG(avg_promised_days) AS value, SUM(shipments) AS n FROM dk_late_breakdown;

-- ===================================================================== KPI-007 promise buffer
-- @variant KPI-007 legacy_dax
-- role: report
-- source: delivery-performance-pipeline/powerbi/README.md:41
-- translation: [Avg Promised Days] - [Avg Transit Days], both AVERAGE over fact_shipment.
SELECT AVG(promised_days) - AVG(transit_days) AS value, COUNT(*) AS n FROM fact_shipment;

-- ===================================================================== KPI-008 delay days
-- @variant KPI-008 legacy_definition
-- role: report
-- source: delivery-performance-pipeline/src/dpp/transform.py:84-85
-- translation: average days_late over shipments the legacy pipeline flags late (days_late > 0). The legacy views bucket days_late (views.sql:64-68) rather than averaging it; this applies the legacy definition to the Ops statistic so the two are comparable.
SELECT AVG(days_late) AS value, COUNT(*) AS n FROM fact_shipment WHERE is_late;

-- @variant KPI-008 ops_simulated
-- role: report
-- source: simulated_legacy/ops_weekly_delivery_report.sql:30-35
-- translation: DATEDIFF(day, estimated, delivered) -> date_diff on DATE casts; the late filter stays a raw timestamp comparison as written.
SELECT AVG(CAST(date_diff('day', CAST(order_estimated_delivery_date AS DATE), CAST(order_delivered_customer_date AS DATE)) AS DOUBLE)) AS value,
       COUNT(*) AS n
FROM olist_orders_dataset
WHERE order_status = 'delivered' AND order_delivered_customer_date > order_estimated_delivery_date;

-- ===================================================================== KPI-009 handling (carrier handoff) days
-- @variant KPI-009 legacy_views
-- role: report
-- source: delivery-performance-pipeline/src/dpp/transform.py:80 ; delivery-performance-pipeline/src/dpp/quality.py:35-40 ; delivery-performance-pipeline/powerbi/README.md:43
-- translation: approval -> carrier handoff in elapsed days, NULL where quality.py nulls handling_days.
SELECT AVG(handling_days) AS value, COUNT(handling_days) AS n FROM fact_shipment;

-- @variant KPI-009 ops_simulated
-- role: report
-- source: simulated_legacy/ops_weekly_delivery_report.sql:22-25
-- translation: DATEDIFF(day, purchase, carrier) -> date_diff on DATE casts; NULL carrier dates drop out of AVG as in T-SQL.
SELECT AVG(CAST(date_diff('day', CAST(order_purchase_timestamp AS DATE), CAST(order_delivered_carrier_date AS DATE)) AS DOUBLE)) AS value,
       COUNT(order_delivered_carrier_date) AS n
FROM olist_orders_dataset
WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL;

-- @variant KPI-009 diag_purchase_start_on_legacy_population
-- role: diagnostic
-- source: delivery-performance-pipeline/src/dpp/transform.py:80 ; simulated_legacy/ops_weekly_delivery_report.sql:22
-- translation: legacy fact rows and elapsed days, but timed from purchase instead of approval (isolates the start-event difference).
SELECT AVG((epoch(order_delivered_carrier_date) - epoch(order_purchase_timestamp)) / 86400.0) AS value,
       COUNT(order_delivered_carrier_date) AS n
FROM fact_shipment;

-- ===================================================================== KPI-010 last-mile days
-- @variant KPI-010 legacy_views
-- role: report
-- source: delivery-performance-pipeline/src/dpp/transform.py:81 ; delivery-performance-pipeline/sql/views.sql:44 ; delivery-performance-pipeline/powerbi/README.md:45
SELECT AVG(last_mile_days) AS value, COUNT(last_mile_days) AS n FROM fact_shipment;

-- ===================================================================== KPI-011 seller dispatch SLA
-- @variant KPI-011 ops_simulated
-- role: report
-- source: simulated_legacy/ops_weekly_delivery_report.sql:38-46
SELECT AVG(CASE WHEN o.order_delivered_carrier_date <= i.shipping_limit_date THEN 1.0 ELSE 0.0 END) AS value, COUNT(*) AS n
FROM olist_order_items_dataset i
JOIN olist_orders_dataset o ON o.order_id = i.order_id
WHERE o.order_delivered_carrier_date IS NOT NULL;

-- ===================================================================== KPI-012 freight per kg
-- @variant KPI-012 legacy_views
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:31 ; delivery-performance-pipeline/powerbi/README.md:47
SELECT SUM(freight_total) / NULLIF(SUM(weight_kg), 0) AS value, COUNT(*) AS n FROM fact_shipment;

-- ===================================================================== KPI-014 freight total
-- @variant KPI-014 legacy_views
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:14
-- translation: sum of the monthly freight_total column over all months.
SELECT SUM(freight_total) AS value, COUNT(*) AS n FROM fact_shipment;

-- ===================================================================== KPI-021 data-quality issues
-- @variant KPI-021 legacy_views
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:84-87 ; delivery-performance-pipeline/src/dpp/quality.py:21-46
-- translation: total order x rule issue rows; per-rule counts are in detail_dq_summary.csv.
SELECT COUNT(*) AS value, COUNT(DISTINCT order_id) AS n FROM dq_issues;

-- @detail dq_summary
SELECT rule_name, dq_action, orders FROM dk_dq_summary ORDER BY orders DESC, rule_name;

-- @detail review_by_lateness_buckets
SELECT lateness_bucket, shipments, avg_review_score FROM dk_review_by_lateness ORDER BY lateness_bucket;

-- @detail ops_weekly_on_time
-- translation: T-SQL DATEADD(week, DATEDIFF(week, 0, x), 0). DATEDIFF(week) counts Sunday boundaries and day 0 is Monday 1900-01-01, so Mon-Sat map to that week's Monday and Sunday maps to the NEXT Monday. DuckDB: date_trunc('week', x + INTERVAL 1 DAY).
SELECT CAST(date_trunc('week', order_approved_at + INTERVAL 1 DAY) AS DATE) AS approval_week,
       COUNT(*) AS orders_delivered,
       AVG(CASE WHEN order_delivered_customer_date <= order_estimated_delivery_date THEN 1.0 ELSE 0.0 END) AS on_time_rate
FROM olist_orders_dataset
WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL
GROUP BY 1 ORDER BY 1 NULLS FIRST;
