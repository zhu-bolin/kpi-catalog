-- DuckDB translation of sources/delivery-performance-pipeline/sql/views.sql.
-- The legacy views are already ANSI SQL. Only three things change:
--   1. dim_date / dim_route / dim_seller joins are replaced by the same columns
--      derived directly (year/month of purchase, route_id, seller_state), because
--      the dimensions are 1:1 lookups built in transform.py:105-129.
--   2. `f.is_late = 1` becomes `f.is_late` (DuckDB BOOLEAN; SQL Server/SQLite store 0/1).
--   3. View names get a dk_ prefix so they are never confused with the legacy objects.
-- crosscheck_legacy.py compares every one of these against the legacy SQLite build.

CREATE OR REPLACE VIEW dk_monthly_performance AS                    -- views.sql:6-17
SELECT
    year(f.order_purchase_timestamp)                       AS year,
    month(f.order_purchase_timestamp)                      AS month,
    COUNT(*)                                               AS shipments,
    AVG(CASE WHEN f.is_late THEN 0.0 ELSE 1.0 END)         AS on_time_rate,
    AVG(f.promised_days)                                   AS avg_promised_days,
    AVG(f.transit_days)                                    AS avg_transit_days,
    SUM(f.freight_total)                                   AS freight_total
FROM fact_shipment f
GROUP BY 1, 2;

CREATE OR REPLACE VIEW dk_route_performance AS                      -- views.sql:20-34 (avg_distance_km omitted)
SELECT
    f.route_id,
    COUNT(*)                                               AS shipments,
    AVG(CASE WHEN f.is_late THEN 0.0 ELSE 1.0 END)         AS on_time_rate,
    AVG(f.transit_days)                                    AS avg_transit_days,
    AVG(f.promised_days)                                   AS avg_promised_days,
    SUM(f.freight_total) / NULLIF(SUM(f.weight_kg), 0)     AS freight_per_kg
FROM fact_shipment f
GROUP BY f.route_id;

CREATE OR REPLACE VIEW dk_seller_performance AS                     -- views.sql:37-47
SELECT
    f.seller_id,
    COUNT(*)                                               AS shipments,
    AVG(CASE WHEN f.is_late THEN 1.0 ELSE 0.0 END)         AS late_rate,
    AVG(f.handling_days)                                   AS avg_handling_days,
    AVG(f.last_mile_days)                                  AS avg_last_mile_days
FROM fact_shipment f
GROUP BY f.seller_id;

CREATE OR REPLACE VIEW dk_late_breakdown AS                         -- views.sql:50-58
SELECT
    CASE WHEN f.is_late THEN 'Late' ELSE 'On time' END     AS outcome,
    COUNT(*)                                               AS shipments,
    AVG(f.handling_days)                                   AS avg_handling_days,
    AVG(f.last_mile_days)                                  AS avg_last_mile_days,
    AVG(f.promised_days)                                   AS avg_promised_days
FROM fact_shipment f
GROUP BY 1;

CREATE OR REPLACE VIEW dk_review_by_lateness AS                     -- views.sql:61-81
SELECT
    CASE
        WHEN f.days_late <= -7 THEN '1: 7+ days early'
        WHEN f.days_late <= 0  THEN '2: 0-6 days early'
        WHEN f.days_late <= 3  THEN '3: 1-3 days late'
        WHEN f.days_late <= 7  THEN '4: 4-7 days late'
        ELSE                        '5: 8+ days late'
    END                                                    AS lateness_bucket,
    COUNT(*)                                               AS shipments,
    AVG(f.review_score)                                    AS avg_review_score
FROM fact_shipment f
WHERE f.review_score IS NOT NULL
GROUP BY 1;

CREATE OR REPLACE VIEW dk_dq_summary AS                             -- views.sql:84-87
SELECT rule_name, dq_action, COUNT(*) AS orders
FROM dq_issues
GROUP BY rule_name, dq_action;
