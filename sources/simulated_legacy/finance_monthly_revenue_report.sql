-- =====================================================================
-- SIMULATED LEGACY REPORT - NOT A REAL COMPANY REPORT
-- Written for the kpi-catalog portfolio project to imitate how a
-- Finance team might plausibly have built a monthly revenue report.
-- No real organisation produced or used this query.
-- Dialect: T-SQL (SQL Server). Tables: the raw Olist CSVs loaded as-is.
-- =====================================================================
-- Finance Monthly Revenue Report (simulated)
-- Placeholder owner: Finance

-- Section 1: monthly revenue, by month the order was APPROVED (payment cleared)
SELECT
    YEAR(o.order_approved_at)                                           AS fiscal_year,
    MONTH(o.order_approved_at)                                          AS fiscal_month,
    COUNT(DISTINCT o.order_id)                                          AS orders,
    SUM(i.price + i.freight_value)                                      AS gmv,
    AVG(i.price + i.freight_value)                                      AS avg_order_value,
    SUM(i.freight_value) / NULLIF(SUM(i.price), 0)                      AS freight_ratio
FROM dbo.olist_orders_dataset o
JOIN dbo.olist_order_items_dataset i ON i.order_id = o.order_id
WHERE o.order_status NOT IN ('canceled', 'unavailable')
  AND o.order_approved_at IS NOT NULL
GROUP BY YEAR(o.order_approved_at), MONTH(o.order_approved_at)
ORDER BY fiscal_year, fiscal_month;

-- Section 2: cancellation rate (all orders ever placed)
SELECT
    COUNT(*)                                                            AS orders_placed,
    SUM(CASE WHEN o.order_status = 'canceled' THEN 1 ELSE 0 END)        AS orders_canceled,
    CAST(SUM(CASE WHEN o.order_status = 'canceled' THEN 1 ELSE 0 END) AS FLOAT) / COUNT(*) AS cancellation_rate
FROM dbo.olist_orders_dataset o;
