from __future__ import annotations

import io
import zipfile
from urllib.request import urlopen

import numpy as np
import pandas as pd
import streamlit as st


DATA_URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797833337810-zippto_night_owl_v1.1.zip"
LAUNCH = pd.Timestamp("2026-09-28 00:00:00", tz="Asia/Kolkata")
CITY_MAP = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "gurugram": "Gurugram", "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
}


@st.cache_data(show_spinner="Downloading and preparing the public challenge dataset…")
def load_dashboard_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    with urlopen(DATA_URL, timeout=90) as response:
        archive_bytes = response.read()
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        def read_csv(name: str) -> pd.DataFrame:
            matches = [path for path in archive.namelist() if path.endswith("/" + name) or path == name]
            if not matches:
                raise FileNotFoundError(f"{name} was not found in the challenge ZIP")
            with archive.open(matches[0]) as stream:
                return pd.read_csv(stream)

        raw = read_csv("orders.csv")
        customers = read_csv("customers.csv")
        stores = read_csv("stores.csv")
        assignment = read_csv("experiment_assignment.csv")
        rider_costs = read_csv("cost_rider_by_hour.csv")
        import json
        cost_sheet = json.loads(archive.read(next(p for p in archive.namelist() if p.endswith("/cost_sheet.json") or p == "cost_sheet.json")))

    raw["is_test"] = raw["is_test"].astype(str).str.casefold().eq("true")
    legacy = raw["source_system"].eq("legacy_pos")
    raw["created_ist"] = pd.Series(index=raw.index, dtype="datetime64[ns, Asia/Kolkata]")
    raw.loc[legacy, "created_ist"] = pd.to_datetime(raw.loc[legacy, "created_at"], utc=True).dt.tz_convert("Asia/Kolkata")
    raw.loc[~legacy, "created_ist"] = pd.to_datetime(raw.loc[~legacy, "created_at"]).dt.tz_localize("Asia/Kolkata")
    raw["city"] = raw["city"].astype(str).str.strip().str.casefold().map(CITY_MAP)
    raw = raw.drop_duplicates("order_id", keep="first")
    clean = raw.loc[raw["status"].eq("DELIVERED") & ~raw["is_test"]].copy()
    clean["hour"] = clean["created_ist"].dt.hour
    clean["is_night"] = clean["hour"].between(0, 3)
    clean["rider_cost"] = clean["hour"].map(rider_costs.set_index("hour")["rider_cost_per_order"])
    clean["packaging_cost"] = float(cost_sheet["packaging_cost_per_order"])
    clean["variable_contribution"] = (
        float(cost_sheet["gross_margin_on_goods"]) * (clean["gmv"] - clean["discount"])
        + clean["delivery_fee"] - clean["rider_cost"] - clean["packaging_cost"]
    )
    launch_orders = clean.loc[clean["created_ist"].ge(LAUNCH)].copy()
    end_date = launch_orders["created_ist"].max().date()
    launch_orders["week"] = ((launch_orders["created_ist"].dt.normalize() - LAUNCH) / pd.Timedelta(days=7)).astype(int) + 1
    launch_orders["hour_band"] = pd.cut(
        launch_orders["hour"], bins=[-1, 3, 7, 11, 15, 19, 23],
        labels=["00-03 Night", "04-07 Early morning", "08-11 Morning", "12-15 Midday", "16-19 Evening", "20-23 Late evening"],
    ).astype(str)

    customers["city"] = customers["city"].astype(str).str.strip().str.casefold().map(CITY_MAP)
    assignment = assignment.merge(customers[["customer_id", "city"]], on="customer_id", how="left", validate="one_to_one")
    group_map = assignment.set_index("customer_id")["experiment_group"]
    launch_orders["experiment_group"] = launch_orders["customer_id"].map(group_map)
    group_shares = assignment.groupby(["city", "experiment_group"]).size().rename("assigned_users").reset_index()
    stores["city"] = stores["city"].astype(str).str.strip().str.casefold().map(CITY_MAP)
    stores["night_enabled"] = stores["night_enabled"].astype(str).str.casefold().eq("true")
    store_counts = stores.loc[stores["night_enabled"]].groupby("city").size()
    return launch_orders, group_shares, store_counts


st.set_page_config(page_title="Zippto Night Owl", layout="wide")
st.title("Zippto Night Owl | Unit economics & demand")
st.caption("Cleaned, delivered, non-test orders since 28 Sep 2026. Amounts in INR.")

orders, group_shares, night_store_counts = load_dashboard_data()
experiment_summary = pd.read_csv("outputs/experiment_summary.csv")
city_options = sorted(orders["city"].dropna().unique().tolist())
band_options = sorted(orders["hour_band"].dropna().unique().tolist())
week_options = sorted(orders["week"].dropna().astype(int).unique().tolist())
group_options = sorted(orders["experiment_group"].dropna().unique().tolist())

c1, c2, c3, c4 = st.columns(4)
with c1:
    selected_cities = st.multiselect("City", city_options, default=city_options)
with c2:
    selected_bands = st.multiselect("Hour band", band_options, default=band_options)
with c3:
    selected_weeks = st.multiselect("Launch week", week_options, default=week_options)
with c4:
    selected_groups = st.multiselect("Experiment group", group_options, default=group_options)

