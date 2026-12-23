"""The steps that put inputs together, `join`, `union` and `lookup`: each one's exact rows, as a
saved step and as a direct function, and what is refused."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from .conftest import ok, refused
from .running import Look, Numbers, run, run_over
from .stepping import SECRET, all_refuse, both_refuse, refusal, same

LEFT = pa.table({"id": [3, 1, None, 2, 1], "v": ["c", "a", "z", "b", "a2"]})
RIGHT = pa.table(
    {"id": [1, 2, None, 9], "v": ["one", "two", "none", "nine"], "w": [1.0, 2.0, 0.0, 9.0]}
)


# -- join -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("how", "rows"),
    [
        ("inner", [(1, "a", "one", 1.0), (2, "b", "two", 2.0), (1, "a2", "one", 1.0)]),
        (
            "left",
            [
                (3, "c", None, None),
                (1, "a", "one", 1.0),
                (None, "z", None, None),
                (2, "b", "two", 2.0),
                (1, "a2", "one", 1.0),
            ],
        ),
        (
            "full",
            [
                (3, "c", None, None),
                (1, "a", "one", 1.0),
                (None, "z", None, None),
                (2, "b", "two", 2.0),
                (1, "a2", "one", 1.0),
                (None, None, "none", 0.0),
                (9, None, "nine", 9.0),
            ],
        ),
        ("semi", [(1, "a"), (2, "b"), (1, "a2")]),
        ("anti", [(3, "c"), (None, "z")]),
    ],
)
def test_join_gives_the_rows_of_each_kind_in_the_order_they_came(lakes, how, rows):
    """A null key equals nothing, and what the second input calls as the first does gets the
    suffix: nothing is overwritten."""
    got = same(lakes, [LEFT, RIGHT], "join", on=["id"], how=how)
    assert [tuple(row.values()) for row in got.to_pylist()] == rows
    names = ["id", "v"] if how in ("semi", "anti") else ["id", "v", "v_right", "w"]
    assert got.column_names == names


def test_join_gives_each_pair_of_a_key_that_several_rows_have(lakes):
    left = pa.table({"k": ["a", "a"], "n": [1, 2]})
    right = pa.table({"k": ["a", "b", "a"], "m": [1, 2, 3]})
    got = same(lakes, [left, right], "join", on=["k"])
    assert list(zip(*got.drop_columns("k").to_pydict().values(), strict=True)) == [
        (1, 1),
        (1, 3),
        (2, 1),
        (2, 3),
    ]


def test_join_on_columns_of_other_names_and_on_two(lakes):
    left = pa.table({"cust": [1, 1, 2], "day": ["a", "b", "a"], "id": [10, 11, 12]})
    right = pa.table({"day": ["b", "a"], "id": [1, 2], "name": ["Ann", "Bo"]})
    got = same(lakes, [left, right], "join", on={"cust": "id", "day": "day"})
    assert got.to_pylist() == [
        {"cust": 1, "day": "b", "id": 11, "name": "Ann"},
        {"cust": 2, "day": "a", "id": 12, "name": "Bo"},
    ]


def test_join_with_itself(lakes):
    """In a pipeline too, where the step takes one input twice."""
    table = pa.table({"id": [1, 2, 3], "boss": [None, 1, 1]})
    want = [(2, 1, None), (3, 1, None)]
    direct = lakes.pipeline.join(table, table, on={"boss": "id"})
    assert [tuple(row.values()) for row in direct.to_pylist()] == want
    assert direct.column_names == ["id", "boss", "boss_right"]
    twice = {"id": "j", "op": "join", "args": {"on": {"boss": "id"}}, "inputs": ["o", "o"]}
    ran = run_over(lakes, table, ("limit", {"n": 9}), twice | {"inputs": ["over", "over"]})
    assert ran.equals(direct)


def test_join_compares_keys_as_they_are(lakes):
    """In their case, a decimal with a whole number digit by digit, NaN with NaN, 0.0 with
    -0.0; and a text as a dictionary with a plain one."""
    texts = pa.array(["A", "a "]).dictionary_encode()
    got = same(lakes, [pa.table({"k": texts}), pa.table({"k": ["a", "A", "a"]})], "join", on=["k"])
    assert got.to_pydict() == {"k": ["A"]}
    whole = pa.table({"k": [2**53 + 1, 2]})
    price = pa.table({"k": pa.array([Decimal(2**53), Decimal("2.00")], pa.decimal128(20, 2))})
    assert same(lakes, [whole, price], "join", on=["k"]).to_pydict() == {"k": [2]}
    ones = pa.table({"k": [math.nan, 0.0]})
    others = pa.table({"k": [-0.0, math.nan], "n": [1, 2]})
    assert same(lakes, [ones, others], "join", on=["k"]).column("n").to_pylist() == [2, 1]


def decimals(precision: int, scale: int, *values: str) -> pa.Array:
    return pa.array([Decimal(v) for v in values], pa.decimal128(precision, scale))


def test_a_full_join_gives_the_keys_of_both_as_they_are(lakes):
    """DuckDB would make 0.50 and 19.99 whole, as the first's keys are, and a DOUBLE of a BIGINT
    beside a UBIGINT."""
    ids, prices = decimals(38, 0, "7"), decimals(10, 2, "0.50", "7.00", "19.99")
    got = same(lakes, [pa.table({"k": ids}), pa.table({"k": prices})], "join", on=["k"], how="full")
    assert got["k"].to_pylist() == [Decimal("7.00"), Decimal("0.50"), Decimal("19.99")]
    big = 2**53 + 1
    one, other = pa.array([big, 5], pa.int64()), pa.array([5, big + 2], pa.uint64())
    got = same(lakes, [pa.table({"k": one}), pa.table({"k": other})], "join", on=["k"], how="full")
    assert got["k"].to_pylist() == [big, 5, big + 2]
    for how, kept in (("inner", [5]), ("left", [big, 5]), ("anti", [big]), ("semi", [5])):
        got = same(lakes, [pa.table({"k": one}), pa.table({"k": other})], "join", on=["k"], how=how)
        assert got["k"].to_pylist() == kept and got.schema.field("k").type == pa.int64()


def test_keys_with_many_digits_are_compared_digit_by_digit(lakes):
    """One that the other's type can't hold has no match; it was SQL_ERROR."""
    long = "12345678901234567890123456789012345678"
    ids = pa.table({"k": decimals(38, 0, "7", long)})
    prices = pa.table({"k": decimals(10, 2, "7.49", "7.00")})
    for tables in ([ids, prices], [prices, ids]):
        for how in ("inner", "semi"):
            got = same(lakes, tables, "join", on=["k"], how=how)
            assert got["k"].to_pylist() == [Decimal("7")]
    named = prices.append_column("name", [["odd", "seven"]])
    found = same(lakes, [ids, named], "lookup", column="k", value="name", to="n", on_missing="null")
    assert found["n"].to_pylist() == ["seven", None]
    for error in both_refuse(lakes, [ids, prices], "join", on=["k"], how="full"):
        assert error.code == "VALUE_NOT_TAKEN" and "`k`" in error.hint and "`cast`" in error.hint
        assert "DECIMAL(38,2)" in error.message and long not in error.message + error.hint


def test_join_keeps_its_order_over_many_rows(lakes):
    count = 200_000
    left = pa.table({"k": [n % 1000 for n in range(count)], "n": range(count)})
    right = pa.table({"k": range(999, -1, -1), "m": range(1000), "_row": range(1000)})
    for how in ("inner", "left", "semi"):
        got = same(lakes, [left, right], "join", on=["k"], how=how)
        assert got.column("n").to_pylist() == list(range(count))


@pytest.mark.parametrize("how", ["inner", "left", "full", "anti", "semi"])
def test_join_with_an_input_of_no_rows_or_of_nulls(lakes, how):
    empty, nulls = LEFT.slice(0, 0), pa.table({"id": pa.nulls(5), "v": pa.nulls(5)})
    for one, other in ((empty, RIGHT), (RIGHT, empty), (nulls, RIGHT), (RIGHT, nulls)):
        rows = {
            "inner": 0,
            "left": one.num_rows,
            "full": one.num_rows + other.num_rows,
            "anti": one.num_rows,
            "semi": 0,
        }
        got = same(lakes, [one, other], "join", on=["id"], how=how)
        assert got.num_rows == rows[how]


def test_join_of_names_with_anything_in_them(lakes):
    """toft's own helper names, a struct with fields that are, a quote and a line's end."""
    odd = {'a "b"\n.c': [1], "_row": [1], "_left": [{"_row": 5, "k": 7}], "_right": [2], "k": [1]}
    got = same(lakes, [pa.table(odd), pa.table(odd)], "join", on=['a "b"\n.c', "k"])
    assert got.num_rows == 1 and got.column_names == [
        *odd,
        "_row_right",
        "_left_right",
        "_right_right",
    ]
    assert got.column("_left").to_pylist() == [{"_row": 5, "k": 7}]


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({"on": []}, "`on` names no column"),
        ({"on": {}}, "`on` names no column"),
        ({"on": ["id", SECRET]}, "column 2 of `on` is none of the first input's"),
        ({"on": {"id": "ID"}}, "column 1 of `on` is none of the second input's"),
        ({"on": {"id": "id", "v": "id"}}, "columns 1 and 2 of `on` are the same one"),
        ({"on": ["id"], "suffix": ""}, "two columns would have the same name"),
        ({"on": ["id"], "suffix": "\0"}, "`suffix` ends no column's name"),
    ],
)
def test_a_join_is_refused_as_the_pipeline_is_written(lakes, args, said):
    assert all_refuse(lakes, [LEFT, RIGHT], "join", **args) == said


def test_two_columns_that_a_suffix_makes_one_are_refused(lakes):
    left, right = pa.table({"k": [1], "V": [1]}), pa.table({"k": [1], "v": [1], "v_right": [1]})
    assert (
        all_refuse(lakes, [left, right], "join", on=["k"]) == "two columns would have the same name"
    )
    for error in both_refuse(lakes, [left, right], "join", on=["k"]):
        assert "of the second input. Give another `suffix`" in error.hint
    assert same(lakes, [left, right], "join", on=["k"], suffix="2").num_columns == 4
    assert same(lakes, [left, right], "join", on=["k"], how="semi").num_columns == 2


@pytest.mark.parametrize(
    ("one", "other", "said"),
    [
        (pa.array([1]), pa.array(["1"]), "compares BIGINT with VARCHAR"),
        (pa.array([2**53 + 1]), pa.array([2.0**53]), "compares BIGINT with DOUBLE"),
        (pa.array([True]), pa.array([1]), "compares BOOLEAN with BIGINT"),
        (pa.array([dt.date(2026, 1, 1)]), pa.array(["2026-01-01"]), "compares DATE with VARCHAR"),
        (
            pa.array([dt.datetime(2026, 1, 1)], pa.timestamp("us")),
            pa.array([dt.datetime(2026, 1, 1)], pa.timestamp("us", tz="UTC")),
            "compares TIMESTAMP with TIMESTAMP WITH TIME ZONE",
        ),
    ],
)
def test_keys_of_other_types_are_refused(lakes, one, other, said):
    for how in ("inner", "anti"):
        tables = [pa.table({"k": one}), pa.table({"k": other})]
        for error in both_refuse(lakes, tables, "join", on=["k"], how=how):
            assert error.message.endswith(f"key 1 of `on` {said}") and "`cast` step" in error.hint


# -- union ----------------------------------------------------------------------------------------


def test_union_puts_columns_of_one_name_together(lakes):
    """In whatever order and case; one that an input has not is null there."""
    one = pa.table({"id": [1, 2], "Name": ["a", None]})
    two = pa.table({"name": ["c"], "x": [0.5], "ID": [3]})
    got = same(lakes, [one, two, one], "union")
    assert got.to_pydict() == {
        "id": [1, 2, 3, 1, 2],
        "Name": ["a", None, "c", "a", None],
        "x": [None, None, 0.5, None, None],
    }
    assert same(lakes, one, "union").equals(one)


def test_union_by_place(lakes):
    one, two = pa.table({"a": [1], "b": ["x"]}), pa.table({"b": [2], "a": ["y"]})
    got = same(lakes, [one, two], "union", by_name=False)
    assert got.to_pydict() == {"a": [1, 2], "b": ["x", "y"]}
    for error in both_refuse(lakes, [one, two.select(["b"])], "union", by_name=False):
        assert error.message.endswith("input 2 has 1 columns, and another has 2")


def test_union_of_numbers_holds_every_one(lakes):
    """The type that holds both; a whole number and a FLOAT make a DOUBLE, not a FLOAT."""
    big = 2**24 + 1
    small = pa.table({"n": pa.array([0.5], pa.float32())})
    got = same(lakes, [pa.table({"n": [big]}), small], "union")
    assert got.to_pydict() == {"n": [big, 0.5]} and got.schema.field("n").type == pa.float64()
    whole = [
        pa.table({"n": pa.array([n], t)}) for n, t in ((2**64 - 1, pa.uint64()), (-1, pa.int8()))
    ]
    assert [int(n) for n in same(lakes, whole, "union")["n"].to_pylist()] == [2**64 - 1, -1]
    price = pa.table({"n": pa.array([Decimal("1.25")], pa.decimal128(12, 2))})
    mixed = same(lakes, [price, pa.table({"n": [2**53 + 1]})], "union")
    assert mixed["n"].to_pylist() == [Decimal("1.25"), Decimal(2**53 + 1)]


def test_union_of_decimals_keeps_every_place(lakes):
    """The most places of any, where DuckDB would take the first's and round the others."""
    ids, prices = decimals(38, 0, "7"), decimals(10, 2, "0.50", "19.99")
    got = same(lakes, [pa.table({"x": ids}), pa.table({"x": prices})], "union")
    assert got["x"].to_pylist() == [Decimal("7.00"), Decimal("0.50"), Decimal("19.99")]
    orders = pa.table({"r": ["n", "n"], "x": decimals(10, 2, "0.50", "0.75")})
    total = lakes.pipeline.sql(orders, "select sum(x) as x from input")  # DECIMAL(38,2)
    rates = pa.table({"x": decimals(18, 6, "0.004321")})
    got = same(lakes, [total, rates, pa.table({"x": [3]})], "union")
    assert got["x"].to_pylist() == [Decimal("1.250000"), Decimal("0.004321"), Decimal(3)]
    assert got.schema.field("x").type == pa.decimal128(38, 6)


