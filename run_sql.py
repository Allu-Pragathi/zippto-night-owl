from __future__ import annotations

import re
from pathlib import Path

import duckdb


ROOT = Path(__file__).resolve().parent
connection = duckdb.connect(":memory:")
connection.execute((ROOT / "00_staging.sql").read_text(encoding="utf-8"))

source = (ROOT / "answer_queries.sql").read_text(encoding="utf-8")
parts = re.split(r"(?m)^-- Q(\d+)\s*$", source)
if len(parts) < 3:
    raise RuntimeError("No numbered -- Qn query blocks found in answer_queries.sql")

for index in range(1, len(parts), 2):
    number = int(parts[index])
    sql = re.sub(r"(?m)^--.*$", "", parts[index + 1]).strip()
    if not sql:
        raise RuntimeError(f"Question {number} has an empty SQL block")
    print(f"\nQ{number}")
    print(connection.execute(sql).df().to_string(index=False))

connection.close()
