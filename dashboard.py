from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import streamlit as st
from scipy import stats

from data_chat import (
    MAX_CALLS_PER_SESSION,
    MODEL,
    SESSION_BUDGET_USD,
    execute_select,
    generate_sql,
    validate_select,
)


ROOT = Path(__file__).resolve().parent
NIGHT_COST_PER_STORE_DATE = 2300.0
QUESTION_RE = re.compile(r"^\s*\d+\.\s+(.*)$")
DATA_URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797833337810-zippto_night_owl_v1.1.zip"


@st.cache_data(show_spinner="Downloading and cleaning the public challenge data in memory…", ttl=3600)
def load_dashboard_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    try:
        response = requests.get(DATA_URL, timeout=(15, 120))
        response.raise_for_status()
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        def read_csv(name: str) -> pd.DataFrame:
            matches = [item for item in archive.namelist() if item.casefold().endswith(name.casefold())]
            if not matches:
                raise ValueError(f"ZIP is missing {name}")
            return pd.read_csv(archive.open(matches[0]))
        raw = read_csv("orders.csv")
        customers = read_csv("customers.csv")
        stores = read_csv("stores.csv")
        assignments = read_csv("experiment_assignment.csv")
        rider_costs = read_csv("cost_rider_by_hour.csv")
        cost_sheet = json.loads(archive.read(next(n for n in archive.namelist() if n.casefold().endswith("cost_sheet.json"))))
    except Exception as exc:
        raise RuntimeError(f"Could not load the public challenge ZIP. Check the dataset URL and network, then retry. Details: {exc}") from exc

    city_map = {"bengaluru":"Bengaluru", "bangalore":"Bengaluru", "blr":"Bengaluru", "mumbai":"Mumbai", "bombay":"Mumbai", "gurugram":"Gurugram", "gurgaon":"Gurugram", "hyderabad":"Hyderabad", "hyd":"Hyderabad"}
    city_name = lambda value: city_map.get(str(value).strip().casefold(), str(value).strip())
    legacy = raw["source_system"].eq("legacy_pos")
    raw["created_ist"] = pd.Series(index=raw.index, dtype="datetime64[ns, Asia/Kolkata]")
    raw.loc[legacy, "created_ist"] = pd.to_datetime(raw.loc[legacy, "created_at"], utc=True).dt.tz_convert("Asia/Kolkata")
    raw.loc[~legacy, "created_ist"] = pd.to_datetime(raw.loc[~legacy, "created_at"]).dt.tz_localize("Asia/Kolkata")
    duplicate_order_rows_removed = int(raw.duplicated(subset=["order_id"], keep="first").sum())
    raw_utc_timestamp_rows = int(raw["created_at"].astype(str).str.endswith("Z").sum())
    raw_row_count = len(raw)
    raw = raw.drop_duplicates("order_id", keep="first")
    raw["is_test"] = raw["is_test"].astype(str).str.casefold().eq("true")
    store_city = stores.set_index("store_id")["city"].map(city_name)
    night_store_map = stores.set_index("store_id")["night_enabled"].astype(str).str.casefold().eq("true")
    assignment = assignments.merge(customers[["customer_id", "city"]], on="customer_id", how="left")
    assignment["city"] = assignment["city"].map(city_name)
    assignment["experiment_group"] = assignment["experiment_group"].astype(str)
    clean = raw.loc[raw.status.eq("DELIVERED") & ~raw.is_test].copy()
    clean["city"] = clean["store_id"].map(store_city).fillna(clean["city"].map(city_name))
    clean["created_ist"] = pd.to_datetime(clean["created_ist"], utc=True).dt.tz_convert("Asia/Kolkata")
    clean["hour"] = clean["created_ist"].dt.hour
    clean["is_night"] = clean["hour"].between(0, 3)
    clean["hour_band"] = pd.cut(clean["hour"], [-1,3,7,11,15,19,23], labels=["00-03 Night","04-07 Early morning","08-11 Morning","12-15 Midday","16-19 Evening","20-23 Late evening"])
    start = clean["created_ist"].dt.normalize().min()
    clean["calendar_week"] = ((clean["created_ist"].dt.normalize() - start) / pd.Timedelta(days=7)).astype(int) + 1
    launch = pd.Timestamp("2026-09-28", tz="Asia/Kolkata")
    launch_week = int((launch.normalize() - start) / pd.Timedelta(days=7)) + 1
    clean["week_label"] = np.where(clean.created_ist.lt(launch), "Pre " + clean.calendar_week.astype(str), "Launch " + (clean.calendar_week-launch_week+1).astype(str))
    clean["week_sort"] = clean["calendar_week"]
    clean = clean.merge(assignment[["customer_id","experiment_group"]], on="customer_id", how="left")
    clean["gmv"] = pd.to_numeric(clean["gmv"])
    clean["discount"] = pd.to_numeric(clean["discount"])
    clean["delivery_fee"] = pd.to_numeric(clean["delivery_fee"])
    clean["delivered_minutes"] = pd.to_numeric(clean["delivered_minutes"])
    clean["promised_minutes"] = pd.to_numeric(clean["promised_minutes"])
    rider_map = rider_costs.set_index("hour")["rider_cost_per_order"]
    clean["variable_contribution"] = float(cost_sheet["gross_margin_on_goods"]) * (clean.gmv-clean.discount) + clean.delivery_fee-clean.hour.map(rider_map)-float(cost_sheet["packaging_cost_per_order"])
    clean["order_date"] = clean.created_ist.dt.date
    orders = clean
    orders["created_ist"] = pd.to_datetime(orders["created_ist"], utc=True).dt.tz_convert("Asia/Kolkata")
    assignments = assignment
    store_counts = stores.assign(city=stores.city.map(city_name), night_enabled=stores.night_enabled.astype(str).str.casefold().eq("true")).loc[lambda d:d.night_enabled].groupby("city").size().rename("night_enabled_stores").reset_index()
    raw_audit = pd.DataFrame([{"raw_row_count":raw_row_count,"duplicate_order_rows_removed":duplicate_order_rows_removed,"raw_utc_timestamp_rows":raw_utc_timestamp_rows}])
    dates = pd.date_range(launch.date(), orders.created_ist.max().date(), freq="D")
    night_store_costs = pd.DataFrame([{"city":city,"night_date":date.date(),"fixed_cost":int(store_counts.loc[store_counts.city.eq(city),"night_enabled_stores"].iloc[0])*float(cost_sheet["night_store_cost_per_store_per_night_inr"])} for city in store_counts.city for date in dates])
    refund_rows = raw.loc[raw.status.eq("REFUNDED") & ~raw.is_test].copy()
    refund_rows["base_order_id"] = refund_rows.order_id.str.replace(r"-R$","",regex=True)
    clean_refunds = refund_rows.groupby("base_order_id",as_index=False).agg(refunded_gmv=("gmv",lambda s:pd.to_numeric(s).abs().sum()))
    night_store_costs["night_date"] = pd.to_datetime(night_store_costs["night_date"]).dt.date
    return orders, assignments, store_counts, raw_audit, night_store_costs, clean_refunds


