"""`x in :list` finds the values that are `x`, whatever the two types are: DuckDB's own `IN` over a
subquery takes one type for both sides first, and rounds what does not fit it.

The two sides are of every type of number a column has. What they are is worked out by Python's
own numbers, which are exact."""

from __future__ import annotations

import math
import struct
import time
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from .conftest import refused
from .running import Look, Numbers, run

D = Decimal
WHOLE = {
    "i8": pa.int8(), "i16": pa.int16(), "i32": pa.int32(), "i64": pa.int64(),
    "u8": pa.uint8(), "u16": pa.uint16(), "u32": pa.uint32(), "u64": pa.uint64(),
}  # fmt: skip
DECIMALS = {f"d{p}_{s}": pa.decimal128(p, s) for p, s in [(4, 2), (12, 4), (38, 0), (38, 2)]}
DECIMALS |= {"d38_10": pa.decimal128(38, 10), "d20_19": pa.decimal128(20, 19)}
FLOATS = {"f32": pa.float32(), "f64": pa.float64()}
TYPES = {**WHOLE, **DECIMALS, **FLOATS}
# each is close to another one, or at an end of a type
EXACT = [
    0, 1, 2, -1, 7, 20, 99, 100, 127, 255, 32767, 2**24, 2**24 + 1, 2**31, 2**53 - 1, 2**53,
    2**53 + 1, 10**15, 10**16 + 2, 2**63 - 1, -(2**63), 2**63, 2**64 - 1, 2**70, 10**22, 10**23,
    int(1e23), 10**36, int(1e36), 10**38 - 1, D("0.5"), D("1.24"), D("1.235"), D("1.2351"),
    D("19.99"), D("0.1"), D("0.10000000001"), D("123456789.123"), D("1000000000000000.5"),
    D("1.0000000000000000001"), D("0.0000000001"),
]  # fmt: skip
CLOSE = [math.nextafter(1.24, 2), math.nextafter(0.1, 1), 0.1 + 0.2, 1e300, -0.0]


def f32(value: float) -> float:
    return struct.unpack("f", struct.pack("f", value))[0]


def held(name: str) -> list[Any]:
    """The values above that a column of the type holds as they are; for a float, the ones closest
    to them."""
    if name == "f64":
        return [*dict.fromkeys(float(v) for v in EXACT), *CLOSE]
    if name == "f32":
        return list(dict.fromkeys(f32(float(v)) for v in EXACT))
    if name in WHOLE:
        type_ = WHOLE[name]
        top = 2 ** (type_.bit_width - (name[0] == "i"))
        return [
            v for v in EXACT if isinstance(v, int) and (-top if name[0] == "i" else 0) <= v < top
        ]
    type_ = DECIMALS[name]
    most = 10 ** (type_.precision - type_.scale)
    kept = (D(v) for v in EXACT if abs(v) < most)
    return [v for v in kept if -v.as_tuple().exponent <= type_.scale]


def as_written(value: float, name: str) -> Decimal | int:
    """The exact number a float is taken for: a whole one is itself, another what it is written as,
    `19.99`."""
    if value == math.trunc(value):
        return int(value)
    if name == "f64":
        return D(repr(value))
    return next(D(text) for n in range(1, 10) if f32(float(text := f"{value:.{n}g}")) == value)


def same(x: Any, of: str, v: Any, of_v: str) -> bool:
    if of in FLOATS and of_v in FLOATS:
        return x == v
    x = as_written(x, of) if of in FLOATS else x
    return x == (as_written(v, of_v) if of_v in FLOATS else v)


def found(x: Any, of: str, values: list[Any], of_v: str) -> bool | None:
    """SQL's `x in values`: null when that can't be told, for a null in either."""
    if not values:
        return False
    if x is None:
        return None
    if any(v is not None and same(x, of, v, of_v) for v in values):
        return True
    return None if None in values else False


