"""Numbers of two types in one expression keep every digit: `coalesce(price, total)` is the number
the column holds, and `n == f` is true for the same number alone. DuckDB makes one type of the two
first, and rounds what doesn't fit it without a word.

What is right is worked out by Python's own numbers, which are exact, for each pair of the types a
column of numbers has."""

from __future__ import annotations

import operator
import time
from datetime import UTC, date, datetime
from typing import Any

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError
from toft.core.rules import compile_rule, evaluate, load_rules

from .every_number import FLOATS, TYPES, D, as_written, f32, held
from .stepping import both_refuse, same
from .test_in_a_list import seen, step

BIG = 2**53 + 1  # the first whole number that no DOUBLE holds
SECRET = 9007199254740993  # it, as an error may never say


def d(precision: int, scale: int, *values: str | None) -> pa.Array:
    return pa.array([None if v is None else D(v) for v in values], pa.decimal128(precision, scale))


def one(**columns: Any) -> pa.Table:
    """A table of one row, or of as many as the columns have."""
    made = {n: v if isinstance(v, pa.Array | list) else [v] for n, v in columns.items()}
    return pa.table(made)


ROW = one(
    price=d(12, 4, "1.2350"),
    total=d(38, 2, "7.50"),
    fine=d(38, 20, "0.07"),
    none4=d(12, 4, None),
    none2=d(38, 2, None),
    n=pa.array([BIG], pa.int64()),
    no_n=pa.array([None], pa.int64()),
    small=pa.array([3], pa.int32()),
    u=pa.array([2**64 - 1], pa.uint64()),
    no_u=pa.array([None], pa.uint64()),
    f=pa.array([0.5], pa.float64()),
    no_f=pa.array([None], pa.float64()),
    f32=pa.array([0.5], pa.float32()),
    no_f32=pa.array([None], pa.float32()),
    code=["1.239"],
    e18=["9e18"],
    e19=["1e19"],
    yes=[True],
    prices=pa.array([[D("1.2350")]], pa.list_(pa.decimal128(12, 4))),
    totals=pa.array([[D("1.24")]], pa.list_(pa.decimal128(38, 2))),
    many=pa.array([[BIG]], pa.list_(pa.int64())),
    few=pa.array([[3]], pa.list_(pa.int64())),
    longs=pa.array([[D(10**35)]], pa.list_(pa.decimal128(38, 2))),
    floats=pa.array([[float(BIG)]], pa.list_(pa.float64())),
)


def worked(s: Any, exprs: list[str], table: pa.Table = ROW) -> dict[str, tuple[Any, pa.DataType]]:
    """What each expression is on the one row, in a direct function and in a run, and its type."""
    got = same(s, table, "map", columns={f"x{n}": expr for n, expr in enumerate(exprs)})
    columns = {expr: got[f"x{n}"] for n, expr in enumerate(exprs)}
    return {expr: (column[0].as_py(), column.type) for expr, column in columns.items()}


# -- one value of several ---------------------------------------------------------------------


ONE_OF = [
    # as DuckDB has it, 1.24
    ("coalesce(price, total)", D("1.2350"), pa.decimal128(38, 4)),
    ("coalesce(none2, price)", D("1.2350"), pa.decimal128(38, 4)),
    ("coalesce(none4, total, price)", D("7.5000"), pa.decimal128(38, 4)),
    ("case(price > 1, price, total)", D("1.2350"), pa.decimal128(38, 4)),
    ("case(price > 9, total, price < 9, price)", D("1.2350"), pa.decimal128(38, 4)),
    ("case(price > 9, total, price)", D("1.2350"), pa.decimal128(38, 4)),
    ("coalesce(none2, price * 1)", D("1.2350"), pa.decimal128(38, 4)),
    ("coalesce(coalesce(none2, price), total)", D("1.2350"), pa.decimal128(38, 4)),
    ("coalesce(none2, 0.125)", D("0.125"), pa.decimal128(38, 3)),
    # a whole number beside a DOUBLE or a FLOAT: a DOUBLE, when it is the same number there
    ("coalesce(no_f, small)", 3.0, pa.float64()),
    ("coalesce(no_f32, small)", 3.0, pa.float64()),
    ("coalesce(no_f, fine)", 0.07, pa.float64()),
    ("coalesce(f, n)", 0.5, pa.float64()),
    ("case(f > 0, f, n)", 0.5, pa.float64()),
    ("coalesce(no_f, no_n, 2)", 2.0, pa.float64()),
    # a UBIGINT beside a signed one has more digits than a DOUBLE, which a file makes of both
    ("coalesce(no_u, n)", D(BIG), pa.decimal128(20, 0)),
    ("coalesce(no_n, u)", D(2**64 - 1), pa.decimal128(20, 0)),
    ("coalesce(no_u, -1)", D(-1), pa.decimal128(20, 0)),
    # the cast that the hint says rounds, as asked for
    ("coalesce(cast(n, 'double'), f)", float(BIG), pa.float64()),
    ("coalesce(cast(price, 'decimal(38,2)'), total)", D("1.24"), pa.decimal128(38, 2)),
    ("nullif(price, total)", D("1.2350"), pa.decimal128(12, 4)),
    ("nullif(n, 9007199254740992e0)", BIG, pa.int64()),
    ("nullif(cast(n, 'double'), n)", float(BIG), pa.float64()),
    ("nullif(n, 9007199254740993)", None, pa.int64()),
    ("nullif(none4, total)", None, pa.decimal128(12, 4)),
    # lists, item by item
    ("concat(prices, prices)", [D("1.2350")] * 2, pa.list_(pa.decimal128(12, 4))),
    ("concat(totals, prices)", [D("1.24"), D("1.2350")], pa.list_(pa.decimal128(38, 4))),
    ("coalesce(prices, totals)", [D("1.2350")], pa.list_(pa.decimal128(38, 4))),
    ("coalesce(few, floats)", [3.0], pa.list_(pa.float64())),
]


