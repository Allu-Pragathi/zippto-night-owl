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
- [DuckDB staging views](00_staging.sql)
- [SQL runner](run_sql.py)
- [Four-week night demand forecast](outputs/night_demand_forecast.csv)
- [Daytime orders by night-user status](outputs/daytime_by_night_user.csv)
- [PDF report with charts and SQL appendix](outputs/report.pdf)
- [City decision scenario](outputs/city_decision_scenario.csv)
- [Refund margin sensitivity](outputs/refund_margin_sensitivity.csv)
- [Orders per store-night by city](outputs/orders_per_store_night_by_city.csv)
- [Experiment margin CI and MDE](outputs/experiment_margin_ci_mde.csv)
- [Live Streamlit dashboard](https://zippto-night-owl-9mgxdtd9ynj2o9mevijtru.streamlit.app)
- [Dashboard source](dashboard.py)
- [AI judgment](ai_judgment.md)

## Data and SQL

Input data is not committed. Run `python download_data.py` to download and extract the public challenge ZIP. The live dashboard downloads the public ZIP at runtime and cleans it in memory; it does not commit order-level or customer-level data. The dashboard offers the 12 reviewed questions with checked SQL; it has no custom question or API-key feature.

To run the SQL answers with DuckDB:

```bash
python run_sql.py
```

Install dependencies and regenerate the analysis outputs and PDF:

```bash
python -m pip install -r requirements.txt
python analyze.py
python generate_pdf_report.py
```

Run the dashboard locally:

```bash
streamlit run dashboard.py
```

The dashboard puts Ask the data above the filters. It starts with Launch 1–8 selected so the cards match the post-launch answer table; city, hour band, and experiment group start unselected. Clearing the week selection includes all 16 weeks. Its margin KPI includes the full fixed night-store cost for selected city-nights, even when a selected night had no orders. It shows IST dates, store-to-order drill-down, weekly forecast, and daytime comparisons.

## Method

`app` timestamps without timezone offsets are interpreted as IST. UTC-stamped `legacy_pos` rows are converted to IST before classifying 00:00–04:00 nights. Duplicate `order_id` rows are collapsed, test and cancelled orders are excluded, and refund rows are deduplicated and linked by stripping the `-R` suffix. Refunds are assigned to the original order's city and hour band.

Night store cost is ₹2,300 per night-enabled store per calendar night from 28 Sep through 22 Nov 2026. The full fixed cost is charged in the night margin numerator, including zero-order store-nights. Contribution margin excludes refunds because the data has no refund handling cost or recovery information; refund amounts are separately reflected in net GMV and refund-rate answers. Experiment outcomes use assigned-user denominators; conversion means at least one delivered order, as no impression/session table was provided. AOV among orderers is descriptive because treatment can affect who orders.

The experiment CIs use user-level Welch standard errors with large-sample 95% normal intervals. Randomization checks and definitions are documented in the report.

