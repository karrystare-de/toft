"""The steps that look at other rows of an input, `window` to `cagr`: each one's exact rows, worked
out by hand, as a saved step and as a direct function."""

from __future__ import annotations

import math
from decimal import Decimal

import pyarrow as pa
import pytest

from toft.core.dsl import AGGREGATES, WINDOW_FUNCTIONS

from .stepping import SECRET, all_refuse, both_refuse, same

D = Decimal
# as they come in: the days of both shops mixed, one day twice, and one with no amount
DAYS = pa.table(
    {
        "id": [1, 2, 3, 4, 5, 6, 7],
        "shop": ["a", "b", "a", "b", "a", "a", None],
        "day": [3, 1, 1, 2, 2, 2, 9],
        "amount": pa.array(
            [D("4.00"), D("10.00"), D("1.50"), D("-2.50"), None, D("3.00"), D("7.00")],
            pa.decimal128(10, 2),
        ),
    }
)


def by_id(table: pa.Table, name: str) -> dict[int, object]:
    return dict(zip(table["id"].to_pylist(), table[name].to_pylist(), strict=True))


def windowed(lakes, call: str, table: pa.Table = DAYS, **args) -> dict[int, object]:
    """What the call gives each row of the shop's days, by its id; every row where it stood."""
    args = {"order_by": ["day"], "per": ["shop"], "outputs": {"out": call}} | args
    got = lakes.pipeline.window(table, **args)
    assert got["id"].to_pylist() == table["id"].to_pylist()
    return by_id(got, "out")


# shop a by day: 3 (day 1), 5 and 6 (day 2, as they came in), 1 (day 3); shop b: 2, 4


def test_each_window_function_is_the_same_in_a_run(lakes):
    """So that the tests below, of a function each, need no run for each."""
    calls = {name: f"{name}()" for name in ("row_number", "rank", "dense_rank", "cumcount")}
    taking = [name for name in (*WINDOW_FUNCTIONS, *AGGREGATES) if name not in calls]
    calls |= {name: f"{name}(amount{', 2' * (name == 'moving_avg')})" for name in taking}
    args = {"order_by": ["day"], "outputs": calls}
    same(lakes, DAYS, "window", **args, per=["shop"], descending=True)
    same(lakes, DAYS, "window", **args)
    assert same(lakes, DAYS.slice(0, 0), "window", **args).num_rows == 0


@pytest.mark.parametrize(
    ("call", "a", "b"),
    [
        ("row_number()", [1, 2, 3, 4], [1, 2]),
        ("rank()", [1, 2, 2, 4], [1, 2]),
        ("dense_rank()", [1, 2, 2, 3], [1, 2]),
        ("cumcount()", [1, 2, 3, 4], [1, 2]),
        ("lag(id, 1)", [None, 3, 5, 6], [None, 2]),
        ("lag(id)", [None, 3, 5, 6], [None, 2]),
        ("lag(id, 3)", [None, None, None, 3], [None, None]),
        ("lead(id)", [5, 6, 1, None], [4, None]),
        ("first(id)", [3, 3, 3, 3], [2, 2]),
        ("last(id)", [1, 1, 1, 1], [4, 4]),
        ("last(amount)", [D("4.00")] * 4, [D("-2.50")] * 2),
        ("cumsum(amount)", ["1.50", "1.50", "4.50", "8.50"], ["10.00", "7.50"]),
        ("cummin(amount)", ["1.50", "1.50", "1.50", "1.50"], ["10.00", "-2.50"]),
        ("cummax(amount)", ["1.50", "1.50", "3.00", "4.00"], ["10.00", "10.00"]),
        ("cumprod(amount)", [1.5, 1.5, 4.5, 18.0], [10.0, 10.0]),
        ("moving_avg(amount, 2)", ["1.50", "1.50", "3.00", "3.50"], ["10.00", "3.75"]),
        ("sum(amount)", ["8.50"] * 4, ["7.50"] * 2),
        ("count(*)", [4] * 4, [2] * 2),
        ("count(amount)", [3] * 4, [2] * 2),
        ("median(amount)", ["3.000"] * 4, ["3.750"] * 2),
        ("count_distinct(day)", [3] * 4, [2] * 2),
    ],
)
def test_each_window_function_gives_each_row_its_own(lakes, call, a, b):
    got = windowed(lakes, call)
    want = [D(v) if isinstance(v, str) else v for v in (*a, *b)]
    assert [got[n] for n in (3, 5, 6, 1, 2, 4)] == want


def test_cumsum_per_group(lakes):
    """It begins again with each group, null too, and runs through all rows without `per`."""
    got = windowed(lakes, "cumsum(amount)")
    assert got[3] == D("1.50") and got[2] == D("10.00") and got[7] == D("7.00")
    alone = windowed(lakes, "cumsum(amount)", per=None)
    assert [alone[n] for n in (2, 3, 4, 5, 6, 1, 7)] == [
        D(v) for v in ("10.00", "11.50", "9.00", "9.00", "12.00", "16.00", "23.00")
    ]