def table(columns: dict[str, list[Any]]) -> pa.Table:
    """A column of each type, a null at its end, as long as the longest."""
    rows = max(map(len, columns.values())) + 1
    arrays = {
        name: pa.array(values + [None] * (rows - len(values)), TYPES[name])
        for name, values in columns.items()
    }
    return pa.table({"id": pa.array(range(rows), pa.int64()), **arrays})


def seen(s: Any, tables: tuple[pa.Table, ...], *steps: Any, **vars: Any) -> list[dict[str, Any]]:
    """The rows a run ends with, its first steps `t1`, `t2` over `tables`."""
    Numbers.held = tables
    first = [
        {"id": f"t{n}", "op": "numbers", "args": {"n": n}, "inputs": []}
        for n in range(1, len(tables) + 1)
    ]
    try:
        run(s, *first, *steps, ("look", {}), vars=vars).raise_for_error()
    finally:
        Numbers.held = ()
    return Look.seen[-1].rows


def step(id: str, op: str, args: dict[str, Any], *inputs: str) -> dict[str, Any]:
    return {"id": id, "op": op, "args": args, "inputs": list(inputs)}


@pytest.mark.parametrize("of_list", TYPES)
def test_each_type_of_number_finds_what_is_the_same_number(lakes, of_list):
    every = {name: held(name) for name in TYPES}
    some = every[of_list][::2]
    # as an expression, and in a person's own SQL, where a DECIMAL is a HUGEINT too
    named = {f"e_{name}": f"{name} in :few" for name in TYPES}
    huge = "CAST(CASE WHEN abs(d38_0) < 1e37 THEN d38_0 END AS HUGEINT)"
    query = "SELECT id, " + ", ".join(
        f"{sql} {how}IN :few AS {'n' if how else 'i'}_{name}"
        for name, sql in [*((name, name) for name in TYPES), ("huge", huge)]
        for how in ("", "NOT ")
    )
    query += " FROM input"
    tables = (table(every), pa.table({"v": pa.array(some, TYPES[of_list])}))
    rows = seen(
        lakes,
        tables,
        step("few", "slice", {"name": "few", "columns": ["v"], "distinct": False}, "t2"),
        step("said", "add", {"columns": named}, "t1"),
        step("asked", "sql", {"query": query}, "t1"),
        step("all", "sql", {"query": "SELECT * FROM asked JOIN said USING (id) ORDER BY id"},
             "asked", "said"),
    )  # fmt: skip
    wrong = []
    for name in (*TYPES, "huge"):
        values = every["d38_0" if name == "huge" else name]
        for row in rows:
            x = values[row["id"]] if row["id"] < len(values) else None
            if name == "huge" and x is not None and abs(x) >= 10**37:
                x = None
            want = found(x, "d38_0" if name == "huge" else name, some, of_list)
            got = [row[f"i_{name}"], None if row[f"n_{name}"] is None else not row[f"n_{name}"]]
            got += [row[f"e_{name}"]] if name != "huge" else []
            wrong += [(name, x, want, got)] if got != [want] * len(got) else []
    assert wrong == []


@pytest.mark.parametrize(
    ("few", "types"),
    [
        ([2.5], WHOLE),
        ([0.12345678901234568], DECIMALS),
        ([2**70], WHOLE),
        ([D("0.12345678901234567890123456789012345678")], [*WHOLE, *FLOATS, "d4_2", "d38_2"]),
    ],
)
def test_a_list_whose_values_are_all_others_is_no_empty_one(lakes, few, types):
    """A null is in no such list and not in none, as SQL has it: `not in` keeps the rest."""
    every = {name: held(name) for name in types}
    columns = {name: f"{name} not in :few" for name in types}
    huge = {"query": "SELECT id, sum(id::HUGEINT) IN :few AS h, "
                     "sum(NULL::HUGEINT) NOT IN :few AS n FROM t1 GROUP BY id"}  # fmt: skip
    rows = seen(lakes, (table(every),), step("m", "map", {"columns": columns}, "t1"), few=few)
    for name, values in every.items():
        nulls = len(rows) - len(values)
        assert [row[name] for row in rows] == [True] * len(values) + [None] * nulls
    rows = seen(lakes, (table(every),), step("m", "sql", huge, "t1"), few=few)
    assert {(row["h"], row["n"]) for row in rows} == {(False, None)}


