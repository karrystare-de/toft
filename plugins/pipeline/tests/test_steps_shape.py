"""The steps that make other rows of an input's, `group_by` to `explode`: each one's exact rows,
worked out by hand, as a saved step and as a direct function."""

from __future__ import annotations

import ast
import datetime as dt
import math
import re
import struct
from decimal import Decimal

import pyarrow as pa
import pytest

from toft.core.dsl import AGGREGATES

from .stepping import SECRET, all_refuse, both_refuse, refusal, same

D = Decimal
SALES = pa.table(
    {
        "region": ["north", "south", "north", None, "south", "north"],
        "month": [1, 1, 2, 1, 2, 1],
        "price": pa.array(["10.50", "20.00", "0.25", "1.00", None, "9.50"], pa.string()).cast(
            pa.decimal128(12, 2)
        ),
        "qty": [2, 1, 4, 3, 5, 1],
    }
)


def rows(table: pa.Table) -> list[tuple]:
    return [tuple(row.values()) for row in table.to_pylist()]


def money(*texts: str | None, digits: tuple[int, int] = (12, 2)) -> pa.Array:
    return pa.array([None if t is None else D(t) for t in texts], pa.decimal128(*digits))


# -- group_by ---------------------------------------------------------------------------------


def test_group_by_makes_one_row_of_each_group_in_the_order_of_its_keys(lakes):
    agg = {
        "total": "sum(price * qty)",
        "n": "count(*)",
        "priced": "count(price)",
        "months": "count_distinct(month)",
        "low": "min(price)",
        "high": "max(price)",
    }
    got = same(lakes, SALES, "group_by", keys=["region"], agg=agg)
    # the keys, then the new columns by name, as a saved document keeps no other order of them
    assert got.column_names == ["region", "high", "low", "months", "n", "priced", "total"]
    assert rows(got) == [
        ("north", D("10.50"), D("0.25"), 2, 3, 3, D("31.50")),
        ("south", D("20.00"), D("20.00"), 2, 2, 1, D("20.00")),
        (None, D("1.00"), D("1.00"), 1, 1, 1, D("3.00")),
    ]


def test_rollup_adds_subtotals_and_level(lakes):
    """A subtotal comes after the rows it is of, and a group whose key is null is no subtotal."""
    args = {"keys": ["region", "month"], "agg": {"total": "sum(price)", "n": "count(*)"}}
    got = same(lakes, SALES, "group_by", **args, rollup=True)
    assert got.column_names == ["region", "month", "n", "total", "level"]
    assert rows(got) == [
        ("north", 1, 2, D("20.00"), 0),
        ("north", 2, 1, D("0.25"), 0),
        ("north", None, 3, D("20.25"), 1),
        ("south", 1, 1, D("20.00"), 0),
        ("south", 2, 1, None, 0),
        ("south", None, 2, D("20.00"), 1),
        (None, 1, 1, D("1.00"), 0),
        (None, None, 1, D("1.00"), 1),
        (None, None, 6, D("41.25"), 3),
    ]


def test_cube_adds_the_subtotals_of_each_combination(lakes):
    args = {"keys": ["region", "month"], "agg": {"n": "count(*)"}}
    got = rows(same(lakes, SALES, "group_by", **args, cube=True))
    assert got == [
        ("north", 1, 2, 0),
        ("north", 2, 1, 0),
        ("north", None, 3, 1),
        ("south", 1, 1, 0),
        ("south", 2, 1, 0),
        ("south", None, 2, 1),
        (None, 1, 1, 0),
        (None, None, 1, 1),
        (None, 1, 4, 2),
        (None, 2, 2, 2),
        (None, None, 6, 3),
    ]


def test_grouping_sets_are_those_asked_for(lakes):
    args = {"keys": ["region", "month"], "agg": {"n": "count(*)"}}
    got = rows(same(lakes, SALES, "group_by", **args, grouping_sets=[["month"], ["region"], []]))
    assert got == [
        ("north", None, 3, 1),
        ("south", None, 2, 1),
        (None, None, 1, 1),
        (None, 1, 4, 2),
        (None, 2, 2, 2),
        (None, None, 6, 3),
    ]


