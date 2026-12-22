"""The rows a step gives are those its input holds and its SQL says, and its columns are what a
lake would make of them: through `pipeline.run`, as a person meets them."""

from __future__ import annotations

import math
from typing import Any

import pyarrow as pa
import pytest

from toft.session import Session

from .conftest import ok
from .running import Look, run

NAN = math.nan
KEEP_ALL = ("filter", {"expr": "id > 0"})


def lake(table: str) -> tuple[str, dict[str, Any]]:
    return ("lake", {"table": table})


def put(s: Session, table: str, rows: pa.Table) -> None:
    ok(s.dispatch("dataset.write", rows, table=table, mode="overwrite"))


# -- NaN ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("before", [(), (KEEP_ALL,)], ids=["from the lake", "after a filter"])
@pytest.mark.parametrize(
    ("expr", "kept"),
    [("f != 5", [1]), ("f > 10", [1]), ("not (f == 5)", [1]), ("f == 5", [2, 3])],
)
def test_a_filter_sees_a_nan(lakes, before, expr, kept):
    """NaN is above every number to DuckDB, and a Parquet file's smallest and largest leave it
    out: rows a reader passes over by them would be lost."""
    for kind in (pa.float64(), pa.float32()):
        rows = {"id": [1, 2, 3], "f": pa.array([NAN, 5.0, 5.0], kind)}
        put(lakes, "sales.f", pa.table(rows))
        ok(run(lakes, lake("sales.f"), *before, ("filter", {"expr": expr}), ("look", {})))
        assert [row["id"] for row in Look.seen[-1].rows] == kept


def test_a_nan_inside_a_struct_or_a_list_is_seen(lakes):
    rows = {"id": [1, 2], "s": [{"x": NAN}, {"x": 5.0}], "l": [[NAN], [5.0]]}
    put(lakes, "sales.f", pa.table(rows))
    for part in ("s.x", "l[1]"):
        sql = f"SELECT id FROM s1 WHERE {part} <> 5"
        step = ("raw", {"sql": sql}, ["s1"])
        ok(run(lakes, lake("sales.f"), step, ("look", {})))
        assert [row["id"] for row in Look.seen[-1].rows] == [1], part