def compare_groups(a: np.ndarray, b: np.ndarray) -> dict[str, float | int]:
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    a, b = a[np.isfinite(a)], b[np.isfinite(b)]
    if len(a) < 2 or len(b) < 2:
        return {"n_a": len(a), "n_b": len(b), "mean_a": np.nan, "mean_b": np.nan,
                "difference": np.nan, "low": np.nan, "high": np.nan, "p": np.nan}
    diff = float(a.mean() - b.mean())
    se = float(np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)))
    return {
        "n_a": len(a), "n_b": len(b), "mean_a": float(a.mean()), "mean_b": float(b.mean()),
        "difference": diff, "low": diff - 1.96 * se, "high": diff + 1.96 * se,
        "p": float(stats.ttest_ind(a, b, equal_var=False).pvalue),
    }


def selected_fixed_cost(
    cities: list[str],
    weeks: list[str],
    groups: list[str],
    selected_bands: list[str],
    orders: pd.DataFrame,
    assignments: pd.DataFrame,
    store_counts: pd.DataFrame,
) -> tuple[float, dict[tuple[str, str], float]]:
    if "00-03 Night" not in selected_bands:
        return 0.0, {}
    count_map = store_counts.set_index("city")["night_enabled_stores"].to_dict()
    all_counts = assignments.loc[assignments["city"].isin(cities)].groupby("city").size()
    selected_counts = assignments.loc[
        assignments["city"].isin(cities) & assignments["experiment_group"].isin(groups)
    ].groupby("city").size()
    week_lookup = orders[["week_label", "week_sort"]].drop_duplicates().set_index("week_label")["week_sort"]
    date0 = orders["order_date"].min()
    max_date = orders["order_date"].max()
    by_city_week: dict[tuple[str, str], float] = {}
    for city in cities:
        group_share = float(selected_counts.get(city, 0)) / float(all_counts.get(city, 1))
        for week in weeks:
            if not week.startswith("Launch "):
                continue
            week_no = int(week_lookup.loc[week])
            start = (pd.Timestamp(date0) + pd.Timedelta(days=7 * (week_no - 1))).date()
            week_dates = [(pd.Timestamp(start) + pd.Timedelta(days=offset)).date() for offset in range(7)]
            week_dates = [date for date in week_dates if date <= max_date]
            cost = float(count_map.get(city, 0)) * NIGHT_COST_PER_STORE_DATE * len(week_dates) * group_share
            by_city_week[(city, week)] = cost
    return float(sum(by_city_week.values())), by_city_week


