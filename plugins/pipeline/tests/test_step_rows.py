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


def write(table: str, mode: str = "append") -> tuple[str, dict[str, Any]]:
    return ("write", {"table": table, "mode": mode})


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


# -- columns that hold no null -----------------------------------------------------------------


def day(*amounts: float | None) -> pa.Table:
    size = len(amounts)
    held = {"id": range(1, size + 1), "amount": pa.array(amounts, pa.float64()), "n": ["a"] * size}
    return pa.table(held)


def nullable(s: Session, table: str) -> dict[str, bool]:
    schema = s.dispatch("dataset.fetch_all", table=table).raise_for_error().value.schema
    return {field.name: field.nullable for field in schema}


def test_what_the_first_day_held_makes_no_column_required(lakes):
    """DuckDB marks a column required in the file it writes when it knows of no null in it, and
    a lake table keeps that: the next day's null would be refused. It knows of none in a file of
    its own, which says so, as the second step reads."""
    every = {"id": True, "amount": True, "n": True}
    steps = (lake("sales.raw"), KEEP_ALL, KEEP_ALL, write("sales.t"))
    put(lakes, "sales.raw", day(1.0, 2.0))
    ok(run(lakes, *steps))
    assert nullable(lakes, "sales.t") == every
    put(lakes, "sales.raw", day(1.0, None))
    ok(run(lakes, *steps))
    assert ok(lakes.dispatch("dataset.show", table="sales.t"))["rows"] == 4
    put(lakes, "sales.raw", day(1.0, 2.0))
    ok(run(lakes, *steps[:3], write("sales.t", "overwrite")))
    assert nullable(lakes, "sales.t") == every


def test_a_required_column_stays_so_in_a_copy_and_takes_a_step_s_rows(lakes):
    """What the source's schema says is kept as it is; rows of a query, which promises nothing,
    go into the table while none of them is null."""
    schema = pa.schema([pa.field("id", pa.int64(), nullable=False), ("v", pa.string())])
    put(lakes, "sales.raw", pa.table({"id": [1, 2], "v": ["a", "b"]}, schema=schema))
    ok(run(lakes, lake("sales.raw"), write("sales.copy")))
    assert nullable(lakes, "sales.copy") == {"id": False, "v": True}
    ok(run(lakes, lake("sales.raw"), KEEP_ALL, write("sales.copy")))
    assert nullable(lakes, "sales.copy") == {"id": False, "v": True}
    assert ok(lakes.dispatch("dataset.show", table="sales.copy"))["rows"] == 4