@pytest.mark.parametrize(
    ("one", "other", "type_"),
    [
        (decimals(38, 0, "1" + "0" * 37), decimals(10, 2, "0.50"), "DECIMAL(38,2)"),
        (pa.array([10**18]), decimals(38, 30, "0.5"), "DECIMAL(38,30)"),
        (pa.array([2**53 + 1]), pa.array([0.5]), "DOUBLE"),
        (decimals(38, 4, "1234567890123456.7891"), pa.array([0.5], pa.float32()), "DOUBLE"),
    ],
)
def test_union_never_rounds_a_number_to_fit(lakes, one, other, type_):
    for tables in ([one, other], [other, one]):
        tables = [pa.table({"id": [1], "n": n}) for n in tables]
        for error in both_refuse(lakes, tables, "union"):
            assert error.code == "VALUE_NOT_TAKEN" and type_ in error.message
            assert "`n`" in error.hint and "`cast`" in error.hint
            assert "0000" not in error.message and "4567" not in error.message + error.hint


def test_union_of_numbers_with_a_double_keeps_those_it_holds(lakes):
    price = pa.table({"n": decimals(18, 2, "19.99", "-0.01")})
    got = same(lakes, [price, pa.table({"n": [2**53, None]}), pa.table({"n": [0.5]})], "union")
    assert got["n"].to_pylist() == [19.99, -0.01, 2.0**53, None, 0.5]