def test_descending_goes_the_other_way_with_nulls_last_still(lakes):
    got = windowed(lakes, "row_number()", order_by=["amount"], descending=True)
    assert [got[n] for n in (1, 6, 3, 5)] == [1, 2, 3, 4]
    got = windowed(lakes, "row_number()", order_by=["day", "id"], descending=[True, False])
    assert [got[n] for n in (1, 5, 6, 3)] == [1, 2, 3, 4]


def test_the_new_columns_come_last_by_name_and_one_takes_the_place_of_its_own(lakes):
    outputs = {"z": "row_number()", "amount": "cumsum(amount)", "m": "rank()"}
    got = same(lakes, DAYS, "window", order_by=["id"], outputs=outputs)
    assert got.column_names == ["id", "shop", "day", "amount", "m", "z"]
    assert got["amount"].to_pylist()[-1] == D("23.00")


def test_a_running_product_and_mean_leave_out_what_has_no_logarithm(lakes):
    table = pa.table({"id": [1, 2, 3, 4], "x": [2.0, -3.0, 0.0, 5.0]})
    assert [*windowed(lakes, "cumprod(x)", table, order_by=["id"], per=None).values()] == [
        2.0, 2.0, 2.0, 10.0,
    ]  # fmt: skip
    late = table.slice(1)
    assert windowed(lakes, "cumprod(x)", late, order_by=["id"], per=None)[2] is None


# -- refused ----------------------------------------------------------------------------------

BY_DAY = {"order_by": ["day"], "outputs": {"n": "rank()"}}
SHARE = {"column": "amount", "out": "part"}
RATE = {"start": "id", "end": "day", "periods": 1, "out": "rate"}


@pytest.mark.parametrize(
    ("op", "args", "said"),
    [
        ("window", BY_DAY | {"order_by": []}, "`order_by` names no column"),
        ("window", BY_DAY | {"order_by": [SECRET]}, "column 1 of `order_by` is none of its input"),
        ("window", BY_DAY | {"per": [SECRET]}, "column 1 of `per` is none of its input's"),
        ("window", BY_DAY | {"per": []}, "`per` names no column"),
        ("window", BY_DAY | {"per": ["shop", "shop"]}, "columns 1 and 2 of `per` are the same"),
        ("window", BY_DAY | {"descending": [True, False]}, "says 2 and `order_by` names 1"),
        ("window", BY_DAY | {"outputs": {}}, "`outputs` names no column"),
        (
            "window",
            BY_DAY | {"outputs": {"Day": "rank()"}},
            "`outputs`, entry 1: another column has",
        ),
        ("window", BY_DAY | {"outputs": {"n": "rank()", "N": "rank()"}}, "of the same name"),
        ("ratio_to_total", SHARE | {"column": SECRET}, "`column` is none of its input's"),
        ("ratio_to_total", SHARE | {"per": [SECRET]}, "column 1 of `per` is none of its input's"),
        ("ratio_to_total", SHARE | {"out": " "}, "`out`: no column can be called so"),
        ("ratio_to_total", SHARE | {"out": "AMOUNT"}, "`out`: another column has that name"),
        ("pct_change", SHARE | {"order_by": []}, "`order_by` names no column"),
        ("pct_change", SHARE | {"order_by": [SECRET]}, "column 1 of `order_by` is none of its"),
        ("pct_change", SHARE | {"order_by": ["day"], "column": SECRET}, "`column` is none of its"),
        ("pct_change", SHARE | {"order_by": ["day"], "per": [SECRET]}, "column 1 of `per` is none"),
        ("pct_change", SHARE | {"order_by": ["day"], "out": ""}, "`out`: no column can be"),
        ("cagr", RATE | {"start": SECRET}, "`start` is none of its input's"),
        ("cagr", RATE | {"end": SECRET}, "`end` is none of its input's"),
        ("cagr", RATE | {"periods": SECRET}, "`periods` is none of its input's"),
        ("cagr", RATE | {"out": ""}, "`out`: no column can be called so"),
    ],
)
def test_wrong_args_are_refused_when_the_pipeline_is_saved_too(lakes, op, args, said):
    assert said in all_refuse(lakes, DAYS, op, **args)


# -- ratio_to_total ---------------------------------------------------------------------------


