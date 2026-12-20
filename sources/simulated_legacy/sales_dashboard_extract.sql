-- =====================================================================
-- SIMULATED LEGACY REPORT - NOT A REAL COMPANY REPORT
-- Written for the kpi-catalog portfolio project to imitate how a
-- Sales / Commercial team might plausibly have built a dashboard extract.
-- No real organisation produced or used this query.
-- Dialect: T-SQL (SQL Server). Tables: the raw Olist CSVs loaded as-is.
-- =====================================================================
-- Sales Dashboard Extract (simulated)
-- Placeholder owner: Sales

-- Section 1: orders placed per month (every status), by PURCHASE month
SELECT
    YEAR(o.order_purchase_timestamp)                                    AS order_year,
    MONTH(o.order_purchase_timestamp)                                   AS order_month,
    COUNT(*)                                                            AS orders_placed
FROM dbo.olist_orders_dataset o
GROUP BY YEAR(o.order_purchase_timestamp), MONTH(o.order_purchase_timestamp)
ORDER BY order_year, order_month;

-- Section 2: revenue per month (every status), by PURCHASE month
SELECT
    YEAR(o.order_purchase_timestamp)                                    AS order_year,
    MONTH(o.order_purchase_timestamp)                                   AS order_month,
    SUM(i.price)                                                        AS gmv,
    SUM(i.price) / COUNT(DISTINCT i.order_id)                           AS avg_order_value,
    SUM(i.freight_value) / NULLIF(SUM(i.price + i.freight_value), 0)    AS freight_share
FROM dbo.olist_orders_dataset o
JOIN dbo.olist_order_items_dataset i ON i.order_id = o.order_id
GROUP BY YEAR(o.order_purchase_timestamp), MONTH(o.order_purchase_timestamp)
ORDER BY order_year, order_month;
