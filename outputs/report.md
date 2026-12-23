# Zippto Night Owl — analysis report

## Executive summary
Cleaned the raw feed to **316,981 delivered, non-test orders**. Since launch, 29,343 of 173,726 delivered orders were placed between 00:00 and 04:00 IST (16.89%). Night contribution margin is **₹-21.52 per order** after charging all enabled store-night costs, including zero-order store-nights; day contribution margin is **₹97.17**.

## Answers to the 12 questions

| # | Question | Answer | Query / calculation |
|---:|---|---|---|
| 1 | Cleaned delivered orders, all 16 weeks | 316981 | `SELECT count(*) AS cleaned_delivered_orders_all_weeks FROM clean_orders;` |
| 2 | Net GMV by city since launch, ranked | 1. Bengaluru: ₹32,123,771.74; 2. Mumbai: ₹29,164,027.49; 3. Gurugram: ₹17,017,372.66; 4. Hyderabad: ₹16,815,852.52 | `WITH refunds AS ( SELECT base_order_id, sum(refunded_gmv) AS refunded_gmv FROM clean_refunds GROUP BY base_order_id ) SELECT o.city, sum(o.gmv_num) - sum(coalesce(r.refunded_gmv, 0)) AS net_gmv FROM clean_orders o LEFT JOIN refunds r ON r.base_order_id = o.order_id WHERE o.since_launch GROUP BY o.city ORDER BY net_gmv DESC;` |
| 3 | Night share of delivered orders since launch | 16.89% (29,343/173,726) | `SELECT 100.0 * count(*) FILTER (WHERE is_night) / count(*) AS night_order_share_pct FROM clean_orders WHERE since_launch;` |
| 4 | Average GMV AOV since launch | Night ₹475.08; day ₹575.30 | `SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart, avg(gmv_num) AS average_order_value FROM clean_orders WHERE since_launch GROUP BY is_night ORDER BY is_night DESC;` |
| 5 | On-time delivery since launch | Night 80.31%; day 66.58% | `SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart, 100.0 * avg((delivered_minutes_num <= promised_minutes_num)::INTEGER) AS on_time_pct FROM clean_orders WHERE since_launch GROUP BY is_night ORDER BY is_night DESC;` |
| 6 | Contribution margin/order since launch | Night ₹-21.52; day ₹97.17 | `WITH fixed AS (SELECT sum(fixed_cost) AS full_night_store_cost FROM night_store_costs) SELECT CASE WHEN o.is_night THEN 'Night' ELSE 'Day' END AS daypart, count(*) AS orders, (sum(o.variable_contribution) - CASE WHEN o.is_night THEN f.full_night_store_cost ELSE 0 END) / count(*) AS contribution_margin_per_order FROM clean_orders o CROSS JOIN fixed f WHERE o.since_launch GROUP BY o.is_night, f.full_night_store_cost ORDER BY o.is_night DESC;` |
| 7 | City with most negative night contribution margin/order | Hyderabad: ₹-52.14 per night order | `WITH night_orders AS ( SELECT city, count(*) AS orders, sum(variable_contribution) AS variable_contribution FROM clean_orders WHERE since_launch AND is_night GROUP BY city ), fixed AS ( SELECT city, sum(fixed_cost) AS store_cost FROM night_store_costs GROUP BY city ) SELECT n.city, (n.variable_contribution - coalesce(f.store_cost, 0)) / n.orders AS night_margin_per_order FROM night_orders n LEFT JOIN fixed f USING (city) ORDER BY night_margin_per_order ASC LIMIT 1;` |
| 8 | Night repeat rate since launch | 85.72% (7,687/8,968 customers) | `WITH customer_nights AS ( SELECT customer_id, count(*) AS night_orders FROM clean_orders WHERE since_launch AND is_night GROUP BY customer_id ) SELECT 100.0 * count(*) FILTER (WHERE night_orders >= 2) / count(*) AS night_repeat_rate_pct, count(*) FILTER (WHERE night_orders >= 2) AS repeat_customers, count(*) AS night_customers FROM customer_nights;` |
| 9 | Refunded GMV as % of GMV since launch | Night 2.72%; Day 1.81% | `WITH linked AS ( SELECT o.is_night, o.gmv_num, coalesce(sum(r.refunded_gmv), 0) AS refunded_gmv FROM clean_orders o LEFT JOIN clean_refunds r ON r.base_order_id = o.order_id WHERE o.since_launch GROUP BY o.order_id, o.is_night, o.gmv_num ) SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart, 100.0 * sum(refunded_gmv) / sum(gmv_num) AS refund_rate_pct FROM linked GROUP BY is_night ORDER BY is_night DESC;` |
| 10 | Duplicate order rows removed | 3,702 extra rows across 3,702 duplicated IDs | `SELECT duplicate_order_rows_removed FROM raw_audit_metrics;` |
| 11 | Raw UTC-stamped timestamp rows | 102,224 of 340,249 | `SELECT raw_utc_timestamp_rows FROM raw_audit_metrics;` |
| 12 | Night orders per assigned user since launch | Free delivery 0.7467; control 0.6501; lift 14.85% (95% CI 9.99% to 19.72%) | `WITH users AS ( SELECT a.customer_id, a.experiment_group, count(o.order_id) AS night_orders FROM experiment_assignment a LEFT JOIN clean_orders o ON o.customer_id = a.customer_id AND o.since_launch AND o.is_night GROUP BY a.customer_id, a.experiment_group ) SELECT experiment_group, count(*) AS assigned_users, avg(night_orders) AS night_orders_per_assigned_user FROM users GROUP BY experiment_group ORDER BY experiment_group;` |