def test_union_with_a_column_of_nulls_alone_takes_the_other_s_type(lakes):
    got = same(lakes, [pa.table({"a": pa.nulls(1)}), pa.table({"a": ["x"]})], "union")
    assert got.to_pydict() == {"a": [None, "x"]}
    assert same(lakes, [LEFT.slice(0, 0), LEFT.slice(0, 0)], "union").num_rows == 0


def test_union_refuses_a_column_of_other_types(lakes):
    """DuckDB would make text of both."""
    tables = [pa.table({"a": [1], "b": [1]}), pa.table({"a": [2], "b": ["x"]})]
    for error in both_refuse(lakes, tables, "union"):
        assert error.message.endswith("a column is BIGINT in one input and VARCHAR in another")
        assert "`b`" in error.hint


def test_union_keeps_the_order_of_many_rows_and_columns(lakes):
    one = pa.table({f"c{n}": [n] * 1000 for n in range(300)})
    got = same(lakes, [one] * 5, "union")
    assert got.num_rows == 5000 and got.column_names == one.column_names
    many = pa.table({"n": range(200_000)})
    assert same(lakes, [many, many], "union")["n"].to_pylist() == [*range(200_000)] * 2


# -- lookup ---------------------------------------------------------------------------------------

CODES = pa.table({"cc": ["NL", None, "DE", "NL"], "n": [1, 2, 3, 4]})
NAMES = pa.table({"code": ["DE", "NL", None], "name": ["Germany", "Netherlands", "none"]})
MAPPING = {"NL": "Netherlands", "DE": "Germany"}
FOUND = ["Netherlands", None, "Germany", "Netherlands"]
FROM_TABLE = {"key": "code", "value": "name"}


