# Zippto Night Owl — analysis report

## Executive summary
Cleaned the raw feed to **316,981 delivered, non-test orders**. Since launch, 29,343 of 173,726 delivered orders were placed between 00:00 and 04:00 IST (16.89%). Night contribution margin is **₹-21.52 per order** after charging all enabled store-night costs, including zero-order store-nights; day contribution margin is **₹97.17**.

## Answers to the 12 questions

| # | Question | Answer | Query / calculation |
|---:|---|---|---|
| 1 | Cleaned delivered orders, all 16 weeks | 316981 | `COUNT(*) FROM cleaned_orders WHERE status='DELIVERED' AND is_test=FALSE` |
| 2 | Net GMV by city since launch, ranked | 1. Bengaluru: ₹32,123,771.74; 2. Mumbai: ₹29,164,027.49; 3. Gurugram: ₹17,017,372.66; 4. Hyderabad: ₹16,815,852.52 | `SUM(delivered.gmv) - SUM(linked_refund.refunded_gmv) GROUP BY city` |
| 3 | Night share of delivered orders since launch | 16.89% (29,343/173,726) | `COUNTIF(hour BETWEEN 0 AND 3) / COUNT(*)` |
| 4 | Average GMV AOV since launch | Night ₹475.08; day ₹575.30 | `AVG(gmv) GROUP BY night_flag` |
| 5 | On-time delivery since launch | Night 80.31%; day 66.58% | `100*AVG(delivered_minutes <= promised_minutes) GROUP BY night_flag` |
| 6 | Contribution margin/order since launch | Night ₹-21.52; day ₹97.17 | `SUM(0.22*(gmv-discount)+delivery_fee-rider_cost-packaging_cost-night_store_fixed_cost)/COUNT(*) GROUP BY night_flag` |
| 7 | City with most negative night contribution margin/order | Hyderabad: ₹-52.14 per night order | `ORDER BY (SUM(variable_contribution)-SUM(all_city_store_night_cost))/COUNT(night_orders) ASC LIMIT 1` |
| 8 | Night repeat rate since launch | 85.72% (7,687/8,968 customers) | `COUNT(customers with >=2 night orders)/COUNT(customers with >=1 night order)` |
| 9 | Refunded GMV as % of GMV since launch | Night 2.72%; Day 1.81% | `SUM(ABS(linked_refund.gmv))/SUM(delivered.gmv) GROUP BY order_time_night_flag` |
| 10 | Duplicate order rows removed | 3,702 extra rows across 3,702 duplicated IDs | `COUNT(*) - COUNT(DISTINCT order_id) on raw orders` |
| 11 | Raw UTC-stamped timestamp rows | 102,224 of 340,249 | `COUNTIF(created_at ends with 'Z')` |
| 12 | Night orders per assigned user since launch | Free delivery 0.7467; control 0.6501; lift 14.85% (95% CI 9.99% to 19.72%) | `SUM(night_order_count)/COUNT(assigned_users) by experiment_group; ratio-of-means lift with delta-method CI` |

## Data quality audit

| Issue | Before | After / retained | Fix |
|---|---:|---:|---|
| Raw rows | 340,249 | 340,249 | No row-level filtering |
| Duplicate order rows | 3,702 | 0 | Kept one row per order_id after normalizing timestamp and city |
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

## Experiment readout

Assignment has 21,098 free-delivery users and 20,902 controls (50.23%/49.77%). City randomization chi-square p-value: 0.4925. Pre-launch delivered order frequency differs by -0.007 per user (p=0.826); pre-launch GMV differs by ₹-11.13 per user (p=0.534). The table uses user-level intent-to-treat outcomes; AOV is conditional on an assigned user having delivered orders, so it is descriptive rather than a clean causal estimand.

| Outcome | Free delivery | Control | Difference (95% CI) | Welch p |
|---|---:|---:|---:|---:|
| Delivered-order conversion (per assigned user) | 0.8950 | 0.8946 | 0.0004 (-0.0055, 0.0063) | 0.8909 |
| Delivered orders per assigned user | 4.2006 | 4.0714 | 0.1292 (0.0635, 0.1949) | 0.0001155 |
| Night delivered orders per assigned user | 0.7467 | 0.6501 | 0.0966 (0.0670, 0.1262) | 1.661e-10 |
| Mean user-level AOV among users with orders (descriptive) | 563.1214 | 560.7464 | 2.3750 (-1.0100, 5.7600) | 0.1691 |
| Contribution margin per assigned user (INR) | 315.4064 | 322.6656 | -7.2593 (-13.5727, -0.9458) | 0.02422 |