## Data quality audit

| Issue | Before | After / retained | Fix |
|---|---:|---:|---|
| Raw rows | 340,249 | 340,249 | No row-level filtering |
| Exact duplicate full rows | 1,133 | 0 | Identical records; collapsed with the repeated order_id group |
| Repeated order_id rows that were not exact full-row copies | 2,569 | 0 | Same order_id but different raw row representation; GMV and status agree within every repeated-ID group |
| Extra rows from repeated order_id values | 3,702 | 0 | One row retained per order_id; duplicate groups had no conflicting GMV/status values |
| Repeated order_id groups with conflicting GMV/status | 0 | 0 | No observed groups; repeated rows carry the same GMV and status |
| Test order rows | 917 | 0 | 900 unique test IDs remained after deduplication; all excluded |
| Delivered non-test rows | 320,442 | 316,981 | Deduplicated and retained for business metrics |
| Negative refund rows | 10,128 | 10,005 | Deduplicated and retained separately; -R suffix linked all to base order IDs; refund hour assigned from original order |
| Cancelled rows | 8,793 | 0 | Excluded from delivered-order metrics |
| Naive app timestamp rows | 238,025 | 0 | Interpreted as IST and normalized to Asia/Kolkata timestamps |
| UTC-stamped rows | 102,224 | 0 | legacy_pos/Z timestamps converted to Asia/Kolkata; app naive timestamps interpreted as IST |
| Rows with non-canonical city spelling | 102,359 | 0 | Mapped aliases; store dimension used as operational city |
| Order rows with customer ID absent from customers.csv | 917 | 0 | All orphan rows are test orders; excluded from the clean analysis |
| Order rows with store ID absent from stores.csv | 0 | 0 | No unmatched store IDs |
| Order rows with rider ID absent from riders.csv | 0 | 0 | No unmatched rider IDs |
| Order/store city mismatches | 0 | 0 | No mismatches after alias normalization; store dimension is the city authority |
| Order/rider city mismatches | 0 | 0 | No mismatches after alias normalization |
| Duplicate customer dimension IDs | 0 | 0 | No duplicates in customers.csv |
| Duplicate store dimension IDs | 0 | 0 | No duplicates in stores.csv |
| Duplicate rider dimension IDs | 0 | 0 | No duplicates in riders.csv |
| Duplicate experiment assignment IDs | 0 | 0 | One assignment per customer |
| Customers absent from experiment assignment | 0 | 0 | All customers have one assigned experiment group |
| Missing/duplicate rider cost hours | 0 | 0 | One rider cost row for every hour 0–23 |
| Refund rows not linked to a clean delivered order | 0 | 0 | Excluded from refund rates and net GMV; check noted |

## File-by-file audit

| File | Rows / entries | Unique key count | How it was used |
|---|---:|---:|---|
| `orders.csv` | 340,249 | 336,547 | Orders, refunds, timestamps, quality fixes, business metrics |
| `customers.csv` | 42,000 | 42,000 | Customer city, reference check, experiment population |
| `stores.csv` | 28 | 28 | Canonical operating city and night-enabled store costs |
| `riders.csv` | 240 | 240 | Rider reference and city consistency checks |
| `experiment_assignment.csv` | 42,000 | 42,000 | Intention-to-treat group and assigned-user denominators |
| `cost_rider_by_hour.csv` | 24 | 24 | Rider cost per order by IST hour |
| `cost_sheet.json` | 4 | 4 | Goods margin, packaging, night store cost |
| `README.md + questions.md` | — | — | Source definitions and all 12 business questions |