@pytest.mark.parametrize("args", [{"mapping": MAPPING}, FROM_TABLE])
def test_lookup_gives_each_key_its_value(lakes, args):
    tables: Any = [CODES] if "mapping" in args else [CODES, NAMES]
    got = same(lakes, tables, "lookup", column="cc", **args)
    assert got.to_pydict() == {"cc": FOUND, "n": [1, 2, 3, 4]}
    new = same(lakes, tables, "lookup", column="cc", to="country", **args)
    assert new.to_pydict() == {**CODES.to_pydict(), "country": FOUND}


@pytest.mark.parametrize("args", [{"mapping": MAPPING}, FROM_TABLE])
def test_a_key_that_has_no_entry_fails_the_step_and_is_never_said(lakes, args):
    codes = pa.table({"cc": ["NL", SECRET], "n": [1, 2]})
    tables: Any = [codes] if "mapping" in args else [codes, NAMES]
    for error in both_refuse(lakes, tables, "lookup", column="cc", **args):
        assert error.code == "LOOKUP_MISSING"
        assert error.message.endswith(": toft pipeline: a lookup has no entry for a source key")
        assert 'on_missing="null"' in error.hint
    got = same(lakes, tables, "lookup", column="cc", on_missing="null", to="c", **args)
    assert got.column("c").to_pylist() == ["Netherlands", None]