def test_one_value_of_several_is_the_number_it_is(lakes):
    got = worked(lakes, [expr for expr, *_ in ONE_OF])
    assert got == {expr: (want, type_) for expr, want, type_ in ONE_OF}


@pytest.mark.parametrize(
    ("expr", "says"),
    [
        ("coalesce(n, f)", ("coalesce", "`n`", "BIGINT", "DOUBLE", "cast(n, 'double')")),
        ("coalesce(no_f, n)", ("coalesce", "`n`", "DOUBLE")),
        ("coalesce(no_f32, n)", ("coalesce", "`n`", "DOUBLE")),
        ("case(f > 0, n, f)", ("case", "`n`", "BIGINT", "DOUBLE", "cast(n, 'double')")),
        ("coalesce(no_f, n + 0)", ("coalesce", "a value", "BIGINT", "cast(x, 'double')")),
        ("coalesce(no_f, 9007199254740993)", ("coalesce", "DOUBLE")),
        ("coalesce(none4, cast('1e36', 'decimal(38,1)'))", ("coalesce", "DECIMAL(38,4)")),
        ("coalesce(none4, '1.23999')", ("coalesce", "a text", "DECIMAL(12,4)")),
        ("coalesce(no_n, '5.7')", ("coalesce", "a text", "BIGINT")),
        ("case(f > 9, total, '1.239')", ("case", "a text", "DECIMAL(38,2)")),
        ("coalesce(many, floats)", ("coalesce", "`many`", "BIGINT[]", "DOUBLE[]")),
        ("concat(floats, many)", ("concat", "`many`", "BIGINT[]", "DOUBLE[]")),
        ("coalesce(longs, prices)", ("coalesce", "`longs`", "DECIMAL(38,2)[]", "DECIMAL(38,4)[]")),
    ],
)
def test_a_value_that_the_one_type_has_not_is_refused_with_the_cast_to_write(lakes, expr, says):
    for error in both_refuse(lakes, ROW, "add", columns={"x": expr}):
        assert error.code == "VALUE_NOT_TAKEN" and error.hint
        assert "`columns`" in error.message and "cast(" in error.hint.lower()
        for words in says:
            assert words in error.message + error.hint
        kept = error.message + error.hint
        assert str(SECRET) not in kept and "1.23" not in kept and "5.7" not in kept


NOTHING_LOST = [
    "coalesce(price, 0)", "coalesce(no_f, 0)", "coalesce(no_f32, 0)", "coalesce(no_f32, 0.1)",
    "coalesce(no_n, 0)", "coalesce(no_u, 0)", "coalesce(no_n, small)", "coalesce(f32, f)",
    "coalesce(price, None)", "coalesce(None, None)", "coalesce(yes, 2)", "coalesce(fine, 5)",
    "coalesce(total, 0)", "coalesce(code, 'none')", "case(yes, 1, 0)", "case(yes, 'a')",
    "case(yes, price, 0)", "case(yes, price)", "price == 1.235", "price > 1", "f > 0.5",
    "n > 5", "n in (1, 2)", "price in (1.235, 2)", "f32 == 0.5", "f32 == f", "code == 'x'",
    "between(price, 1, 2)", "nullif(price, 0)", "nullif(code, '')",
    "list_contains(many, 5)", "list_contains(prices, 1.5)", "contains(code, '2')", "yes == 1",
    "concat(code, 'x')", "concat(price, total)", "coalesce(many, many)", "price < f",
    "small < f", "n <= u", "small in (1, 2.5, 3)", "prices == prices", "yes and f > 0",
]  # fmt: skip


