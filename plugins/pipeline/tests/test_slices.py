"""What a run makes of a `slice` and a `var`: a list for `in`, one value bound as a parameter, and a
temporary table that later steps read by its name. The step after a slice takes what the slice
was given, and none of a slice's values is in SQL, in a message or in run history."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from .conftest import ok, refused
from .running import Look, Numbers, chain, orders, run, temp_scopes

ORDERS = ("numbers", {"n": 25})  # orders 0 to 24, whose amount is their id
MARKER = "MARKER-VALUE-89"
CUT = {"op": "slice", "id": "cut"}


def cut(name: str = "ids", *, inputs: list[str] | None = None, **args: Any) -> dict[str, Any]:
    """The step `cut`, a slice called `name` of one column, `id`, unless `args` say another."""
    given = {"columns": ["id"], **args}
    step = {**CUT, "args": {"name": name, **{k: v for k, v in given.items() if v is not None}}}
    return step if inputs is None else {**step, "inputs": inputs}


def after(op: str, args: dict[str, Any], *inputs: str) -> dict[str, Any]:
    return {"op": op, "args": args, "inputs": list(inputs)}


def kept(s: Any, table: pa.Table, *steps: Any, **more: Any) -> pa.Table:
    """The rows the last of `steps` has in a run over `table`, the source `far`."""
    Numbers.held = (table,)
    try:
        far = {"id": "far", "op": "numbers", "args": {"n": 1}, "inputs": []}
        run(s, far, *steps, ("look", {}), **more).raise_for_error()
    finally:
        Numbers.held = ()
    return Look.seen[-1].table


# -- a list ------------------------------------------------------------------------------------


def test_a_slice_of_one_column_is_a_list_a_filter_reads_and_is_not_in_the_chain(lakes):
    seen: list[dict[str, Any]] = []

    def read(folder: Path) -> None:
        seen.append(pq.read_table(folder / "cut.parquet").to_pydict())

    Look.act = read
    steps = (
        ORDERS,
        cut(where="amount > 20", inputs=["s1"]),
        after("filter", {"expr": "id in :ids"}, "s1"),
        ("look", {}),
    )
    res = ok(run(lakes, *steps))
    assert Look.seen[-1].table.column("id").to_pylist() == [21, 22, 23, 24]
    assert Look.seen[-1].table.column_names == ["id", "amount", "day", "note"]
    assert seen == [{"v": [21, 22, 23, 24]}]
    assert res["variables"] == [{"name": "ids", "kind": "list"}]
    line = res["steps"][1]
    assert (line["id"], line["rows"], line["columns"]) == ("cut", 4, {"ids": "BIGINT"})
    assert temp_scopes(lakes) == []


def test_a_sql_step_reads_a_list_as_a_subquery(lakes):
    steps = (
        ORDERS,
        cut(where="amount < 3", inputs=["s1"]),
        after("sql", {"query": "select id from s1 where id in :ids"}, "s1"),
        ("look", {}),
    )
    ok(run(lakes, *steps))
    assert Look.seen[-1].table.column("id").to_pylist() == [0, 1, 2]


SAME = pa.table({"id": [3, 1, 3, None, 2, 1, None, 5], "n": [1, 2, 3, 4, 5, 6, 7, 8]})


@pytest.mark.parametrize(
    ("args", "values"),
    [
        ({}, [3, 1, 2, 5]),  # a null is no value; each value once, where it came first
        ({"distinct": False}, [3, 1, 3, 2, 1, 5]),
        ({"length": 2}, [3, 1]),
        ({"offset": 1}, [1, 2, 5]),
        ({"offset": 1, "length": 2}, [1, 2]),
        ({"offset": 1, "length": 2, "distinct": False}, [1, 3]),
        ({"where": "n > 2"}, [3, 2, 1, 5]),  # `where` first, so 1 is where row 6 has it
        ({"where": "n > 2", "offset": 1, "length": 1}, [2]),
        ({"length": 0}, []),
        ({"offset": 100}, []),
        ({"offset": 2**70, "length": 2**70}, []),
    ],
)
def test_where_then_distinct_then_offset_then_length_in_the_order_of_the_rows(lakes, args, values):
    found: list[Any] = []
    Look.act = lambda folder: found.extend(pq.read_table(folder / "cut.parquet")["v"].to_pylist())
    kept(lakes, SAME, cut(inputs=["far"], **args), after("filter", {"expr": "id in :ids"}, "far"))
    assert found == values


def test_a_slice_with_no_row_is_a_list_with_no_value(lakes):
    steps = (cut(where="n > 100"), after("filter", {"expr": "id in :ids"}, "far"))
    assert kept(lakes, SAME, *steps).num_rows == 0
    steps = (cut(where="n > 100"), after("filter", {"expr": "id not in :ids"}, "far"))
    assert kept(lakes, SAME, *steps).num_rows == SAME.num_rows


@pytest.mark.parametrize(
    "values",
    [
        ["it's", "x') or true --", "$ids", ":ids", '"', ""],
        [Decimal("1.10"), Decimal("2.05")],
        [dt.date(2026, 3, 1), dt.date(1, 1, 1)],
        [dt.datetime(2026, 3, 1, 8, 30, 0, 1)],
        [dt.datetime(2026, 3, 1, 8, tzinfo=dt.UTC)],
        [b"\x00'", b"a"],
        [1.5, float("nan"), float("inf")],
        [True, False],
    ],
    ids=repr,
)
def test_a_list_holds_values_of_any_type_as_they_are(lakes, values):
    """They stay in the file that DuckDB wrote: no text and no float of Python's is between."""
    rows = pa.table({"id": range(len(values)), "a": pa.array(values)})
    found = kept(lakes, rows, cut(columns=["a"]), after("filter", {"expr": "a in :ids"}, "far"))
    assert found.column("id").to_pylist() == list(range(len(values)))