## Unit economics build-up

Net revenue is 22% of (GMV minus discounts) plus delivery fees. We subtract hour-specific rider cost and ₹7 packaging per order; the full ₹2,060,800 night-store bill is charged to night orders across 56 launch-period nights.

| Segment | Orders | GMV (₹) | Discounts (₹) | Net revenue (₹) | Rider cost (₹) | Packaging (₹) | Night store cost (₹) | Contribution margin (₹) | Margin/order (₹) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Night | 29,343 | 13,940,154.26 | 318,078.94 | 3,336,581.57 | 1,701,894.00 | 205,401.00 | 2,060,800.00 | -631,513.43 | -21.52 |
| Day | 144,383 | 83,063,651.18 | 1,693,106.82 | 20,067,264.76 | 5,026,270.00 | 1,010,681.00 | 0.00 | 14,030,313.76 | 97.17 |

### Contribution margin by city and hour band

The night row for each city includes its full enabled-store night cost. Other bands have no night store charge.

| City | Hour band | Orders | Variable contribution (₹) | Night store cost (₹) | Contribution margin/order (₹) |
|---|---|---:|---:|---:|---:|
| Bengaluru | 00-03 Night | 10,070 | 497,384.28 | 515,200.00 | -1.77 |
| Bengaluru | 04-07 Early morning | 1,432 | 144,454.04 | 0.00 | 100.88 |
| Bengaluru | 08-11 Morning | 8,835 | 858,645.54 | 0.00 | 97.19 |
| Bengaluru | 12-15 Midday | 10,203 | 1,016,373.59 | 0.00 | 99.62 |
| Bengaluru | 16-19 Evening | 14,848 | 1,439,787.50 | 0.00 | 96.97 |
| Bengaluru | 20-23 Late evening | 13,361 | 1,261,834.70 | 0.00 | 94.44 |
| Gurugram | 00-03 Night | 5,239 | 249,820.05 | 515,200.00 | -50.65 |
| Gurugram | 04-07 Early morning | 789 | 75,605.06 | 0.00 | 95.82 |
| Gurugram | 08-11 Morning | 4,624 | 455,544.18 | 0.00 | 98.52 |
| Gurugram | 12-15 Midday | 5,479 | 542,180.06 | 0.00 | 98.96 |
| Gurugram | 16-19 Evening | 7,915 | 777,965.66 | 0.00 | 98.29 |
| Gurugram | 20-23 Late evening | 6,963 | 664,507.17 | 0.00 | 95.43 |
| Hyderabad | 00-03 Night | 5,061 | 251,303.83 | 515,200.00 | -52.14 |
| Hyderabad | 04-07 Early morning | 768 | 76,721.58 | 0.00 | 99.90 |
| Hyderabad | 08-11 Morning | 4,755 | 458,692.40 | 0.00 | 96.47 |
| Hyderabad | 12-15 Midday | 5,435 | 532,875.63 | 0.00 | 98.05 |
| Hyderabad | 16-19 Evening | 7,749 | 758,558.94 | 0.00 | 97.89 |
| Hyderabad | 20-23 Late evening | 6,874 | 658,000.46 | 0.00 | 95.72 |
| Mumbai | 00-03 Night | 8,973 | 430,778.42 | 515,200.00 | -9.41 |
| Mumbai | 04-07 Early morning | 1,340 | 129,385.90 | 0.00 | 96.56 |
| Mumbai | 08-11 Morning | 8,002 | 782,564.62 | 0.00 | 97.80 |
| Mumbai | 12-15 Midday | 9,387 | 924,764.95 | 0.00 | 98.52 |
| Mumbai | 16-19 Evening | 13,445 | 1,308,502.37 | 0.00 | 97.32 |
| Mumbai | 20-23 Late evening | 12,179 | 1,163,349.41 | 0.00 | 95.52 |

City values before standardization: `Bengaluru` 80,300, `Mumbai` 72,839, `Gurugram` 42,640, `Hyderabad` 42,111, `Bombay` 15,687, `mumbai` 15,577, `bengaluru` 11,624, `Bangalore` 11,578, `BLR` 11,501, `Gurgaon` 9,228, `gurugram` 9,088, `hyderabad` 9,041, `Hyd` 9,035.