def load_answer_queries() -> dict[int, str]:
    source = (ROOT / "answer_queries.sql").read_text(encoding="utf-8")
    parts = re.split(r"(?m)^-- Q(\d+)\s*$", source)
    return {
        int(parts[i]): re.sub(r"(?m)^--.*$", "", parts[i + 1]).strip()
        for i in range(1, len(parts), 2)
    }


def load_sample_questions() -> list[str]:
    questions = []
    for line in (ROOT / "questions.md").read_text(encoding="utf-8").splitlines():
        match = QUESTION_RE.match(line)
        if match:
            questions.append(match.group(1).replace("**", "").replace(chr(96), "").strip())
    return questions


st.set_page_config(page_title="Zippto Night Owl", layout="wide")
st.title("Zippto Night Owl | Unit economics & demand")
st.caption("All timestamps are shown in India Standard Time (IST). Contribution margin excludes refunds because no refund cost data was supplied.")

orders, assignments, store_counts, raw_audit, night_store_costs, clean_refunds = load_dashboard_data()
city_options = sorted(orders["city"].dropna().unique().tolist())
band_options = sorted(orders["hour_band"].dropna().unique().tolist())
week_order = orders[["week_label", "week_sort"]].drop_duplicates().sort_values("week_sort")
week_options = week_order["week_label"].tolist()
group_options = sorted(orders["experiment_group"].dropna().unique().tolist())
st.subheader("Ask the data")
st.caption("The 12 reviewed questions run without an API key. Custom questions need OPENAI_API_KEY in Streamlit secrets; the SQL is shown next to each result.")
sample_questions = load_sample_questions()
sample = st.selectbox("Choose a brief question (optional)", ["Choose one…"] + sample_questions)
question = st.text_input("Or type a question", placeholder="Which city has the lowest night margin?")
submitted = st.button("Ask")
if submitted:
    effective_question = sample if sample != "Choose one…" else question.strip()
    if not effective_question:
        st.warning("Enter a question or choose one of the brief questions.")
    else:
        normalize = lambda value: " ".join(re.sub(r"[^a-z0-9 ]+", " ", value.casefold().replace("**", "")).split())
        normalized = normalize(effective_question)
        normalized_questions = [normalize(item) for item in sample_questions]
        known_index = next((i for i, item in enumerate(normalized_questions) if item == normalized), None)
        queries = load_answer_queries()
        try:
            if known_index is not None:
                sql = queries[known_index + 1]
                meta = {"model": "Reviewed DuckDB query", "estimated_cost_usd": 0.0}
            else:
                try:
                    api_key = st.secrets.get("OPENAI_API_KEY", "")
                    model = st.secrets.get("OPENAI_MODEL", MODEL)
                except Exception:
                    api_key, model = "", MODEL
                if not api_key:
                    st.error("Custom questions need OPENAI_API_KEY in Streamlit app secrets. The 12 reviewed questions work without a key.")
                    st.stop()
                calls = int(st.session_state.get("chat_call_count", 0))
                spent = float(st.session_state.get("chat_estimated_spend_usd", 0.0))
                if calls >= MAX_CALLS_PER_SESSION or spent >= SESSION_BUDGET_USD:
                    st.error(f"Session chat cap reached: {MAX_CALLS_PER_SESSION} custom calls or estimated USD {SESSION_BUDGET_USD:.2f}.")
                    st.stop()
                sql, meta = generate_sql(effective_question, api_key, model)
                st.session_state["chat_call_count"] = calls + 1
                st.session_state["chat_estimated_spend_usd"] = spent + float(meta["estimated_cost_usd"])
            checked_sql = validate_select(sql)
            st.code(checked_sql, language="sql")
            sql_orders = orders.rename(columns={
                "gmv": "gmv_num", "discount": "discount_num", "delivery_fee": "delivery_fee_num",
                "delivered_minutes": "delivered_minutes_num", "promised_minutes": "promised_minutes_num",
            }).copy()
            sql_orders["since_launch"] = sql_orders["week_label"].str.startswith("Launch ")
            sql_orders["launch_week"] = pd.to_numeric(
                sql_orders["week_label"].str.extract(r"Launch (\d+)")[0], errors="coerce"
            )
            answer_df = execute_select(checked_sql, sql_orders, assignments, clean_refunds, raw_audit, night_store_costs)
            st.dataframe(answer_df, hide_index=True, width="stretch")
            st.caption(
                f"Reviewed source: {meta['model']}. Estimated custom-call cost this session: USD "
                f"{st.session_state.get('chat_estimated_spend_usd', 0.0):.5f}."
            )
        except Exception as exc:
            st.error(f"Could not safely answer this query: {exc}")