def test_a_slice_with_a_million_values_runs(lakes):
    rows = orders(1_000_000)
    count = "select count(*) as n from far where id in :ids"
    found = kept(lakes, rows, cut(inputs=["far"]), after("sql", {"query": count}, "far"))
    assert found.to_pylist() == [{"n": 1_000_000}]


# -- one value ---------------------------------------------------------------------------------


def test_a_scalar_slice_is_one_value_bound_as_a_parameter(lakes):
    steps = (
        ORDERS,
        after("sql", {"query": "select max(amount) - 2 as top from s1"}, "s1"),
        cut("top", columns=["top"], scalar=True, inputs=["s2"]),
        after("filter", {"expr": "amount > :top"}, "s1"),
        ("look", {}),
    )
    res = ok(run(lakes, *steps))
    assert Look.seen[-1].table.column("id").to_pylist() == [23, 24]
    assert res["variables"] == [{"name": "top", "kind": "scalar"}]


@pytest.mark.parametrize(
    "value",
    [
        "it's $top :top \" --",
        "",
        2**62,
        1.1,
        float("nan"),
        True,
        Decimal("12345678901234567890.12"),
        dt.date(2026, 3, 1),
        dt.datetime(2026, 3, 1, 8, 30, 0, 123456),
        dt.datetime(2026, 3, 1, 8, 30, tzinfo=dt.UTC),
        dt.time(8, 30),
        b"\x00'",
    ],
    ids=repr,
)
def test_a_scalar_holds_a_value_of_any_plain_type(lakes, value):
    rows = pa.table({"id": [1, 2], "a": pa.array([value, None], pa.array([value]).type)})
    steps = (cut("top", columns=["a"], scalar=True), after("filter", {"expr": "a == :top"}, "far"))
    assert kept(lakes, rows, *steps).column("id").to_pylist() == [1]