@pytest.mark.parametrize(
    ("few", "in_", "not_in"),
    [([], [], [0, 1, 2]), ([None], [], []), ([1.25, None], [0], []), ([1.25], [0], [1])],
)
def test_nulls_and_an_empty_list_are_what_sql_has_them_be(lakes, few, in_, not_in):
    rows = pa.table(
        {"id": [0, 1, 2], "a": pa.array([D("1.25"), D("1.26"), None], pa.decimal128(9, 2))}
    )
    for how, want in (("in", in_), ("not in", not_in)):
        kept = seen(lakes, (rows,), step("f", "filter", {"expr": f"a {how} :few"}, "t1"), few=few)
        assert [row["id"] for row in kept] == want


def test_one_list_is_compared_with_columns_of_several_types(lakes):
    """In one query, each as it is; and grouped by a test, which DuckDB knows by its text."""
    rows = pa.table({
        "id": [1, 2, 3, 4],
        "price": pa.array([D("1.2350"), D("2"), D("3.00"), None], pa.decimal128(12, 4)),
        "total": pa.array([D("1.24"), D("2.00"), D("3.50"), D("1")], pa.decimal128(38, 2)),
        "name": ["2", "x", "3.5", None],
    })  # fmt: skip
    query = """
        SELECT id IN :few AS a, count(*) AS n, count(*) FILTER (WHERE price IN :few) AS prices,
               list(id ORDER BY id) FILTER (WHERE total IN :few) AS totals,
               '(SELECT "_list"."v" FROM read_parquet($few) AS "_list")' AS said
        FROM t1 WHERE name NOT IN :no OR name IS NULL
        GROUP BY id IN :few, id IN :no_number ORDER BY a
    """
    got = seen(
        lakes, (rows,), step("q", "sql", {"query": query}, "t1"),
        few=[1.24, 2, 3.5], no=["y"], no_number=[],
    )  # fmt: skip
    said = '(SELECT "_list"."v" FROM read_parquet($few) AS "_list")'
    assert got == [
        {"a": False, "n": 3, "prices": 0, "totals": [1, 3], "said": said},
        {"a": True, "n": 1, "prices": 1, "totals": [2], "said": said},
    ]


def test_a_query_that_is_wrong_says_so_and_not_what_its_lists_are(lakes):
    held_ = {"query": "SELECT id FROM t1 WHERE id IN :few AND nope IN :few"}
    first = {"id": "t1", "op": "numbers", "args": {"n": 3}, "inputs": []}
    error = refused(
        run(lakes, first, step("q", "sql", held_, "t1"), vars={"few": [1]}), "SQL_ERROR"
    )
    assert 'Referenced column "nope" not found' in error.message
    assert "_in0" not in error.message and "STRUCT" not in error.message


def test_a_long_list_beside_another_type_is_read_in_good_time(lakes):
    """A million whole numbers, and prices to look up in them."""
    many = pa.table({"v": pa.array(range(1_000_000), pa.int64())})
    prices = pa.table({"id": range(200_000), "a": pa.array(range(200_000), pa.float64())})
    started = time.perf_counter()
    rows = seen(
        lakes, (prices, many),
        step("few", "slice", {"name": "few", "columns": ["v"]}, "t2"),
        step("f", "filter", {"expr": "a in :few and id < 5"}, "t1"),
    )  # fmt: skip
    assert [row["id"] for row in rows] == [0, 1, 2, 3, 4]
    assert time.perf_counter() - started < 30  # some two seconds alone
