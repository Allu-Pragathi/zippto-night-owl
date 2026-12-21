-- DuckDB staging views. Run from the project root after python download_data.py.
SET TimeZone = 'Asia/Kolkata';

CREATE OR REPLACE VIEW raw_orders AS
SELECT * FROM read_csv_auto('orders.csv', header = true, all_varchar = true);
CREATE OR REPLACE VIEW customers AS
SELECT * FROM read_csv_auto('customers.csv', header = true, all_varchar = true);
CREATE OR REPLACE VIEW stores AS
SELECT * FROM read_csv_auto('stores.csv', header = true, all_varchar = true);
CREATE OR REPLACE VIEW riders AS
SELECT * FROM read_csv_auto('riders.csv', header = true, all_varchar = true);
CREATE OR REPLACE VIEW experiment_assignment AS
SELECT * FROM read_csv_auto('experiment_assignment.csv', header = true, all_varchar = true);
CREATE OR REPLACE VIEW cost_rider_by_hour AS
SELECT * FROM read_csv_auto('cost_rider_by_hour.csv', header = true, all_varchar = true);
CREATE OR REPLACE VIEW cost_assumptions AS
SELECT * FROM read_json_auto('cost_sheet.json');

CREATE OR REPLACE VIEW raw_orders_parsed AS
SELECT *,
  CASE
    WHEN lower(trim(source_system)) = 'legacy_pos'
      THEN timezone('Asia/Kolkata', try_cast(created_at AS TIMESTAMPTZ))
    ELSE try_cast(created_at AS TIMESTAMP)
  END AS created_ist,
  CASE lower(trim(city))
    WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
    WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
    WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
    WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad'
  END AS city_clean,
  try_cast(gmv AS DOUBLE) AS gmv_num,
  try_cast(discount AS DOUBLE) AS discount_num,
  try_cast(delivery_fee AS DOUBLE) AS delivery_fee_num,
  try_cast(promised_minutes AS DOUBLE) AS promised_minutes_num,
  try_cast(delivered_minutes AS DOUBLE) AS delivered_minutes_num,
  lower(trim(is_test)) IN ('true', '1', 'yes') AS is_test_bool
FROM raw_orders;

CREATE OR REPLACE VIEW order_rows_deduped AS
SELECT * EXCLUDE (order_row)
FROM (
  SELECT *, row_number() OVER (PARTITION BY order_id ORDER BY created_ist, order_id) AS order_row
  FROM raw_orders_parsed
)
WHERE order_row = 1;

CREATE OR REPLACE VIEW raw_audit_metrics AS
SELECT
  count(*) - count(DISTINCT order_id) AS duplicate_order_rows_removed,
  count(*) FILTER (WHERE right(trim(created_at), 1) = 'Z') AS raw_utc_timestamp_rows,
  count(*) AS raw_row_count
FROM raw_orders;

CREATE OR REPLACE VIEW clean_refunds AS
SELECT *, regexp_replace(order_id, '-R$', '') AS base_order_id, abs(gmv_num) AS refunded_gmv
FROM order_rows_deduped
WHERE upper(status) = 'REFUNDED' AND NOT is_test_bool;

CREATE OR REPLACE VIEW clean_orders AS
WITH delivered AS (
  SELECT * FROM order_rows_deduped
  WHERE upper(status) = 'DELIVERED' AND NOT is_test_bool
),
with_store_city AS (
  SELECT d.* EXCLUDE (city), coalesce(
    CASE lower(trim(s.city))
      WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
      WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
      WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
      WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad'
    END,
    d.city_clean
  ) AS city,
  coalesce(lower(trim(s.night_enabled)) IN ('true', '1', 'yes'), false) AS night_enabled
  FROM delivered d LEFT JOIN stores s USING (store_id)
),
with_cost AS (
  SELECT o.*, c.cost AS rider_cost,
    a.packaging_cost_per_order AS packaging_cost,
    a.gross_margin_on_goods * (o.gmv_num - o.discount_num) + o.delivery_fee_num - c.cost - a.packaging_cost_per_order AS variable_contribution,
    extract(hour FROM o.created_ist)::INTEGER AS hour
  FROM with_store_city o
  CROSS JOIN cost_assumptions a
  LEFT JOIN (SELECT try_cast(hour AS INTEGER) AS hour, try_cast(rider_cost_per_order AS DOUBLE) AS cost FROM cost_rider_by_hour) c
    ON c.hour = extract(hour FROM o.created_ist)::INTEGER
)
SELECT *, hour BETWEEN 0 AND 3 AS is_night,
  created_ist >= TIMESTAMP '2026-09-28 00:00:00' AS since_launch,
  CASE WHEN created_ist >= TIMESTAMP '2026-09-28 00:00:00'
    THEN floor(date_diff('day', DATE '2026-09-28', created_ist::DATE) / 7) + 1
    ELSE NULL END AS launch_week
FROM with_cost;

CREATE OR REPLACE VIEW night_store_costs AS
WITH dates AS (
  SELECT d::DATE AS night_date
  FROM generate_series(
    DATE '2026-09-28',
    (SELECT max(created_ist::DATE) FROM clean_orders WHERE since_launch),
    INTERVAL 1 DAY
  ) AS t(d)
), enabled AS (
  SELECT CASE lower(trim(city))
    WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
    WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
    WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
    WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad'
  END AS city, count(*) AS enabled_stores
  FROM stores WHERE lower(trim(night_enabled)) IN ('true', '1', 'yes') GROUP BY 1
)
SELECT e.city, d.night_date, e.enabled_stores,
       e.enabled_stores * a.night_store_cost_per_store_per_night_inr AS fixed_cost
FROM enabled e CROSS JOIN dates d CROSS JOIN cost_assumptions a;
