-- Execute after 00_staging.sql with python run_sql.py.
-- Each block is an executable DuckDB query. The same statements are embedded
-- in outputs/answers.csv and outputs/report.md by analyze.py.

-- Q1
SELECT count(*) AS cleaned_delivered_orders_all_weeks FROM clean_orders;

-- Q2
WITH refunds AS (
  SELECT base_order_id, sum(refunded_gmv) AS refunded_gmv
  FROM clean_refunds GROUP BY base_order_id
)
SELECT o.city, sum(o.gmv_num) - sum(coalesce(r.refunded_gmv, 0)) AS net_gmv
FROM clean_orders o
LEFT JOIN refunds r ON r.base_order_id = o.order_id
WHERE o.since_launch
GROUP BY o.city
ORDER BY net_gmv DESC;

-- Q3
SELECT 100.0 * count(*) FILTER (WHERE is_night) / count(*) AS night_order_share_pct
FROM clean_orders WHERE since_launch;

-- Q4
SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart,
       avg(gmv_num) AS average_order_value
FROM clean_orders WHERE since_launch
GROUP BY is_night ORDER BY is_night DESC;

-- Q5
SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart,
       100.0 * avg((delivered_minutes_num <= promised_minutes_num)::INTEGER) AS on_time_pct
FROM clean_orders WHERE since_launch
GROUP BY is_night ORDER BY is_night DESC;

-- Q6
WITH fixed AS (SELECT sum(fixed_cost) AS full_night_store_cost FROM night_store_costs)
SELECT CASE WHEN o.is_night THEN 'Night' ELSE 'Day' END AS daypart,
       count(*) AS orders,
       (sum(o.variable_contribution) - CASE WHEN o.is_night THEN f.full_night_store_cost ELSE 0 END) / count(*) AS contribution_margin_per_order
FROM clean_orders o CROSS JOIN fixed f
WHERE o.since_launch
GROUP BY o.is_night, f.full_night_store_cost
ORDER BY o.is_night DESC;

-- Q7
WITH night_orders AS (
  SELECT city, count(*) AS orders, sum(variable_contribution) AS variable_contribution
  FROM clean_orders WHERE since_launch AND is_night GROUP BY city
), fixed AS (
  SELECT city, sum(fixed_cost) AS store_cost FROM night_store_costs GROUP BY city
)
SELECT n.city, (n.variable_contribution - coalesce(f.store_cost, 0)) / n.orders AS night_margin_per_order
FROM night_orders n LEFT JOIN fixed f USING (city)
ORDER BY night_margin_per_order ASC LIMIT 1;

-- Q8
WITH customer_nights AS (
  SELECT customer_id, count(*) AS night_orders
  FROM clean_orders WHERE since_launch AND is_night GROUP BY customer_id
)
SELECT 100.0 * count(*) FILTER (WHERE night_orders >= 2) / count(*) AS night_repeat_rate_pct,
       count(*) FILTER (WHERE night_orders >= 2) AS repeat_customers,
       count(*) AS night_customers
FROM customer_nights;

-- Q9
WITH linked AS (
  SELECT o.is_night, o.gmv_num, coalesce(sum(r.refunded_gmv), 0) AS refunded_gmv
  FROM clean_orders o
  LEFT JOIN clean_refunds r ON r.base_order_id = o.order_id
  WHERE o.since_launch
  GROUP BY o.order_id, o.is_night, o.gmv_num
)
SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart,
       100.0 * sum(refunded_gmv) / sum(gmv_num) AS refund_rate_pct
FROM linked GROUP BY is_night ORDER BY is_night DESC;

-- Q10
SELECT duplicate_order_rows_removed FROM raw_audit_metrics;

-- Q11
SELECT raw_utc_timestamp_rows FROM raw_audit_metrics;

-- Q12
WITH users AS (
  SELECT a.customer_id, a.experiment_group, count(o.order_id) AS night_orders
  FROM experiment_assignment a
  LEFT JOIN clean_orders o
    ON o.customer_id = a.customer_id AND o.since_launch AND o.is_night
  GROUP BY a.customer_id, a.experiment_group
)
SELECT experiment_group, count(*) AS assigned_users,
       avg(night_orders) AS night_orders_per_assigned_user
FROM users GROUP BY experiment_group ORDER BY experiment_group;