def test_what_loses_nothing_is_duckdb_s_own_as_it_was():
    from toft.core.dsl import to_sql
    from toft_pipeline.types.duckdb import tables

    with tables.opened([ROW], memory_bytes=2**28, threads=1) as db:
        (rows,) = db.inputs
        for expr in NOTHING_LOST:
            assert to_sql(expr, rows.columns, type_of=rows.type_of) == to_sql(expr, rows.columns)


def test_a_null_and_what_is_no_number_stay_what_they_were(lakes):
    table = pa.table({
        "f": pa.array([None, float("nan"), float("inf"), -0.0, 1e300]),
        "n": pa.array([None] * 5, pa.int64()),
        "p": d(38, 20, *[None] * 5),
    })  # fmt: skip
    got = same(lakes, table, "add", columns={"a": "coalesce(n, f)", "b": "coalesce(f, p, n)"})
    for name in "ab":
        first, *rest = got[name].to_pylist()
        assert first is None and [repr(v) for v in rest] == ["nan", "inf", "-0.0", "1e+300"]


def test_only_the_value_that_is_taken_is_worked_out(lakes):
    """What stands after it may fail, or have too many digits for the one type."""
    table = one(a=d(38, 2, "6"), b=d(12, 4, "0"), long=pa.array([BIG], pa.int64()), f=[0.5])
    got = same(
        lakes, table, "add",
        columns={
            "guarded": "case(b != 0, a / b, 0)", "unread": "coalesce(a, a / b, b)",
            "kept": "coalesce(f, long, long + 0)", "other": "case(b == 0, f, long + 1)",
        },
    )  # fmt: skip
    assert got.select(["guarded", "unread", "kept", "other"]).to_pylist() == [
        {"guarded": 0, "unread": 6, "kept": 0.5, "other": 0.5}
    ]


@pytest.mark.parametrize("of", TYPES)
def test_each_type_of_number_is_kept_by_coalesce_or_refused(lakes, of):
    """For each pair of types, each value of the one beside the other: the number itself, or
    VALUE_NOT_TAKEN when a DOUBLE has none like it or a DECIMAL has too few digits."""
    kinds = list(TYPES)
    values = held(of)
    table = pa.table({
        "x": pa.array(values, TYPES[of]),
        **{f"no_{o}": pa.nulls(len(values), TYPES[o]) for o in kinds},
    })  # fmt: skip
    for other in kinds:
        expr = {"y": f"coalesce(no_{other}, x)"}
        try:
            made = lakes.pipeline.map(table, columns=expr)["y"]
        except Exception as error:
            assert error.code == "VALUE_NOT_TAKEN", (of, other)  # type: ignore[attr-defined]
            assert any(not _one_type_has(v, of, other) for v in values), (of, other)
            continue
        assert all(_one_type_has(v, of, other) for v in values), (of, other)
        for x, y in zip(values, made.to_pylist(), strict=True):
            if of == "f32" and other not in FLOATS:  # its fraction is the one it is written as
                x, y = as_written(x, of), as_written(y, "f32" if made.type == TYPES[of] else "f64")
            elif isinstance(y, float) and of not in FLOATS:
                y = as_written(y, "f32" if y == f32(float(x)) else "f64")
            assert x == y, (of, other, x)


def _one_type_has(x: Any, of: str, other: str) -> bool:
    """Whether the one type of `of` and `other` has the number `x` of the type `of`."""
    if of in FLOATS:
        return True
    if other in FLOATS:
        return as_written(float(x), "f64") == x
    whole = 38 - max(_places(of), _places(other))
    return -(10**whole) < x < 10**whole  # abs() of a long Decimal is rounded


def _places(of: str) -> int:
    return TYPES[of].scale if of.startswith("d") else 0


# -- comparisons ------------------------------------------------------------------------------

OPS = {
    "==": operator.eq, "!=": operator.ne, "<": operator.lt,
    "<=": operator.le, ">": operator.gt, ">=": operator.ge,
}  # fmt: skip


def _pair(x: Any, of: str, y: Any, of_y: str) -> tuple[Any, Any]:
    """Two numbers as Python compares them exactly: a FLOAT beside a DOUBLE is what it holds, and
    beside another number what it is written as."""
    if of in FLOATS and of_y in FLOATS:
        return x, y
    return as_written(x, of) if of in FLOATS else x, as_written(y, of_y) if of_y in FLOATS else y


