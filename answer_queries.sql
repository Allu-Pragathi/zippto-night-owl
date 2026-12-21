-- DuckDB-style queries for the cleaned staging tables produced by analyze.py.
-- clean_orders: one row per order_id, canonical city, created_ist, delivered non-test orders.
-- clean_refunds: one row per REFUNDED order, base_order_id, refunded_gmv (positive INR).
-- Assignment and store tables retain every assigned customer and store.

-- Q1: delivered orders, all 16 weeks
SELECT COUNT(*) AS delivered_orders
FROM clean_orders;

-- Q2: net GMV by city since launch (refunds assigned to original order city/date)
WITH launch_orders AS (
  SELECT * FROM clean_orders WHERE created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
), refunds AS (
  SELECT base_order_id, SUM(refunded_gmv) AS refunded_gmv
  FROM clean_refunds GROUP BY base_order_id
)
SELECT o.city, SUM(o.gmv) - SUM(COALESCE(r.refunded_gmv, 0)) AS net_gmv
FROM launch_orders o LEFT JOIN refunds r ON r.base_order_id = o.order_id
GROUP BY o.city ORDER BY net_gmv DESC;

-- Q3: night share (night is 00:00 through 03:59 IST)
SELECT 100.0 * COUNT(*) FILTER (WHERE EXTRACT(HOUR FROM created_ist) BETWEEN 0 AND 3) / COUNT(*) AS night_share_pct
FROM clean_orders WHERE created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30';

-- Q4: GMV AOV by night/day
SELECT CASE WHEN EXTRACT(HOUR FROM created_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS band,
       AVG(gmv) AS aov
FROM clean_orders WHERE created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
GROUP BY 1;

-- Q5: on-time delivery by night/day
SELECT CASE WHEN EXTRACT(HOUR FROM created_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS band,
       100.0 * AVG((delivered_minutes <= promised_minutes)::INT) AS on_time_pct
FROM clean_orders WHERE created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
GROUP BY 1;

-- Q6: contribution per order; store cost includes all enabled store-nights, even with no order.
WITH nights AS (
  SELECT COUNT(*) AS night_count
  FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY)
), store_cost AS (
  SELECT city, COUNT(*) * 2300.0 * (SELECT night_count FROM nights) AS cost
  FROM stores WHERE night_enabled GROUP BY city
), enriched AS (
  SELECT o.*, CASE WHEN EXTRACT(HOUR FROM created_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS band,
         0.22 * (gmv - discount) + delivery_fee - rider_cost_per_order - 7.0 AS variable_contribution
  FROM clean_orders o JOIN cost_rider_by_hour c USING (hour)
  WHERE created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
), by_city_band AS (
  SELECT city, band, COUNT(*) AS orders, SUM(variable_contribution) AS variable_contribution
  FROM enriched GROUP BY city, band
)
SELECT b.band,
       (SUM(b.variable_contribution) - CASE WHEN b.band='Night' THEN SUM(sc.cost) ELSE 0 END) / SUM(b.orders) AS margin_per_order
FROM by_city_band b LEFT JOIN store_cost sc USING (city)
GROUP BY b.band;

-- Q7: city with lowest night margin per order
WITH nights AS (
  SELECT COUNT(*) AS night_count
  FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY)
), store_cost AS (
  SELECT city, COUNT(*) * 2300.0 * (SELECT night_count FROM nights) AS cost
  FROM stores WHERE night_enabled GROUP BY city
), night_orders AS (
  SELECT city, COUNT(*) AS orders,
         SUM(0.22*(gmv-discount)+delivery_fee-rider_cost_per_order-7.0) AS variable_contribution
  FROM clean_orders o JOIN cost_rider_by_hour c USING (hour)
  WHERE created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
    AND EXTRACT(HOUR FROM created_ist) BETWEEN 0 AND 3
  GROUP BY city
)
SELECT n.city, (n.variable_contribution-s.cost)/n.orders AS night_margin_per_order
FROM night_orders n JOIN store_cost s USING (city)
ORDER BY night_margin_per_order ASC LIMIT 1;

-- Q8: night repeat rate
WITH counts AS (
  SELECT customer_id, COUNT(*) AS night_orders
  FROM clean_orders
  WHERE created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
    AND EXTRACT(HOUR FROM created_ist) BETWEEN 0 AND 3
  GROUP BY customer_id
)
SELECT 100.0 * COUNT(*) FILTER (WHERE night_orders >= 2) / COUNT(*) AS repeat_rate_pct
FROM counts;

-- Q9: refund rate, refunds linked to their original order's hour band
WITH refunds AS (
  SELECT base_order_id, SUM(refunded_gmv) AS refunded_gmv FROM clean_refunds GROUP BY base_order_id
)
SELECT CASE WHEN EXTRACT(HOUR FROM o.created_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS band,
       100.0 * SUM(COALESCE(r.refunded_gmv, 0)) / SUM(o.gmv) AS refund_rate_pct
FROM clean_orders o LEFT JOIN refunds r ON r.base_order_id=o.order_id
WHERE o.created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
GROUP BY 1;

-- Q10: extra duplicate rows removed
SELECT COUNT(*) - COUNT(DISTINCT order_id) AS duplicate_rows_removed FROM raw_orders;

-- Q11: raw timestamps stamped UTC (literal Z suffix)
SELECT COUNT(*) FILTER (WHERE RIGHT(created_at, 1)='Z') AS utc_stamped_rows FROM raw_orders;

-- Q12: night orders per assigned user and lift (left join preserves assigned users with zero orders)
WITH user_nights AS (
  SELECT a.customer_id, a.experiment_group, COUNT(o.order_id) AS night_orders
  FROM experiment_assignment a
  LEFT JOIN clean_orders o ON o.customer_id=a.customer_id
    AND o.created_ist >= TIMESTAMPTZ '2026-09-28 00:00:00+05:30'
    AND EXTRACT(HOUR FROM o.created_ist) BETWEEN 0 AND 3
  GROUP BY a.customer_id, a.experiment_group
)
SELECT experiment_group, AVG(night_orders) AS night_orders_per_assigned_user
FROM user_nights GROUP BY experiment_group;