def test_an_entry_whose_value_is_null_is_an_entry(lakes):
    got = same(lakes, CODES, "lookup", column="cc", mapping={"NL": None, "DE": "x"})
    assert got.column("cc").to_pylist() == [None, None, "x", None]


def test_a_key_that_is_in_the_table_twice(lakes):
    """Refused when a row looks it up, even with one value: it is no table of keys."""
    twice = pa.concat_tables([NAMES, NAMES.slice(1, 1)])
    for on_missing in ("error", "null"):
        for error in both_refuse(
            lakes, [CODES, twice], "lookup", column="cc", on_missing=on_missing, **FROM_TABLE
        ):
            assert error.code == "LOOKUP_KEY_TWICE" and "NL" not in error.message + error.hint
    german = CODES.slice(2, 1)
    got = same(lakes, [german, twice], "lookup", column="cc", **FROM_TABLE)
    assert got.column("cc").to_pylist() == ["Germany"]


def test_the_keys_of_a_mapping_are_made_the_column_s_type(lakes):
    table = pa.table(
        {
            "n": [1, 20],
            "price": pa.array([Decimal("1.50"), Decimal("2.00")], pa.decimal128(9, 2)),
            "day": [dt.date(2026, 3, 1), dt.date(2026, 3, 2)],
            "ok": [True, False],
            "rate": [0.1, 2.0],
        }
    )
    for column, mapping in {
        "n": {"1": "a", "20": "b"},
        "price": {"1.5": "a", "2": "b"},
        "day": {"2026-03-01": "a", "2026-03-02": "b"},
        "ok": {"true": "a", "false": "b"},
        "rate": {"0.1": "a", "2": "b"},
    }.items():
        got = same(lakes, table, "lookup", column=column, mapping=mapping, to="x")
        assert got.column("x").to_pylist() == ["a", "b"]


