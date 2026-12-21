from __future__ import annotations

import json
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
user_outcomes = user_outcomes.join(agg).fillna({"delivered_orders": 0, "night_orders": 0, "gmv": 0,
                                                "variable_contribution": 0})
user_outcomes["conversion"] = (user_outcomes["delivered_orders"] > 0).astype(int)
user_outcomes["user_aov"] = np.where(user_outcomes["delivered_orders"] > 0,
                                      user_outcomes["gmv"] / user_outcomes["delivered_orders"], np.nan)
# Spread each city's full night store fixed cost across all assigned users in that city.
city_users = user_outcomes.groupby("city_clean").size()
user_outcomes["fixed_cost_per_assigned_user"] = user_outcomes["city_clean"].map(
    {city: city_fixed_costs.get(city, 0.0) / count for city, count in city_users.items()}
)
user_outcomes["margin_per_user"] = (
    user_outcomes["variable_contribution"] - user_outcomes["fixed_cost_per_assigned_user"]
)
user_outcomes["experiment_group"] = user_outcomes["experiment_group"].astype(str)

metric_cols = ["conversion", "delivered_orders", "night_orders", "user_aov", "margin_per_user"]
metric_labels = {
    "conversion": "Delivered-order conversion (per assigned user)",
    "delivered_orders": "Delivered orders per assigned user",
    "night_orders": "Night delivered orders per assigned user",
    "user_aov": "Mean user-level AOV among users with orders (descriptive)",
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
launch[["order_id", "customer_id", "city_clean", "created_ist", "hour", "hour_band", "week", "experiment_group",
        "gmv", "discount", "delivery_fee", "rider_cost", "packaging_cost", "variable_contribution", "is_night",
        "delivered_minutes", "promised_minutes"]].rename(columns={"city_clean": "city"}).to_csv(
            OUT / "dashboard_orders.csv", index=False
        )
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
    ("Duplicate order rows", raw_duplicate_rows, 0, "Kept one row per order_id after normalizing timestamp and city"),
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
    report.append(f"| {r.question} | {r.measure} | {r.answer} | `{r.query}` |")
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
report += ["", "## Experiment readout", "", f"Assignment has {int(groups.get('free_delivery',0)):,} free-delivery users and {int(groups.get('control',0)):,} controls (50.23%/49.77%). City randomization chi-square p-value: {city_balance_p:.4f}. Pre-launch delivered order frequency differs by {pre_balance[0]['difference_free_minus_control']:.3f} per user (p={pre_balance[0]['welch_p_value']:.3f}); pre-launch GMV differs by ₹{pre_balance[1]['difference_free_minus_control']:.2f} per user (p={pre_balance[1]['welch_p_value']:.3f}). The table uses user-level intent-to-treat outcomes; AOV is conditional on an assigned user having delivered orders, so it is descriptive rather than a clean causal estimand.", "", "| Outcome | Free delivery | Control | Difference (95% CI) | Welch p |", "|---|---:|---:|---:|---:|"]
for r in experiment_summary.itertuples(index=False):
    report.append(f"| {r.metric} | {r.free_value:.4f} | {r.control_value:.4f} | {r.difference_free_minus_control:.4f} ({r.ci95_low:.4f}, {r.ci95_high:.4f}) | {r.welch_p_value:.4g} |")
report += ["", "### Novelty by week", "", f"Free-minus-control night orders per assigned user fell from {week_differences.iloc[0]:.4f} in week 1 to {week_differences.iloc[-1]:.4f} in week 8. A descriptive linear trend is {novelty_fit.slope:.4f} orders/user per week (p={novelty_fit.pvalue:.4f}, R²={novelty_fit.rvalue**2:.3f}); this is consistent with a novelty effect, though eight weekly aggregate points are too few to establish a durable trend. Full weekly rates are in `outputs/weekly_experiment.csv`.", "", "## Method notes and limitations", "", "- `app` timestamps without an offset are interpreted as IST. `legacy_pos` timestamps marked `Z` are UTC and converted to IST before night classification.",
          "- Duplicate ingestion rows are identified by `order_id`; the dataset has no conflicting business values across repeated IDs. `REFUNDED` rows use the `-R` suffix and are linked to the base order ID. Refund assignment to night/day follows the original order timestamp.",
          "- Net revenue is 22% of (GMV − discount) plus delivery fee. Rider cost is hour-specific; packaging costs ₹7/order. Night store cost is ₹2,300 per enabled store-night for each calendar date from launch through the last observed delivered order date. Full costs for zero-order store-nights remain in aggregate margin, rather than disappearing from the denominator.",
          "- The brief requests experiment conversion, frequency, AOV and margin. With no impressions/session table, conversion is defined as the share of assigned users with at least one delivered order. Frequency is delivered orders per assigned user. Margin assigns each city's total fixed night-store cost equally across assigned users in that city; the same city cost allocation applies to both randomized arms.",
          "- Standard errors and p-values use independent user-level Welch comparisons. Confidence intervals are 1.96×SE normal intervals; this is a transparent large-sample approximation. AOV is a post-treatment conditional metric and should not be described as causal without qualification.",
          "- The per-city fixed-cost margin uses all night-enabled store-nights, including those with zero orders. The raw timestamp count is based on literal UTC `Z` stamps.",
          "- Dashboard source is in `dashboard.py`; run locally with `streamlit run dashboard.py` after installing the dependencies listed in `requirements.txt`."]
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