SMALL = {
    "i8": pa.array([5], pa.int8()),
    "i32": pa.array([5], pa.int32()),
    "i64": pa.array([5], pa.int64()),
    "u64": pa.array([5], pa.uint64()),
    "f32": pa.array([1.5], pa.float32()),
    "f64": pa.array([1.5], pa.float64()),
    "price": pa.array([Decimal("19.99")], pa.decimal128(10, 2)),
    "total": pa.array([Decimal("1.00")], pa.decimal128(38, 2)),
    "text": pa.array(["a"]),
    "bytes": pa.array([b"a"]),
    "flag": pa.array([True]),
    "day": pa.array([dt.date(2026, 3, 1)]),
    "at": pa.array([dt.datetime(2026, 3, 1)], pa.timestamp("ms")),
    "at_z": pa.array([dt.datetime(2026, 3, 1, tzinfo=dt.UTC)], pa.timestamp("us", "UTC")),
    "time": pa.array([dt.time(8, 30)]),
}


@pytest.mark.parametrize("found", [True, False])
def test_one_value_has_the_type_of_the_column_it_was_cut_from(lakes, found):
    """Whatever it is that day, so a new column of it goes on fitting its table: 19.99 of a
    DECIMAL(10,2) is no DECIMAL(4,2), and 5 of a BIGINT no INTEGER. So is a null that stands for a
    value past a dry run's first rows."""
    rows = pa.table(SMALL)
    Numbers.held = (pa.concat_tables([rows, rows.slice(0, 0) if found else rows]),)
    where = None if found else "i32 == 6"
    cuts = [
        {
            **cut(f"v_{name}", columns=[name], where=where, scalar=True, inputs=["far"]),
            "id": f"c_{name}",
        }
        for name in SMALL
    ]
    query = f"select {', '.join(f':v_{name} as {name}' for name in SMALL)} from far"
    columns = {name: f":v_{name}" for name in SMALL}
    far = {"id": "far", "op": "numbers", "args": {"n": 1}, "inputs": []}
    last = (after("map", {"columns": columns}, "far"), after("sql", {"query": query}, "far"))
    res = run(lakes, far, *cuts, *last, dry_run=True, rows=1)
    assert res.ok, res.errors
    source, *_, mapped, asked = (line["columns"] for line in res.report["steps"])
    if not found:  # a text has no type of its own, so that DuckDB compares one with a date
        source["text"] = '"NULL"'
    assert mapped == asked == source


def test_a_text_is_compared_with_a_date_as_one_in_the_expression_is(lakes):
    rows = pa.table({
        "id": [1, 2, 3], "said": ["2026-03-02"] * 3,
        "day": [dt.date(2026, 3, 1), dt.date(2026, 3, 2), dt.date(2026, 3, 3)],
    })  # fmt: skip
    since = cut("since", columns=["said"], where="id == 1", scalar=True)
    steps = (since, after("filter", {"expr": "day >= :since"}, "far"))
    assert kept(lakes, rows, *steps).column("id").to_pylist() == [2, 3]


def test_a_value_of_another_width_is_compared_as_it_is(lakes):
    """A sum is a DECIMAL(38,2), and a price beside it keeps its four places."""
    prices = ["1.2350", "1.2400", "1.2449", "6.9999", "7.0000"]
    rows = pa.table({
        "id": range(5),
        "price": pa.array(map(Decimal, prices), pa.decimal128(12, 4)),
        "part": pa.array([Decimal("0.62"), Decimal("0.62"), None, None, None], pa.decimal128(9, 2)),
    })  # fmt: skip
    top = (
        after("sql", {"query": "select sum(part) as top from far"}, "far"),
        cut("top", columns=["top"], scalar=True, inputs=["s2"]),
    )
    tests = {
        "price == :top": [1],
        "price < :top": [0],
        "price in (:top, 7)": [1, 4],
        "price not in (:top, 7)": [0, 2, 3],
        "price >= :top and price <= :top + 0.0049": [1, 2],
    }
    for expr, ids in tests.items():
        rows_kept = kept(lakes, rows, *top, after("filter", {"expr": expr}, "far"))
        assert rows_kept.column("id").to_pylist() == ids, expr