@pytest.mark.parametrize("of", TYPES)
def test_each_pair_of_types_is_compared_as_the_numbers_are(lakes, of):
    values = [*held(of), None]
    others = {name: [*held(name), None] for name in TYPES}
    most = max(map(len, others.values()))
    rows = [(x, n) for x in values for n in range(most)]
    table = pa.table({
        "x": pa.array([x for x, _ in rows], TYPES[of]),
        "z": pa.array([values[n % len(values)] for _, n in rows], TYPES[of]),
        **{
            name: pa.array([ys[n] if n < len(ys) else None for _, n in rows], TYPES[name])
            for name, ys in others.items()
        },
    })  # fmt: skip
    asked = {f"{name} {op}": f"x {op} {name}" for name in others for op in OPS}
    asked |= {f"{name} in": f"x in ({name}, z)" for name in others}
    asked |= {f"{name} not in": f"x not in (z, {name})" for name in others}
    asked |= {f"{name} between": f"between(x, {name}, z)" for name in others}
    asked |= {f"{name} nullif": f"is_null(nullif(x, {name}))" for name in others}
    got = lakes.pipeline.map(table, columns={**asked, "x": "x"}).to_pydict()
    wrong = []
    for name, ys in others.items():
        pairs = [
            None if x is None or n >= len(ys) or ys[n] is None else _pair(x, of, ys[n], name)
            for x, n in rows
        ]
        zs = [values[n % len(values)] for _, n in rows]
        own = [
            None if x is None or z is None else (x, z) for (x, _), z in zip(rows, zs, strict=True)
        ]
        for op, holds in OPS.items():
            want = [None if pair is None else holds(*pair) for pair in pairs]
            wrong += _differ(f"x {op} {name}", rows, want, got[f"{name} {op}"])
        equal = [None if pair is None else pair[0] == pair[1] for pair in pairs]
        same_ = [None if pair is None else pair[0] == pair[1] for pair in own]
        among = [_or(a, b) for a, b in zip(equal, same_, strict=True)]
        wrong += _differ(f"in {name}", rows, among, got[f"{name} in"])
        none = [None if v is None else not v for v in among]
        wrong += _differ(f"not in {name}", rows, none, got[f"{name} not in"])
        low = [None if pair is None else pair[0] >= pair[1] for pair in pairs]
        high = [None if pair is None else pair[0] <= pair[1] for pair in own]
        within = [_and(a, b) for a, b in zip(low, high, strict=True)]
        wrong += _differ(f"between {name}", rows, within, got[f"{name} between"])
        gone = [x is None or e is True for (x, _), e in zip(rows, equal, strict=True)]
        wrong += _differ(f"nullif {name}", rows, gone, got[f"{name} nullif"])
    assert wrong[:5] == []


def _or(a: bool | None, b: bool | None) -> bool | None:
    return True if a or b else None if a is None or b is None else False


def _and(a: bool | None, b: bool | None) -> bool | None:
    return False if a is False or b is False else None if a is None or b is None else True


def _differ(what: str, rows: list[Any], want: list[Any], got: list[Any]) -> list[Any]:
    return [(what, *row, w, g) for row, w, g in zip(rows, want, got, strict=True) if w is not g]


BESIDE = {
    "n == 9007199254740992e0": False,
    "n > 9007199254740992e0": True,
    "n + 0 <= 9007199254740992e0": False,
    "9007199254740992e0 < n": True,
    "n in (1.5, 9007199254740992e0)": False,
    "n not in (9007199254740992e0, 1e300)": True,
    "n in (1e300, 9007199254740993)": True,
    "between(n, 1e0, 9007199254740992e0)": False,
    "between(n + 0, 9007199254740992e0, 1e300)": True,
    "total == 7.5": True,
    "total < cast('1e37', 'decimal(38,0)')": True,
    "price < cast('1e37', 'decimal(38,0)')": True,
    "price == cast('1e37', 'decimal(38,0)')": False,
    "cast('-1e37', 'decimal(38,0)') >= price": False,
    "cast('1e37', 'decimal(38,0)') in (price, 5)": False,
    "between(price, cast('-1e37', 'decimal(38,0)'), 2)": True,
    # a text says a number, and is none that is only close to it
    "price == '1.235'": True,
    "price == ' 1.23500 '": True,
    "price == '1.23499'": False,
    "price != '1.23499'": True,
    "small == '3.2'": False,
    "small in ('3.2', '4')": False,
    "small in ('3', '4')": True,
    "n == '9007199254740993'": True,
    "cast(n, 'double') == '9007199254740993'": False,
    "cast(n, 'double') == '9007199254740992'": True,
    "f == '0.5'": True,
    "f == '5e-1'": True,
    "small == '0x3'": True,
    "small > '2.9999'": True,
    "small >= '3.0000000000000000001'": False,
    "total > '7.499'": True,
    "'7.501' <= total": False,
    "f < '0.50001'": True,
    "code == 1.24": False,
    "code == 1.239": True,
    "code in (1.24, 5)": False,
    "nullif(code, 1.24)": "1.239",
    # in a list
    "list_contains(totals, price)": False,
    "list_contains(prices, 1.235)": True,
    "list_contains(prices, cast('1.235', 'decimal(38,3)'))": True,
    "list_contains(floats, n)": False,
    "list_contains(many, 9007199254740992e0)": False,
    "list_contains(floats, 9007199254740992)": True,
    "list_contains(totals, '1.239')": False,
    "list_contains(totals, '1.240')": True,
    "list_contains(totals, none4)": None,
    "contains(totals, price)": False,
    "contains(floats, n)": False,
    # and lists beside one another
    "prices == totals": False,
    "totals != prices": True,
    "many == floats": False,
    "many in (floats, many)": True,
    "prices < totals": True,
    "prices > totals": False,
    "cast(n, 'double') < '9007199254740993'": True,
    "cast(n, 'double') >= '9007199254740992.5'": False,
    "cast(e18, 'decimal(38,2)') < '9000000000000000000.001'": True,
    "cast(e19, 'decimal(38,2)') > '9999999999999999999.999'": True,
}