def test_ratio_to_total_is_each_value_s_part_of_its_group(lakes):
    got = same(lakes, DAYS, "ratio_to_total", column="amount", per=["shop"], out="part")
    assert got.column_names == [*DAYS.column_names, "part"]
    part = by_id(got, "part")
    assert part == {
        1: 4 / 8.5, 2: 10 / 7.5, 3: 1.5 / 8.5, 4: -2.5 / 7.5, 5: None, 6: 3 / 8.5, 7: 1.0,
    }  # fmt: skip
    cents = pa.table({"id": [1, 2], "x": pa.array([D("0.1"), D("0.2")], pa.decimal128(3, 1))})
    got = same(lakes, cents, "ratio_to_total", column="x", out="part")
    assert got["part"].to_pylist() == [1 / 3, 2 / 3]  # 0.1 / 0.3 is another DOUBLE


def test_a_part_of_nothing_is_null(lakes):
    table = pa.table({"x": [5, -5, None], "g": [1.0, 0.0, math.inf]})
    got = same(lakes, table, "ratio_to_total", column="x", out="part")
    assert got["part"].to_pylist() == [None] * 3
    got = same(
        lakes, pa.table({"x": pa.array([None], "i8")}), "ratio_to_total", column="x", out="p"
    )
    assert got["p"].to_pylist() == [None]


def test_a_ratio_needs_no_room_for_its_total(lakes):
    table = pa.table({"x": [2**63 - 1, 2**63 - 1]})
    got = same(lakes, table, "ratio_to_total", column="x", out="part")
    assert got["part"].to_pylist() == [0.5, 0.5]
    floats = pa.table({"x": [1e300, -1e300, 1e-300]})  # the total is the last
    for error in both_refuse(lakes, floats, "ratio_to_total", column="x", out="part"):
        assert error.code == "NUMBER_OVERFLOW"


# -- pct_change -------------------------------------------------------------------------------


def test_pct_change_first_row_null(lakes):
    args = {"column": "amount", "order_by": ["day"], "out": "change"}
    got = by_id(same(lakes, DAYS, "pct_change", per=["shop"], **args), "change")
    # shop a by day: 1.50, none, 3.00, 4.00; shop b: 10.00, -2.50
    assert got == {3: None, 5: None, 6: None, 1: 1 / 3, 2: None, 4: -1.25, 7: None}
    whole = by_id(same(lakes, DAYS, "pct_change", **args), "change")
    assert whole[2] is None and whole[3] == -0.85
    debt = pa.table({"n": [1, 2, 3], "x": [-100, -50, 50]})  # the formula's, as the README says
    got = lakes.pipeline.pct_change(debt, column="x", order_by=["n"], out="c")
    assert got["c"].to_pylist() == [None, -0.5, -2.0]


def test_a_change_from_nothing_is_null(lakes):
    table = pa.table({"n": [1, 2, 3, 4], "x": [0, 5, 0, -2]})
    got = same(lakes, table, "pct_change", column="x", order_by=["n"], out="c")
    assert got["c"].to_pylist() == [None, None, -1.0, None]
    floats = pa.table({"n": [1, 2, 3], "x": [1e-300, 1e300, 1e300]})
    for error in both_refuse(lakes, floats, "pct_change", column="x", order_by=["n"], out="c"):
        assert error.code == "NUMBER_OVERFLOW"


# -- cagr -------------------------------------------------------------------------------------

GROWTH = pa.table(
    {
        "was": pa.array([D("100.00")] * 4 + [D("0.00"), D("-1.00"), None], pa.decimal128(9, 2)),
        "is": [121, 100, 0, -5, 10, 10, 10],
        "years": [2.0, 3.0, 2.0, 2.0, 2.0, 2.0, 2.0],
    }
)


def test_cagr_is_the_growth_of_each_period(lakes):
    for periods in ("years", 2, 2.0):
        args = {"start": "was", "end": "is", "periods": periods, "out": "rate"}
        got = same(lakes, GROWTH, "cagr", **args)["rate"].to_pylist()
        assert got[0] == pytest.approx(0.1, abs=1e-15)
        assert got[1:] == [0.0, -1.0, None, None, None, None]


def test_cagr_of_no_period_is_null_and_a_written_one_is_refused(lakes):
    table = pa.table({"a": [1, 1, 1], "b": [2, 2, 2], "n": [0, -1, None]})
    got = same(lakes, table, "cagr", start="a", end="b", periods="n", out="rate")
    assert got["rate"].to_pylist() == [None] * 3
    for periods in (0, -1, 0.0):
        for error in both_refuse(
            lakes, table, "cagr", start="a", end="b", periods=periods, out="rate"
        ):
            assert "`periods`" in error.message
    for a, b in ((1e-300, 1e300), (1e300, 1e-300)):  # the last is no growth of -1, all of it lost
        far = pa.table({"a": [a], "b": [b]})
        for error in both_refuse(lakes, far, "cagr", start="a", end="b", periods=2, out="rate"):
            assert error.code == "NUMBER_OVERFLOW"
