from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from data_chat import execute_select, validate_select


ROOT = Path(__file__).resolve().parent
def load_answer_queries() -> dict[int, str]:
    parts = re.split(r"(?m)^-- Q(\d+)\s*$", (ROOT / "answer_queries.sql").read_text(encoding="utf-8"))
    return {int(parts[i]): re.sub(r"(?m)^--.*$", "", parts[i + 1]).strip()
            for i in range(1, len(parts), 2)}


def load_sample_questions() -> list[str]:
    questions = []
    for line in (ROOT / "questions.md").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if match:
            questions.append(match.group(1).replace("**", "").replace(chr(96), "").strip())
    return questions


orders = pd.read_csv(ROOT / "outputs" / "dashboard_orders.csv.gz", compression="gzip")
orders = orders.rename(columns={
    "gmv": "gmv_num",
    "discount": "discount_num",
    "delivery_fee": "delivery_fee_num",
    "delivered_minutes": "delivered_minutes_num",
    "promised_minutes": "promised_minutes_num",
})
orders["since_launch"] = orders["week_label"].str.startswith("Launch ")
orders["launch_week"] = pd.to_numeric(orders["week_label"].str.extract(r"Launch (\d+)")[0], errors="coerce")
assignments = pd.read_csv(ROOT / "outputs" / "dashboard_assignments.csv")
clean_refunds = pd.read_csv(ROOT / "outputs" / "dashboard_refunds.csv")
raw_audit = pd.read_csv(ROOT / "outputs" / "raw_audit_metrics.csv")
night_store_costs = pd.read_csv(ROOT / "outputs" / "night_store_costs.csv")
questions = load_sample_questions()
queries = load_answer_queries()

assert len(questions) == 12, f"Expected 12 brief questions, found {len(questions)}"
assert set(queries) == set(range(1, 13)), "Expected query blocks Q1 through Q12"
results = []
for number, question in enumerate(questions, start=1):
    frame = execute_select(queries[number], orders, assignments, clean_refunds, raw_audit, night_store_costs)
    assert not frame.empty, f"Q{number} returned no rows"
    results.append({"question": number, "sql_rows": len(frame), "columns": ", ".join(frame.columns)})

for unsafe in [
    "DELETE FROM clean_orders",
    "SELECT * FROM read_csv_auto('orders.csv')",
    "SELECT 1; DROP TABLE clean_orders",
]:
    try:
        validate_select(unsafe)
    except ValueError:
        continue
    raise AssertionError(f"Unsafe SQL was accepted: {unsafe}")

print(pd.DataFrame(results).to_string(index=False))
print("PASS: all 12 reviewed SQL examples executed; write, multi-statement, and file-read SQL were rejected.")