st.caption("Leave a filter empty to include all available values.")
f1, f2, f3, f4 = st.columns(4)
with f1:
    city_filter = st.multiselect("City", city_options, help="Leave empty to include all cities.")
    selected_cities = city_filter or city_options
with f2:
    band_filter = st.multiselect("Hour band", band_options, help="Leave empty to include all hour bands.")
    selected_bands = band_filter or band_options
with f3:
    week_filter = st.multiselect("Week (pre-launch and launch)", week_options, help="Leave empty to include all 16 weeks.")
    selected_weeks = week_filter or week_options
with f4:
    group_filter = st.multiselect("Experiment group", group_options, help="Leave empty to include both groups.")
    selected_groups = group_filter or group_options

filtered = orders.loc[
    orders["city"].isin(selected_cities)
    & orders["hour_band"].isin(selected_bands)
    & orders["week_label"].isin(selected_weeks)
    & orders["experiment_group"].isin(selected_groups)
].copy()
fixed_cost, fixed_by_city_week = selected_fixed_cost(
    selected_cities, selected_weeks, selected_groups, selected_bands, orders, assignments, store_counts
)
order_count = len(filtered)
gmv_total = float(filtered["gmv"].sum()) if order_count else 0.0
margin_total = float(filtered["variable_contribution"].sum()) - fixed_cost if order_count else 0.0
night_rows = filtered.loc[filtered["is_night"]]
night_customers = night_rows.groupby("customer_id").size()
repeat_rate = float((night_customers >= 2).mean()) if len(night_customers) else 0.0
on_time = float(filtered["delivered_minutes"].le(filtered["promised_minutes"]).mean()) if order_count else 0.0

k1, k2, k3, k4, k5, k6 = st.columns(6)
k1.metric("Delivered orders", f"{order_count:,}")
k2.metric("GMV", f"₹{gmv_total:,.0f}")
k3.metric("AOV", f"₹{gmv_total / order_count:,.2f}" if order_count else "—")
k4.metric("Margin / order", f"₹{margin_total / order_count:,.2f}" if order_count else "—")
k5.metric("Night repeat rate", f"{repeat_rate:.1%}" if "00-03 Night" in selected_bands else "—")
k6.metric("On-time", f"{on_time:.1%}" if order_count else "—")