def test_group_by_no_key_makes_one_row_of_all_and_of_none(lakes):
    agg = {"n": "count(*)", "k": "count(qty)", "total": "sum(qty)", "mean": "avg(qty)"}
    assert rows(same(lakes, SALES, "group_by", keys=[], agg=agg)) == [(6, D("2.6666666667"), 6, 16)]
    assert rows(same(lakes, SALES.slice(0, 0), "group_by", keys=[], agg=agg)) == [
        (0, None, 0, None)
    ]


def test_group_by_of_no_row_makes_none(lakes):
    args = {"keys": ["region"], "agg": {"n": "count(*)"}}
    got = same(lakes, SALES.slice(0, 0), "group_by", **args)
    assert got.num_rows == 0 and got.column_names == ["region", "n"]


def test_the_two_zeros_of_a_double_are_one_key_and_come_out_as_0(lakes):
    """They are equal, and which of them came out would be up to the row that DuckDB saw first."""
    table = pa.table({"x": [-0.0, 0.0, -0.0, None, math.nan, math.nan], "n": [1, 2, 4, 8, 16, 32]})
    agg = {"low": "min(x)", "n": "sum(n)", "high": "max(x)"}
    got = same(lakes, table, "group_by", keys=["x"], agg=agg)
    assert str(rows(got)) == "[(0.0, 0.0, 0.0, 7), (nan, nan, nan, 48), (None, None, None, 8)]"
    got = same(lakes, table, "pivot", on="n", values=[1, 2, 4, 8, 16, 32], agg="count(*)")
    assert str([row[0] for row in rows(got)]) == "[0.0, nan, None]"


def bits(table: pa.Table) -> set[str]:
    """Each DOUBLE of a table's one row as it is kept: two zeros are equal, and no NaN is."""
    return {struct.pack(">d", value).hex() for value in table.to_pylist()[0].values()}


@pytest.mark.parametrize("odd", ["8000000000000000", "fff8000000000000"])
def test_a_value_that_is_picked_is_one_of_all_that_are_equal_to_it(lakes, odd):
    """0.0 and -0.0 are equal, and so are all NaNs to DuckDB: which of them the middle one was, of
    200,000 rows, was up to which thread came first."""
    one = {"8000000000000000": "0000000000000000", "fff8000000000000": "7ff8000000000000"}[odd]
    (value,) = struct.unpack(">d", bytes.fromhex(odd))
    table = pa.table({"x": pa.array([value, value], pa.float64())})
    assert bits(table.slice(0, 1)) == {odd}  # as it comes in
    agg = {f: f"{f}(x)" for f in ("min", "max", "median")}
    assert bits(same(lakes, table, "group_by", keys=["x"], agg=agg)) == {one}
    outputs = agg | {"cummin": "cummin(x)", "cummax": "cummax(x)"}
    got = same(lakes, table, "window", order_by=["x"], outputs=outputs)
    assert bits(got.drop(["x"])) == {one}
    row = lakes.pipeline.window(table, ["x"], {"a": "first(x)", "b": "last(x)", "c": "lead(x)"})
    assert bits(row) == {odd}  # that is the value of one row, whichever its others are


def test_a_group_with_no_value_has_a_count_of_0_and_nulls(lakes):
    table = pa.table({"g": ["a", "a"], "x": money(None, None), "f": pa.array([None, None], "f8")})
    agg = {name: f"{name}(x)" for name in ("sum", "avg", "min", "max", "median", "geomean")}
    agg |= {"product": "product(f)", "fsum": "sum(f)", "favg": "avg(f)", "fmed": "median(f)"}
    counts = {"count": "count(x)", "distinct": "count_distinct(x)"}
    (row,) = same(lakes, table, "group_by", keys=["g"], agg=agg | counts).to_pylist()
    assert row == {"g": "a", "count": 0, "distinct": 0} | dict.fromkeys(agg)