def test_a_number_is_itself_beside_any_other(lakes):
    got = worked(lakes, list(BESIDE))
    assert {expr: value for expr, (value, _) in got.items()} == BESIDE


@pytest.mark.parametrize(
    "expr",
    [
        "longs > prices",
        "small > '3.00000000000000000000000000000000001'",
        "floats <= many",
    ],
)
def test_an_order_that_can_t_be_told_is_refused(lakes, expr):
    """A text or a list that is the same as the other but for the digits its type hasn't."""
    for error in both_refuse(lakes, ROW, "filter", expr=expr):
        assert error.code == "VALUE_NOT_TAKEN" and "`expr`" in error.message
        kept = error.message + error.hint
        assert "cast(" in error.hint and str(SECRET) not in kept and "00000" not in kept


def test_the_steps_that_take_an_expression_all_keep_the_digits(lakes):
    table = pa.table({"n": [BIG, BIG - 1, None], "f": [float(BIG)] * 3})
    assert same(lakes, table, "filter", expr="n == f")["n"].to_pylist() == [BIG - 1]
    assert same(lakes, table, "filter", expr="not n == f")["n"].to_pylist() == [BIG]
    assert same(lakes, table, "map", columns={"x": "n > f"})["x"].to_pylist() == [True, False, None]
    assert lakes.pipeline.slice(table, name="a", where="n != f")["n"].to_pylist() == [BIG]
    cut = step("cut", "slice", {"name": "a", "where": "n != f"}, "t1")
    kept = seen(lakes, (table,), cut, step("q", "sql", {"query": "SELECT n FROM a"}, "t1"))
    assert kept == [{"n": BIG}]


def test_a_variable_and_a_lookup_are_compared_as_they_are(lakes):
    """What a slice cut has its column's type, and a value of Python's its own."""
    rows = pa.table({"id": [1, 2], "n": [BIG, BIG - 1], "price": d(12, 4, "1.2350", "1.24")})
    totals = pa.table({"t": d(38, 2, "1.24")})
    kept = seen(
        lakes, (rows, totals),
        step("cut", "slice", {"name": "least", "columns": ["t"], "scalar": True}, "t2"),
        step("m", "add", {"columns": {
            "same": "price == :least", "of": "coalesce(:least, price)", "n_is": "n == :f",
            "text": "price == :said", "held": "coalesce(case(id in :ids, price, :least), 0)",
        }}, "t1"),
        f=float(BIG), said="1.23499", ids=[1],
    )  # fmt: skip
    assert [row["same"] for row in kept] == [False, True]
    assert [row["of"] for row in kept] == [D("1.24")] * 2
    assert [row["n_is"] for row in kept] == [False, True]
    assert [row["text"] for row in kept] == [False, False]
    assert [row["held"] for row in kept] == [D("1.2350"), D("1.24")]


def test_long_and_nested_ones_are_made_and_run_in_time(lakes):
    table = pa.table({
        "a": d(12, 4, *["1.2350"] * 50_000), "b": d(38, 2, *["2"] * 50_000),
        "n": [BIG] * 50_000, "f": [0.5] * 50_000,
    })  # fmt: skip
    started = time.perf_counter()
    nested = "coalesce(" * 30 + "b" + ", a)" * 30
    listed = "n in (" + ", ".join(f"{i}.5e0" for i in range(500)) + ")"
    compared = "case(" * 12 + "n > f" + ", a, b) > f" * 12
    got = lakes.pipeline.map(table, columns={"x": nested, "y": listed, "z": compared})
    assert got["x"][0].as_py() == D("2.0000") and got["y"][0].as_py() is False
    assert time.perf_counter() - started < 20  # some two seconds alone