@pytest.mark.parametrize(
    "values",
    [
        pa.array([1], pa.timestamp("ns")),
        pa.array([["a"]]),
        pa.array([{"a": 1}]),
    ],
    ids=["nanoseconds", "list", "struct"],
)
def test_a_value_no_parameter_holds_as_it_is_is_refused(lakes, values):
    Numbers.held = (pa.table({"a": values}),)
    steps = (("numbers", {"n": 1}), cut("top", columns=["a"], scalar=True), ("look", {}))
    message = refused(run(lakes, *steps[:2], after("look", {}, "s1")), "VALUE_NOT_READ").message
    assert "step `cut` (slice): `top` can't hold the value as it is" in message


@pytest.mark.parametrize(
    ("where", "said"),
    [
        ("id < 0", "`top` is one value, and the slice has no row with a value"),
        ("id < 2", "`top` is one value, and the slice has 2 rows"),
    ],
)
def test_a_scalar_slice_without_exactly_one_value_is_refused(lakes, where, said):
    steps = (
        ORDERS,
        cut("top", where=where, scalar=True, inputs=["s1"]),
        after("filter", {"expr": "id > :top"}, "s1"),
        ("write", {"table": "sales.out"}),
    )
    for dry_run in (False, True):
        message = refused(run(lakes, *steps, dry_run=dry_run), "NOT_ONE_VALUE").message
        assert f"step `cut` (slice): {said}" in message
    refused(lakes.dispatch("dataset.fetch_all", table="sales.out"), "TABLE_NOT_FOUND")


def test_a_scalar_slice_of_a_null_has_no_value(lakes):
    Numbers.held = (pa.table({"a": pa.array([None], pa.int64())}),)
    steps = (("numbers", {"n": 1}), cut("top", columns=["a"], scalar=True, inputs=["s1"]))
    refused(run(lakes, *steps, after("look", {}, "s1")), "NOT_ONE_VALUE")


def test_a_dry_run_that_read_a_part_goes_on_without_the_one_value(lakes):
    """The row may be past its cap: a null stands for it, with a warning, and the rest is seen."""
    steps = (
        ORDERS,
        cut("top", where="id == 20", scalar=True, inputs=["s1"]),
        after("filter", {"expr": "id > :top"}, "s1"),
        ("look", {}),
    )
    res = run(lakes, *steps, dry_run=True, rows=5)
    assert res.ok, res.errors
    assert [w.code for w in res.warnings] == ["NO_VALUE_YET", "FIRST_ROWS_ONLY"]
    assert (
        "step `cut` (slice): no value for `top` is in the first 5 rows" in res.warnings[0].message
    )
    assert [line["rows"] for line in res.report["steps"]] == [5, 0, 0, 0]
    assert res.report["variable_values"] == [
        {"name": "top", "kind": "scalar", "value": None, "count": None}
    ]
    ok(run(lakes, *steps))
    assert Look.seen[-1].table.column("id").to_pylist() == [21, 22, 23, 24]


# -- a temporary table -------------------------------------------------------------------------


def test_a_slice_of_several_columns_is_a_table_a_sql_step_reads_by_name(lakes):
    steps = (
        ORDERS,
        cut("Big", columns=["id", "day"], where="amount > 22", inputs=["s1"]),
        after("filter", {"expr": "id < 3"}, "s1"),
        after(
            "sql", {"query": "select s3.id, b.day from s3 join big b on b.id = s3.id + 23"}, "s3"
        ),
        after("sql", {"query": 'select count(*) as n from "Big" where id > 23'}, "s1"),
        ("look", {}),
    )
    res = ok(run(lakes, *steps))
    assert Look.seen[-1].rows == [{"n": 1}]
    assert [line["rows"] for line in res["steps"]] == [25, 2, 3, 2, 1, 1]
    assert res["variables"] == []