# -- the aggregates -----------------------------------------------------------------------------


def one(lakes, values: pa.Array, call: str):
    """What `call` gives of the column `x`, with its type."""
    got = lakes.pipeline.group_by(pa.table({"x": values}), keys=[], agg={"out": call})
    return got.column("out")[0].as_py(), str(got.schema.field("out").type)


def test_each_aggregate_is_the_same_in_a_run(lakes):
    """So that the tests below, of many small tables, need no run for each."""
    of = {f"{f} {x}": f"{f}({x})" for f in AGGREGATES for x in ("price", "qty", "price / 3")}
    assert same(lakes, SALES, "group_by", keys=["region"], agg=of).num_rows == 3


def test_the_median_of_money_is_the_mean_of_the_two_in_the_middle(lakes):
    """DuckDB's own is 19.99."""
    values = money("20.00", "1.00", "19.99", "99.00", None)
    assert one(lakes, values, "median(x)") == (D("19.995"), "decimal128(38, 3)")
    assert one(lakes, money("5.00", "1.00", "3.10"), "median(x)")[0] == D("3.100")
    assert one(lakes, money("-0.01", "-0.02"), "median(x)")[0] == D("-0.015")
    assert one(lakes, pa.array([1, 2**62, 2**62 + 1, 2**63 - 1]), "median(x)") == (
        D(2**62) + D("0.5"),
        "decimal128(38, 1)",
    )


def test_the_average_of_money_has_ten_places_more_and_is_rounded_half_away_from_zero(lakes):
    assert one(lakes, money("10.00", "10.00", "10.01"), "avg(x)") == (
        D("10.003333333333"),
        "decimal128(38, 12)",
    )
    assert one(lakes, money("-0.01", "0.00", "-0.01"), "avg(x)")[0] == D("-0.006666666667")
    assert one(lakes, pa.array([1, 2]), "avg(x)") == (D("1.5000000000"), "decimal128(38, 10)")


def test_a_sum_keeps_its_digits_or_fails(lakes):
    assert one(lakes, money("0.10", "0.20"), "sum(x)") == (D("0.30"), "decimal128(38, 2)")
    assert one(lakes, pa.array([2**62, 2**62 - 1]), "sum(x)") == (2**63 - 1, "int64")
    table = pa.table({"x": pa.array([2**62, 2**62])})
    direct, ran = both_refuse(lakes, table, "group_by", keys=[], agg={"out": "sum(x)"})
    assert direct.code == ran.code == "NUMBER_OVERFLOW" and "`agg`, `out`" in direct.message
    wide = "sum(cast(x, 'decimal(38,0)'))"
    assert one(lakes, table["x"].combine_chunks(), wide)[0] == D(2**63)
    most = pa.table({"x": pa.array([D(10**38 - 1), D(1)], pa.decimal128(38, 0))})
    for error in both_refuse(lakes, most, "group_by", keys=[], agg={"out": "sum(x)"}):
        assert error.code == "NUMBER_OVERFLOW" and str(10**38 - 1) not in error.message


@pytest.mark.parametrize("n", [1000, 1001, 4000, 4001])
def test_the_middle_of_a_large_group_is_its_own(lakes, n):
    table = pa.table({"x": [*range(n)]})
    assert lakes.pipeline.group_by(table, [], {"m": "median(x)"})["m"][0].as_py() == D(n - 1) / 2


def test_doubles_are_added_in_the_order_of_the_rows(lakes):
    """As one thread does that reads them all. Beside 1e34 nothing of a third is left, so the sum is
    of what was lost, added one by one. This many rows are read by several threads, and the sum of
    their sums has other last digits."""
    values = [1e34, *[1 / 3] * 300_000, -1e34]  # one thread alone reads 200,000
    lost = 0.0
    for value in values[1:-1]:
        lost += value
    table = pa.table({"g": [1] * len(values), "x": values})
    got = lakes.pipeline.group_by(table, ["g"], {"s": "sum(x)"})
    assert got["s"].to_pylist() == [lost]


