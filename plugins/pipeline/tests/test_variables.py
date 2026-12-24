"""The variables of a run that hold a list: a Parquet file in the run's temp scope, read as a
subquery, whose values are in no SQL, no message and no run history."""

from __future__ import annotations

import datetime as dt
import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft_pipeline.document import PipelineDocument

from .conftest import ok, refused
from .running import Look, Numbers, chain, orders, run, temp_scopes
from .stepping import refusal

LAKE = ("lake", {"table": "sales.orders"})
MARKER = "MARKER-VALUE-89"


def kept(table: pa.Table, expr: str, s: Any, **vars: Any) -> list[Any]:
    """The `id`s of the rows of `table` that a filter keeps in a run given `vars`."""
    Numbers.held = (table,)
    try:
        steps = (("numbers", {"n": 1}), ("filter", {"expr": expr}), ("look", {}))
        run(s, *steps, vars=vars).raise_for_error()
    finally:
        Numbers.held = ()
    return Look.seen[-1].table.column("id").to_pylist()


def test_a_list_variable_is_a_file_with_the_column_v_that_a_filter_reads(lakes):
    seen: list[pa.Table] = []

    def read(folder: Path) -> None:
        seen.extend(pq.read_table(f) for f in folder.glob("_*.parquet"))

    Look.act = read
    steps = (LAKE, ("filter", {"expr": "id in :few"}), ("look", {}))
    ok(run(lakes, *steps, vars={"few": [4, 1]}))
    assert Look.seen[-1].table.column("id").to_pylist() == [1, 4]
    assert [table.to_pydict() for table in seen] == [{"v": [4, 1]}]
    assert temp_scopes(lakes) == []


@pytest.mark.parametrize(
    ("values", "given", "found"),
    [
        (["a", "it's", "x') or true --"], ["it's", "x') or true --"], [1, 2]),
        ([1, 2, 3], [3.0, 1], [0, 2]),
        ([1, 2, None], [2, None], [1]),
        ([1, 2, 3], [], []),
        (["a", "b"], [], []),
        (["a", "b"], [None], []),
        ([True, False], [False], [1]),
        ([Decimal("1.10"), Decimal("2.00")], [Decimal("1.1"), 5], [0]),
        ([Decimal(10**20), Decimal(1)], [10**20], [0]),
        ([dt.date(2026, 3, 1), dt.date(2026, 3, 2)], [dt.date(2026, 3, 2)], [1]),
        ([dt.datetime(2026, 3, 1, 8, 30)], [dt.datetime(2026, 3, 1, 8, 30)], [0]),
        (
            [dt.datetime(2026, 3, 1, 8, tzinfo=dt.UTC)],
            [dt.datetime(2026, 3, 1, 10, tzinfo=dt.timezone(dt.timedelta(hours=2)))],
            [0],
        ),
        ([dt.time(8, 30), dt.time(9)], [dt.time(9)], [1]),
    ],
)
def test_a_list_holds_values_of_any_one_type(lakes, values, given, found):
    rows = pa.table({"id": pa.array(range(len(values)), pa.int64()), "a": pa.array(values)})
    assert kept(rows, "a in :few", lakes, few=given) == found


def test_a_value_is_never_sql_and_a_column_may_be_called_like_the_variable(lakes):
    rows = pa.table({"id": [1, 2, 3], "few": ["$few", "x", '" or 1=1'], "v": ["x", "y", "z"]})
    assert kept(rows, "few in :few", lakes, few=["$few", '" or 1=1', "';"]) == [1, 3]
    assert kept(rows, "v not in :few", lakes, few=["x"]) == [2, 3]


def test_a_long_list_runs(lakes):
    started = time.perf_counter()
    found = kept(orders(5, start=99_998), "id in :few", lakes, few=list(range(100_000)))
    assert found == [99_998, 99_999]
    assert time.perf_counter() - started < 60  # some ten seconds alone


@pytest.mark.parametrize(
    "given",
    [
        [1, "a"],
        [True, 1],
        [1.5, Decimal("1.5")],
        [2**60 + 1, 0.5],
        [dt.date(2026, 1, 1), dt.datetime(2026, 1, 1)],
        [dt.datetime(2026, 1, 1), dt.datetime(2026, 1, 1, tzinfo=dt.UTC)],
        [dt.time(1, tzinfo=dt.UTC)],
        [Decimal("NaN")],
        [Decimal(10**39)],
    ],
)
def test_values_of_no_one_type_are_refused_before_anything_is_read(lakes, given):
    steps = (("numbers", {"n": 5}), ("filter", {"expr": "note in :few"}))
    ok(lakes.dispatch("pipeline.save", document=chain(*steps, vars={"few": ["a"]})))
    error = refused(
        lakes.dispatch("pipeline.run", name="p", vars={"few": given}), "INVALID_VARIABLE"
    )
    assert error.message == "the variable `few` was given values that are not of one type"
    assert "all texts, or all numbers" in error.hint
    assert Numbers.given == []


