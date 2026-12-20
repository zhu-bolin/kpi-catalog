-- Revenue, order and customer KPI variants. Same block format as 10_delivery_variants.sql.
-- Finance and Sales report these per month; the variants recompute each formula over the
-- whole period. The monthly breakdowns are in the detail_* files.

-- ===================================================================== KPI-013 freight ratio
-- @variant KPI-013 finance_simulated
-- role: report
-- source: simulated_legacy/finance_monthly_revenue_report.sql:18-22
SELECT SUM(i.freight_value) / NULLIF(SUM(i.price), 0) AS value, COUNT(*) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL;

-- @variant KPI-013 sales_simulated
-- role: report
-- source: simulated_legacy/sales_dashboard_extract.sql:26-28
SELECT SUM(i.freight_value) / NULLIF(SUM(i.price + i.freight_value), 0) AS value, COUNT(*) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id;

-- @variant KPI-013 diag_sales_formula_on_finance_population
-- role: diagnostic
-- source: simulated_legacy/finance_monthly_revenue_report.sql:21-22 ; simulated_legacy/sales_dashboard_extract.sql:26
-- translation: isolates the denominator: Sales formula, Finance row filter.
SELECT SUM(i.freight_value) / NULLIF(SUM(i.price + i.freight_value), 0) AS value, COUNT(*) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL;

-- ===================================================================== KPI-015 GMV
-- @variant KPI-015 finance_simulated
-- role: report
-- source: simulated_legacy/finance_monthly_revenue_report.sql:16-22
SELECT SUM(i.price + i.freight_value) AS value, COUNT(DISTINCT o.order_id) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL;

-- @variant KPI-015 sales_simulated
-- role: report
-- source: simulated_legacy/sales_dashboard_extract.sql:24-28
SELECT SUM(i.price) AS value, COUNT(DISTINCT o.order_id) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id;

-- @variant KPI-015 diag_price_only_on_finance_population
-- role: diagnostic
-- source: simulated_legacy/finance_monthly_revenue_report.sql:21-22 ; simulated_legacy/sales_dashboard_extract.sql:24
-- translation: isolates the numerator (freight included or not) from the status filter.
SELECT SUM(i.price) AS value, COUNT(DISTINCT o.order_id) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL;

-- ===================================================================== KPI-016 average order value
-- @variant KPI-016 finance_simulated
-- role: report
-- source: simulated_legacy/finance_monthly_revenue_report.sql:17-22
-- translation: AVG over the order x item join rows, i.e. an average ITEM value despite the column name.
SELECT AVG(i.price + i.freight_value) AS value, COUNT(*) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL;

-- @variant KPI-016 sales_simulated
-- role: report
-- source: simulated_legacy/sales_dashboard_extract.sql:25-28
SELECT SUM(i.price) / COUNT(DISTINCT i.order_id) AS value, COUNT(DISTINCT i.order_id) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id;

-- @variant KPI-016 diag_order_grain_on_finance_population
-- role: diagnostic
-- source: simulated_legacy/finance_monthly_revenue_report.sql:16-17 ; simulated_legacy/sales_dashboard_extract.sql:25
-- translation: Finance numerator and filter, but divided by distinct orders (isolates the grain error).
SELECT SUM(i.price + i.freight_value) / COUNT(DISTINCT o.order_id) AS value, COUNT(DISTINCT o.order_id) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL;

-- ===================================================================== KPI-017 order volume
-- @variant KPI-017 sales_simulated
-- role: report
-- source: simulated_legacy/sales_dashboard_extract.sql:15-17
SELECT COUNT(*) AS value, COUNT(*) AS n FROM olist_orders_dataset;

-- @variant KPI-017 finance_simulated
-- role: report
-- source: simulated_legacy/finance_monthly_revenue_report.sql:15-22
-- translation: COUNT(DISTINCT order_id) per approval month; months are disjoint, so the period total is one COUNT(DISTINCT).
SELECT COUNT(DISTINCT o.order_id) AS value, COUNT(DISTINCT o.order_id) AS n
FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL;

-- @variant KPI-017 ops_simulated
-- role: report
-- source: simulated_legacy/ops_weekly_delivery_report.sql:51-53
SELECT COUNT(*) AS value, COUNT(*) AS n FROM olist_orders_dataset WHERE order_approved_at IS NOT NULL;

-- @variant KPI-017 diag_max_monthly_shift_purchase_vs_approval
-- role: diagnostic
-- source: simulated_legacy/sales_dashboard_extract.sql:13-14 ; simulated_legacy/finance_monthly_revenue_report.sql:13-14
-- translation: same orders (approval date present), counted by purchase month vs approval month; value = largest absolute monthly difference, n = orders whose two months differ.
WITH base AS (SELECT * FROM olist_orders_dataset WHERE order_approved_at IS NOT NULL),
p AS (SELECT date_trunc('month', order_purchase_timestamp) AS m, COUNT(*) AS c FROM base GROUP BY 1),
a AS (SELECT date_trunc('month', order_approved_at) AS m, COUNT(*) AS c FROM base GROUP BY 1)
SELECT MAX(ABS(COALESCE(p.c, 0) - COALESCE(a.c, 0))) AS value,
       (SELECT COUNT(*) FROM base WHERE date_trunc('month', order_purchase_timestamp) <> date_trunc('month', order_approved_at)) AS n
FROM p FULL OUTER JOIN a ON p.m = a.m;

-- @detail order_volume_by_month
SELECT COALESCE(s.m, f.m, op.m) AS month, s.c AS sales_orders_purchase_month,
       f.c AS finance_orders_approval_month, op.c AS ops_orders_approval_month