def test_doubles_are_added_so_that_no_small_one_is_lost(lakes):
    assert one(lakes, pa.array([1e16, 1.0, -1e16]), "sum(x)") == (1.0, "double")
    assert one(lakes, pa.array([0.1] * 10), "sum(x)")[0] == 1.0
    assert one(lakes, pa.array([math.inf, 1.0]), "sum(x)")[0] == math.inf
    for call in ("sum(x)", "avg(x)", "product(x)"):
        table = pa.table({"x": [1.7e308, 1.7e308]})
        assert refusal(lambda t=table, c=call: one(lakes, t["x"], c)).code == "NUMBER_OVERFLOW"
    assert one(lakes, pa.array([1.6e308, 1.7e308]), "median(x)")[0] == 0.8e308 + 0.85e308


def test_geomean_ignores_nonpositive(lakes):
    got, type_ = one(lakes, money("2.00", "8.00", "0.00", "-4.00", None), "geomean(x)")
    assert got == pytest.approx(4.0, rel=1e-15) and type_ == "double"
    assert one(lakes, money("0.00", "-1.00"), "geomean(x)")[0] is None
    assert one(lakes, pa.array([1e300, 1e300, 1e-300]), "geomean(x)")[0] == pytest.approx(1e100)


def test_the_product_is_right_whatever_it_passes_on_its_way(lakes):
    assert one(lakes, pa.array([2, 3, 7]), "product(x)") == (42.0, "double")
    assert one(lakes, money("1.10", "-1.10"), "product(x)")[0] == pytest.approx(-1.21, rel=1e-15)
    assert one(lakes, pa.array([1e300, 1e300, 0.0]), "product(x)")[0] == 0.0
    there_and_back = pa.array([1e200, -1e200, 1e-200, 1e-200])
    assert one(lakes, there_and_back, "product(x)")[0] == pytest.approx(-1.0, rel=1e-12)
    # on the way it is a number that a DOUBLE holds with a few digits alone
    small = pa.array([1e-200, 1e-120, 1e300])
    assert one(lakes, small, "product(x)")[0] == pytest.approx(1e-20, rel=1e-12)
    for few in ([1e-200, 1e-200], [1e-160, 1e-156, 1e7]):  # the last has a few digits, 1e-309
        error = refusal(lambda few=few: one(lakes, pa.array(few), "product(x)"))
        assert error.code == "NUMBER_OVERFLOW"
    assert one(lakes, pa.array([math.inf, 1e200, 1e200]), "product(x)")[0] == math.inf


def test_whole_numbers_past_a_bigint_keep_their_digits(lakes):
    """DuckDB works them out in a HUGEINT, which a file has as a DOUBLE."""
    table = pa.table({"u": pa.array([2**64 - 1], pa.uint64()), "n": pa.array([2], pa.int64())})
    for op, args in (
        ("group_by", {"keys": [], "agg": {"x": "min(u - n)", "y": "max(u + n)"}}),
        ("window", {"order_by": ["n"], "outputs": {"x": "first(u - n)", "y": "cummax(u + n)"}}),
    ):
        got = same(lakes, table, op, **args)
        assert {str(got.schema.field(name).type) for name in "xy"} == {"decimal128(38, 0)"}
        assert (got["x"][0].as_py(), got["y"][0].as_py()) == (2**64 - 3, 2**64 + 1)


def test_a_column_of_nulls_alone_is_one_of_numbers_that_has_none(lakes):
    table = pa.table({"x": pa.nulls(2), "n": [1, 2]})
    agg = {f: f"{f}(x)" for f in AGGREGATES}
    (row,) = same(lakes, table, "group_by", keys=[], agg=agg).to_pylist()
    assert row == dict.fromkeys(AGGREGATES) | {"count": 0, "count_distinct": 0}
    got = same(lakes, table, "ratio_to_total", column="x", out="part")
    assert got["part"].to_pylist() == [None, None]


# -- pivot ------------------------------------------------------------------------------------


