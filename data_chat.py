from __future__ import annotations

import re

import duckdb
import pandas as pd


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