filtered = orders.loc[
    orders["city"].isin(selected_cities)
    & orders["hour_band"].isin(selected_bands)
    & orders["week"].astype(int).isin(selected_weeks)
    & orders["experiment_group"].isin(selected_groups)
].copy()

launch_date = LAUNCH.date()
last_date = orders["created_ist"].dt.date.max()
all_dates = pd.date_range(launch_date, last_date, freq="D").date
selected_dates = sum(((date - launch_date).days // 7 + 1) in selected_weeks for date in all_dates)
group_table = group_shares.pivot(index="city", columns="experiment_group", values="assigned_users").fillna(0)
city_assigned = group_table.sum(axis=1)
city_fixed_costs: dict[str, float] = {}
fixed_cost = 0.0
if "00-03 Night" in selected_bands:
    for city in selected_cities:
        cost = float(night_store_counts.get(city, 0)) * float(2300.0) * selected_dates
        share = 1.0
        if set(selected_groups) != set(group_options):
            assigned = float(city_assigned.get(city, 0))
            share = float(group_table.loc[city, selected_groups].sum()) / assigned if assigned else 0.0
        city_fixed_costs[city] = cost * share
        fixed_cost += city_fixed_costs[city]

order_count = len(filtered)
gmv_total = float(filtered["gmv"].sum()) if order_count else 0.0
margin_total = float(filtered["variable_contribution"].sum()) - fixed_cost if order_count else 0.0
night_rows = filtered.loc[filtered["is_night"]]
night_customer_orders = night_rows.groupby("customer_id").size()
repeat_rate = float((night_customer_orders >= 2).mean()) if len(night_customer_orders) else 0.0
on_time = float(filtered["delivered_minutes"].le(filtered["promised_minutes"]).mean()) if order_count else 0.0

k1, k2, k3, k4, k5, k6 = st.columns(6)
k1.metric("Delivered orders", f"{order_count:,}")
k2.metric("GMV", f"₹{gmv_total:,.0f}")
k3.metric("AOV", f"₹{gmv_total / order_count:,.2f}" if order_count else "—")
k4.metric("Margin / order", f"₹{margin_total / order_count:,.2f}" if order_count else "—")
k5.metric("Night repeat rate", f"{repeat_rate:.1%}" if "00-03 Night" in selected_bands else "—")
k6.metric("On-time", f"{on_time:.1%}" if order_count else "—")

st.subheader("Demand trend")
weekly = filtered.assign(hour_segment=filtered["is_night"].map({True: "Night", False: "Day"})).groupby(
    ["week", "hour_segment"], as_index=False
).agg(orders=("order_id", "size"), gmv=("gmv", "sum"))
st.line_chart(weekly, x="week", y="orders", color="hour_segment")
st.dataframe(weekly, hide_index=True, use_container_width=True)

st.subheader("Contribution margin by city and hour band")
city_band = filtered.groupby(["city", "hour_band"], as_index=False).agg(
    orders=("order_id", "size"), gmv=("gmv", "sum"), variable_margin=("variable_contribution", "sum"),
    on_time_pct=("delivered_minutes", lambda values: 100 * values.le(filtered.loc[values.index, "promised_minutes"]).mean()),
)
city_band["fixed_store_cost"] = city_band.apply(
    lambda row: city_fixed_costs.get(row["city"], 0.0) if row["hour_band"] == "00-03 Night" else 0.0, axis=1
)
city_band["contribution_margin"] = city_band["variable_margin"] - city_band["fixed_store_cost"]
city_band["margin_per_order"] = city_band["contribution_margin"] / city_band["orders"]
st.bar_chart(city_band, x="city", y="margin_per_order", color="hour_band")
st.dataframe(city_band, hide_index=True, use_container_width=True)

st.subheader("Free-delivery experiment (all launch weeks)")
night_effect = experiment_summary.loc[experiment_summary["metric"].eq("Night delivered orders per assigned user")].iloc[0]
margin_effect = experiment_summary.loc[experiment_summary["metric"].eq("Contribution margin per assigned user (INR)")].iloc[0]
ec1, ec2 = st.columns(2)
with ec1:
    st.caption("Night orders per assigned user")
    st.bar_chart(pd.DataFrame({"Group": ["Free delivery", "Control"], "Orders/user": [night_effect["free_value"], night_effect["control_value"]]}), x="Group", y="Orders/user")
    st.caption(f"Difference {night_effect['difference_free_minus_control']:.4f} (95% CI {night_effect['ci95_low']:.4f} to {night_effect['ci95_high']:.4f}); p={night_effect['welch_p_value']:.3g}")
with ec2:
    st.caption("Contribution margin per assigned user (INR)")
    st.bar_chart(pd.DataFrame({"Group": ["Free delivery", "Control"], "INR/user": [margin_effect["free_value"], margin_effect["control_value"]]}), x="Group", y="INR/user")
    st.caption(f"Difference ₹{margin_effect['difference_free_minus_control']:.2f} (95% CI ₹{margin_effect['ci95_low']:.2f} to ₹{margin_effect['ci95_high']:.2f}); p={margin_effect['welch_p_value']:.3g}")

st.subheader("Order drill-down")
st.caption("Showing up to 1,000 filtered order rows. Margin KPIs include full selected enabled-store night costs, including zero-order nights.")
st.dataframe(filtered.sort_values("created_ist", ascending=False).head(1000), hide_index=True, use_container_width=True)