def test_pivot_makes_a_column_of_each_value(lakes):
    table = SALES.select(["region", "month", "price"])
    got = same(lakes, table, "pivot", on="month", values=[2, 1, 7], agg="sum(price)")
    assert got.column_names == ["region", "2", "1", "7"]  # in the order they are listed
    assert rows(got) == [
        ("north", D("0.25"), D("20.00"), None),
        ("south", None, D("20.00"), None),
        (None, None, D("1.00"), None),
    ]


def test_pivot_names_columns_as_a_mapping_says_and_null_has_one(lakes):
    table = SALES.select(["month", "region"])
    values = {"Đơn giá": "north", "none": None, "a b": "south"}
    got = same(lakes, table, "pivot", on="region", values=values, agg="count(*)")
    assert got.column_names == ["month", "a b", "none", "Đơn giá"]  # by name, as a mapping has none
    assert rows(got) == [(1, 1, 1, 2), (2, 1, 0, 1)]


def test_a_pivot_counts_0_where_there_is_no_row(lakes):
    table = pa.table({"k": [1, 2], "on": ["a", "b"], "x": [5, 5]})
    for call in ("count(x)", "count_distinct(x)"):
        got = same(lakes, table, "pivot", on="on", values=["a", "b"], agg=call)
        assert rows(got) == [(1, 1, 0), (2, 0, 1)]


def test_a_pivot_takes_each_number_its_column_can_hold(lakes):
    many, long = [2**63 + 5, 1], [D(10**38 - 1), D(1)]
    for on in (pa.array(many, pa.uint64()), pa.array(long, pa.decimal128(38, 0))):
        values = [int(value) for value in on.to_pylist()]
        table = pa.table({"on": on, "x": [1, 2]})
        assert rows(same(lakes, table, "pivot", on="on", values=values, agg="sum(x)")) == [(1, 2)]
        for error in both_refuse(lakes, table, "pivot", on="on", values=[10**38], agg="sum(x)"):
            assert "more than 38 digits" in f"{error.message} {error.hint}"


def test_the_hint_for_a_row_that_is_not_listed_is_python(lakes):
    table = pa.table({"on": ["a", None], "x": [1, 2]})
    error = refusal(lambda: lakes.pipeline.pivot(table, "on", ["a"], "sum(x)"))
    given = re.search(r"\{.*\}", str(error.hint))
    assert error.code == "VALUE_NOT_LISTED" and given
    values = {"a": "a"} | ast.literal_eval(given[0])
    assert rows(lakes.pipeline.pivot(table, "on", values, "sum(x)")) == [(1, 2)]


def test_pivot_has_a_row_for_each_combination_of_the_columns_left(lakes):
    """What the aggregate takes is none of them, nor is `on`; with none left there is one row."""
    got = same(lakes, SALES, "pivot", on="month", values=[1, 2], agg="sum(price * qty)")
    assert got.column_names == ["region", "1", "2"]
    alone = SALES.select(["month", "qty"])
    assert rows(same(lakes, alone, "pivot", on="month", values=[1, 2], agg="sum(qty)")) == [(7, 9)]
    none = alone.slice(0, 0)
    assert rows(same(lakes, none, "pivot", on="month", values=[1], agg="sum(qty)")) == [(None,)]
    none = none.select(["month"])
    assert rows(same(lakes, none, "pivot", on="month", values=[1], agg="count(*)")) == [(0,)]


@pytest.mark.parametrize(
    ("values", "given"),
    [
        (pa.array([dt.date(2026, 3, 1), dt.date(2026, 3, 2)]), ["2026-03-01", "2026-03-02"]),
        (pa.array([True, False]), [True, False]),
        (pa.array([0.1, 0.30000000000000004]), [0.1, 0.30000000000000004]),
        (money("1.50", "2.00"), [1.5, 2]),
        (pa.array([2**53 + 1, 2**53]), [2**53 + 1, 2**53]),
        (pa.array(["a", "a "]), {"one": "a", "two": "a "}),
    ],
)
def test_pivot_finds_a_value_of_any_type_as_it_is(lakes, values, given):
    table = pa.table({"on": values, "x": [1, 2]})
    assert rows(same(lakes, table, "pivot", on="on", values=given, agg="sum(x)")) == [(1, 2)]