@pytest.mark.parametrize(
    ("expr", "says"),
    [
        ("coalesce(prices, 1)", ("DECIMAL(12,4)[]", "INTEGER")),
        ("trim(price) == 1", ("trim(DECIMAL(12,4))",)),
        ("coalesce(code, n)", ("VARCHAR", "BIGINT")),
        # numbers that would lose digits, and beside them what goes with no number
        ("coalesce(price, total, day)", ("DECIMAL(38,2)", "DATE")),
        ("coalesce(day, '2.5', n)", ("DATE", "BIGINT")),
        ("list_contains(codes, 5)", ("list_contains",)),
        ("contains(codes, price)", ("contains",)),
        ("list_contains(split(code, '.'), 5)", ("list_contains",)),
        ("list_contains(prices, code)", ("list_contains",)),
    ],
)
def test_an_expression_that_duckdb_refuses_says_what_it_said(lakes, expr, says):
    table = ROW.append_column("codes", pa.array([["5", "7"]]))
    table = table.append_column("day", pa.array([date(2026, 3, 1)]))
    for error in both_refuse(lakes, table, "add", columns={"x": expr}):
        assert error.code == "SQL_ERROR" and error.hint
        for words in says:
            assert words in error.message


# -- numbers inside others, whole ones in a DOUBLE, and a FLOAT -------------------------------

LONG, POINT = 2**55, 1234567890.12  # 3.602879701896397e+16 as it is written shortest
_ID_K = pa.struct([("id", pa.int64()), ("k", pa.int32())])
_K_ID = pa.struct([("K", pa.int64()), ("Id", pa.float64())])
_NOTE = pa.struct([("id", pa.int64()), ("a note, (b)", pa.string())])
_MAP = pa.map_(pa.string(), pa.decimal128(38, 10))
INSIDE = one(
    a=pa.array([[D("1234567890.12"), None]], pa.list_(pa.decimal128(38, 10))),
    b=pa.array([[POINT, None]], pa.list_(pa.float64())),
    no_b=pa.array([None], pa.list_(pa.float64())),
    tenth=pa.array([[D("0.1")]], pa.list_(pa.decimal128(12, 4))),
    tenth32=pa.array([[0.1]], pa.list_(pa.float32())),
    deep=pa.array(
        [[[{"x": D("0.07")}]]], pa.list_(pa.list_(pa.struct([("x", pa.decimal128(38, 20))])))
    ),
    deep64=pa.array([[[{"x": 0.07}]]], pa.list_(pa.list_(pa.struct([("x", pa.float64())])))),
    s=pa.array([{"id": BIG, "k": 1}], _ID_K),
    no_s=pa.array([None], _ID_K),
    small=pa.array([{"id": 5, "k": 1}], _ID_K),
    r=pa.array([{"K": 1, "Id": float(BIG)}], _K_ID),
    no_r=pa.array([None], _K_ID),
    five=pa.array([{"K": 1, "Id": 5.0}], _K_ID),
    note=pa.array([{"id": BIG, "a note, (b)": 'it"s'}], _NOTE),
    m=pa.array([[("a", D("1234567890.12"))]], _MAP),
    m64=pa.array([[("a", POINT)]], pa.map_(pa.string(), pa.float64())),
    keys=pa.array([[(BIG, 1), (BIG - 1, 2)]], pa.map_(pa.int64(), pa.int32())),
    keys64=pa.array([[(float(BIG), 1)]], pa.map_(pa.float64(), pa.int32())),
    maps=pa.array([[[("a", D("1234567890.12"))]]], pa.list_(_MAP)),
    maps64=pa.array([[[("a", POINT)]]], pa.list_(pa.map_(pa.string(), pa.float64()))),
    wide=pa.array([[D(10**35)]], pa.list_(pa.decimal128(38, 2))),
    no_fine=pa.array([None], pa.list_(pa.decimal128(12, 4))),
    ul=pa.array([[BIG]], pa.list_(pa.uint64())),
    nl=pa.array([[-BIG]], pa.list_(pa.int64())),
    n=pa.array([BIG], pa.int64()),
    u=pa.array([1], pa.uint64()),
    f=[float(LONG)],
    no_f=pa.array([None], pa.float64()),
    huge=[1e23],
    f32=pa.array([19.99], pa.float32()),
    no_f32=pa.array([None], pa.float32()),
    k=pa.array([5], pa.int32()),
    text=[str(LONG)],
)
INSIDE_ARE = {
    # the same number in a decimal and in a DOUBLE, in a list, a struct or a map
    "a == b": True,
    "a != b": False,
    "a <= b": True,
    "nullif(a, b)": None,
    "a in (b, tenth)": True,
    "coalesce(no_b, a)": [POINT, None],
    "concat(b, a)": [POINT, None, POINT, None],
    "tenth == tenth32": True,
    "concat(tenth, tenth32)": [0.1, 0.1],
    "deep == deep64": True,
    "coalesce(deep, deep64)": [[{"x": 0.07}]],
    "m == m64": True,
    "case(k > 5, m64, m)": [("a", POINT)],
    "keys == keys64": False,
    "maps == maps64": True,
    # a struct's fields go by their names, in any order and case
    "s == r": False,
    "no_s == r": None,
    # a null is not told from a number that the one type has not
    "s == no_r": None,
    "not (s == no_r)": None,
    "s != no_r": None,
    "wide < no_fine": None,
    "wide in (no_fine, no_fine)": None,
    "small == five": True,
    "coalesce(no_r, small)": {"K": 1, "Id": 5.0},
    "coalesce(no_s, five)": {"id": 5.0, "k": 1},
    "note == r": False,
    # a file has no HUGEINT: DuckDB writes one as a DOUBLE
    "concat(ul, nl)": [D(BIG), D(-BIG)],
    "coalesce(n, 99999999999999999999)": D(BIG),
    "coalesce(u + k, 0)": D(6),
    "coalesce(n + u + u, u)": D(BIG + 2),
    # a whole DOUBLE is the number it is, and the one it is written as
    "f == '36028797018963968'": True,
    "f == '3.602879701896397e+16'": True,
    "f == '36028797018963969'": False,
    "f < '36028797018963969'": True,
    "f == text": True,
    "f in ('1', '36028797018963968')": True,
    "coalesce(no_f, '36028797018963968')": float(LONG),
    "huge == '99999999999999991611392'": True,
    "huge == '1e23'": True,
    # a FLOAT that becomes a DOUBLE is the number it is written as
    "coalesce(f32, k)": 19.99,
    "coalesce(f32, k) == 19.99": True,
    "case(k > 5, k, f32)": 19.99,
}


