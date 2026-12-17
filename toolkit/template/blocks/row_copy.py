"""The row copy block: what subset and masker share when they read rows from one database and
write them to another: a row limit in each engine's words, and a value as each driver binds it.

A carrier imports datetime as dt and Decimal (from decimal) for it.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

# --- row copy block: begin (from template/blocks/row_copy.py; do not edit) ---


def limited(engine: str, sql: str, limit: int | None) -> str:
    """``sql`` (a SELECT * ...) that returns at most ``limit`` rows, as ``engine`` writes it."""
    if not limit:
        return sql
    if engine == "oracle":
        return f"{sql} FETCH FIRST {limit} ROWS ONLY"
    if engine == "mssql":
        return sql.replace("SELECT *", f"SELECT TOP {limit} *", 1)
    return f"{sql} LIMIT {limit}"


def bindable(engine: str, value: Any) -> Any:
    """``value`` as ``engine``'s driver takes it: sqlite3 binds no dates or Decimals."""
    if engine == "sqlite" and isinstance(value, (dt.date, dt.datetime, Decimal)):
        return value.isoformat(sep=" ") if isinstance(value, dt.datetime) else str(value)
    return value


# --- row copy block: end ---