def test_pivot_fails_on_a_value_it_has_no_column_for(lakes):
    """Never a total without some rows; the error says neither the value nor which it is."""
    table = pa.table({"on": ["a", SECRET, None], "x": [1, 2, 3]})
    for given in (["a"], {"a": "a", "none": None}):
        for kept in (table, table.slice(1, 1)):
            for error in both_refuse(lakes, kept, "pivot", on="on", values=given, agg="sum(x)"):
                assert error.code == "VALUE_NOT_LISTED"
    for error in both_refuse(lakes, table, "pivot", on="on", values=["a", SECRET], agg="sum(x)"):
        assert error.code == "VALUE_NOT_LISTED"  # the null
    assert rows(same(lakes, table.slice(0, 1), "pivot", on="on", values=["a"], agg="sum(x)")) == [
        (1,)
    ]


# -- unpivot ----------------------------------------------------------------------------------

WIDE = pa.table({"id": [2, 1], "jan": [10, None], "feb": [30, 40]})


def test_unpivot_makes_a_row_of_each_column(lakes):
    got = same(lakes, WIDE, "unpivot", columns=["feb", "jan"])
    assert got.column_names == ["id", "name", "value"]
    assert rows(got) == [(2, "feb", 30), (2, "jan", 10), (1, "feb", 40), (1, "jan", None)]
    named = same(lakes, WIDE, "unpivot", columns=["id", "jan", "feb"], name="feb", value="id")
    assert rows(named)[:3] == [("id", 2), ("jan", 10), ("feb", 30)]
    assert same(lakes, WIDE.slice(0, 0), "unpivot", columns=["jan"]).num_rows == 0


def test_unpivot_keeps_every_digit_of_columns_of_several_types(lakes):
    table = pa.table({"a": money("1.23"), "b": money("0.12345", digits=(38, 5)), "c": [7]})
    got = same(lakes, table, "unpivot", columns=["a", "b", "c"])
    assert got["value"].to_pylist() == [D("1.23"), D("0.12345"), D(7)]
    wide = pa.table({"a": money("1.23"), "b": pa.array([D(10**38 - 1)], pa.decimal128(38, 0))})
    for error in both_refuse(lakes, wide, "unpivot", columns=["a", "b"]):
        assert error.code == "VALUE_NOT_TAKEN"


# -- explode ----------------------------------------------------------------------------------


def test_explode_makes_a_row_of_each_item_and_loses_no_row(lakes):
    table = pa.table(
        {"id": [1, 2, 3, 4], "tags": [["b", "a", None], [], None, ["c"]], "z": [0] * 4}
    )
    got = same(lakes, table, "explode", column="tags")
    assert got.column_names == ["id", "tags", "z"]
    assert [row[:2] for row in rows(got)] == [
        (1, "b"), (1, "a"), (1, None), (2, None), (3, None), (4, "c"),
    ]  # fmt: skip
    assert same(lakes, table.slice(0, 0), "explode", column="tags").num_rows == 0
    fixed = pa.table({"x": pa.array([[1, 2], None], pa.list_(pa.int8(), 2))})
    assert rows(same(lakes, fixed, "explode", column="x")) == [(1,), (2,), (None,)]
    lists = pa.table({"x": [[[1, 2], [3]], [[]]]})
    assert rows(same(lakes, lists, "explode", column="x")) == [([1, 2],), ([3],), ([],)]


def test_explode_takes_lists_alone(lakes):
    for error in both_refuse(lakes, SALES, "explode", column="region"):
        assert "`column` holds VARCHAR" in error.message and "split" in str(error.hint)


# -- refused ----------------------------------------------------------------------------------

BY = {"keys": ["region"], "agg": {"n": "count(*)"}}
ON = {"on": "month", "values": [1, 2], "agg": "count(*)"}