st.subheader("Demand and margin by week")
weekly = filtered.assign(
    hour_segment=filtered["is_night"].map({True: "Night", False: "Day"})
).groupby(["week_label", "week_sort", "hour_segment"], as_index=False).agg(
    orders=("order_id", "size"), gmv=("gmv", "sum"), variable_margin=("variable_contribution", "sum")
).sort_values(["week_sort", "hour_segment"])
st.line_chart(weekly, x="week_label", y="orders", color="hour_segment")
weekly_margin = filtered.groupby(["week_label", "week_sort"], as_index=False).agg(
    orders=("order_id", "size"), variable_margin=("variable_contribution", "sum")
)
weekly_margin["fixed_store_cost"] = weekly_margin.apply(
    lambda row: sum(value for (city, week), value in fixed_by_city_week.items() if week == row["week_label"]),
    axis=1,
)
weekly_margin["contribution_margin"] = weekly_margin["variable_margin"] - weekly_margin["fixed_store_cost"]
weekly_margin["margin_per_order"] = weekly_margin["contribution_margin"] / weekly_margin["orders"]
st.bar_chart(weekly_margin.sort_values("week_sort"), x="week_label", y="margin_per_order")
st.dataframe(weekly, hide_index=True, width="stretch")
st.caption("The unfiltered view includes all 16 weeks. Select Pre 1–Pre 8 to inspect the pre-launch baseline.")

st.subheader("Contribution margin by city and hour band")
city_band = filtered.groupby(["city", "hour_band"], as_index=False).agg(
    orders=("order_id", "size"), gmv=("gmv", "sum"), variable_margin=("variable_contribution", "sum"),
    on_time_pct=("delivered_minutes", lambda values: 100 * values.le(filtered.loc[values.index, "promised_minutes"]).mean()),
)
city_band["fixed_store_cost"] = city_band.apply(
    lambda row: sum(value for (city, week), value in fixed_by_city_week.items() if city == row["city"])
    if row["hour_band"] == "00-03 Night" else 0.0,
    axis=1,
)
city_band["contribution_margin"] = city_band["variable_margin"] - city_band["fixed_store_cost"]
city_band["margin_per_order"] = city_band["contribution_margin"] / city_band["orders"]
st.bar_chart(city_band, x="city", y="margin_per_order", color="hour_band")
st.dataframe(city_band, hide_index=True, width="stretch")

st.subheader("Free-delivery experiment (filtered by city, week, hour band, and group)")
base_assignments = assignments.loc[
    assignments["city"].isin(selected_cities) & assignments["experiment_group"].isin(selected_groups)
].copy()
period_orders = filtered.copy()
user_agg = period_orders.groupby("customer_id").agg(
    orders=("order_id", "size"),
    night_orders=("is_night", "sum"),
    night_gmv=("gmv", lambda values: values[period_orders.loc[values.index, "is_night"]].sum()),
    night_variable_margin=("variable_contribution", lambda values: values[period_orders.loc[values.index, "is_night"]].sum()),
    gmv=("gmv", "sum"),
    variable_margin=("variable_contribution", "sum"),
)
experiment_users = base_assignments.set_index("customer_id").join(user_agg).fillna(
    {"orders": 0, "night_orders": 0, "night_gmv": 0, "night_variable_margin": 0, "gmv": 0, "variable_margin": 0}
)
experiment_users["conversion"] = (experiment_users["orders"] > 0).astype(int)
experiment_users["night_conversion"] = (experiment_users["night_orders"] > 0).astype(int)
experiment_users["aov"] = np.where(experiment_users["orders"] > 0, experiment_users["gmv"] / experiment_users["orders"], np.nan)
experiment_users["night_aov"] = np.where(
    experiment_users["night_orders"] > 0,
    experiment_users["night_gmv"] / experiment_users["night_orders"],
    np.nan,
)
city_assigned_all = assignments.loc[assignments["city"].isin(selected_cities)].groupby("city").size()
city_fixed_selected = {
    city: sum(value for (fixed_city, _), value in fixed_by_city_week.items() if fixed_city == city)
    for city in selected_cities
}
experiment_users["fixed_per_user"] = [
    city_fixed_selected.get(city, 0.0) / max(int(city_assigned_all.get(city, 1)), 1)
    for city in experiment_users["city"]
]
experiment_users["contribution_margin_per_user"] = experiment_users["variable_margin"] - experiment_users["fixed_per_user"]
experiment_users["night_variable_margin_per_user"] = experiment_users["night_variable_margin"]