def test_numbers_inside_others_are_the_numbers_they_are(lakes):
    got = worked(lakes, list(INSIDE_ARE), INSIDE)
    assert {expr: value for expr, (value, _) in got.items()} == INSIDE_ARE


@pytest.mark.parametrize(
    ("expr", "says"),
    [
        ("coalesce(s, r)", ("`s` (STRUCT)", "their one type", "decimal(38,6)")),
        ("coalesce(no_r, note)", ("`note` (STRUCT)", "their one type")),
        ("coalesce(keys, keys64)", ("`keys` (MAP)", "their one type")),
        # the cast to write is one that `cast` knows
        ("case(k > 5, u, '5.7')", ("a text", "UBIGINT", "cast(x, 'decimal(38,0)')")),
        ("case(k > 5, k, '5.7')", ("a text", "INTEGER", "cast(x, 'bigint')")),
        ("coalesce(no_f32, '16777217')", ("a text", "FLOAT", "cast(x, 'double')")),
    ],
)
def test_a_refusal_names_what_can_be_written(lakes, expr, says):
    for error in both_refuse(lakes, INSIDE, "add", columns={"x": expr}):
        assert error.code == "VALUE_NOT_TAKEN" and error.hint
        for words in says:
            assert words in error.message + error.hint
        assert "it" + '"s' not in error.message + error.hint


# -- rules ------------------------------------------------------------------------------------


@pytest.fixture
def con(sandboxed):
    sandboxed.execute(f"""
        CREATE VIEW t AS SELECT * FROM (VALUES
            (1, 1.2350::DECIMAL(12,4), 1.24::DECIMAL(38,2), {BIG}::BIGINT, {BIG - 1}::DOUBLE, 'a'),
            (2, 1.2400::DECIMAL(12,4), 1.24::DECIMAL(38,2), {BIG - 1}::BIGINT,
             {BIG - 1}::DOUBLE, 'b'),
            (3, NULL, NULL, NULL, NULL, NULL)
        ) AS rows(id, price, "Total", n, f, word)
    """)
    sandboxed.execute("""
        CREATE VIEW codes AS SELECT * FROM (VALUES
            (1.24::DECIMAL(38,2), 9007199254740992::DOUBLE, 'a'), (NULL, NULL, NULL)
        ) AS codes(total, f, word)
    """)
    return sandboxed


def broken(con: Any, **rule: Any) -> list[int]:
    """The ids of the rows that break the rule."""
    rules = load_rules([rule])
    (verdict,) = evaluate(
        con, "t", rules, datetime.now(UTC), sample=9, views={"sales.codes": "codes"}
    )
    assert verdict.violations == len(verdict.sample)
    return [row["id"] for row in verdict.sample]