@pytest.mark.parametrize(
    ("op", "args", "said"),
    [
        ("group_by", BY | {"keys": ["region", "region"]}, "columns 1 and 2 of `keys` are the same"),
        ("group_by", BY | {"keys": [SECRET]}, "column 1 of `keys` is none of its input's"),
        ("group_by", BY | {"agg": {}}, "`agg` names no column"),
        ("group_by", BY | {"agg": {"Region": "count(*)"}}, "another column has that name"),
        ("group_by", BY | {"agg": {"n": "count(*)", "N": "count(*)"}}, "column of the same name"),
        ("group_by", BY | {"rollup": True, "cube": True}, "more than one of"),
        ("group_by", BY | {"keys": [], "rollup": True}, "no `keys` to make subtotals of"),
        ("group_by", BY | {"agg": {"Level": "count(*)"}, "cube": True}, "is called `level`"),
        ("group_by", BY | {"grouping_sets": []}, "`grouping_sets` has 0 entries"),
        ("group_by", BY | {"grouping_sets": [["month"]]}, "entry 1 is no list of `keys`"),
        ("group_by", BY | {"grouping_sets": [["region"] * 2]}, "entry 1 is no list of `keys`"),
        ("group_by", BY | {"grouping_sets": [[], ["region"], []]}, "entry 3 has the keys of"),
        ("group_by", BY | {"grouping_sets": [[]]}, "is in none of `grouping_sets`"),
        ("pivot", ON | {"on": SECRET}, "`on` is none of its input's"),
        ("pivot", ON | {"values": []}, "`values` has no entry"),
        ("pivot", ON | {"values": [1, 1]}, "entry 2: it is the value of entry 1"),
        ("pivot", ON | {"values": {"a": 1, "b": 1}}, "`b`: it is the value of entry 1"),
        ("pivot", ON | {"values": ["x", "X"]}, "column of the same name"),
        ("pivot", ON | {"values": ["x", " "]}, "no column can be called so"),
        ("pivot", ON | {"values": {"Region": 1}}, "another column has that name already"),
        ("unpivot", {"columns": []}, "`columns` names no column"),
        ("unpivot", {"columns": [SECRET]}, "column 1 of `columns` is none of"),
        ("unpivot", {"columns": ["qty"], "name": "Region"}, "`name`: another column has that"),
        ("unpivot", {"columns": ["qty"], "value": "NAME"}, "`value`: another column has that"),
        ("unpivot", {"columns": ["qty"], "value": ""}, "`value`: no column can be called so"),
        ("explode", {"column": SECRET}, "`column` is none of its input's"),
    ],
)
def test_wrong_args_are_refused_when_the_pipeline_is_saved_too(lakes, op, args, said):
    assert said in all_refuse(lakes, SALES, op, **args)


def test_a_subtotal_has_one_column_that_is_called_level(lakes):
    table = pa.table({"level": [1], "n": [1]})
    said = all_refuse(lakes, table, "group_by", keys=["level"], agg={"s": "sum(n)"}, rollup=True)
    assert "is called `level`" in said
    assert rows(same(lakes, table, "group_by", keys=["level"], agg={"s": "sum(n)"})) == [(1, 1)]


def test_more_keys_or_groupings_than_there_is_room_for_are_refused(lakes):
    table = pa.table({f"k{n}": [n] for n in range(64)})
    agg, names = {"n": "count(*)"}, table.column_names
    said = all_refuse(lakes, table, "group_by", keys=names, agg=agg, rollup=True)
    assert "more than 63 `keys`" in said
    sets = [[key for n, key in enumerate(names[:11]) if made >> n & 1] for made in range(1025)]
    said = all_refuse(lakes, table, "group_by", keys=names[:11], agg=agg, grouping_sets=sets)
    assert "`grouping_sets` has 1,025 entries" in said


