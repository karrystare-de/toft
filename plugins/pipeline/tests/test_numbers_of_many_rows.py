"""What the steps work out over many rows is what Python works out of the same rows, in `decimal`
and `fractions`: over hundreds of random small tables for each type of number, with nulls, equal
values and tables of one row. The tables are the groups of one table, so each function runs once."""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Callable, Sequence
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any

import pyarrow as pa
import pytest

from .every_number import DECIMALS, FLOATS, TYPES, held

TABLES = 200
_LARGEST = 10**16  # a value: so no sum of ten has more digits than its type
# the places of an average: ten more than its values, but where 38 digits leave fewer
PLACES = {"d38_10": 20, "d20_19": 29}


def some_tables(name: str, seed: int) -> tuple[pa.Table, list[list[tuple[int, Any]]]]:
    """A table with the rows of `TABLES` small ones, `t` saying whose each is, and those: each its
    rows' `o` with their `x`. The rows of all are mixed, as no step may lean on their order."""
    rng = random.Random(f"{name} {seed}")
    values = [v for v in held(name) if abs(v) < _LARGEST]
    tables = []
    for _ in range(TABLES):
        few = rng.sample(values, k=min(3, len(values)))  # so that some are equal
        size = rng.choice([1, 1, 2, 3, 4, 7, 10])
        tables.append(
            [
                (rng.randint(1, 4), None if rng.random() < 0.2 else rng.choice([*few, *values]))
                for _ in range(size)
            ]
        )
    places = [t for t, rows in enumerate(tables) for _ in rows]
    rng.shuffle(places)
    left = [iter(rows) for rows in tables]
    rows = [(t, *next(left[t])) for t in places]
    columns = [list(column) for column in zip(*rows, strict=True)]
    table = pa.table({"t": columns[0], "o": columns[1], "x": pa.array(columns[2], TYPES[name])})
    return table.append_column("id", pa.array(range(len(rows)))), tables


def exact(value: Any) -> Fraction:
    return Fraction(value)


def there(rows: Sequence[tuple[int, Any]]) -> list[Any]:
    return [x for _, x in rows if x is not None]


def rounded(value: Fraction, places: int) -> Decimal:
    """Half away from zero, worked out in whole numbers."""
    scaled = abs(value) * 10**places
    whole = (2 * scaled.numerator + scaled.denominator) // (2 * scaled.denominator)
    with localcontext(prec=60):
        return Decimal(whole if value >= 0 else -whole).scaleb(-places)


def scale(name: str) -> int:
    return TYPES[name].scale if name in DECIMALS else 0


def total(name: str, values: list[Any]) -> Any:
    if not values:
        return None
    return math.fsum(values) if name in FLOATS else sum(map(exact, values))


def mean(name: str, values: list[Any], places: int) -> Any:
    if not values:
        return None
    if name in FLOATS:
        return math.fsum(values) / len(values)
    return rounded(sum(map(exact, values)) / len(values), places)