@pytest.mark.parametrize(
    ("rule", "ids"),
    [
        # 1.2350 is no 1.24, and 9007199254740993 no 9007199254740992.0
        ({"column": "price", "to": "sales.codes", "to_column": "total"}, [1]),
        ({"column": "PRICE", "to": "sales.codes", "to_column": "TOTAL"}, [1]),
        ({"column": "total", "to": "sales.codes", "to_column": "total"}, []),
        ({"column": "n", "to": "sales.codes", "to_column": "f"}, [1]),
        ({"column": "f", "to": "sales.codes", "to_column": "f"}, []),
        ({"column": "word", "to": "sales.codes", "to_column": "word"}, [2]),
        ({"column": "n", "values": [float(BIG - 1)]}, [1]),
        ({"column": "N", "values": [float(BIG - 1), 5, BIG]}, []),
        ({"column": "n", "values": [BIG - 1, 5]}, [1]),
        ({"column": "f", "values": [BIG]}, [1, 2]),
        ({"column": "price", "values": [1.24, 7]}, [1]),
        ({"column": "price", "values": ["1.2350", "1.23999"]}, [2]),
        ({"column": "f", "values": [str(BIG - 1), "0.1"]}, []),
        ({"column": "f", "values": [str(BIG), "0.1"]}, [1, 2]),
        ({"column": "word", "values": ["a", "b"]}, []),
        ({"column": "n", "max": float(BIG - 1)}, [1]),
        ({"column": "n", "min": float(BIG - 1)}, []),
        ({"column": "f", "min": BIG}, [1, 2]),
        ({"column": "price", "min": 1.235, "max": 1.239}, [2]),
        ({"column": "price", "min": "1.23501", "max": "1.24001"}, [1]),
        ({"column": "word", "min": "b"}, [1]),
        ({"expr": "n == f"}, [1, 3]),
        ({"expr": "price == total"}, [1, 3]),
        ({"expr": "coalesce(price, total) != 1.235"}, [1, 3]),
        ({"expr": "coalesce(price, total, 0) in (1.24, 0)"}, [1]),
    ],
)
def test_a_rule_compares_numbers_as_they_are(con, rule, ids):
    kind = {"to": "relationship", "values": "accepted_values", "expr": "expect"}
    type_ = next((made for key, made in kind.items() if key in rule), "range")
    if "expr" in rule:
        rule = {"expr": rule["expr"].replace("total", "Total")}
    assert sorted(broken(con, type=type_, **rule)) == ids


def test_a_rule_that_would_round_a_number_can_t_run_and_says_what_to_write(con):
    for rule, says in (
        ({"type": "expect", "expr": "coalesce(n, f) > 0"}, ("rule 1 (expect): ", "`n`", "DOUBLE")),
        ({"type": "range", "column": "f", "max": "9007199254740991.99999999999999999999"},
         ("rule 1 (range): ", "a text")),
    ):  # fmt: skip
        with pytest.raises(HandlerError) as e:
            broken(con, **rule)
        assert e.value.code == "VALUE_NOT_TAKEN" and e.value.hint
        assert all(words in e.value.message for words in says)
        assert "9007199" not in e.value.message + e.value.hint


def test_a_rule_of_many_values_is_as_quick_as_one_of_few(sandboxed):
    """Each value is made one of the column's type once, and not beside each row."""
    sandboxed.execute("""
        CREATE VIEW t AS SELECT range AS id, (range % 400 / 4)::DECIMAL(38,2) AS price,
        range % 1500 AS n FROM range(200000)
    """)
    started = time.perf_counter()
    assert broken(sandboxed, type="accepted_values", column="price",
                  values=[n / 4 for n in range(400)] + [0.123]) == []  # fmt: skip
    assert broken(sandboxed, type="accepted_values", column="n",
                  values=[f"{n}.0" for n in range(1500)]) == []  # fmt: skip
    assert time.perf_counter() - started < 10  # some two seconds alone; 35 with a test for each row


def test_a_rule_matches_no_text_with_a_number(con):
    with pytest.raises(HandlerError, match="VARCHAR") as e:
        broken(con, type="relationship", column="word", to="sales.codes", to_column="total")
    assert e.value.code == "INVALID_RULES"


def test_a_rule_that_loses_nothing_runs_the_sql_it_did(con):
    """Bound values are asked for one by one, as a driver of any kind takes them."""
    rules = load_rules([
        {"type": "accepted_values", "column": "word", "values": ["a", "b"]},
        {"type": "range", "column": "price", "min": 0, "max": 5},
        {"type": "relationship", "column": "word", "to": "sales.codes", "to_column": "word"},
        {"type": "expect", "expr": "price > 0 and word != 'x'"},
    ])  # fmt: skip
    columns = {name: type_ for name, type_, *_ in con.execute("DESCRIBE t").fetchall()}
    for rule in rules:
        asked: dict[str, Any] = {"view": "t", "columns": columns, "views": {"sales.codes": "codes"}}
        now = datetime.now(UTC)

        def type_of(sql: str, view: str) -> str:
            return con.execute(f"DESCRIBE SELECT {sql} AS x FROM {view}").fetchall()[0][1]

        assert compile_rule(rule, now, **asked, type_of=type_of) == compile_rule(rule, now, **asked)