### City decision scenario

Each city uses its own full night-enabled store-night cost, including no-order nights. The proposed action is a test design tied to the observed deficit, not a claim that an unobserved policy scenario has already happened.

| City | Night orders | Variable contribution (₹) | Fixed store cost (₹) | Margin/order (₹) | Decision scenario |
|---|---:|---:|---:|---:|---|
| Hyderabad | 5,061 | 251,303.83 | 515,200.00 | -52.14 | Projection: largest deficit; test store-level hours/coverage before expanding or subsidizing night demand. |
| Gurugram | 5,239 | 249,820.05 | 515,200.00 | -50.65 | Projection: large deficit; test narrower overnight coverage at stronger stores with comparison stores. |
| Mumbai | 8,973 | 430,778.42 | 515,200.00 | -9.41 | Projection: smallest deficit after Bengaluru; test a minimum basket or paid-fee offer against the current policy. |
| Bengaluru | 10,070 | 497,384.28 | 515,200.00 | -1.77 | Projection: near break-even; retain the current night footprint and test regular delivery fees against free delivery. |

### Night orders per enabled store-night by city

Store-nights equal each city's night-enabled store count multiplied by the 56 launch-period calendar nights, including zero-order nights.

| City | Night-enabled stores | Store-nights | Night orders | Orders/store-night |
|---|---:|---:|---:|---:|
| Hyderabad | 4 | 224 | 5,061 | 22.59 |
| Gurugram | 4 | 224 | 5,239 | 23.39 |
| Mumbai | 4 | 224 | 8,973 | 40.06 |
| Bengaluru | 4 | 224 | 10,070 | 44.96 |

## Experiment readout

Assignment has 21,098 free-delivery users and 20,902 controls (50.23%/49.77%). City randomization chi-square p-value: 0.4925. Pre-launch delivered order frequency differs by -0.007 per user (p=0.826); pre-launch GMV differs by ₹-11.13 per user (p=0.534). Outcomes use assigned-user denominators; AOV rows are conditional on having the relevant orders and are descriptive rather than clean causal estimands.

| Outcome | Free delivery | Control | Difference (95% CI) | Welch p |
|---|---:|---:|---:|---:|
| Delivered-order conversion (per assigned user) | 0.8950 | 0.8946 | 0.0004 (-0.0055, 0.0063) | 0.8909 |
| Delivered orders per assigned user | 4.2006 | 4.0714 | 0.1292 (0.0635, 0.1949) | 0.0001155 |
| Night conversion (per assigned user) | 0.2153 | 0.2118 | 0.0035 (-0.0043, 0.0114) | 0.3773 |
| Night delivered orders per assigned user | 0.7467 | 0.6501 | 0.0966 (0.0670, 0.1262) | 1.661e-10 |
| Mean user-level AOV among users with orders (descriptive) | 563.1214 | 560.7464 | 2.3750 (-1.0100, 5.7600) | 0.1691 |
| Mean user-level night AOV among users with night orders (descriptive) | 473.8930 | 474.3380 | -0.4450 (-6.4473, 5.5572) | 0.8845 |
| Night variable contribution per assigned user (INR; excludes fixed store costs) | 27.8211 | 40.2984 | -12.4774 (-14.1554, -10.7993) | 5.503e-48 |
| Contribution margin per assigned user (INR) | 315.4064 | 322.6656 | -7.2593 (-13.5727, -0.9458) | 0.02422 |

Contribution margin per assigned user is ₹-7.26 lower under free delivery (95% CI ₹-13.57 to ₹-0.95; p=0.0242). The approximate minimum detectable effect at 80% power and two-sided 5% alpha is ₹9.02 per assigned user, using the observed pooled standard deviation and arm sizes. Smaller effects could be missed by this experiment.

### Refund sensitivity

Primary contribution margin excludes refunds because refund recovery and handling costs are not supplied. The sensitivity below subtracts every linked refund's full GMV from contribution as a conservative loss scenario; it is not the primary margin definition.

| Segment | Base margin/order (refunds excluded) | Refunded GMV/order | Sensitivity margin/order (full refunded GMV subtracted) |
|---|---:|---:|---:|
| Night | ₹-21.52 | ₹12.92 | ₹-34.44 |
| Day | ₹97.17 | ₹10.42 | ₹86.76 |

### Novelty by week