### Novelty by week

Free-minus-control night orders per assigned user fell from 0.0290 in week 1 to -0.0000 in week 8. A descriptive linear trend is -0.0034 orders/user per week (p=0.0018, R²=0.825); this is consistent with a novelty effect, though eight weekly aggregate points are too few to establish a durable trend. Full weekly rates are in `outputs/weekly_experiment.csv`.

## Method notes and limitations

- `app` timestamps without an offset are interpreted as IST. `legacy_pos` timestamps marked `Z` are UTC and converted to IST before night classification.
- Duplicate ingestion rows are identified by `order_id`; the dataset has no conflicting business values across repeated IDs. `REFUNDED` rows use the `-R` suffix and are linked to the base order ID. Refund assignment to night/day follows the original order timestamp.
- Net revenue is 22% of (GMV − discount) plus delivery fee. Rider cost is hour-specific; packaging costs ₹7/order. Night store cost is ₹2,300 per enabled store-night for each calendar date from launch through the last observed delivered order date. Full costs for zero-order store-nights remain in aggregate margin, rather than disappearing from the denominator.
- The brief requests experiment conversion, frequency, AOV and margin. With no impressions/session table, conversion is defined as the share of assigned users with at least one delivered order. Frequency is delivered orders per assigned user. Margin assigns each city's total fixed night-store cost equally across assigned users in that city; the same city cost allocation applies to both randomized arms.
- Standard errors and p-values use independent user-level Welch comparisons. Confidence intervals are 1.96×SE normal intervals; this is a transparent large-sample approximation. AOV is a post-treatment conditional metric and should not be described as causal without qualification.
- The per-city fixed-cost margin uses all night-enabled store-nights, including those with zero orders. The raw timestamp count is based on literal UTC `Z` stamps.
- Dashboard source is in `dashboard.py`; run locally with `streamlit run dashboard.py` after installing the dependencies listed in `requirements.txt`.

## CFO memo

**Decision:** Keep the 00:00–04:00 service available, but stop blanket free delivery at night. Run a tightly targeted offer only where incremental contribution is positive, then recheck after several more weeks.

## Evidence

1. **Night demand is real, but current economics are negative.** Night orders are 16.89% of delivered orders since launch, and 85.72% of customers with a night order came back for at least one more. After rider, packaging, and the full cost of every enabled store-night, including nights with no orders, night contribution is **−₹21.52/order**. Day contribution is **+₹97.17/order**.
2. **The free-delivery experiment buys night frequency, not conversion.** Free delivery produced **0.7467 night orders per assigned user** versus **0.6501** in control, a **14.85% lift** (absolute difference +0.0966; 95% CI +0.0670 to +0.1262; p<0.001). Delivered-order conversion was essentially unchanged (89.50% vs 89.46%; p=0.891). Overall delivered frequency rose by 0.129 orders/user, but contribution margin per assigned user fell by **₹7.26** (95% CI −₹13.57 to −₹0.95; p=0.024).
3. **The night basket and service profile need a targeted response.** Night AOV is **₹475.08** vs **₹575.30** by day, and night refunds are **2.72%** of GMV vs **1.81%**. Night on-time performance is better (80.31% vs 66.58%), so delivery speed is not the obvious reason to subsidize every night order.

## Risks and next step

The free-delivery lift narrows from +0.0290 night orders/user in week 1 to approximately zero in week 8, which is consistent with a novelty effect. It is only eight weekly points, so it does not prove the habit disappears. AOV is measured among users who ordered and is descriptive; there is no session or impression data, so “conversion” here means at least one delivered order per assigned user. Keep the control, test city/store/hour-specific offers, and judge them on total incremental margin after no-order store-night costs, not order growth alone. Hyderabad is the weakest city at **−₹52.14/night order** and should be the first place to investigate.

## AI judgment

- **Where AI helped:** generated the first-pass cleaning and metric pipeline, including timezone normalization, deduplication, refund linking, and the assigned-user experiment table.
- **How I checked it:** compared status and duplicate counts before/after; verified every `-R` refund matched a clean delivered base order; checked raw UTC `Z` count against `legacy_pos`; reconciled store costs across the 56 launch-period nights; and rechecked experiment balance on city and pre-period order/GMV.
- **One place the first AI draft was wrong:** it reported 900 test orders as the raw test count. That was the unique test-order count after deduplication. I reconciled it against the raw `is_test` flag: there are 917 raw test rows, 17 of them duplicate rows, leaving 900 unique test IDs to exclude. The data-quality table now reports both stages.