exp_metrics = [
    ("Overall conversion (assigned users)", "conversion"),
    ("Delivered orders per assigned user", "orders"),
    ("Night conversion (assigned users)", "night_conversion"),
    ("Night orders per assigned user", "night_orders"),
    ("Overall AOV among orderers (₹)", "aov"),
    ("Night AOV among night orderers (₹)", "night_aov"),
    ("Night variable contribution per assigned user (₹)", "night_variable_margin_per_user"),
    ("Contribution margin per assigned user (₹)", "contribution_margin_per_user"),
]
exp_rows = []
for label, column in exp_metrics:
    free = experiment_users.loc[experiment_users["experiment_group"].eq("free_delivery"), column].to_numpy(dtype=float)
    control = experiment_users.loc[experiment_users["experiment_group"].eq("control"), column].to_numpy(dtype=float)
    result = compare_groups(free, control)
    exp_rows.append({
        "Outcome": label, "Free delivery": result["mean_a"], "Control": result["mean_b"],
        "Difference": result["difference"], "95% CI": f"{result['low']:.4f} to {result['high']:.4f}",
        "Welch p": result["p"], "n free": result["n_a"], "n control": result["n_b"],
    })
exp_table = pd.DataFrame(exp_rows)
st.dataframe(exp_table, hide_index=True, width="stretch")
night_order_effect = next(row for row in exp_rows if row["Outcome"] == "Night orders per assigned user")
if np.isfinite(night_order_effect["Control"]) and night_order_effect["Control"] != 0:
    lift = 100 * (night_order_effect["Free delivery"] / night_order_effect["Control"] - 1)
    st.caption(f"Filtered night-order lift: {lift:.2f}% (relative free-delivery vs control).")

st.subheader("City → store → order drill-down")
if selected_cities and not filtered.empty:
    drill_city = st.selectbox("Drill-down city", selected_cities)
    city_orders = filtered.loc[filtered["city"].eq(drill_city)]
    store_options = sorted(city_orders["store_id"].dropna().unique().tolist())
    if store_options:
        drill_store = st.selectbox("Store", store_options)
        store_orders = city_orders.loc[city_orders["store_id"].eq(drill_store)].sort_values("created_ist", ascending=False)
        display_cols = [
            "order_id", "customer_id", "store_id", "city", "created_ist", "week_label", "hour_band",
            "experiment_group", "gmv", "discount", "delivery_fee", "variable_contribution",
        ]
        st.dataframe(store_orders[display_cols].head(1000), hide_index=True, width="stretch")
    else:
        st.info("No stores match the current filters.")
else:
    st.info("Select at least one city and week to drill into orders.")

st.subheader("Bonus: daytime ordering by night-user status")
daytime = pd.read_csv(ROOT / "outputs" / "daytime_by_night_user.csv")
st.dataframe(daytime, hide_index=True, width="stretch")
st.caption("Descriptive comparison; the near-zero difference is not evidence of a causal effect.")

st.subheader("Bonus: four-week night demand forecast")
forecast = pd.read_csv(ROOT / "outputs" / "night_demand_forecast.csv", parse_dates=["date"])
st.line_chart(forecast.set_index("date")[["predicted_night_orders", "lower_95_rough", "upper_95_rough"]])
backtest = pd.read_csv(ROOT / "outputs" / "forecast_backtest.csv")
mape = 100 * (backtest["actual_night_orders"] - backtest["predicted_night_orders"]).abs().div(backtest["actual_night_orders"]).mean()
bias = backtest["predicted_night_orders"].sub(backtest["actual_night_orders"]).mean()
st.caption(f"Backtest: MAPE {mape:.1f}%; mean forecast bias +{bias:.1f} orders/day (mostly overpredicted). Range is a rough holdout-error band, not a policy interval.")

st.caption("The app downloads the public challenge ZIP at runtime, cleans it in memory, and does not commit order-level or customer-level data.")