def middle(name: str, values: list[Any]) -> Any:
    if not values:
        return None
    ordered = sorted(values)
    two = (ordered[(len(ordered) - 1) // 2], ordered[len(ordered) // 2])
    return sum(two) / 2 if name in FLOATS else sum(map(exact, two)) / 2


def product_of(values: list[Any]) -> Fraction | None:
    return math.prod(map(exact, values), start=Fraction(1)) if values else None


def root_of_product(values: list[Any]) -> float | None:
    """The geometric mean of those above 0, in 50 digits."""
    above = [v for v in values if v > 0]
    if not above:
        return None
    with localcontext(prec=50):
        logs = [(Decimal(f.numerator) / f.denominator).ln() for f in map(exact, above)]
        return float((sum(logs) / len(logs)).exp())


def agree(got: Any, want: Any, name: str, of: Sequence[Any], close: float = 0.0) -> bool:
    """Whether two results are one: each digit of an exact number, and a float but for its last
    digits, beside the largest value it was made of."""
    if got is None or want is None:
        return got is want
    if name in FLOATS or close:
        most = max([abs(float(want)), *(0.0 if close else abs(float(v)) for v in of)])
        return abs(float(got) - float(want)) <= (close or 1e-15) * most
    return Fraction(got) == Fraction(want)


@pytest.fixture
def pl(lakes: Any) -> Any:
    return lakes.pipeline


@pytest.mark.parametrize("name", TYPES)
def test_the_aggregates_of_a_group_are_python_s(pl, name):
    table, tables = some_tables(name, 1)
    places = PLACES.get(name, scale(name) + 10)
    works: dict[str, Callable[[list[Any]], Any]] = {
        "sum": lambda v: total(name, v),
        "avg": lambda v: mean(name, v, places),
        "median": lambda v: middle(name, v),
        "min": lambda v: min(v, default=None),
        "max": lambda v: max(v, default=None),
        "count": len,
        "count_distinct": lambda v: len(set(v)),
    }
    agg = {f: f"{f}(x)" for f in works}
    got = pl.group_by(table, keys=["t"], agg=agg | {"rows": "count(*)"}).to_pylist()
    assert [row["t"] for row in got] == [*range(TABLES)]
    for row, rows in zip(got, tables, strict=True):
        values = there(rows)
        assert row["rows"] == len(rows)
        for f, work in works.items():
            assert agree(row[f], work(values), name, values), (f, values, row[f], work(values))


@pytest.mark.parametrize(
    ("digits", "after", "places"),
    [(1, 0, 10), (1, 1, 11), (4, 4, 14), (18, 0, 10), (18, 18, 28), (28, 18, 28), (38, 0, 10)]
    + [(38, 2, 12), (38, 18, 20), (38, 25, 25), (38, 30, 30), (38, 37, 37), (38, 38, 38)],
)
def test_a_mean_is_right_in_a_decimal_of_any_size(pl, digits, after, places):
    """Up to the largest whose mean has room for the places it gets."""
    rng = random.Random(f"{digits} {after}")
    most = min(10 ** (digits - 1), 10 ** (38 - places + after - 1)) - (digits > 1)
    tables = [
        [Decimal(rng.randint(-most, most)).scaleb(-after) for _ in range(rng.randint(1, 9))]
        for _ in range(TABLES)
    ]
    x = pa.array([v for values in tables for v in values], pa.decimal128(digits, after))
    t = [n for n, values in enumerate(tables) for _ in values]
    agg = {"a": "avg(x)", "m": "median(x)", "s": "sum(x)"}
    got = pl.group_by(pa.table({"t": t, "x": x}), keys=["t"], agg=agg)
    assert got.schema.field("a").type == pa.decimal128(38, places) and got.num_rows == TABLES
    for row in got.to_pylist():
        values = tables[row["t"]]
        assert row["s"] == sum(map(exact, values))
        assert row["a"] == mean("", values, places), values
        assert row["m"] == rounded(exact(middle("", values)), min(after + 1, 38)), values


@pytest.mark.parametrize("name", TYPES)
def test_products_and_geometric_means_are_python_s_but_for_their_last_digits(pl, name):
    table, tables = some_tables(name, 2)
    agg = {"product": "product(x)", "geomean": "geomean(x)"}
    got = pl.group_by(table, keys=["t"], agg=agg).to_pylist()
    for row, rows in zip(got, tables, strict=True):
        values = there(rows)
        product, root = product_of(values), root_of_product(values)
        assert agree(row["product"], product, name, values, 1e-14), (values, row, product)
        assert agree(row["geomean"], root, name, values, 1e-13), (values, row, root)


@pytest.mark.parametrize("name", TYPES)
def test_what_a_window_gives_each_row_is_python_s(pl, name):
    table, _ = some_tables(name, 3)
    places = PLACES.get(name, scale(name) + 10)
    outputs = {
        "row_number": "row_number()", "rank": "rank()", "dense_rank": "dense_rank()",
        "lag": "lag(x, 2)", "lead": "lead(x)", "first": "first(x)", "last": "last(x)",
        "cumsum": "cumsum(x)", "cumcount": "cumcount()", "cummin": "cummin(x)",
        "cummax": "cummax(x)", "cumprod": "cumprod(x)", "moving": "moving_avg(x, 3)",
        "median": "median(x)", "sum": "sum(x)",
    }  # fmt: skip
    got = pl.window(table, order_by=["o"], per=["t"], outputs=outputs)
    assert got["id"].to_pylist() == [*range(table.num_rows)]
    in_order = sorted(got.to_pylist(), key=lambda row: (row["t"], row["o"], row["id"]))
    for _, group in itertools.groupby(in_order, key=lambda row: row["t"]):
        rows = list(group)
        xs, days = [row["x"] for row in rows], [row["o"] for row in rows]
        for n, row in enumerate(rows):
            so_far = [x for x in xs[: n + 1] if x is not None]
            last = [x for x in xs[max(0, n - 2) : n + 1] if x is not None]
            every = [x for x in xs if x is not None]
            above = [x for x in so_far if x > 0]
            same = {
                "row_number": n + 1,
                "cumcount": n + 1,
                "rank": days.index(row["o"]) + 1,
                "dense_rank": len(set(days[:n]) | {row["o"]}),
                "lag": xs[n - 2] if n >= 2 else None,
                "lead": xs[n + 1] if n + 1 < len(xs) else None,
                "first": xs[0],
                "last": xs[-1],
                "cummin": min(so_far, default=None),
                "cummax": max(so_far, default=None),
            }
            assert same == {name: row[name] for name in same}, rows
            assert agree(row["cumsum"], total(name, so_far), name, so_far), rows
            assert agree(row["moving"], mean(name, last, places), name, last), rows
            assert agree(row["median"], middle(name, every), name, every), rows
            assert agree(row["sum"], total(name, every), name, every), rows
            assert agree(row["cumprod"], product_of(above), name, above, 1e-14), rows


@pytest.mark.parametrize("name", TYPES)
def test_parts_and_changes_are_python_s(pl, name):
    table, tables = some_tables(name, 4)
    got = pl.ratio_to_total(table, column="x", per=["t"], out="part")
    got = pl.pct_change(got, column="x", order_by=["o", "id"], per=["t"], out="change")
    in_order = sorted(got.to_pylist(), key=lambda row: (row["t"], row["o"], row["id"]))
    for t, group in itertools.groupby(in_order, key=lambda row: row["t"]):
        rows, before = list(group), None
        whole = total(name, there(tables[t]))
        for row in rows:
            x = row["x"]
            part = None if x is None or not whole else float(exact(x) / exact(whole))
            change = (
                float((exact(x) - exact(before)) / exact(before))
                if x is not None and before
                else None
            )
            for value, want in ((row["part"], part), (row["change"], change)):
                assert (value is None) == (want is None), row
                near = 1e-9 if name in FLOATS else 5e-16
                assert want is None or abs(value - want) <= near * abs(want), (row, want)
            before = x


def test_roll_ups_are_the_sums_of_their_rows(pl):
    """Of any three keys, with nulls among them, which are no subtotals."""
    rng = random.Random(88)
    keys = ["a", "b", "c"]
    for cube in (False, True):
        rows = [
            (*(rng.choice([None, 1, 2]) for _ in keys), Decimal(rng.randint(-999, 999)) / 100)
            for _ in range(200)
        ]
        columns = [list(column) for column in zip(*rows, strict=True)]
        table = pa.table(dict(zip([*keys, "x"], columns, strict=True)))
        got = pl.group_by(table, keys=keys, agg={"s": "sum(x)"}, rollup=not cube, cube=cube)
        want = {}
        for level in range(8) if cube else (0, 1, 3, 7):
            for row in rows:
                key = tuple(None if level >> (2 - n) & 1 else row[n] for n in range(3))
                want[level, key] = want.get((level, key), 0) + row[3]
        found = {(r["level"], (r["a"], r["b"], r["c"])): r["s"] for r in got.to_pylist()}
        assert len(found) == got.num_rows and found == want


def test_a_pivot_and_back_are_the_same_rows(pl):
    rng = random.Random(89)
    names = ["a", "B", "Đơn giá", "x y", "2026"]
    rows = {(rng.randint(1, 40), rng.choice(names)): rng.randint(-9, 9) for _ in range(120)}
    table = pa.table(
        {"k": [k for k, _ in rows], "on": [on for _, on in rows], "x": [*rows.values()]}
    )
    wide = pl.pivot(table, on="on", values=names, agg="sum(x)")
    assert wide.column_names == ["k", *names]
    back = pl.unpivot(wide, columns=names, name="on", value="x").to_pylist()
    assert {(r["k"], r["on"]): r["x"] for r in back if r["x"] is not None} == rows
    assert len(back) == len(names) * wide.num_rows