@pytest.mark.parametrize(
    ("column", "mapping", "said"),
    [
        ([1], {"1": "a", "1.5": "b"}, "`mapping`, entry 2: a key is none a BIGINT column can hold"),
        ([1], {SECRET: "b"}, "`mapping`, entry 1: a key is none a BIGINT column can hold"),
        ([1], {str(2**70): "b"}, "`mapping`, entry 1: a key is none a BIGINT column can hold"),
        (
            [0.5],
            {str(2**53 + 1): "b"},
            "`mapping`, entry 1: a key is none a DOUBLE column can hold",
        ),
        ([dt.date(2026, 1, 1)], {SECRET: "b"}, "`mapping`: a key is none a DATE column can hold"),
        (
            [dt.date(2026, 1, 1)],
            {"2026-01-01 1.5": "b", "2026-01-01 10:00": "a"},
            "`mapping`: a key is none a DATE column can hold",
        ),
        (
            pa.array([dt.datetime(2026, 1, 1, 10)], pa.timestamp("us")),
            {"2026-01-01 10:00 PM": "b"},
            "`mapping`: a key is none a TIMESTAMP column can hold",
        ),
    ],
)
def test_a_key_the_column_can_t_hold_is_refused_and_not_said(lakes, column, mapping, said):
    table = pa.table({"k": column})
    for error in both_refuse(lakes, table, "lookup", column="k", mapping=mapping):
        assert error.message.endswith(said) and "1.5" not in error.message + error.hint


def test_two_keys_of_a_mapping_that_are_one_in_the_column(lakes):
    table = pa.table({"k": [1]})
    for error in both_refuse(lakes, table, "lookup", column="k", mapping={"1": "a", "01": "b"}):
        assert error.code == "LOOKUP_KEY_TWICE"
        assert "`mapping`" in error.hint and "dedupe" not in error.hint  # there is no table


@pytest.mark.parametrize(
    ("mapping", "values", "type_"),
    [
        ({"a": 1, "b": 2}, [1, 2], pa.int64()),
        ({"a": 1, "b": 0.5}, [1.0, 0.5], pa.float64()),
        ({"a": True, "b": None}, [True, None], pa.bool_()),
        ({"a": None, "b": None}, [None, None], pa.string()),
    ],
)
def test_the_values_of_a_mapping_have_their_own_type(lakes, mapping, values, type_):
    got = same(lakes, pa.table({"k": ["a", "b"]}), "lookup", column="k", mapping=mapping)
    assert got.column("k").to_pylist() == values and got.schema.field("k").type == type_


def test_lookup_of_no_rows_of_nulls_and_in_no_rows(lakes):
    for keys in (
        CODES.slice(0, 0),
        pa.table({"cc": pa.nulls(2, pa.string())}),
        pa.table({"cc": pa.nulls(2)}),
    ):
        for tables, args in (
            ([keys], {"mapping": MAPPING}),
            ([keys, NAMES.slice(0, 0)], FROM_TABLE),
        ):
            got = same(lakes, tables, "lookup", column="cc", **args)
            assert got.column("cc").to_pylist() == [None] * keys.num_rows


def test_a_mapping_of_many_entries(lakes):
    count = 5000
    mapping = {f"key-{n}": n for n in range(count)}
    table = pa.table({"k": [f"key-{n % count}" for n in range(20_000)], "_row": [0] * 20_000})
    got = same(lakes, table, "lookup", column="k", mapping=mapping)
    assert got.column("k").to_pylist() == [n % count for n in range(20_000)]


@pytest.mark.parametrize(
    ("tables", "args", "said"),
    [
        (1, {"column": "cc"}, "it has nothing to look in"),
        (1, {"column": "cc", "mapping": {}}, "`mapping` has no entry"),
        (1, {"column": "cc", **FROM_TABLE}, "it has no second input to look in"),
        (
            2,
            {"column": "cc", "mapping": MAPPING},
            "it has a `mapping` and a second input to look in",
        ),
        (
            2,
            {"column": "cc", "mapping": MAPPING, "key": "code"},
            "`mapping` goes with no `key` and no `value`",
        ),
        (
            1,
            {"column": "c", "mapping": MAPPING},
            "`column` is none of the first input's",
        ),
        (2, {"column": "cc", "value": "name"}, "`key` is none of the second input's"),
        (
            2,
            {"column": "cc", "key": "code", "value": "nme"},
            "`value` is none of the second input's",
        ),
        (
            1,
            {"column": "cc", "mapping": MAPPING, "to": "N"},
            "`to`: another column has that name already",
        ),
        (1, {"column": "cc", "mapping": MAPPING, "to": " "}, "`to`: no column can be called so"),
        (
            1,
            {"column": "cc", "mapping": {"a": 1, "b": "x"}},
            "the values of `mapping` are not of one kind",
        ),
        (
            1,
            {"column": "cc", "mapping": {"a": 2**70}},
            "`mapping`, entry 1: that number is too large",
        ),
        (
            1,
            {"column": "cc", "mapping": {"a": 0.5, "b": 2**53 + 1}},
            "`mapping`, entry 2: that whole number has too many digits for a DOUBLE",
        ),
    ],
)
def test_a_lookup_is_refused_as_the_pipeline_is_written(lakes, tables, args, said):
    assert all_refuse(lakes, [CODES, NAMES][:tables], "lookup", **args) == said