def test_a_join_a_lookup_and_a_union_take_a_table_as_an_input(lakes):
    steps = (
        ORDERS,
        cut("big", columns=["id", "note"], where="amount > 22", inputs=["s1"]),
        after("join", {"on": ["id"], "how": "inner"}, "s1", "big"),
        after("select", {"columns": ["id", "note"]}, "s3"),
        after("union", {}, "s4", "big"),
        ("look", {}),
    )
    ok(run(lakes, *steps))
    assert Look.seen[-1].table.column("id").to_pylist() == [23, 24, 23, 24]


def test_a_slice_with_every_column_leaves_out_rows_that_are_the_same(lakes):
    rows = pa.table({"a": [2, 1, 2, None, None], "b": ["x", "y", "x", None, None]})
    count = after("sql", {"query": "select * from big"}, "far")
    found = kept(lakes, rows, cut("big", columns=None), count)
    assert found.to_pylist() == [
        {"a": 2, "b": "x"},
        {"a": 1, "b": "y"},
        {"a": None, "b": None},
    ]
    found = kept(lakes, rows, cut("big", columns=None, distinct=False), count)
    assert found.num_rows == 5


def test_a_step_reads_no_table_it_does_not_name(lakes):
    """Its level comes from what it names, so a table it finds out another way is not there."""
    steps = (
        ORDERS,
        cut("big", columns=["id", "day"], inputs=["s1"]),
        after("raw", {"sql": "select * from big"}, "s1"),
        ("look", {}),
    )
    assert not run(lakes, *steps).ok


# -- a slice of a slice, and expressions that read a variable --------------------------------------


def test_a_slice_reads_the_variable_and_the_table_of_another(lakes):
    steps = (
        ORDERS,
        {
            **cut("late", columns=["id"], where="id in :ids and day > '2026-03-24'"),
            "id": "s2",
            "inputs": ["big"],
        },
        cut("big", columns=["id", "day"], where="id > :least", inputs=["s1"]),
        {**cut("ids", where="amount > 20", inputs=["s1"]), "id": "s4"},
        {"id": "v", "op": "var", "args": {"name": "least", "value": 21}, "inputs": []},
        after("filter", {"expr": "id in :late"}, "s1"),
        ("look", {}),
    )
    res = ok(run(lakes, *steps))
    assert Look.seen[-1].table.column("id").to_pylist() == [24]
    assert [line["id"] for line in res["steps"]] == [
        "s1",
        "s4",
        "v",
        "cut",
        "s2",
        "s6",
        "s7",
    ]


# -- a constant --------------------------------------------------------------------------------


def test_a_constant_is_read_as_a_variable_of_the_document_is(lakes):
    steps = (
        ORDERS,
        {"id": "v", "op": "var", "args": {"name": "few", "value": [3, 4, 24]}, "inputs": []},
        {"id": "w", "op": "var", "args": {"name": "least", "value": 4}, "inputs": []},
        after("filter", {"expr": "id in :few and amount >= :least"}, "s1"),
        ("look", {}),
    )
    res = ok(run(lakes, *steps))
    assert Look.seen[-1].table.column("id").to_pylist() == [4, 24]
    assert res["variables"] == [
        {"name": "few", "kind": "list"},
        {"name": "least", "kind": "scalar"},
    ]
    line = res["steps"][1]
    assert (line["id"], line["op"], line["rows"], line["columns"]) == ("v", "var", None, None)


# -- a value given to the run --------------------------------------------------------------------


