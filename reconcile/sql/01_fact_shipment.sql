-- DuckDB translation of the legacy pandas ETL:
--   sources/delivery-performance-pipeline/src/dpp/transform.py:36-92  (build_shipments)
--   sources/delivery-performance-pipeline/src/dpp/quality.py:21-74    (apply_rules)
-- Result: fact_shipment, which should match the legacy fact table row for row
-- (checked by crosscheck_legacy.py against the legacy SQLite build).
-- See reconcile/TRANSLATIONS.md, section "transform.py / quality.py", for each step.

-- transform.py:26-33  zip_centroids: zip prefixes with at least one geolocation point inside Brazil.
-- Only whether a centroid exists matters here (it drives the missing_location rule);
-- distance_km values are not used by any reconciled KPI.
CREATE OR REPLACE TABLE zip_with_centroid AS
SELECT DISTINCT CAST(geolocation_zip_code_prefix AS INTEGER) AS zip
FROM olist_geolocation_dataset
WHERE geolocation_lat BETWEEN -34.0 AND 6.0
  AND geolocation_lng BETWEEN -74.0 AND -34.0;

-- transform.py:36-49  order_items_summary: one row per order
CREATE OR REPLACE TABLE order_items_summary AS
SELECT
    i.order_id,
    COUNT(i.order_item_id)                    AS n_items,
    COUNT(DISTINCT i.seller_id)               AS n_sellers,
    arg_min(i.seller_id, i.order_item_id)     AS seller_id,        -- "first" after sort by order_item_id
    SUM(i.price)                              AS price_total,
    SUM(i.freight_value)                      AS freight_total,
    SUM(p.product_weight_g) / 1000.0          AS weight_kg          -- SUM of all-NULL is NULL = pandas min_count=1
FROM olist_order_items_dataset i
LEFT JOIN olist_products_dataset p ON p.product_id = i.product_id
GROUP BY i.order_id;

-- transform.py:56-92  build_shipments: one wide row per delivered order
CREATE OR REPLACE TABLE shipments AS
WITH rev AS (
    SELECT order_id, AVG(review_score) AS review_score       -- transform.py:87
    FROM olist_order_reviews_dataset GROUP BY order_id
)
SELECT
    o.order_id,
    o.order_status,
    o.order_purchase_timestamp,
    o.order_approved_at,
    o.order_delivered_carrier_date,
    o.order_delivered_customer_date,
    o.order_estimated_delivery_date,
    c.customer_state,
    s.seller_state,
    ois.seller_id,
    ois.n_items,
    ois.price_total,
    ois.freight_total,
    ois.weight_kg,
    (sz.zip IS NULL OR cz.zip IS NULL)                                                     AS distance_missing,
    (epoch(o.order_estimated_delivery_date) - epoch(o.order_purchase_timestamp)) / 86400.0 AS promised_days,   -- :78
    (epoch(o.order_delivered_customer_date) - epoch(o.order_purchase_timestamp)) / 86400.0 AS transit_days,    -- :79
    (epoch(o.order_delivered_carrier_date)  - epoch(o.order_approved_at)) / 86400.0        AS handling_days_raw, -- :80
    (epoch(o.order_delivered_customer_date) - epoch(o.order_delivered_carrier_date)) / 86400.0 AS last_mile_days_raw, -- :81
    date_diff('day', CAST(o.order_estimated_delivery_date AS DATE),
                     CAST(o.order_delivered_customer_date AS DATE))                        AS days_late,       -- :84
    rev.review_score,                                                                                          -- :88
    s.seller_state || '->' || c.customer_state                                             AS route_id          -- :90
FROM olist_orders_dataset o
LEFT JOIN olist_customers_dataset c ON c.customer_id = o.customer_id
LEFT JOIN order_items_summary ois    ON ois.order_id = o.order_id
LEFT JOIN olist_sellers_dataset s    ON s.seller_id = ois.seller_id
LEFT JOIN zip_with_centroid sz       ON sz.zip = CAST(s.seller_zip_code_prefix AS INTEGER)
LEFT JOIN zip_with_centroid cz       ON cz.zip = CAST(c.customer_zip_code_prefix AS INTEGER)
LEFT JOIN rev                        ON rev.order_id = o.order_id
WHERE o.order_status = 'delivered';                                                                          -- :59

-- quality.py:21-46  every rule evaluated on the original values; NULL comparisons count as "passes"
-- (pandas: rule(df).fillna(False)). One row per order x broken rule, like dq_issues.
CREATE OR REPLACE TABLE dq_issues AS
SELECT order_id, rule_name, dq_action FROM (
    SELECT order_id, 'missing_delivered_date'   AS rule_name, 'reject' AS dq_action FROM shipments WHERE order_delivered_customer_date IS NULL
    UNION ALL SELECT order_id, 'missing_items',            'reject' FROM shipments WHERE n_items IS NULL
    UNION ALL SELECT order_id, 'delivered_before_purchase','reject' FROM shipments WHERE COALESCE(order_delivered_customer_date < order_purchase_timestamp, FALSE)
    UNION ALL SELECT order_id, 'negative_freight',         'reject' FROM shipments WHERE COALESCE(freight_total < 0, FALSE)
    UNION ALL SELECT order_id, 'transit_too_long',         'reject' FROM shipments WHERE COALESCE(transit_days > 120, FALSE)
    UNION ALL SELECT order_id, 'missing_approved_date',    'null:handling_days' FROM shipments WHERE order_approved_at IS NULL
    UNION ALL SELECT order_id, 'missing_carrier_date',     'null:handling_days,last_mile_days' FROM shipments WHERE order_delivered_carrier_date IS NULL
    UNION ALL SELECT order_id, 'carrier_before_approval',  'null:handling_days' FROM shipments WHERE COALESCE(order_delivered_carrier_date < order_approved_at, FALSE)
    UNION ALL SELECT order_id, 'delivered_before_carrier', 'null:last_mile_days' FROM shipments WHERE COALESCE(order_delivered_customer_date < order_delivered_carrier_date, FALSE)
    UNION ALL SELECT order_id, 'missing_location',         'null:distance_km' FROM shipments WHERE distance_missing
);

-- quality.py:66-74  drop rejected rows, NULL the affected stage on the rest
CREATE OR REPLACE TABLE fact_shipment AS
SELECT
    s.* EXCLUDE (handling_days_raw, last_mile_days_raw),
    CASE WHEN COALESCE(s.order_delivered_carrier_date < s.order_approved_at, FALSE) THEN NULL
         ELSE s.handling_days_raw END                                   AS handling_days,
    CASE WHEN COALESCE(s.order_delivered_customer_date < s.order_delivered_carrier_date, FALSE) THEN NULL
         ELSE s.last_mile_days_raw END                                  AS last_mile_days,
    s.days_late > 0                                                     AS is_late          -- transform.py:85
FROM shipments s
WHERE s.order_id NOT IN (SELECT order_id FROM dq_issues WHERE dq_action = 'reject');