def test_a_document_s_own_list_of_no_one_type_is_not_saved():
    document = chain(("numbers", {"n": 5}), vars={"few": [1, MARKER]})
    error = refusal(lambda: PipelineDocument.from_dict(document).validate())
    assert error.code == "INVALID_PIPELINE" and MARKER not in error.message + str(error.hint)
    assert "`few` holds values that are not of one type" in error.message


def test_a_list_of_another_type_than_the_column_says_what_to_do(lakes):
    steps = (("numbers", {"n": 5}), ("filter", {"expr": "day in :days"}))
    error = refused(run(lakes, *steps, vars={"days": ["2026-03-01"]}), "SQL_ERROR")
    assert "DATE and VARCHAR" in error.message and "2026-03-01" not in error.message
    assert "`cast`" in error.hint and "p.run(days=[datetime.date(2026, 3, 1)])" in error.hint


def test_a_null_in_a_list_is_said(lakes):
    steps = (("numbers", {"n": 5}), ("filter", {"expr": "id not in :few"}))
    res = run(lakes, *steps, vars={"few": [1, None]}).raise_for_error()
    (warning,) = res.warnings
    assert warning.code == "NULL_VARIABLE" and "`few` has a null in it" in warning.message
    assert "not in" in warning.hint


def test_no_value_of_a_list_is_in_run_history_or_an_error(lakes):
    steps = (("numbers", {"n": 5}), ("filter", {"expr": "note in :few"}))
    for vars, code in (
        ({"few": [MARKER]}, None),
        ({"few": [MARKER, 1]}, "INVALID_VARIABLE"),
        ({"few": [dt.date(2026, 7, 9)]}, "SQL_ERROR"),
    ):
        res = run(lakes, *steps, vars=vars)
        if code is None:
            ok(res)
        told = json.dumps(res.to_dict(), default=str)
        told += json.dumps(ok(lakes.dispatch("runs.show", run_id=res.run_id)), default=str)
        assert [e.code for e in res.errors] == ([code] if code else [])
        assert MARKER not in told and "2026-07-09" not in told


IN_ORDER = {
    "in": ("filter", {"expr": "id in :few"}),
    "in, and more": ("filter", {"expr": "note != 'y' and id in :few"}),
    "not in": ("filter", {"expr": "id not in :few or id > 0"}),
    "add": ("add", {"columns": {"_row": "case(id in :few, -id, 0)"}}),
    "map": ("map", {"columns": {"id": "id", "_row": "id in :few"}}),
    "slice": ("slice", {"name": "big", "where": "id in :few", "distinct": False}),
    "slice, distinct": ("slice", {"name": "big", "where": "id in :few"}),
}


@pytest.mark.parametrize("rows", [6, 5_000, 300_000])
@pytest.mark.parametrize("what", IN_ORDER)
def test_a_step_that_reads_a_list_keeps_the_order_of_its_rows(lakes, what, rows):
    """DuckDB joins the rows with the list, and a join keeps no order by itself."""
    op, args = IN_ORDER[what]
    order = [(n * 7_919) % rows for n in range(rows)]  # no order that a join makes by chance
    table = pa.table({"id": pa.array(order, pa.int64()), "note": ["x"] * rows})
    Numbers.held = (table,)
    few = {"name": "few", "columns": ["id"], "where": "id > 1"}
    steps = [
        ("numbers", {"n": 1}),
        {"op": "slice", "args": few, "inputs": ["s1"]},
        {"op": op, "args": args, "inputs": ["s1"]},
    ]
    if op == "slice":
        steps.append({"op": "sql", "args": {"query": "select * from big"}, "inputs": ["s1"]})
    run(lakes, *steps, ("look", {})).raise_for_error()
    found = Look.seen[-1].table
    expected = dict.fromkeys(("not in", "add", "map"), order)
    assert found.column("id").to_pylist() == expected.get(what, [n for n in order if n > 1])
    columns = {"add": ["id", "note", "_row"], "map": ["_row", "id"]}
    assert found.column_names == columns.get(what, ["id", "note"])