def test_a_show_says_which_values_each_run_has_to_give(lakes):
    """A null of `vars` or of a `var`. A slice has none in the document either, and its rows are
    what gives it one."""
    var = {"op": "var", "inputs": []}
    steps = (
        ORDERS,
        cut("ids", inputs=["s1"]),
        {**cut("top", scalar=True, inputs=["s1"]), "id": "cut_2"},
        {**cut("big", columns=None, inputs=["s1"]), "id": "cut_3"},
        {**var, "id": "v1", "args": {"name": "least", "value": 0}},
        {**var, "id": "v2", "args": {"name": "most", "value": None}},
        {**var, "id": "v3", "args": {"name": "few", "value": []}},
        after("filter", {"expr": "id in :ids"}, "s1"),
    )
    document = chain(*steps, vars={"since": None, "until": False})
    ok(lakes.dispatch("pipeline.save", document=document))
    shown = ok(lakes.dispatch("pipeline.show", name="p"))["variables"]
    assert not any(line.pop("is_date") for line in shown)
    assert [tuple(line.values()) for line in shown] == [
        ("since", "scalar", None, True),
        ("until", "scalar", False, False),
        ("ids", "list", None, False),
        ("top", "scalar", None, False),
        ("least", "scalar", 0, False),
        ("most", "scalar", None, True),
        ("few", "list", [], False),
    ]
    error = refused(lakes.dispatch("pipeline.run", name="p"), "VARIABLE_NOT_GIVEN")
    assert "`most`" in error.message and "`since`" in error.message and "`ids`" not in error.message


def test_a_run_gives_a_slice_or_a_constant_another_value(lakes):
    steps = (
        ORDERS,
        cut(where="amount > 20", inputs=["s1"]),
        {"id": "v", "op": "var", "args": {"name": "least", "value": 21}, "inputs": []},
        after("filter", {"expr": "id in :ids and id > :least"}, "s1"),
        ("look", {}),
    )
    document = chain(*steps)
    lakes.dispatch("pipeline.save", document=document).raise_for_error()
    given = {"ids": [2, 3, 24], "least": 2}
    res = ok(lakes.dispatch("pipeline.run", name="p", vars=given))
    assert Look.seen[-1].table.column("id").to_pylist() == [3, 24]
    line = res["steps"][1]
    assert (line["id"], line["rows"], line["columns"]) == ("cut", None, None)


@pytest.mark.parametrize(
    ("given", "code", "said"),
    [
        ({"ids": 3}, "INVALID_VARIABLE", "`ids` takes a list, and was given one value"),
        ({"least": [3]}, "INVALID_VARIABLE", "`least`"),
        ({"big": [3]}, "INVALID_VARIABLE", "`big` is a temporary table of the pipeline"),
        ({"cut": [3]}, "UNKNOWN_VARIABLE", "none of the pipeline's"),
    ],
)
def test_a_value_of_another_kind_is_refused_before_anything_is_read(lakes, given, code, said):
    steps = (
        ORDERS,
        cut(inputs=["s1"]),
        {**cut("big", columns=None, inputs=["s1"]), "id": "all"},
        {"id": "v", "op": "var", "args": {"name": "least", "value": 21}, "inputs": []},
        after("filter", {"expr": "id in :ids and id > :least"}, "s1"),
    )
    lakes.dispatch("pipeline.save", document=chain(*steps)).raise_for_error()
    res = lakes.dispatch("pipeline.run", name="p", vars=given)
    message = refused(res, code).message
    assert said in message
    assert "[3]" not in message


def test_a_constant_that_is_null_is_one_each_run_gives(lakes):
    steps = (
        ORDERS,
        {"id": "v", "op": "var", "args": {"name": "least", "value": None}, "inputs": []},
        after("filter", {"expr": "id > :least"}, "s1"),
        ("look", {}),
    )
    lakes.dispatch("pipeline.save", document=chain(*steps)).raise_for_error()
    refused(lakes.dispatch("pipeline.run", name="p"), "VARIABLE_NOT_GIVEN")
    ok(lakes.dispatch("pipeline.run", name="p", vars={"least": 22}))
    assert Look.seen[-1].table.column("id").to_pylist() == [23, 24]
