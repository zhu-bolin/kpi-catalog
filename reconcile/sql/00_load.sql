-- Raw Olist CSVs as DuckDB views. {data_dir} is filled in by reconcile.py.
-- The view names mirror the dbo.* table names the simulated T-SQL reports use,
-- so each translated query can name the same tables as its source.

CREATE OR REPLACE VIEW olist_orders_dataset      AS SELECT * FROM read_csv_auto('{data_dir}/olist_orders_dataset.csv');
CREATE OR REPLACE VIEW olist_order_items_dataset AS SELECT * FROM read_csv_auto('{data_dir}/olist_order_items_dataset.csv');
CREATE OR REPLACE VIEW olist_order_reviews_dataset AS SELECT * FROM read_csv_auto('{data_dir}/olist_order_reviews_dataset.csv');
CREATE OR REPLACE VIEW olist_products_dataset    AS SELECT * FROM read_csv_auto('{data_dir}/olist_products_dataset.csv');
CREATE OR REPLACE VIEW olist_sellers_dataset     AS SELECT * FROM read_csv_auto('{data_dir}/olist_sellers_dataset.csv');
CREATE OR REPLACE VIEW olist_customers_dataset   AS SELECT * FROM read_csv_auto('{data_dir}/olist_customers_dataset.csv');
CREATE OR REPLACE VIEW olist_geolocation_dataset AS SELECT * FROM read_csv_auto('{data_dir}/olist_geolocation_dataset.csv');