FROM (SELECT date_trunc('month', order_purchase_timestamp) AS m, COUNT(*) AS c FROM olist_orders_dataset GROUP BY 1) s
FULL OUTER JOIN (SELECT date_trunc('month', o.order_approved_at) AS m, COUNT(DISTINCT o.order_id) AS c
                 FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
                 WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL GROUP BY 1) f ON f.m = s.m
FULL OUTER JOIN (SELECT date_trunc('month', order_approved_at) AS m, COUNT(*) AS c
                 FROM olist_orders_dataset WHERE order_approved_at IS NOT NULL GROUP BY 1) op ON op.m = COALESCE(s.m, f.m)
ORDER BY 1;

-- @detail revenue_by_month
SELECT COALESCE(f.m, s.m) AS month, f.gmv AS finance_gmv_approval_month, s.gmv AS sales_gmv_purchase_month,
       f.aov AS finance_aov_item_grain, s.aov AS sales_aov_order_grain
FROM (SELECT date_trunc('month', o.order_approved_at) AS m, SUM(i.price + i.freight_value) AS gmv, AVG(i.price + i.freight_value) AS aov
      FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id
      WHERE o.order_status NOT IN ('canceled', 'unavailable') AND o.order_approved_at IS NOT NULL GROUP BY 1) f
FULL OUTER JOIN (SELECT date_trunc('month', o.order_purchase_timestamp) AS m, SUM(i.price) AS gmv, SUM(i.price) / COUNT(DISTINCT i.order_id) AS aov
      FROM olist_orders_dataset o JOIN olist_order_items_dataset i ON i.order_id = o.order_id GROUP BY 1) s ON s.m = f.m
ORDER BY 1;

-- ===================================================================== KPI-018 cancellation rate
-- @variant KPI-018 finance_simulated
-- role: report
-- source: simulated_legacy/finance_monthly_revenue_report.sql:30-31
SELECT AVG(CASE WHEN order_status = 'canceled' THEN 1.0 ELSE 0.0 END) AS value, COUNT(*) AS n FROM olist_orders_dataset;

-- @variant KPI-018 cs_simulated
-- role: report
-- source: simulated_legacy/customer_service_review_report.sql:50-52
SELECT AVG(CASE WHEN order_status IN ('canceled', 'unavailable') THEN 1.0 ELSE 0.0 END) AS value, COUNT(*) AS n FROM olist_orders_dataset;

-- ===================================================================== KPI-019 average review score
-- @variant KPI-019 legacy_dax
-- role: report
-- source: delivery-performance-pipeline/src/dpp/transform.py:87-88 ; delivery-performance-pipeline/powerbi/README.md:49
-- translation: per-order mean review (pandas groupby mean) averaged over delivered, DQ-cleaned shipments.
SELECT AVG(review_score) AS value, COUNT(review_score) AS n FROM fact_shipment;

-- @variant KPI-019 cs_simulated
-- role: report
-- source: simulated_legacy/customer_service_review_report.sql:16-18
SELECT AVG(CAST(review_score AS DOUBLE)) AS value, COUNT(*) AS n FROM olist_order_reviews_dataset;

-- @variant KPI-019 diag_review_rows_delivered_only
-- role: diagnostic
-- source: simulated_legacy/customer_service_review_report.sql:16-18 ; delivery-performance-pipeline/src/dpp/transform.py:59
-- translation: CS review-row grain restricted to delivered orders, to separate the status filter from the grain.
SELECT AVG(CAST(r.review_score AS DOUBLE)) AS value, COUNT(*) AS n
FROM olist_order_reviews_dataset r JOIN olist_orders_dataset o ON o.order_id = r.order_id
WHERE o.order_status = 'delivered';

-- ===================================================================== KPI-020 review score by lateness
-- @variant KPI-020 legacy_views_late
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:61-81 ; delivery-performance-pipeline/src/dpp/transform.py:84-85
-- translation: buckets 3-5 of vw_review_by_lateness pooled (shipment-weighted) = shipments with days_late > 0.
SELECT SUM(avg_review_score * shipments) / SUM(shipments) AS value, SUM(shipments) AS n
FROM dk_review_by_lateness WHERE lateness_bucket >= '3';

-- @variant KPI-020 cs_simulated_late
-- role: report
-- source: simulated_legacy/customer_service_review_report.sql:21-31
SELECT AVG(CAST(r.review_score AS DOUBLE)) AS value, COUNT(*) AS n
FROM olist_order_reviews_dataset r JOIN olist_orders_dataset o ON o.order_id = r.order_id
WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL
  AND o.order_delivered_customer_date > o.order_estimated_delivery_date;

-- @variant KPI-020 legacy_views_on_time
-- role: report
-- source: delivery-performance-pipeline/sql/views.sql:61-81
-- translation: buckets 1-2 pooled = shipments with days_late <= 0.
SELECT SUM(avg_review_score * shipments) / SUM(shipments) AS value, SUM(shipments) AS n
FROM dk_review_by_lateness WHERE lateness_bucket < '3';

-- @variant KPI-020 cs_simulated_on_time
-- role: report
-- source: simulated_legacy/customer_service_review_report.sql:21-31
SELECT AVG(CAST(r.review_score AS DOUBLE)) AS value, COUNT(*) AS n
FROM olist_order_reviews_dataset r JOIN olist_orders_dataset o ON o.order_id = r.order_id
WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL
  AND NOT (o.order_delivered_customer_date > o.order_estimated_delivery_date);
