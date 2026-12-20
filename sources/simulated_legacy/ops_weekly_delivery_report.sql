-- =====================================================================
-- SIMULATED LEGACY REPORT - NOT A REAL COMPANY REPORT
-- Written for the kpi-catalog portfolio project to imitate how an
-- Operations team might plausibly have built a weekly delivery report.
-- No real organisation produced or used this query.
-- Dialect: T-SQL (SQL Server). Tables: the raw Olist CSVs loaded as-is.
-- =====================================================================
-- Ops Weekly Delivery Report (simulated)
-- Placeholder owner: Operations

-- Section 1: weekly delivery KPIs, grouped by week of order APPROVAL
SELECT
    DATEADD(week, DATEDIFF(week, 0, o.order_approved_at), 0)            AS approval_week,
    COUNT(*)                                                            AS orders_delivered,
    SUM(CASE WHEN o.order_delivered_customer_date <= o.order_estimated_delivery_date
             THEN 1 ELSE 0 END)                                         AS on_time_orders,
    SUM(CASE WHEN o.order_delivered_customer_date >  o.order_estimated_delivery_date
             THEN 1 ELSE 0 END)                                         AS late_orders,
    CAST(SUM(CASE WHEN o.order_delivered_customer_date <= o.order_estimated_delivery_date
                  THEN 1 ELSE 0 END) AS FLOAT) / COUNT(*)               AS on_time_rate,
    AVG(CAST(DATEDIFF(day, o.order_purchase_timestamp, o.order_delivered_customer_date) AS FLOAT)) AS avg_delivery_days,
    AVG(CAST(DATEDIFF(day, o.order_purchase_timestamp, o.order_delivered_carrier_date) AS FLOAT))  AS avg_handoff_days
FROM dbo.olist_orders_dataset o
WHERE o.order_status = 'delivered'
  AND o.order_delivered_customer_date IS NOT NULL
GROUP BY DATEADD(week, DATEDIFF(week, 0, o.order_approved_at), 0)
ORDER BY approval_week;

-- Section 2: how late are the late orders?
SELECT
    COUNT(*)                                                            AS late_orders,
    AVG(CAST(DATEDIFF(day, o.order_estimated_delivery_date, o.order_delivered_customer_date) AS FLOAT)) AS avg_days_late
FROM dbo.olist_orders_dataset o
WHERE o.order_status = 'delivered'
  AND o.order_delivered_customer_date > o.order_estimated_delivery_date;

-- Section 3: seller dispatch SLA - item handed to carrier by shipping_limit_date
SELECT
    COUNT(*)                                                            AS items_handed_over,
    SUM(CASE WHEN o.order_delivered_carrier_date <= i.shipping_limit_date
             THEN 1 ELSE 0 END)                                         AS items_within_limit,
    CAST(SUM(CASE WHEN o.order_delivered_carrier_date <= i.shipping_limit_date
                  THEN 1 ELSE 0 END) AS FLOAT) / COUNT(*)               AS dispatch_sla_rate
FROM dbo.olist_order_items_dataset i
JOIN dbo.olist_orders_dataset o ON o.order_id = i.order_id
WHERE o.order_delivered_carrier_date IS NOT NULL;

-- Section 4: weekly order intake (any status), by week of approval
SELECT
    DATEADD(week, DATEDIFF(week, 0, o.order_approved_at), 0)            AS approval_week,
    COUNT(*)                                                            AS orders_approved
FROM dbo.olist_orders_dataset o
WHERE o.order_approved_at IS NOT NULL
GROUP BY DATEADD(week, DATEDIFF(week, 0, o.order_approved_at), 0)
ORDER BY approval_week;
