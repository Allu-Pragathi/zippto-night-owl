from __future__ import annotations

import re
from typing import Any

import duckdb
import pandas as pd
import requests


MODEL = "gpt-6-luna"
MAX_OUTPUT_TOKENS = 400
MAX_CALLS_PER_SESSION = 10
SESSION_BUDGET_USD = 0.02
# Update these estimates if the selected API model's published rates change.
INPUT_USD_PER_MILLION_TOKENS = 0.05
OUTPUT_USD_PER_MILLION_TOKENS = 0.25
BLOCKED_SQL = re.compile(
    r"\b(insert|update|delete|merge|create|alter|drop|truncate|copy|export|import|"
    r"attach|detach|install|load|pragma|call|set|reset|vacuum|checkpoint)\b",
    re.IGNORECASE,
)
BLOCKED_EXTERNAL = re.compile(
    r"\b(read_csv|read_csv_auto|read_parquet|read_json|read_json_auto|glob|httpfs|"
    r"sqlite_scan|postgres_scan|mysql_scan|http_get)\s*\(",
    re.IGNORECASE,
)


def validate_select(sql: str) -> str:
    """Allow one SELECT/CTE query and reject mutation or external data access."""
    sql = sql.replace(chr(96) * 3 + "sql", "").replace(chr(96) * 3, "").strip()
    sql = re.sub(r"(?m)--.*$", "", sql).strip()
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.DOTALL).strip()
    if sql.endswith(";"):
        sql = sql[:-1].rstrip()
    if not sql or not re.match(r"^(select|with)\b", sql, flags=re.IGNORECASE):
        raise ValueError("Only one SELECT query (a read-only WITH query is allowed) can run.")
    if ";" in sql:
        raise ValueError("Only one SQL statement can run at a time.")
    if BLOCKED_SQL.search(sql):
        raise ValueError("The query contains a blocked SQL operation.")
    if BLOCKED_EXTERNAL.search(sql):
        raise ValueError("File and network table functions are not allowed.")
    return sql


def execute_select(
    sql: str,
    clean_orders: pd.DataFrame,
    assignments: pd.DataFrame,
    clean_refunds: pd.DataFrame,
    raw_audit_metrics: pd.DataFrame,
    night_store_costs: pd.DataFrame,
) -> pd.DataFrame:
    sql = validate_select(sql)
    connection = duckdb.connect(
        database=":memory:",
        config={"enable_external_access": "false", "threads": "2", "memory_limit": "512MB"},
    )
    try:
        connection.register("clean_orders", clean_orders)
        connection.register("clean_refunds", clean_refunds)
        connection.register("experiment_assignment", assignments)
        connection.register("raw_audit_metrics", raw_audit_metrics)
        connection.register("night_store_costs", night_store_costs)
        return connection.execute(f"SELECT * FROM ({sql}) AS safe_result LIMIT 5000").df()
    finally:
        connection.close()


def generate_sql(question: str, api_key: str, model: str = MODEL) -> tuple[str, dict[str, Any]]:
    """Ask the OpenAI Responses API for SQL only. The caller gets the key from Streamlit secrets."""
    instructions = (
        "Translate the user's data question into exactly one DuckDB SELECT query. "
        "Return only SQL, with no markdown fences or explanation. Use only the registered tables "
        "clean_orders, clean_refunds, and experiment_assignment. clean_orders is one cleaned, delivered, non-test order "
        "per order_id and has city, store_id, customer_id, created_ist (IST timestamp), is_night, "
        "since_launch, launch_week, gmv_num, discount_num, delivery_fee_num, rider_cost, packaging_cost, "
        "variable_contribution, delivered_minutes_num, promised_minutes_num. "
        "clean_refunds has base_order_id and refunded_gmv for linked refunds. experiment_assignment has customer_id, experiment_group, city. raw_audit_metrics has aggregate counts "
        "for duplicate_order_rows_removed, raw_utc_timestamp_rows, and raw_row_count. night_store_costs has "
        "city, night_date, enabled_stores, fixed_cost. Assume a SELECT-only environment; "
        "never use file, network, extension, or system functions."
    )
    response = requests.post(
        "https://api.openai.com/v1/responses",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "instructions": instructions,
            "input": question[:1000],
            "max_output_tokens": MAX_OUTPUT_TOKENS,
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    sql = payload.get("output_text")
    if not sql:
        texts = []
        for item in payload.get("output", []):
            for part in item.get("content", []):
                if part.get("type") in {"output_text", "text"}:
                    texts.append(part.get("text", ""))
        sql = "\n".join(texts)
    if not sql:
        raise ValueError("The model returned no SQL.")
    usage = payload.get("usage", {})
    estimate = (
        int(usage.get("input_tokens", 0)) * INPUT_USD_PER_MILLION_TOKENS
        + int(usage.get("output_tokens", 0)) * OUTPUT_USD_PER_MILLION_TOKENS
    ) / 1_000_000
    return validate_select(sql), {
        "model": model,
        "input_tokens": int(usage.get("input_tokens", 0)),
        "output_tokens": int(usage.get("output_tokens", 0)),
        "estimated_cost_usd": estimate,
    }
