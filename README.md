# Zippto Night Owl

Round 2 Data Analyst (Gen AI) build for the Zippto midnight-to-4 AM unit-economics brief.

## Findings

- Cleaned delivered orders: **316,981** across 16 weeks.
- Night share since launch: **16.89%**.
- Night contribution margin: **−₹21.52/order** after full enabled-store-night costs, including zero-order nights. Day margin is **+₹97.17/order**.
- Free delivery raised night delivered orders per assigned user by **14.85%** (0.7467 vs 0.6501), but reduced all-period contribution margin by **₹7.26 per assigned user**.
- Decision and caveats: [CFO memo](cfo_memo.md).

## Deliverables

- [Analysis report and 12 answer table](outputs/report.md)
- [Answer table as CSV](outputs/answers.csv)
- [Data quality audit](outputs/data_quality.csv)
- [File-by-file audit](outputs/data_inventory.csv)
- [Contribution margin build-up](outputs/margin_breakdown.csv)
- [City and hour-band margins](outputs/margin_by_city_hour.csv)
- [Experiment effects, confidence intervals and significance](outputs/experiment_summary.csv)
- [Weekly novelty readout](outputs/weekly_experiment.csv)
- [SQL query file](answer_queries.sql)
- [Live Streamlit dashboard](https://zippto-night-owl-9mgxdtd9ynj2o9mevijtru.streamlit.app)
- [Dashboard source](dashboard.py)
- [AI judgment](ai_judgment.md)

## Run the analysis

The source dataset is not committed. Run this helper to download and extract the supplied ZIP beside `analyze.py`:

```bash
python download_data.py
```

Install dependencies and regenerate the output files:

```bash
python -m pip install -r requirements.txt
python analyze.py
```

Run the dashboard locally:

```bash
streamlit run dashboard.py
```

The dashboard filters by city, hour band, launch week and experiment group. It downloads the public challenge ZIP on first load and caches the cleaned dashboard data. Its margin KPI includes the full fixed night-store cost for selected city-nights, even when a selected night had no orders. Filtered order rows support drill-down.

## Method

`app` timestamps without timezone offsets are interpreted as IST. UTC-stamped `legacy_pos` rows are converted to IST before classifying 00:00–04:00 nights. Duplicate `order_id` rows are collapsed, test and cancelled orders are excluded, and refund rows are deduplicated and linked by stripping the `-R` suffix. Refunds are assigned to the original order's city and hour band.

Night store cost is ₹2,300 per night-enabled store per calendar night from 28 Sep through 22 Nov 2026. The full fixed cost is charged in the night margin numerator, including zero-order store-nights. Experiment outcomes use assigned-user denominators; conversion means at least one delivered order, as no impression/session table was provided. AOV among orderers is descriptive because treatment can affect who orders.

The experiment CIs use user-level Welch standard errors with large-sample 95% normal intervals. Randomization checks and definitions are documented in the report.