def test_a_cube_of_many_keys_is_refused_before_it_fills_the_memory(lakes):
    table = pa.table({f"k{n}": [n] for n in range(11)})
    args = {"keys": table.column_names, "agg": {"n": "count(*)"}}
    assert "2,048 groupings" in all_refuse(lakes, table, "group_by", **args, cube=True)
    got = lakes.pipeline.group_by(table.drop(["k10"]), args["keys"][:10], args["agg"], cube=True)
    assert got.num_rows == 1024


@pytest.mark.parametrize("call", ["sum(region)", "avg(day)", "median(paid)", "product(region)"])
def test_what_is_no_number_is_not_added_up(lakes, call):
    table = pa.table({"region": [SECRET], "day": [dt.date(2026, 3, 1)], "paid": [True]})
    for error in both_refuse(lakes, table, "group_by", keys=[], agg={"out": call}):
        assert error.code == "INVALID_PARAMS" and "takes numbers" in error.message
        assert "`agg`, `out`" in error.message and "case(" in str(error.hint)


def test_a_pivot_s_value_is_one_of_the_column_s_type(lakes):
    table = pa.table({"on": [1], "day": [dt.date(2026, 3, 1)], "x": [1]})
    for given in (["1"], [1.5], [True]):
        for error in both_refuse(lakes, table, "pivot", on="on", values=given, agg="sum(x)"):
            assert error.code == "INVALID_PARAMS" and "`values`, entry 1" in error.message
    for error in both_refuse(lakes, table, "pivot", on="day", values=[SECRET], agg="sum(x)"):
        assert error.code == "VALUE_NOT_TAKEN"
    twice = ["2026-03-01", "2026-3-1"]
    for error in both_refuse(lakes, table, "pivot", on="day", values=twice, agg="sum(x)"):
        assert error.code == "VALUE_TWICE"


def test_unpivot_refuses_columns_of_two_kinds(lakes):
    for error in both_refuse(lakes, SALES, "unpivot", columns=["qty", "price", "region"]):
        assert "column 3 of `columns` holds VARCHAR" in error.message


# -- names ------------------------------------------------------------------------------------


def test_a_column_may_be_called_as_a_function_or_as_a_step_s_own(lakes):
    names = ["sum", "_row", "_v1", "_p1", "_in", "_n", "count", "a b", "Đơn giá", "k", "_each"]
    table = pa.table({name: [n, n + 1] for n, name in enumerate(names)})
    keys = ["Đơn giá", "a b", "_v1", "_row"]
    agg = {"_p1": "sum(sum)", "_all": "max(_row)", "_k1": "min(_v1)", "LEVEL": "sum(_in + _p1)"}
    assert rows(same(lakes, table, "group_by", keys=keys, agg=agg)) == [
        (8, 7, 2, 1, 7, 1, 2, 0),
        (9, 8, 3, 2, 9, 2, 3, 1),
    ]
    got = same(lakes, table, "unpivot", columns=["sum", "_v1"], name="_c1", value="_place")
    assert got["_place"].to_pylist() == [0, 2, 1, 3]
    outputs = {"_p1": "cumsum(_p1)", "_v2": "lag(_v1)", "_all": "row_number()"}
    got = same(lakes, table, "window", order_by=["_row"], outputs=outputs)
    assert got["_p1"].to_pylist() == [3, 7] and got["_v2"].to_pylist() == [None, 2]
    assert got["_all"].to_pylist() == [1, 2]


def test_a_pivot_of_hundreds_of_values_and_back(lakes):
    many = [f"v{n}" for n in range(400)]
    table = pa.table({"k": [n % 3 for n in range(1200)], "on": many * 3, "x": range(1200)})
    wide = lakes.pipeline.pivot(table, on="on", values=many, agg="sum(x)")
    assert wide.column_names == ["k", *many] and wide.num_rows == 3
    back = lakes.pipeline.unpivot(wide, columns=many, name="on", value="x")
    found = {(row["k"], row["on"]): row["x"] for row in back.to_pylist() if row["x"] is not None}
    assert found == {(n % 3, f"v{n % 400}"): n for n in range(1200)}