def test_keys_of_other_types_than_the_table_s_are_refused(lakes):
    tables = [CODES, pa.table({"cc": [1], "name": ["x"]})]
    for error in both_refuse(lakes, tables, "lookup", column="cc", value="name"):
        assert error.message.endswith("`column` compares VARCHAR with BIGINT")
    assert refusal(lambda: lakes.pipeline.lookup(CODES, NAMES, NAMES, column="cc", **FROM_TABLE))


# -- what a run warns of -----------------------------------------------------------------------


def joined(s: Any, how: str, left: list[Any], right: list[Any]) -> Any:
    Numbers.held = (pa.table({"k": left}), pa.table({"k": right}))
    sources = ({"id": f"t{n}", "op": "numbers", "args": {"n": n}, "inputs": []} for n in (1, 2))
    step = {"id": "both", "op": "join", "inputs": ["t1", "t2"], "args": {"on": ["k"], "how": how}}
    try:
        return run(s, *sources, step, ("look", {}))
    finally:
        Numbers.held = ()


def test_a_join_of_keys_that_are_in_both_inputs_twice_is_a_warning(lakes):
    """3 x 3 rows and more than both inputs have. It may be meant, so the run goes on."""
    for how in ("inner", "left", "full"):
        res = joined(lakes, how, [1, 1, 1], [1, 1, 1])
        (warning,) = res.warnings
        assert res.ok and warning.code == "ROWS_MULTIPLIED" and "`on`" in warning.hint
        assert warning.message.startswith("step `both` (join): it made 9 rows of 3 and 3: ")
    for how, left, right in (
        ("inner", [1, 2], [1, 1, 1, 2, 2]),
        ("left", [1, 2, 3], [1, 1, 1, 1]),
        ("full", [1, 2], [3, 4]),
        ("full", [1, 1, 1], [1, 2]),
        ("semi", [1, 1, 1], [1, 1, 1]),
        ("anti", [], []),
    ):
        assert joined(lakes, how, left, right).warnings == ()


def test_a_dry_run_that_cut_the_table_to_look_in_says_so_for_a_missing_key(lakes):
    """A real run finds the key: the dry run must not advise to add it."""
    steps = [
        {"id": "all", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []},
        {"id": "last", "op": "sort", "args": {"by": ["id"], "descending": True}, "inputs": ["all"]},
        {"id": "own", "op": "numbers", "args": {"n": 1}, "inputs": []},
        {
            "id": "found",
            "op": "lookup",
            "inputs": ["own", "last"],
            "args": {"column": "id", "value": "amount", "to": "got"},
        },
        {"id": "seen", "op": "look", "args": {}, "inputs": ["found"]},
    ]
    Numbers.held = (pa.table({"id": [1, 5]}),)
    ok(run(lakes, *steps))
    assert Look.seen[-1].table["got"].to_pylist() == [1.0, 5.0]
    res = run(lakes, *steps, dry_run=True, rows=2)
    assert res.ok, res.errors
    assert Look.seen[-1].table["got"].to_pylist() == [1.0, None]
    warning = next(w for w in res.warnings if w.code == "LOOKUP_MISSING")
    assert (
        warning.message.startswith("step `found` (lookup): ") and "first 2 rows" in warning.message
    )
    assert "reads the whole table" in warning.hint
    Numbers.held = (pa.table({"id": [1, 7]}),)
    refused(run(lakes, *steps), "LOOKUP_MISSING")
    refused(run(lakes, *steps, dry_run=True, rows=100), "LOOKUP_MISSING")