The relative night-order lift fell from 36.6% in week 1 to -0.0% in week 8 (free delivery versus control). The absolute difference moved from 0.0290 to -0.0000 night orders/user. A descriptive linear trend is -0.0034 orders/user per week (p=0.0018, R²=0.825); this is consistent with a novelty effect, though eight weekly aggregate points are too few to establish a durable trend. Full rates are in `outputs/weekly_experiment.csv`.

## Bonus analysis

### Do night users also order more during the day?

| Period | Night-user day orders/user | Users without a night order: day orders/user | Difference (95% CI) | p |
|---|---:|---:|---:|---:|
| Since launch | 3.439 (n=8,968) | 3.437 (n=33,032) | 0.002 (-0.069, 0.073) | 0.96 |
| Before launch | 3.454 (n=8,968) | 3.399 (n=33,032) | 0.055 (-0.016, 0.126) | 0.13 |

This is a descriptive comparison by observed night-user status, not proof that night ordering causes more or fewer daytime orders.

### Four-week night demand forecast

A day-of-week mean model fit on launch weeks 1–6 predicted holdout weeks 7–8 with MAE 23.4 orders/day, RMSE 29.3, and MAPE 4.8%. The forecast then refits weekday means on the most recent four observed weeks. That observed baseline averaged 3,570 night orders/week. Forecast dates are 23 Nov–20 Dec 2026; the rough 95% range uses the holdout RMSE and is not a causal policy interval.

| Date | Weekday | Forecast night orders | Rough lower range | Rough upper range |
|---|---|---:|---:|---:|
| 2026-11-23 | Monday | 502 | 445 | 560 |
| 2026-11-24 | Tuesday | 521 | 464 | 579 |
| 2026-11-25 | Wednesday | 525 | 468 | 582 |
| 2026-11-26 | Thursday | 488 | 430 | 545 |
| 2026-11-27 | Friday | 516 | 459 | 574 |
| 2026-11-28 | Saturday | 513 | 456 | 570 |
| 2026-11-29 | Sunday | 504 | 447 | 562 |
| 2026-11-30 | Monday | 502 | 445 | 560 |
| 2026-12-01 | Tuesday | 521 | 464 | 579 |
| 2026-12-02 | Wednesday | 525 | 468 | 582 |
| 2026-12-03 | Thursday | 488 | 430 | 545 |
| 2026-12-04 | Friday | 516 | 459 | 574 |
| 2026-12-05 | Saturday | 513 | 456 | 570 |
| 2026-12-06 | Sunday | 504 | 447 | 562 |
| 2026-12-07 | Monday | 502 | 445 | 560 |
| 2026-12-08 | Tuesday | 521 | 464 | 579 |
| 2026-12-09 | Wednesday | 525 | 468 | 582 |
| 2026-12-10 | Thursday | 488 | 430 | 545 |
| 2026-12-11 | Friday | 516 | 459 | 574 |
| 2026-12-12 | Saturday | 513 | 456 | 570 |
| 2026-12-13 | Sunday | 504 | 447 | 562 |
| 2026-12-14 | Monday | 502 | 445 | 560 |
| 2026-12-15 | Tuesday | 521 | 464 | 579 |
| 2026-12-16 | Wednesday | 525 | 468 | 582 |
| 2026-12-17 | Thursday | 488 | 430 | 545 |
| 2026-12-18 | Friday | 516 | 459 | 574 |
| 2026-12-19 | Saturday | 513 | 456 | 570 |
| 2026-12-20 | Sunday | 504 | 447 | 562 |

Ending free delivery could lower demand; this baseline assumes recent weekday patterns continue and does not estimate a new fee-policy effect.

## Method notes and limitations

- `app` timestamps without an offset are interpreted as IST. `legacy_pos` timestamps marked `Z` are UTC and converted to IST before night classification.
- Duplicate types are reported separately: 1,133 exact full-row copies and 2,569 rows with a repeated `order_id` but a non-identical raw representation. All 3,702 extra repeated-ID rows were removed; none of the repeated-ID groups conflict on GMV or status. `REFUNDED` rows use the `-R` suffix and are linked to their base order. Refunds are assigned to the original order time.
- Net revenue is 22% of (GMV − discount) plus delivery fee. **Contribution margin excludes refunds** because the supplied cost sheet has no refund recovery or reverse-logistics cost. Refunds are included in net GMV and refund-rate metrics. Rider cost is hour-specific; packaging costs ₹7/order. Night store cost is ₹2,300 per enabled store-night from launch through the last observed delivered-order date, including zero-order nights.
- The brief requests experiment conversion, frequency, AOV and margin. With no impressions/session table, conversion is defined as the share of assigned users with at least one delivered order. Frequency is delivered orders per assigned user. Margin assigns each city's total fixed night-store cost equally across assigned users in that city; the same city cost allocation applies to both randomized arms.
- Standard errors and p-values use independent user-level Welch comparisons. Confidence intervals are 1.96×SE normal intervals; this is a transparent large-sample approximation. AOV is a post-treatment conditional metric and should not be described as causal without qualification.
- The per-city fixed-cost margin uses all night-enabled store-nights, including those with zero orders. The raw timestamp count is based on literal UTC `Z` stamps.
- The dashboard downloads the public challenge ZIP at runtime and cleans it in memory. No order-level or customer-level data is stored in the repository. Dashboard source is in `dashboard.py`.

