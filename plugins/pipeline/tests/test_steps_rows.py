"""The steps that pick and order rows, `filter` to `sample`: each one's exact rows, as a saved step
and as a direct function. Which of two rows that tie comes first is said, and holds on many rows."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from .running import run
from .stepping import SECRET, all_refuse, both_refuse, same

ROWS = pa.table(
    {
        "n": [1, 2, 3, 4, 5, 6],
        "v": [2.0, None, 5.0, 2.0, math.nan, -0.0],
        "g": ["b", "a", "b", None, "a", None],
    }
)
MANY = 200_000


def numbers(table: pa.Table) -> list[int]:
    return table.column("n").to_pylist()


def test_filter_keeps_the_rows_it_is_true_for(lakes):
    assert numbers(same(lakes, ROWS, "filter", expr="v > 1 and g == 'b'")) == [1, 3]
    assert numbers(same(lakes, ROWS, "filter", expr="g == None")) == [4, 6]
    assert numbers(same(lakes, ROWS, "filter", expr="v == 0")) == [6]
    assert numbers(same(lakes, ROWS, "filter", expr="v > 100")) == [5]  # NaN is above all


def test_a_variable_that_is_null_keeps_no_row_unless_it_is_asked_for(lakes):
    """As a null in a column: nothing is above it. The run warns of one that is given as null."""

    def kept(expr: str, least: float | None) -> int:
        steps = (("lake", {"table": "sales.orders"}), ("filter", {"expr": expr}))
        res = run(lakes, *steps, vars={"least": least})
        assert res.ok, res.errors
        assert [w.code for w in res.warnings] == ["NULL_VARIABLE"] * (least is None)
        return res.report["steps"][1]["rows"]

    assert kept("amount > :least", 2.0) == 3 and kept("amount > :least", None) == 0
    assert kept(":least == None or amount > :least", None) == 6
    assert kept(":least == None or amount > :least", 2.0) == 3


# -- sort -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "order"),
    [
        ({"by": ["v"]}, [6, 1, 4, 3, 5, 2]),
        ({"by": ["v"], "descending": True}, [5, 3, 1, 4, 6, 2]),
        ({"by": ["g", "v"]}, [5, 2, 1, 3, 6, 4]),
        ({"by": ["g", "v"], "descending": [False, True]}, [5, 2, 3, 1, 4, 6]),
        ({"by": ["g"], "descending": True}, [1, 3, 2, 5, 4, 6]),
    ],
)
def test_sort_puts_nulls_last_and_keeps_rows_that_tie_as_they_stood(lakes, args, order):
    assert numbers(same(lakes, ROWS, "sort", **args)) == order


def test_sort_keeps_many_rows_that_tie_as_they_stood(lakes):
    table = pa.table({"n": range(MANY), "v": [n % 3 for n in range(MANY)], "_row": ["x"] * MANY})
    got = same(lakes, table, "sort", by=["v"])
    assert numbers(got) == sorted(range(MANY), key=lambda n: n % 3)
    assert got.column_names == ["n", "v", "_row"]
    down = same(lakes, table, "sort", by=["v"], descending=True)
    assert numbers(down) == sorted(range(MANY), key=lambda n: -(n % 3))


# -- limit ----------------------------------------------------------------------------------------


def test_limit_keeps_the_first_as_they_came(lakes):
    assert numbers(same(lakes, ROWS, "limit", n=2)) == [1, 2]
    assert numbers(same(lakes, ROWS, "limit", n=0)) == []
    assert numbers(same(lakes, ROWS, "limit", n=99)) == [1, 2, 3, 4, 5, 6]
    table = pa.table({"n": range(MANY)})
    assert numbers(same(lakes, table, "limit", n=150_000)) == list(range(150_000))


# -- top_n ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "order"),
    [
        ({"n": 3, "by": ["v"]}, [5, 3, 1]),
        ({"n": 9, "by": ["v"]}, [5, 3, 1, 4, 6, 2]),  # a null last; 1 and 4 tie: as they came
        ({"n": 1, "by": ["v"], "per": ["g"]}, [5, 3, 4]),  # a, b, and those with no group
        ({"n": 2, "by": ["g", "v"]}, [3, 1]),
        ({"n": 0, "by": ["v"], "per": ["g"]}, []),
    ],
)
def test_top_n_keeps_the_highest(lakes, args, order):
    assert numbers(same(lakes, ROWS, "top_n", **args)) == order


def test_top_n_of_many_that_tie_keeps_those_that_came_first(lakes):
    table = pa.table(
        {"n": range(MANY), "v": [n % 7 for n in range(MANY)], "g": [0, 1] * (MANY // 2)}
    )
    assert numbers(same(lakes, table, "top_n", n=3, by=["v"])) == [6, 13, 20]
    assert numbers(same(lakes, table, "top_n", n=2, by=["v"], per=["g"])) == [6, 20, 13, 27]


# -- sample ---------------------------------------------------------------------------------------


def test_sample_gives_the_same_rows_each_time_in_the_order_they_came(lakes):
    table = pa.table({"n": range(MANY)})
    got = numbers(same(lakes, table, "sample", n=1000))
    assert (
        len(got) == 1000
        and got == sorted(got)
        and numbers(lakes.pipeline.sample(table, 1000)) == got
    )
    assert abs(sum(got) / 1000 - MANY / 2) < MANY / 20  # from all of it
    others = numbers(same(lakes, table, "sample", n=1000, seed=1))
    assert len({*got} & {*others}) < 50
    part = numbers(same(lakes, table, "sample", fraction=0.1))
    assert abs(len(part) - MANY / 10) < MANY / 100 and part == sorted(part)
    assert numbers(same(lakes, table, "sample", fraction=1.0)) == list(range(MANY))


def test_a_sample_of_more_rows_than_there_are_is_all_of_them(lakes):
    assert numbers(same(lakes, ROWS, "sample", n=99)) == [1, 2, 3, 4, 5, 6]
    assert numbers(same(lakes, ROWS, "sample", n=0)) == []


# -- all of them ----------------------------------------------------------------------------------

EVERY = [
    ("filter", {"expr": "n > 0"}),
    ("sort", {"by": ["v"]}),
    ("limit", {"n": 10}),
    ("top_n", {"n": 10, "by": ["v"]}),
    ("top_n", {"n": 10, "by": ["v"], "per": ["g"]}),
    ("sample", {"n": 10}),
    ("sample", {"fraction": 1.0}),
]


@pytest.mark.parametrize(("op", "args"), EVERY)
def test_no_rows_one_row_and_only_nulls(lakes, op, args):
    nulls = pa.table({c: pa.nulls(3, ROWS.schema.field(c).type) for c in ROWS.column_names})
    for table in (ROWS.schema.empty_table(), ROWS.slice(0, 1), nulls):
        rows = 0 if op == "filter" and table is nulls else table.num_rows
        assert same(lakes, table, op, **args).num_rows == rows


@pytest.mark.parametrize(("op", "args"), EVERY)
def test_every_type_goes_through_as_it_was(lakes, op, args):
    zoned = pa.timestamp("us", tz="Europe/Amsterdam")
    table = pa.table(
        {
            "n": [1, 2],
            "v": [0.5, 1.5],
            "g": ["x", None],
            "zoned": pa.array([dt.datetime(2026, 3, 1, tzinfo=dt.UTC), None], zoned),
            "nanos": pa.array([1_700_000_000_123_456_789, None], pa.timestamp("ns")),
            "price": pa.array([Decimal("1.10"), None], pa.decimal128(20, 2)),
            "list": [[1, 2], None],
            "struct": [{"a": 1}, None],
            "bytes": [b"\x00\xff", None],
            'a "dot." and\nmore': [1, None],
            "_row": [7, 8],
            "_place": [7, 8],
        }
    )
    got = same(lakes, table, op, **args)
    held = got.take(pc.sort_indices(got["n"])).cast(table.schema)
    assert held.equals(table) and got.column_names == table.column_names


@pytest.mark.parametrize(
    ("op", "args", "said"),
    [
        ("sort", {"by": []}, "`by` names no column"),
        ("sort", {"by": ["n", SECRET]}, "column 2 of `by` is none of its input's"),
        ("sort", {"by": ["n", "v"], "descending": [True]}, "`descending` says 1 and `by` names 2"),
        ("limit", {"n": -4111}, "`n` is less than 0"),
        ("top_n", {"n": -1, "by": ["n"]}, "`n` is less than 0"),
        ("top_n", {"n": 1, "by": []}, "`by` names no column"),
        ("top_n", {"n": 1, "by": ["N"]}, "column 1 of `by` is none of its input's"),
        ("top_n", {"n": 1, "by": ["n"], "per": ["G"]}, "column 1 of `per` is none of its input's"),
        ("sample", {}, "it takes `n` or `fraction`, and was given neither"),
        (
            "sample",
            {"n": 1, "fraction": 0.1},
            "it takes `n` or `fraction`, and was given both `n` and `fraction`",
        ),
        ("sample", {"n": -1}, "`n` is less than 0"),
        ("sample", {"fraction": 0.0}, "`fraction` is not above 0 and at most 1"),
        ("sample", {"fraction": 10.0}, "`fraction` is not above 0 and at most 1"),
        ("sample", {"n": 1, "seed": -1}, "`seed` is less than 0 or too large"),
        ("sample", {"n": 1, "seed": 2**64}, "`seed` is less than 0 or too large"),
    ],
)
def test_a_bad_arg_is_refused_as_the_pipeline_is_written(lakes, op, args, said):
    assert all_refuse(lakes, ROWS, op, **args) == said


def test_a_fraction_that_is_no_number_is_refused(lakes):
    direct, _ = both_refuse(lakes, ROWS, "sample", fraction=math.nan)
    assert direct.message == "pipeline.sample: `fraction` is not above 0 and at most 1"


def test_a_count_no_file_reaches_is_every_row(lakes):
    """A number past what DuckDB counts in is no error of DuckDB's."""
    for op, args in (("limit", {}), ("top_n", {"by": ["n"]}), ("sample", {})):
        for n in (2**63 - 1, 2**70):
            assert same(lakes, ROWS, op, n=n, **args).num_rows == 6
    for error in both_refuse(lakes, ROWS, "filter", expr="nope > 1"):
        assert error.message.endswith("`expr`: 'nope' is not a column here")
