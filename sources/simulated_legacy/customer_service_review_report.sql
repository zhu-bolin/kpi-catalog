-- =====================================================================
-- SIMULATED LEGACY REPORT - NOT A REAL COMPANY REPORT
-- Written for the kpi-catalog portfolio project to imitate how a
-- Customer Service team might plausibly have built a review report.
-- No real organisation produced or used this query.
-- Dialect: T-SQL (SQL Server). Tables: the raw Olist CSVs loaded as-is.
-- =====================================================================
-- Customer Service Review & Late-Order Report (simulated)
-- Placeholder owner: Customer Service

-- "Today" for a snapshot dataset = the last purchase timestamp in the data
DECLARE @as_of DATETIME = (SELECT MAX(order_purchase_timestamp) FROM dbo.olist_orders_dataset);

-- Section 1: review score overview (every review received, any order status)
SELECT
    COUNT(*)                                                            AS reviews,
    AVG(CAST(r.review_score AS FLOAT))                                  AS avg_review_score
FROM dbo.olist_order_reviews_dataset r;

-- Section 2: review score for late vs on-time deliveries (one row per review)
SELECT
    CASE WHEN o.order_delivered_customer_date > o.order_estimated_delivery_date
         THEN 'Late' ELSE 'On time' END                                 AS delivery_outcome,
    COUNT(*)                                                            AS reviews,
    AVG(CAST(r.review_score AS FLOAT))                                  AS avg_review_score
FROM dbo.olist_order_reviews_dataset r
JOIN dbo.olist_orders_dataset o ON o.order_id = r.order_id
WHERE o.order_status = 'delivered'
  AND o.order_delivered_customer_date IS NOT NULL
GROUP BY CASE WHEN o.order_delivered_customer_date > o.order_estimated_delivery_date
              THEN 'Late' ELSE 'On time' END;

-- Section 3: late orders as the customer sees them - delivered late OR overdue and still not delivered
SELECT
    SUM(CASE WHEN o.order_delivered_customer_date > o.order_estimated_delivery_date THEN 1
             WHEN o.order_delivered_customer_date IS NULL
                  AND o.order_estimated_delivery_date < @as_of THEN 1
             ELSE 0 END)                                                AS late_orders,
    COUNT(*)                                                            AS active_orders,
    CAST(SUM(CASE WHEN o.order_delivered_customer_date > o.order_estimated_delivery_date THEN 1
                  WHEN o.order_delivered_customer_date IS NULL
                       AND o.order_estimated_delivery_date < @as_of THEN 1
                  ELSE 0 END) AS FLOAT) / COUNT(*)                      AS late_rate
FROM dbo.olist_orders_dataset o
WHERE o.order_status NOT IN ('canceled', 'unavailable');

-- Section 4: cancellation rate (customer-facing: canceled OR unavailable)
SELECT
    COUNT(*)                                                            AS orders_placed,
    CAST(SUM(CASE WHEN o.order_status IN ('canceled', 'unavailable') THEN 1 ELSE 0 END) AS FLOAT)
        / COUNT(*)                                                      AS cancellation_rate
FROM dbo.olist_orders_dataset o;