## CFO memo

**Decision: Keep midnight-to-4 AM delivery open, end blanket free delivery, and test city-level fee and coverage changes against control stores.**

## Evidence

1. **Night demand is meaningful and the service still loses money.** Night orders are 16.89% of post-launch delivered orders. Night repeat is 85.72%. After rider, packaging, and all 56 nights of enabled-store costs (including zero-order store-nights), night contribution is **−₹21.52/order**. Day contribution is **+₹97.17/order**. Refunds are not deducted from contribution margin because the brief has no refund recovery or reverse-logistics cost.
2. **Free delivery grows night frequency without improving night conversion or basket value.** Night orders per assigned user are 0.7467 versus 0.6501 in control, a 14.85% lift (95% CI 9.99%–19.72%). Night conversion is 21.53% versus 21.18% (difference +0.35 percentage points; 95% CI −0.43 to +1.14 pp; p=0.377). Night AOV is ₹473.89 versus ₹474.34 among users with night orders (difference −₹0.45; 95% CI −₹6.45 to +₹5.56; p=0.884). Night variable contribution is ₹27.82 versus ₹40.30 per assigned user, a −₹12.48 difference (95% CI −₹14.16 to −₹10.80; p<0.001). Overall contribution margin per assigned user is ₹7.26 lower with free delivery.
3. **The economics vary by city, so one national policy is too blunt.** Bengaluru is close to break-even; Hyderabad and Gurugram have the deepest deficits. Night orders per enabled store-night help distinguish low demand from broad fixed-cost allocation. Treat each proposed city action below as a projection to test, not a measured outcome.

## City actions

| City | Current night margin/order | Action |
|---|---:|---|
| Bengaluru | −₹1.77 | **Projection:** retain the footprint and test regular fees against free delivery. |
| Mumbai | −₹9.41 | **Projection:** test a paid fee or minimum basket against the current policy. |
| Gurugram | −₹50.65 | **Projection:** test narrower coverage at stronger stores with comparison stores. |
| Hyderabad | −₹52.14 | **Projection:** test store hours and coverage before expansion or subsidy. |

## Risks and next step

Contribution margin per assigned user is ₹7.26 lower under free delivery (95% CI −₹13.57 to −₹0.95); the approximate 80%-power MDE is ₹9.02. The free-delivery relative night-order lift falls from about 37% in week 1 to approximately 0% in week 8. Eight weekly comparisons are suggestive, not proof that habit disappears. There is no impression/session table, so conversion means at least one delivered order per assigned user. AOV is conditional on ordering and is descriptive. The four-week demand forecast is a weekday-pattern baseline, not a fee-ending causal estimate; removing free delivery could reduce demand. Run the city tests with a control, score full store-night contribution including nights with zero orders, and review after four weeks.

## AI judgment

- **Where AI helped:** draft the pandas cleaning and unit-economics pipeline, the DuckDB staging/query layer, and the Streamlit layout. The checked business numbers come from rerunning those scripts against the supplied tables.
- **How I checked it:** reconciled raw and clean row counts; compared all 12 reviewed DuckDB query outputs to the Python analysis; checked city and pre-period experiment balance; and backtested the weekday forecast on launch weeks 7–8.
- **One place the first draft was wrong:** the first DuckDB city view selected the original orders.city field even after it had created a canonical store-city field. The 12-query run split Bengaluru, Mumbai, Gurugram, and Hyderabad into aliases and gave the wrong city totals and night margin. Comparing against the Python outputs exposed the mismatch; the staging view now excludes the raw city field and uses the store's canonical city.
- **Chat status:** the dashboard runs only the 12 reviewed questions with their checked DuckDB SQL. It does not generate SQL from custom prompts, call an AI API, or use an API key.

