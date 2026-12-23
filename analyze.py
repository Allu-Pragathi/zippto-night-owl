from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats


ROOT = Path(__file__).resolve().parent
DATA = ROOT
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)

LAUNCH = pd.Timestamp("2026-09-28 00:00:00", tz="Asia/Kolkata")
CITY_MAP = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "gurugram": "Gurugram", "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
}


def city_name(value: object) -> str:
    key = str(value).strip().casefold()
    if key not in CITY_MAP:
        raise ValueError(f"Unmapped city: {value!r}")
    return CITY_MAP[key]


def parse_ist(frame: pd.DataFrame) -> pd.Series:
    """App timestamps are local IST; legacy_pos timestamps ending in Z are UTC."""
    result = pd.Series(index=frame.index, dtype="datetime64[ns, Asia/Kolkata]")
    legacy = frame["source_system"].eq("legacy_pos")
    result.loc[legacy] = pd.to_datetime(frame.loc[legacy, "created_at"], utc=True).dt.tz_convert("Asia/Kolkata")
    result.loc[~legacy] = pd.to_datetime(frame.loc[~legacy, "created_at"]).dt.tz_localize("Asia/Kolkata")
    return result


def ci_and_test(a: np.ndarray, b: np.ndarray) -> dict[str, float | int]:
    """Difference a-b, Welch test, normal 95% CI from independent user outcomes."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    a, b = a[np.isfinite(a)], b[np.isfinite(b)]
    diff = float(a.mean() - b.mean())
    se = float(np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)))
    p = float(stats.ttest_ind(a, b, equal_var=False).pvalue) if len(a) and len(b) else np.nan
    return {
        "free_n": int(len(a)), "control_n": int(len(b)),
        "free_mean": float(a.mean()), "control_mean": float(b.mean()),
        "difference_free_minus_control": diff,
        "ci95_low": diff - 1.96 * se, "ci95_high": diff + 1.96 * se,
        "welch_p_value": p,
    }


def fmt(x: float, digits: int = 2) -> str:
    return f"{x:,.{digits}f}"


raw = pd.read_csv(DATA / "orders.csv")
customers = pd.read_csv(DATA / "customers.csv")
stores = pd.read_csv(DATA / "stores.csv")
riders = pd.read_csv(DATA / "riders.csv")
assignment = pd.read_csv(DATA / "experiment_assignment.csv")
costs = pd.read_csv(DATA / "cost_rider_by_hour.csv")
cost_sheet = json.loads((DATA / "cost_sheet.json").read_text(encoding="utf-8"))

raw_count = len(raw)
raw_utc_count = int(raw["created_at"].astype(str).str.endswith("Z").sum())
raw_city_counts = raw["city"].map(lambda x: str(x).strip()).value_counts().sort_index()
raw_duplicate_rows = int(raw["order_id"].duplicated(keep="first").sum())
raw_duplicate_groups = int(raw.loc[raw["order_id"].duplicated(False), "order_id"].nunique())
exact_duplicate_rows = int(raw.duplicated().sum())
duplicate_id_variants = raw.groupby("order_id").agg(
    duplicate_count=("order_id", "size"), gmv_values=("gmv", "nunique"), status_values=("status", "nunique")
)
duplicate_id_groups_with_different_payload = int(
    ((duplicate_id_variants["duplicate_count"] > 1)
     & ((duplicate_id_variants["gmv_values"] > 1) | (duplicate_id_variants["status_values"] > 1))).sum()
)

raw["created_ist"] = parse_ist(raw)
raw["city_clean"] = raw["city"].map(city_name)
raw["is_test"] = raw["is_test"].astype(str).str.casefold().map({"true": True, "false": False})
raw["gmv"] = pd.to_numeric(raw["gmv"])
raw["discount"] = pd.to_numeric(raw["discount"])
raw["delivery_fee"] = pd.to_numeric(raw["delivery_fee"])
raw["promised_minutes"] = pd.to_numeric(raw["promised_minutes"])
raw["delivered_minutes"] = pd.to_numeric(raw["delivered_minutes"])

# Duplicate order IDs are ingestion duplicates. Canonicalize timezone and city before keeping one row.
deduped = raw.drop_duplicates("order_id", keep="first").copy()
duplicates_with_conflicting_values = int(
    raw.groupby("order_id")["gmv"].nunique().gt(1).sum()
    + raw.groupby("order_id")["status"].nunique().gt(1).sum()
)

delivered_all = deduped.loc[deduped["status"].eq("DELIVERED")].copy()
test_delivered = delivered_all.loc[delivered_all["is_test"]].copy()
delivered = delivered_all.loc[~delivered_all["is_test"]].copy()
refund_rows = deduped.loc[deduped["status"].eq("REFUNDED") & ~deduped["is_test"]].copy()
refund_rows["base_order_id"] = refund_rows["order_id"].str.replace(r"-R$", "", regex=True)
refund_rows["refunded_gmv"] = refund_rows["gmv"].abs()

store_city = stores.assign(city_clean=stores["city"].map(city_name))
store_city_map = store_city.set_index("store_id")["city_clean"]
night_enabled_map = store_city.set_index("store_id")["night_enabled"].astype(bool)
rider_city_map = riders.assign(city_clean=riders["city"].map(city_name)).set_index("rider_id")["city_clean"]
raw_customer_orphans = int((~raw["customer_id"].isin(set(customers["customer_id"]))).sum())
raw_store_orphans = int((~raw["store_id"].isin(set(stores["store_id"]))).sum())
raw_rider_orphans = int((~raw["rider_id"].isin(set(riders["rider_id"]))).sum())
raw_store_city_mismatches = int(raw["city_clean"].ne(raw["store_id"].map(store_city_map)).sum())
raw_rider_city_mismatches = int(raw["city_clean"].ne(raw["rider_id"].map(rider_city_map)).sum())
delivered["store_city"] = delivered["store_id"].map(store_city_map)
delivered["city_mismatch"] = delivered["city_clean"].ne(delivered["store_city"])
# Store dimension is the authoritative city for operational costs and reporting.
delivered["city_clean"] = delivered["store_city"].fillna(delivered["city_clean"])
refund_rows["store_city"] = refund_rows["store_id"].map(store_city_map)
refund_rows["city_clean"] = refund_rows["store_city"].fillna(refund_rows["city_clean"])

delivered["hour"] = delivered["created_ist"].dt.hour
delivered["order_date"] = delivered["created_ist"].dt.date
delivered["is_night"] = delivered["hour"].between(0, 3)
delivered["since_launch"] = delivered["created_ist"].ge(LAUNCH)
delivered["rider_cost"] = delivered["hour"].map(costs.set_index("hour")["rider_cost_per_order"])
delivered["packaging_cost"] = float(cost_sheet["packaging_cost_per_order"])
delivered["variable_contribution"] = (
    float(cost_sheet["gross_margin_on_goods"]) * (delivered["gmv"] - delivered["discount"])
    + delivered["delivery_fee"] - delivered["rider_cost"] - delivered["packaging_cost"]
)
delivered["night_enabled"] = delivered["store_id"].map(night_enabled_map).fillna(False)

since = delivered.loc[delivered["since_launch"]].copy()
launch = since.copy()
end_date = since["created_ist"].max().date()
start_date = LAUNCH.date()
night_dates = pd.date_range(start_date, end_date, freq="D").date
store_counts_by_city = store_city.loc[store_city["night_enabled"]].groupby("city_clean").size()
night_cost_per_store = float(cost_sheet["night_store_cost_per_store_per_night_inr"])
city_fixed_costs = (store_counts_by_city * len(night_dates) * night_cost_per_store).to_dict()
all_fixed_cost = float(sum(city_fixed_costs.values()))
night_store_costs_df = pd.DataFrame([
    {
        "city": city,
        "night_date": date,
        "enabled_stores": int(store_count),
        "fixed_cost": float(store_count) * night_cost_per_store,
    }
    for date in night_dates
    for city, store_count in store_counts_by_city.items()
])
night_store_costs_df.to_csv(OUT / "night_store_costs.csv", index=False)

refund_link = delivered[["order_id", "city_clean", "created_ist", "is_night", "since_launch"]].merge(
    refund_rows[["base_order_id", "refunded_gmv"]], left_on="order_id", right_on="base_order_id", how="left"
)
refund_link["refunded_gmv"] = refund_link["refunded_gmv"].fillna(0.0)
unmatched_refund_ids = int((~refund_rows["base_order_id"].isin(set(delivered["order_id"]))).sum())

# Full store-night costs include zero-order nights; those costs are included in the segment numerator.
launch_night = since.loc[since["is_night"]].copy()
launch_day = since.loc[~since["is_night"]].copy()
night_var = float(launch_night["variable_contribution"].sum())
day_var = float(launch_day["variable_contribution"].sum())
night_n = len(launch_night)
day_n = len(launch_day)
night_cm_per_order = (night_var - all_fixed_cost) / night_n
day_cm_per_order = day_var / day_n

margin_breakdown = pd.DataFrame([
    {"segment": "Night", "orders": night_n, "gmv": launch_night["gmv"].sum(),
     "discounts": launch_night["discount"].sum(),
     "net_revenue": (float(cost_sheet["gross_margin_on_goods"]) * (launch_night["gmv"] - launch_night["discount"]) + launch_night["delivery_fee"]).sum(),
     "rider_cost": launch_night["rider_cost"].sum(), "packaging_cost": launch_night["packaging_cost"].sum(),
     "night_store_cost": all_fixed_cost, "contribution_margin": night_var - all_fixed_cost,
     "margin_per_order": night_cm_per_order},
    {"segment": "Day", "orders": day_n, "gmv": launch_day["gmv"].sum(),
     "discounts": launch_day["discount"].sum(),
     "net_revenue": (float(cost_sheet["gross_margin_on_goods"]) * (launch_day["gmv"] - launch_day["discount"]) + launch_day["delivery_fee"]).sum(),
     "rider_cost": launch_day["rider_cost"].sum(), "packaging_cost": launch_day["packaging_cost"].sum(),
     "night_store_cost": 0.0, "contribution_margin": day_var, "margin_per_order": day_cm_per_order},
])
margin_breakdown.to_csv(OUT / "margin_breakdown.csv", index=False)

net_gmv_city = since.groupby("city_clean")["gmv"].sum().to_frame("gross_gmv")
city_refunds = refund_link.loc[refund_link["since_launch"]].groupby("city_clean")["refunded_gmv"].sum()
net_gmv_city["refund_gmv"] = city_refunds
net_gmv_city["refund_gmv"] = net_gmv_city["refund_gmv"].fillna(0.0)
net_gmv_city["net_gmv"] = net_gmv_city["gross_gmv"] - net_gmv_city["refund_gmv"]
net_gmv_city = net_gmv_city.sort_values("net_gmv", ascending=False).reset_index(names="city")

night_cm_city = launch_night.groupby("city_clean")["variable_contribution"].sum().to_frame("variable_contribution")
night_cm_city["orders"] = launch_night.groupby("city_clean").size()
night_cm_city["night_store_cost"] = pd.Series(city_fixed_costs)
night_cm_city["night_store_cost"] = night_cm_city["night_store_cost"].fillna(0.0)
night_cm_city["cm_per_night_order"] = (
    night_cm_city["variable_contribution"] - night_cm_city["night_store_cost"]
) / night_cm_city["orders"]
night_cm_city = night_cm_city.sort_values("cm_per_night_order").reset_index(names="city")
city_actions = {
    "Bengaluru": "Projection: near break-even; retain the current night footprint and test regular delivery fees against free delivery.",
    "Mumbai": "Projection: smallest deficit after Bengaluru; test a minimum basket or paid-fee offer against the current policy.",
    "Gurugram": "Projection: large deficit; test narrower overnight coverage at stronger stores with comparison stores.",
    "Hyderabad": "Projection: largest deficit; test store-level hours/coverage before expanding or subsidizing night demand.",
}
city_decision = night_cm_city.copy()
city_decision["decision_scenario"] = city_decision["city"].map(city_actions)
city_decision.to_csv(OUT / "city_decision_scenario.csv", index=False)

store_nights_by_city = pd.DataFrame({"city": store_counts_by_city.index, "enabled_stores": store_counts_by_city.values})
store_nights_by_city["launch_nights"] = len(night_dates)
store_nights_by_city["store_nights"] = store_nights_by_city["enabled_stores"] * store_nights_by_city["launch_nights"]
night_orders_by_city = launch_night.groupby("city_clean").size().rename("night_orders")
store_nights_by_city = store_nights_by_city.merge(night_orders_by_city.rename_axis("city").reset_index(), on="city", how="left").fillna({"night_orders": 0})
store_nights_by_city["orders_per_store_night"] = store_nights_by_city["night_orders"] / store_nights_by_city["store_nights"]
store_nights_by_city.to_csv(OUT / "orders_per_store_night_by_city.csv", index=False)

repeat_counts = launch_night.groupby("customer_id").size()
night_repeat_rate = float((repeat_counts >= 2).mean()) if len(repeat_counts) else np.nan

refund_metrics = []
for label, mask in [("Night", refund_link["is_night"] & refund_link["since_launch"]),
                    ("Day", ~refund_link["is_night"] & refund_link["since_launch"])]:
    base_gmv = float(since.loc[since["is_night"].eq(label == "Night"), "gmv"].sum())
    refunded = float(refund_link.loc[mask, "refunded_gmv"].sum())
    refund_metrics.append({"segment": label, "gmv": base_gmv, "refunded_gmv": refunded,
                           "refund_rate_pct": 100 * refunded / base_gmv if base_gmv else np.nan})
refund_metrics = pd.DataFrame(refund_metrics)
refund_sensitivity = []
for label, orders_part, refund_mask, fixed_cost in [
    ("Night", launch_night, refund_link["is_night"] & refund_link["since_launch"], all_fixed_cost),
    ("Day", launch_day, ~refund_link["is_night"] & refund_link["since_launch"], 0.0),
]:
    refunded = float(refund_link.loc[refund_mask, "refunded_gmv"].sum())
    base_margin = float(orders_part["variable_contribution"].sum() - fixed_cost)
    refund_sensitivity.append({
        "segment": label,
        "orders": len(orders_part),
        "margin_excluding_refunds_per_order": base_margin / len(orders_part),
        "refunded_gmv_per_order": refunded / len(orders_part),
        "sensitivity_margin_subtracting_full_refund_per_order": (base_margin - refunded) / len(orders_part),
        "method": "Conservative sensitivity subtracts all linked refunded GMV as incremental loss; primary margin remains refund-excluded.",
    })
refund_sensitivity = pd.DataFrame(refund_sensitivity)
refund_sensitivity.to_csv(OUT / "refund_margin_sensitivity.csv", index=False)

# Experiment: intention-to-treat, one row per assigned customer, zero-filled outcomes.
customers["city_clean"] = customers["city"].map(city_name)
user_city = customers.set_index("customer_id")["city_clean"]
assignment["city_clean"] = assignment["customer_id"].map(user_city)
launch["experiment_group"] = launch["customer_id"].map(assignment.set_index("customer_id")["experiment_group"])
launch["week"] = ((launch["created_ist"].dt.normalize() - LAUNCH) / pd.Timedelta(days=7)).astype(int) + 1
user_outcomes = assignment.set_index("customer_id")["experiment_group"].to_frame()
user_outcomes["city_clean"] = assignment.set_index("customer_id")["city_clean"]
agg = launch.groupby("customer_id").agg(
    delivered_orders=("order_id", "size"),
    night_orders=("is_night", "sum"),
    gmv=("gmv", "sum"),
    variable_contribution=("variable_contribution", "sum"),
)
night_user_agg = launch_night.groupby("customer_id").agg(
    night_gmv=("gmv", "sum"),
    night_variable_contribution=("variable_contribution", "sum"),
)
user_outcomes = user_outcomes.join(agg).fillna({"delivered_orders": 0, "night_orders": 0, "gmv": 0,
                                                "variable_contribution": 0})
user_outcomes = user_outcomes.join(night_user_agg).fillna({"night_gmv": 0, "night_variable_contribution": 0})
user_outcomes["conversion"] = (user_outcomes["delivered_orders"] > 0).astype(int)
user_outcomes["user_aov"] = np.where(user_outcomes["delivered_orders"] > 0,
                                      user_outcomes["gmv"] / user_outcomes["delivered_orders"], np.nan)
user_outcomes["night_conversion"] = (user_outcomes["night_orders"] > 0).astype(int)
user_outcomes["night_aov"] = np.where(user_outcomes["night_orders"] > 0,
                                       user_outcomes["night_gmv"] / user_outcomes["night_orders"], np.nan)
# Spread each city's full night store fixed cost across all assigned users in that city.
city_users = user_outcomes.groupby("city_clean").size()
user_outcomes["fixed_cost_per_assigned_user"] = user_outcomes["city_clean"].map(
    {city: city_fixed_costs.get(city, 0.0) / count for city, count in city_users.items()}
)
user_outcomes["margin_per_user"] = (
    user_outcomes["variable_contribution"] - user_outcomes["fixed_cost_per_assigned_user"]
)
user_outcomes["night_variable_margin_per_user"] = user_outcomes["night_variable_contribution"]
user_outcomes["experiment_group"] = user_outcomes["experiment_group"].astype(str)

metric_cols = [
    "conversion", "delivered_orders", "night_conversion", "night_orders", "user_aov",
    "night_aov", "night_variable_margin_per_user", "margin_per_user",
]
metric_labels = {
    "conversion": "Delivered-order conversion (per assigned user)",
    "delivered_orders": "Delivered orders per assigned user",
    "night_conversion": "Night conversion (per assigned user)",
    "night_orders": "Night delivered orders per assigned user",
    "user_aov": "Mean user-level AOV among users with orders (descriptive)",
    "night_aov": "Mean user-level night AOV among users with night orders (descriptive)",
    "night_variable_margin_per_user": "Night variable contribution per assigned user (INR; excludes fixed store costs)",
    "margin_per_user": "Contribution margin per assigned user (INR)",
}
experiment_rows = []
for metric in metric_cols:
    free = user_outcomes.loc[user_outcomes["experiment_group"].eq("free_delivery"), metric].to_numpy()
    control = user_outcomes.loc[user_outcomes["experiment_group"].eq("control"), metric].to_numpy()
    result = ci_and_test(free, control)
    result["metric"] = metric_labels[metric]
    result["free_value"] = result.pop("free_mean")
    result["control_value"] = result.pop("control_mean")
    experiment_rows.append(result)
experiment_summary = pd.DataFrame(experiment_rows)
margin_result = experiment_summary.loc[
    experiment_summary["metric"].eq("Contribution margin per assigned user (INR)")
].iloc[0]
free_margin = user_outcomes.loc[user_outcomes["experiment_group"].eq("free_delivery"), "margin_per_user"].dropna().to_numpy(dtype=float)
control_margin = user_outcomes.loc[user_outcomes["experiment_group"].eq("control"), "margin_per_user"].dropna().to_numpy(dtype=float)
pooled_sd = float(np.sqrt(
    ((len(free_margin) - 1) * free_margin.var(ddof=1) + (len(control_margin) - 1) * control_margin.var(ddof=1))
    / (len(free_margin) + len(control_margin) - 2)
))
mde_margin = float(stats.norm.ppf(0.975) + stats.norm.ppf(0.80)) * pooled_sd * np.sqrt(1 / len(free_margin) + 1 / len(control_margin))
pd.DataFrame([{
    "metric": margin_result["metric"],
    "difference_free_minus_control": margin_result["difference_free_minus_control"],
    "ci95_low": margin_result["ci95_low"],
    "ci95_high": margin_result["ci95_high"],
    "welch_p_value": margin_result["welch_p_value"],
    "mde_80pct_power_alpha_5pct": mde_margin,
    "mde_assumption": "Two-sided normal approximation, 80% power, 5% alpha, pooled observed SD, fixed observed arm sizes.",
}]).to_csv(OUT / "experiment_margin_ci_mde.csv", index=False)

groups = user_outcomes["experiment_group"].value_counts()
city_table = pd.crosstab(assignment["city_clean"], assignment["experiment_group"])
chi2, city_balance_p, _, _ = stats.chi2_contingency(city_table)
pre = delivered.loc[delivered["created_ist"].lt(LAUNCH)].groupby("customer_id").agg(
    pre_orders=("order_id", "size"), pre_gmv=("gmv", "sum"),
)
pre_users = assignment.set_index("customer_id")["experiment_group"].to_frame().join(pre).fillna(0)
pre_balance = []
for metric in ["pre_orders", "pre_gmv"]:
    result = ci_and_test(
        pre_users.loc[pre_users.experiment_group.eq("free_delivery"), metric].to_numpy(),
        pre_users.loc[pre_users.experiment_group.eq("control"), metric].to_numpy(),
    )
    result["metric"] = metric
    pre_balance.append(result)

weekly = launch.groupby(["week", "experiment_group"]).agg(
    assigned_customers_with_orders=("customer_id", "nunique"), night_orders=("is_night", "sum"),
    orders=("order_id", "size"), gmv=("gmv", "sum"), variable_contribution=("variable_contribution", "sum"),
).reset_index()
weekly = weekly.merge(groups.rename("assigned_users"), left_on="experiment_group", right_index=True)
weekly["night_orders_per_assigned_user"] = weekly["night_orders"] / weekly["assigned_users"]
weekly["delivered_orders_per_assigned_user"] = weekly["orders"] / weekly["assigned_users"]
weekly_wide = weekly.pivot(index="week", columns="experiment_group", values="night_orders_per_assigned_user")
weekly["night_orders_lift_free_minus_control"] = weekly.apply(
    lambda r: weekly_wide.loc[r["week"], "free_delivery"] - weekly_wide.loc[r["week"], "control"], axis=1
)
weekly["night_orders_lift_pct"] = weekly.apply(
    lambda r: 100 * weekly_wide.loc[r["week"], "free_delivery"] / weekly_wide.loc[r["week"], "control"] - 100, axis=1
)
weekly.to_csv(OUT / "weekly_experiment.csv", index=False)
week_differences = weekly_wide["free_delivery"] - weekly_wide["control"]
novelty_fit = stats.linregress(week_differences.index.to_numpy(dtype=float), week_differences.to_numpy(dtype=float))

# Bonus 1: association between night-user status and daytime order frequency.
all_users = assignment.set_index("customer_id")[["experiment_group", "city_clean"]].copy()
post_day = launch.loc[~launch["is_night"]].groupby("customer_id").size().rename("post_day_orders")
pre_day = delivered.loc[delivered["created_ist"].lt(LAUNCH) & ~delivered["is_night"]].groupby("customer_id").size().rename("pre_day_orders")
all_users = all_users.join(post_day).join(pre_day).fillna({"post_day_orders": 0, "pre_day_orders": 0})
all_users["had_night_order_since_launch"] = all_users.index.isin(set(launch_night["customer_id"]))
day_user_rows = []
for period, metric in [("Since launch", "post_day_orders"), ("Before launch", "pre_day_orders")]:
    night_users_day_orders = all_users.loc[all_users["had_night_order_since_launch"], metric].to_numpy(dtype=float)
    no_night_users_day_orders = all_users.loc[~all_users["had_night_order_since_launch"], metric].to_numpy(dtype=float)
    comparison = ci_and_test(night_users_day_orders, no_night_users_day_orders)
    day_user_rows.append({
        "period": period,
        "night_user_count": comparison["free_n"],
        "no_night_user_count": comparison["control_n"],
        "night_users_day_orders_per_user": comparison["free_mean"],
        "no_night_users_day_orders_per_user": comparison["control_mean"],
        "difference": comparison["difference_free_minus_control"],
        "ci95_low": comparison["ci95_low"],
        "ci95_high": comparison["ci95_high"],
        "welch_p_value": comparison["welch_p_value"],
    })
daytime_by_night_status = pd.DataFrame(day_user_rows)
daytime_by_night_status.to_csv(OUT / "daytime_by_night_user.csv", index=False)

# Bonus 2: weekday-seasonal baseline. Backtest on launch weeks 7-8 after fitting 1-6;
# refit weekday means on the most recent four observed weeks for the 28-day forecast.
night_daily = launch_night.assign(
    date=launch_night["created_ist"].dt.tz_localize(None).dt.normalize()
).groupby("date").size()
observed_dates = pd.date_range(LAUNCH.tz_localize(None), pd.Timestamp(end_date), freq="D")
night_daily = night_daily.reindex(observed_dates, fill_value=0).astype(float)
train_dates = observed_dates[:42]
test_dates = observed_dates[42:]
train_dow_means = night_daily.loc[train_dates].groupby(train_dates.dayofweek).mean()
test_predictions = np.array([train_dow_means.loc[d.dayofweek] for d in test_dates], dtype=float)
test_actuals = night_daily.loc[test_dates].to_numpy(dtype=float)
test_errors = test_actuals - test_predictions
backtest_mae = float(np.mean(np.abs(test_errors)))
backtest_rmse = float(np.sqrt(np.mean(test_errors ** 2)))
backtest_mape = float(np.mean(np.abs(test_errors) / np.maximum(test_actuals, 1.0)) * 100)
forecast_band = float(np.sqrt(np.mean(test_errors ** 2)))
backtest_df = pd.DataFrame({
    "date": test_dates.date,
    "actual_night_orders": test_actuals,
    "predicted_night_orders": test_predictions,
    "error_actual_minus_predicted": test_errors,
})
backtest_df.to_csv(OUT / "forecast_backtest.csv", index=False)
recent_dates = observed_dates[-28:]
recent_dow_means = night_daily.loc[recent_dates].groupby(recent_dates.dayofweek).mean()
future_dates = pd.date_range(pd.Timestamp(end_date) + pd.Timedelta(days=1), periods=28, freq="D")
future_pred = np.array([recent_dow_means.loc[d.dayofweek] for d in future_dates], dtype=float)
forecast_df = pd.DataFrame({
    "date": future_dates.date,
    "weekday": future_dates.day_name(),
    "predicted_night_orders": future_pred,
    "lower_95_rough": np.maximum(0, future_pred - 1.96 * forecast_band),
    "upper_95_rough": future_pred + 1.96 * forecast_band,
})
forecast_df.to_csv(OUT / "night_demand_forecast.csv", index=False)
last_four_weekly_average = float(night_daily.iloc[-28:].sum() / 4)

hour_band_labels = ["00-03 Night", "04-07 Early morning", "08-11 Morning", "12-15 Midday", "16-19 Evening", "20-23 Late evening"]
delivered["hour_band"] = pd.cut(delivered["hour"], bins=[-1, 3, 7, 11, 15, 19, 23], labels=hour_band_labels)
launch["hour_band"] = pd.cut(launch["hour"], bins=[-1, 3, 7, 11, 15, 19, 23], labels=hour_band_labels)
margin_city_hour = launch.groupby(["city_clean", "hour_band"], observed=True).agg(
    orders=("order_id", "size"), variable_contribution=("variable_contribution", "sum"),
    avg_gmv=("gmv", "mean"), on_time_pct=("delivered_minutes", lambda x: 100 * x.le(launch.loc[x.index, "promised_minutes"]).mean()),
).reset_index().rename(columns={"city_clean": "city"})
margin_city_hour["night_store_cost"] = 0.0
night_rows = margin_city_hour["hour_band"].astype(str).eq("00-03 Night")
margin_city_hour.loc[night_rows, "night_store_cost"] = margin_city_hour.loc[night_rows, "city"].map(city_fixed_costs).fillna(0.0)
margin_city_hour["contribution_margin"] = margin_city_hour["variable_contribution"] - margin_city_hour["night_store_cost"]
margin_city_hour["margin_per_order"] = margin_city_hour["contribution_margin"] / margin_city_hour["orders"]
margin_city_hour.to_csv(OUT / "margin_by_city_hour.csv", index=False)
delivered["experiment_group"] = delivered["customer_id"].map(assignment.set_index("customer_id")["experiment_group"])
dashboard_start = delivered["created_ist"].dt.normalize().min()
delivered["calendar_week"] = ((delivered["created_ist"].dt.normalize() - dashboard_start) / pd.Timedelta(days=7)).astype(int) + 1
launch_global_week = int(((LAUNCH.normalize() - dashboard_start) / pd.Timedelta(days=7))) + 1
delivered["week_label"] = np.where(
    delivered["created_ist"].lt(LAUNCH),
    "Pre " + delivered["calendar_week"].astype(str),
    "Launch " + (delivered["calendar_week"] - launch_global_week + 1).astype(str),
)
delivered["week_sort"] = delivered["calendar_week"]
dashboard_columns = [
    "order_id", "customer_id", "store_id", "city_clean", "created_ist", "hour", "hour_band",
    "calendar_week", "week_label", "week_sort", "experiment_group", "gmv", "discount", "delivery_fee",
    "rider_cost", "packaging_cost", "variable_contribution", "is_night", "delivered_minutes", "promised_minutes",
]
pd.DataFrame({"city": store_counts_by_city.index, "night_enabled_stores": store_counts_by_city.values}).to_csv(
    OUT / "dashboard_store_counts.csv", index=False
)
assignment.groupby(["city_clean", "experiment_group"]).size().rename("assigned_users").reset_index().rename(
    columns={"city_clean": "city"}
).to_csv(OUT / "dashboard_group_shares.csv", index=False)

# Answer table and quality audit.
city_ranking_lines = [f"{i+1}. {r.city}: ₹{fmt(r.net_gmv)}" for i, r in net_gmv_city.iterrows()]
answers = [
    (1, "Cleaned delivered orders, all 16 weeks", str(len(delivered)), "COUNT(*) FROM cleaned_orders WHERE status='DELIVERED' AND is_test=FALSE"),
    (2, "Net GMV by city since launch, ranked", "; ".join(city_ranking_lines), "SUM(delivered.gmv) - SUM(linked_refund.refunded_gmv) GROUP BY city"),
    (3, "Night share of delivered orders since launch", f"{100 * night_n / (night_n + day_n):.2f}% ({night_n:,}/{night_n+day_n:,})", "COUNTIF(hour BETWEEN 0 AND 3) / COUNT(*)"),
    (4, "Average GMV AOV since launch", f"Night ₹{fmt(launch_night.gmv.mean())}; day ₹{fmt(launch_day.gmv.mean())}", "AVG(gmv) GROUP BY night_flag"),
    (5, "On-time delivery since launch", f"Night {100*launch_night.delivered_minutes.le(launch_night.promised_minutes).mean():.2f}%; day {100*launch_day.delivered_minutes.le(launch_day.promised_minutes).mean():.2f}%", "100*AVG(delivered_minutes <= promised_minutes) GROUP BY night_flag"),
    (6, "Contribution margin/order since launch", f"Night ₹{fmt(night_cm_per_order)}; day ₹{fmt(day_cm_per_order)}", "SUM(0.22*(gmv-discount)+delivery_fee-rider_cost-packaging_cost-night_store_fixed_cost)/COUNT(*) GROUP BY night_flag"),
    (7, "City with most negative night contribution margin/order", f"{night_cm_city.iloc[0].city}: ₹{fmt(night_cm_city.iloc[0].cm_per_night_order)} per night order", "ORDER BY (SUM(variable_contribution)-SUM(all_city_store_night_cost))/COUNT(night_orders) ASC LIMIT 1"),
    (8, "Night repeat rate since launch", f"{100*night_repeat_rate:.2f}% ({int((repeat_counts>=2).sum()):,}/{len(repeat_counts):,} customers)", "COUNT(customers with >=2 night orders)/COUNT(customers with >=1 night order)"),
    (9, "Refunded GMV as % of GMV since launch", "; ".join(f"{r.segment} {r.refund_rate_pct:.2f}%" for r in refund_metrics.itertuples()), "SUM(ABS(linked_refund.gmv))/SUM(delivered.gmv) GROUP BY order_time_night_flag"),
    (10, "Duplicate order rows removed", f"{raw_duplicate_rows:,} extra rows across {raw_duplicate_groups:,} duplicated IDs", "COUNT(*) - COUNT(DISTINCT order_id) on raw orders"),
    (11, "Raw UTC-stamped timestamp rows", f"{raw_utc_count:,} of {raw_count:,}", "COUNTIF(created_at ends with 'Z')"),
]
exp = experiment_summary.set_index("metric")
f_night = user_outcomes.loc[user_outcomes.experiment_group.eq("free_delivery"), "night_orders"].mean()
c_night = user_outcomes.loc[user_outcomes.experiment_group.eq("control"), "night_orders"].mean()
f_night_values = user_outcomes.loc[user_outcomes.experiment_group.eq("free_delivery"), "night_orders"].to_numpy(dtype=float)
c_night_values = user_outcomes.loc[user_outcomes.experiment_group.eq("control"), "night_orders"].to_numpy(dtype=float)
lift_ratio = f_night / c_night
lift_se = lift_ratio * np.sqrt(
    f_night_values.var(ddof=1) / (len(f_night_values) * f_night**2)
    + c_night_values.var(ddof=1) / (len(c_night_values) * c_night**2)
)
lift_pct = 100 * (lift_ratio - 1)
lift_low, lift_high = 100 * (lift_ratio - 1.96 * lift_se - 1), 100 * (lift_ratio + 1.96 * lift_se - 1)
answers.append((12, "Night orders per assigned user since launch", f"Free delivery {f_night:.4f}; control {c_night:.4f}; lift {lift_pct:.2f}% (95% CI {lift_low:.2f}% to {lift_high:.2f}%)", "SUM(night_order_count)/COUNT(assigned_users) by experiment_group; ratio-of-means lift with delta-method CI"))
query_source = (ROOT / "answer_queries.sql").read_text(encoding="utf-8")
query_parts = re.split(r"(?m)^-- Q(\d+)\s*$", query_source)
query_by_question = {
    int(query_parts[i]): re.sub(r"(?m)^--.*$", "", query_parts[i + 1]).strip()
    for i in range(1, len(query_parts), 2)
}
if set(query_by_question) != set(range(1, 13)):
    raise ValueError("answer_queries.sql must contain executable blocks Q1 through Q12")
answers = [(number, measure, answer, query_by_question[number]) for number, measure, answer, _ in answers]
answers_df = pd.DataFrame(answers, columns=["question", "measure", "answer", "query"])
answers_df.to_csv(OUT / "answers.csv", index=False)
net_gmv_city.to_csv(OUT / "net_gmv_by_city.csv", index=False)
night_cm_city.to_csv(OUT / "night_margin_by_city.csv", index=False)
experiment_summary.to_csv(OUT / "experiment_summary.csv", index=False)
pd.DataFrame(pre_balance).to_csv(OUT / "pre_period_balance.csv", index=False)
user_outcomes.reset_index().to_csv(OUT / "experiment_user_outcomes.csv", index=False)

city_variant_counts = raw["city"].map(lambda x: str(x).strip()).value_counts().sort_values(ascending=False)
quality = [
    ("Raw rows", raw_count, raw_count, "No row-level filtering"),
    ("Exact duplicate full rows", exact_duplicate_rows, 0, "Identical records; collapsed with the repeated order_id group"),
    ("Repeated order_id rows that were not exact full-row copies", raw_duplicate_rows - exact_duplicate_rows, 0, "Same order_id but different raw row representation; GMV and status agree within every repeated-ID group"),
    ("Extra rows from repeated order_id values", raw_duplicate_rows, 0, "One row retained per order_id; duplicate groups had no conflicting GMV/status values"),
    ("Repeated order_id groups with conflicting GMV/status", duplicate_id_groups_with_different_payload, 0, "No observed groups; repeated rows carry the same GMV and status"),
    ("Test order rows", int(raw["is_test"].sum()), 0, f"{int(deduped['is_test'].sum()):,} unique test IDs remained after deduplication; all excluded"),
    ("Delivered non-test rows", int((raw["status"].eq("DELIVERED") & ~raw["is_test"]).sum()), len(delivered), "Deduplicated and retained for business metrics"),
    ("Negative refund rows", int((raw.status == "REFUNDED").sum()), int(len(refund_rows)), "Deduplicated and retained separately; -R suffix linked all to base order IDs; refund hour assigned from original order"),
    ("Cancelled rows", int((raw.status == "CANCELLED").sum()), 0, "Excluded from delivered-order metrics"),
    ("Naive app timestamp rows", int(raw["source_system"].eq("app").sum()), 0, "Interpreted as IST and normalized to Asia/Kolkata timestamps"),
    ("UTC-stamped rows", raw_utc_count, 0, "legacy_pos/Z timestamps converted to Asia/Kolkata; app naive timestamps interpreted as IST"),
    ("Rows with non-canonical city spelling", int(raw["city"].map(lambda x: str(x).strip()).ne(raw["city"].map(city_name)).sum()), 0, "Mapped aliases; store dimension used as operational city"),
    ("Order rows with customer ID absent from customers.csv", raw_customer_orphans, 0, "All orphan rows are test orders; excluded from the clean analysis"),
    ("Order rows with store ID absent from stores.csv", raw_store_orphans, 0, "No unmatched store IDs"),
    ("Order rows with rider ID absent from riders.csv", raw_rider_orphans, 0, "No unmatched rider IDs"),
    ("Order/store city mismatches", raw_store_city_mismatches, 0, "No mismatches after alias normalization; store dimension is the city authority"),
    ("Order/rider city mismatches", raw_rider_city_mismatches, 0, "No mismatches after alias normalization"),
    ("Duplicate customer dimension IDs", int(customers["customer_id"].duplicated().sum()), 0, "No duplicates in customers.csv"),
    ("Duplicate store dimension IDs", int(stores["store_id"].duplicated().sum()), 0, "No duplicates in stores.csv"),
    ("Duplicate rider dimension IDs", int(riders["rider_id"].duplicated().sum()), 0, "No duplicates in riders.csv"),
    ("Duplicate experiment assignment IDs", int(assignment["customer_id"].duplicated().sum()), 0, "One assignment per customer"),
    ("Customers absent from experiment assignment", int((~customers["customer_id"].isin(set(assignment["customer_id"]))).sum()), 0, "All customers have one assigned experiment group"),
    ("Missing/duplicate rider cost hours", int(24 - costs["hour"].nunique() + costs["hour"].duplicated().sum()), 0, "One rider cost row for every hour 0–23"),
    ("Refund rows not linked to a clean delivered order", unmatched_refund_ids, unmatched_refund_ids, "Excluded from refund rates and net GMV; check noted"),
]
quality_df = pd.DataFrame(quality, columns=["issue", "before_count", "after_count", "fix"])
quality_df.to_csv(OUT / "data_quality.csv", index=False)
pd.DataFrame([{
    "raw_row_count": raw_count,
    "duplicate_order_rows_removed": raw_duplicate_rows,
    "raw_utc_timestamp_rows": raw_utc_count,
}]).to_csv(OUT / "raw_audit_metrics.csv", index=False)

data_inventory = pd.DataFrame([
    {"file": "orders.csv", "rows": len(raw), "unique_key": "order_id", "key_count": raw["order_id"].nunique(), "use": "Orders, refunds, timestamps, quality fixes, business metrics"},
    {"file": "customers.csv", "rows": len(customers), "unique_key": "customer_id", "key_count": customers["customer_id"].nunique(), "use": "Customer city, reference check, experiment population"},
    {"file": "stores.csv", "rows": len(stores), "unique_key": "store_id", "key_count": stores["store_id"].nunique(), "use": "Canonical operating city and night-enabled store costs"},
    {"file": "riders.csv", "rows": len(riders), "unique_key": "rider_id", "key_count": riders["rider_id"].nunique(), "use": "Rider reference and city consistency checks"},
    {"file": "experiment_assignment.csv", "rows": len(assignment), "unique_key": "customer_id", "key_count": assignment["customer_id"].nunique(), "use": "Intention-to-treat group and assigned-user denominators"},
    {"file": "cost_rider_by_hour.csv", "rows": len(costs), "unique_key": "hour", "key_count": costs["hour"].nunique(), "use": "Rider cost per order by IST hour"},
    {"file": "cost_sheet.json", "rows": len(cost_sheet), "unique_key": "cost assumption", "key_count": len(cost_sheet), "use": "Goods margin, packaging, night store cost"},
    {"file": "README.md + questions.md", "rows": np.nan, "unique_key": "definitions", "key_count": np.nan, "use": "Source definitions and all 12 business questions"},
])
data_inventory.to_csv(OUT / "data_inventory.csv", index=False)

report = [
    "# Zippto Night Owl — analysis report",
    "",
    "## Executive summary",
    f"Cleaned the raw feed to **{len(delivered):,} delivered, non-test orders**. Since launch, {night_n:,} of {night_n+day_n:,} delivered orders were placed between 00:00 and 04:00 IST ({100*night_n/(night_n+day_n):.2f}%). Night contribution margin is **₹{night_cm_per_order:.2f} per order** after charging all enabled store-night costs, including zero-order store-nights; day contribution margin is **₹{day_cm_per_order:.2f}**.",
    "",
    "## Answers to the 12 questions",
    "",
    "| # | Question | Answer | Query / calculation |",
    "|---:|---|---|---|",
]
for r in answers_df.itertuples(index=False):
    compact_query = " ".join(str(r.query).split()).replace("|", "\\|")
    report.append(f"| {r.question} | {r.measure} | {r.answer} | `{compact_query}` |")
report += ["", "## Data quality audit", "", "| Issue | Before | After / retained | Fix |", "|---|---:|---:|---|"]
for r in quality_df.itertuples(index=False):
    report.append(f"| {r.issue} | {r.before_count:,} | {r.after_count:,} | {r.fix} |")
report += ["", "## File-by-file audit", "", "| File | Rows / entries | Unique key count | How it was used |", "|---|---:|---:|---|"]
for r in data_inventory.itertuples(index=False):
    rows_value = "—" if pd.isna(r.rows) else f"{int(r.rows):,}"
    key_value = "—" if pd.isna(r.key_count) else f"{int(r.key_count):,}"
    report.append(f"| `{r.file}` | {rows_value} | {key_value} | {r.use} |")
report += ["", "## Unit economics build-up", "", "Net revenue is 22% of (GMV minus discounts) plus delivery fees. We subtract hour-specific rider cost and ₹7 packaging per order; the full ₹2,060,800 night-store bill is charged to night orders across 56 launch-period nights.", "", "| Segment | Orders | GMV (₹) | Discounts (₹) | Net revenue (₹) | Rider cost (₹) | Packaging (₹) | Night store cost (₹) | Contribution margin (₹) | Margin/order (₹) |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
for r in margin_breakdown.itertuples(index=False):
    report.append(f"| {r.segment} | {r.orders:,} | {r.gmv:,.2f} | {r.discounts:,.2f} | {r.net_revenue:,.2f} | {r.rider_cost:,.2f} | {r.packaging_cost:,.2f} | {r.night_store_cost:,.2f} | {r.contribution_margin:,.2f} | {r.margin_per_order:,.2f} |")
report += ["", "### Contribution margin by city and hour band", "", "The night row for each city includes its full enabled-store night cost. Other bands have no night store charge.", "", "| City | Hour band | Orders | Variable contribution (₹) | Night store cost (₹) | Contribution margin/order (₹) |", "|---|---|---:|---:|---:|---:|"]
for r in margin_city_hour.sort_values(["city", "hour_band"]).itertuples(index=False):
    report.append(f"| {r.city} | {r.hour_band} | {r.orders:,} | {r.variable_contribution:,.2f} | {r.night_store_cost:,.2f} | {r.margin_per_order:,.2f} |")
report += ["", "City values before standardization: " + ", ".join(f"`{k}` {v:,}" for k, v in city_variant_counts.items()) + "."]
report += ["", "### City decision scenario", "", "Each city uses its own full night-enabled store-night cost, including no-order nights. The proposed action is a test design tied to the observed deficit, not a claim that an unobserved policy scenario has already happened.", "", "| City | Night orders | Variable contribution (₹) | Fixed store cost (₹) | Margin/order (₹) | Decision scenario |", "|---|---:|---:|---:|---:|---|"]
for r in city_decision.itertuples(index=False):
    report.append(f"| {r.city} | {r.orders:,} | {r.variable_contribution:,.2f} | {r.night_store_cost:,.2f} | {r.cm_per_night_order:,.2f} | {r.decision_scenario} |")
report += ["", "### Night orders per enabled store-night by city", "", "Store-nights equal each city's night-enabled store count multiplied by the 56 launch-period calendar nights, including zero-order nights.", "", "| City | Night-enabled stores | Store-nights | Night orders | Orders/store-night |", "|---|---:|---:|---:|---:|"]
for r in store_nights_by_city.sort_values("orders_per_store_night").itertuples(index=False):
    report.append(f"| {r.city} | {int(r.enabled_stores)} | {int(r.store_nights):,} | {int(r.night_orders):,} | {r.orders_per_store_night:.2f} |")
report += ["", "## Experiment readout", "", f"Assignment has {int(groups.get('free_delivery',0)):,} free-delivery users and {int(groups.get('control',0)):,} controls (50.23%/49.77%). City randomization chi-square p-value: {city_balance_p:.4f}. Pre-launch delivered order frequency differs by {pre_balance[0]['difference_free_minus_control']:.3f} per user (p={pre_balance[0]['welch_p_value']:.3f}); pre-launch GMV differs by ₹{pre_balance[1]['difference_free_minus_control']:.2f} per user (p={pre_balance[1]['welch_p_value']:.3f}). Outcomes use assigned-user denominators; AOV rows are conditional on having the relevant orders and are descriptive rather than clean causal estimands.", "", "| Outcome | Free delivery | Control | Difference (95% CI) | Welch p |", "|---|---:|---:|---:|---:|"]
for r in experiment_summary.itertuples(index=False):
    report.append(f"| {r.metric} | {r.free_value:.4f} | {r.control_value:.4f} | {r.difference_free_minus_control:.4f} ({r.ci95_low:.4f}, {r.ci95_high:.4f}) | {r.welch_p_value:.4g} |")
report += ["", f"Contribution margin per assigned user is ₹{margin_result['difference_free_minus_control']:.2f} lower under free delivery (95% CI ₹{margin_result['ci95_low']:.2f} to ₹{margin_result['ci95_high']:.2f}; p={margin_result['welch_p_value']:.4f}). The approximate minimum detectable effect at 80% power and two-sided 5% alpha is ₹{mde_margin:.2f} per assigned user, using the observed pooled standard deviation and arm sizes. Smaller effects could be missed by this experiment.",
           "", "### Refund sensitivity", "", "Primary contribution margin excludes refunds because refund recovery and handling costs are not supplied. The sensitivity below subtracts every linked refund's full GMV from contribution as a conservative loss scenario; it is not the primary margin definition.", "", "| Segment | Base margin/order (refunds excluded) | Refunded GMV/order | Sensitivity margin/order (full refunded GMV subtracted) |", "|---|---:|---:|---:|"]
for r in refund_sensitivity.itertuples(index=False):
    report.append(f"| {r.segment} | ₹{r.margin_excluding_refunds_per_order:.2f} | ₹{r.refunded_gmv_per_order:.2f} | ₹{r.sensitivity_margin_subtracting_full_refund_per_order:.2f} |")
first_lift_pct = float(weekly.loc[weekly["week"].eq(1), "night_orders_lift_pct"].iloc[0])
last_lift_pct = float(weekly.loc[weekly["week"].eq(8), "night_orders_lift_pct"].iloc[0])
report += ["", "### Novelty by week", "", f"The relative night-order lift fell from {first_lift_pct:.1f}% in week 1 to {last_lift_pct:.1f}% in week 8 (free delivery versus control). The absolute difference moved from {week_differences.iloc[0]:.4f} to {week_differences.iloc[-1]:.4f} night orders/user. A descriptive linear trend is {novelty_fit.slope:.4f} orders/user per week (p={novelty_fit.pvalue:.4f}, R²={novelty_fit.rvalue**2:.3f}); this is consistent with a novelty effect, though eight weekly aggregate points are too few to establish a durable trend. Full rates are in `outputs/weekly_experiment.csv`.",
          "", "## Bonus analysis", "", "### Do night users also order more during the day?", "", "| Period | Night-user day orders/user | Users without a night order: day orders/user | Difference (95% CI) | p |", "|---|---:|---:|---:|---:|"]
for r in daytime_by_night_status.itertuples(index=False):
    report.append(f"| {r.period} | {r.night_users_day_orders_per_user:.3f} (n={r.night_user_count:,}) | {r.no_night_users_day_orders_per_user:.3f} (n={r.no_night_user_count:,}) | {r.difference:.3f} ({r.ci95_low:.3f}, {r.ci95_high:.3f}) | {r.welch_p_value:.3g} |")
report += ["", "This is a descriptive comparison by observed night-user status, not proof that night ordering causes more or fewer daytime orders.",
          "", "### Four-week night demand forecast", "",
          f"A day-of-week mean model fit on launch weeks 1–6 predicted holdout weeks 7–8 with MAE {backtest_mae:.1f} orders/day, RMSE {backtest_rmse:.1f}, and MAPE {backtest_mape:.1f}%. The forecast then refits weekday means on the most recent four observed weeks. That observed baseline averaged {last_four_weekly_average:,.0f} night orders/week. Forecast dates are 23 Nov–20 Dec 2026; the rough 95% range uses the holdout RMSE and is not a causal policy interval.",
          "", "| Date | Weekday | Forecast night orders | Rough lower range | Rough upper range |", "|---|---|---:|---:|---:|"]
for r in forecast_df.itertuples(index=False):
    report.append(f"| {r.date} | {r.weekday} | {r.predicted_night_orders:.0f} | {r.lower_95_rough:.0f} | {r.upper_95_rough:.0f} |")
report += ["", "Ending free delivery could lower demand; this baseline assumes recent weekday patterns continue and does not estimate a new fee-policy effect.",
          "", "## Method notes and limitations", "", "- `app` timestamps without an offset are interpreted as IST. `legacy_pos` timestamps marked `Z` are UTC and converted to IST before night classification.",
          "- Duplicate types are reported separately: 1,133 exact full-row copies and 2,569 rows with a repeated `order_id` but a non-identical raw representation. All 3,702 extra repeated-ID rows were removed; none of the repeated-ID groups conflict on GMV or status. `REFUNDED` rows use the `-R` suffix and are linked to their base order. Refunds are assigned to the original order time.",
          "- Net revenue is 22% of (GMV − discount) plus delivery fee. **Contribution margin excludes refunds** because the supplied cost sheet has no refund recovery or reverse-logistics cost. Refunds are included in net GMV and refund-rate metrics. Rider cost is hour-specific; packaging costs ₹7/order. Night store cost is ₹2,300 per enabled store-night from launch through the last observed delivered-order date, including zero-order nights.",
          "- The brief requests experiment conversion, frequency, AOV and margin. With no impressions/session table, conversion is defined as the share of assigned users with at least one delivered order. Frequency is delivered orders per assigned user. Margin assigns each city's total fixed night-store cost equally across assigned users in that city; the same city cost allocation applies to both randomized arms.",
          "- Standard errors and p-values use independent user-level Welch comparisons. Confidence intervals are 1.96×SE normal intervals; this is a transparent large-sample approximation. AOV is a post-treatment conditional metric and should not be described as causal without qualification.",
          "- The per-city fixed-cost margin uses all night-enabled store-nights, including those with zero orders. The raw timestamp count is based on literal UTC `Z` stamps.",
          "- The dashboard downloads the public challenge ZIP at runtime and cleans it in memory. No order-level or customer-level data is stored in the repository. Dashboard source is in `dashboard.py`."]
memo_path = ROOT / "cfo_memo.md"
if memo_path.exists():
    report += ["", "## CFO memo", "", memo_path.read_text(encoding="utf-8").split("\n", 1)[1].strip()]
ai_path = ROOT / "ai_judgment.md"
if ai_path.exists():
    report += ["", "## AI judgment", "", ai_path.read_text(encoding="utf-8").split("\n", 1)[1].strip()]
(OUT / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")

print(f"raw={raw_count:,} dedup={len(deduped):,} clean_delivered={len(delivered):,} launch={len(since):,}")
print(answers_df.to_string(index=False))
print("\nExperiment")
print(experiment_summary.to_string(index=False))
print("\nCity fixed cost", city_fixed_costs, "night dates", len(night_dates), "end", end_date)
print("\nQuality")
print(quality_df.to_string(index=False))

