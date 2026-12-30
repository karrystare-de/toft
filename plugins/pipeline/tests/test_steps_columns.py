"""The steps that work on columns, `select` to `cast`: each one's exact rows, as a saved step and as
a direct function, and what is refused as the pipeline is written."""

from __future__ import annotations

import ast
import datetime as dt
import json
import math
import re
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from .conftest import ok
from .running import Look, chain, run
from .stepping import SECRET, all_refuse, both_refuse, same

SMALL = pa.table({"id": [1, 2], "name": ["Ann", None], "amount": [0.5, 2.0]})
# names a person's file may have, and SQL's own words
ODD = {
    'a "quoted" one': [1],
    "a.dot": [2],
    "two words": [3],
    "a\nline": [4],
    "it's": [5],
    "select": [6],
    "_row": [7],
    "input": [8],
    "Zeile ß": [9],
    "*": [10],
}


def test_select_keeps_the_columns_in_the_order_it_names_them(lakes):
    got = same(lakes, SMALL, "select", columns=["amount", "id"])
    assert got.to_pydict() == {"amount": [0.5, 2.0], "id": [1, 2]}
    assert got.column_names == ["amount", "id"]


def test_drop_keeps_the_others(lakes):
    got = same(lakes, SMALL, "drop", columns=["name"])
    assert got.to_pydict() == {"id": [1, 2], "amount": [0.5, 2.0]}


def test_reorder_puts_those_it_names_first_and_keeps_the_rest(lakes):
    got = same(lakes, SMALL, "reorder", columns=["amount"])
    assert list(got.to_pydict()) == ["amount", "id", "name"]
    assert got.column("name").to_pylist() == ["Ann", None]


def test_rename_takes_the_old_name_first(lakes):
    got = same(lakes, SMALL, "rename", columns={"id": "order_id"})
    assert got.to_pydict() == {"order_id": [1, 2], "name": ["Ann", None], "amount": [0.5, 2.0]}
    assert all_refuse(lakes, SMALL, "rename", columns={"order_id": "id"}) == (
        "column 1 of `columns` is none of its input's"
    )


def test_rename_can_swap_two_names_and_change_a_name_s_case(lakes):
    table = pa.table({"a": [1], "b": [2], "c": [3]})
    assert same(lakes, table, "rename", columns={"a": "b", "b": "a"}).to_pydict() == {
        "b": [1],
        "a": [2],
        "c": [3],
    }
    assert same(lakes, table, "rename", columns={"a": "A"}).column_names == ["A", "b", "c"]
    turned = same(lakes, table, "rename", columns={"a": "b", "b": "c", "c": "a"})
    assert turned.to_pydict() == {"b": [1], "c": [2], "a": [3]}


def test_map_gives_its_columns_and_those_it_keeps(lakes):
    got = same(
        lakes,
        SMALL,
        "map",
        columns={"double": "amount * 2", "who": "coalesce(upper(name), '?')"},
        keep=["id"],
    )
    assert got.to_pydict() == {"id": [1, 2], "double": [1.0, 4.0], "who": ["ANN", "?"]}
    alone = same(lakes, SMALL, "map", columns={"id": "id + 1"})
    assert alone.to_pydict() == {"id": [2, 3]}


def test_add_keeps_every_column_and_puts_the_new_ones_last(lakes):
    got = same(lakes, SMALL, "add", columns={"tax": "amount / 4", "big": "amount > 1"})
    assert got.to_pydict() == {
        "id": [1, 2],
        "name": ["Ann", None],
        "amount": [0.5, 2.0],
        "tax": [0.125, 0.5],
        "big": [False, True],
    }


@pytest.mark.parametrize("op", ["map", "add"])
def test_new_columns_come_in_the_order_of_their_names(lakes, op):
    """A saved document keeps a mapping's names sorted, so they can't come as they were written:
    a run from before the save and one from after it would differ."""
    for names in (["b", "c", "a"], ["a", "b", "c"]):
        got = same(lakes, SMALL, op, columns=dict.fromkeys(names, "id"))
        assert got.column_names[-3:] == ["a", "b", "c"]


@pytest.mark.parametrize(
    "n", [2**63, 12345678901234567890123, 1 - 10**38], ids=["2^63", "23", "38"]
)
def test_a_constant_of_twenty_digits_and_more_keeps_each_of_them(lakes, n):
    """A file has no HUGEINT, as DuckDB reads one, and COPY writes it as a DOUBLE."""
    columns = {"x": str(n), "y": f"id + {n}", "z": f"case(id == 1, {n}, id)"}
    got = same(lakes, SMALL, "add", columns=columns)
    assert got["x"].to_pylist() == [Decimal(n)] * 2 and got["z"][0].as_py() == n
    assert got["y"].to_pylist() == [Decimal(n + 1), Decimal(n + 2)]
    # and a variable's, which a lake then holds
    ok(lakes.dispatch("dataset.write", SMALL, table="sales.small"))
    adds = {"x": ":v", "y": ":v + 1", "small": ":low"}
    steps = (("lake", {"table": "sales.small"}), ("filter", {"expr": "id != :v"}),
             ("add", {"columns": adds}), ("write", {"table": "sales.wide"}))  # fmt: skip
    ok(lakes.dispatch("pipeline.save", document=chain(*steps, vars={"v": n, "low": -(2**63)})))
    ok(lakes.dispatch("pipeline.run", name="p"))
    held = lakes.dispatch("dataset.fetch_all", table="sales.wide").value
    assert held["x"].to_pylist() == [Decimal(n)] * 2 and held["y"][0].as_py() == n + 1
    assert held.schema.field("x").type == pa.decimal128(len(str(abs(n))), 0)
    assert held.schema.field("small").type == pa.int64()


@pytest.mark.parametrize(
    ("n", "type_"),
    [
        (2**63 - 2, pa.int64()), (2**63 - 1, pa.int64()), (2**63, pa.decimal128(19, 0)),
        (1 - 2**63, pa.int64()), (-(2**63), pa.int64()), (-(2**63) - 1, pa.decimal128(19, 0)),
    ],
)  # fmt: skip
def test_the_ends_of_64_bits_as_a_constant_and_as_a_variable(lakes, n, type_):
    got = same(lakes, SMALL, "add", columns={"x": str(n), "y": f"coalesce({n}, id)"})
    assert got.schema.field("x").type == type_ and got["y"].to_pylist() == [n] * 2
    ok(lakes.dispatch("dataset.write", SMALL, table="sales.small"))
    steps = (("lake", {"table": "sales.small"}), ("add", {"columns": {"x": ":v"}}),
             ("write", {"table": "sales.wide"}))  # fmt: skip
    ok(lakes.dispatch("pipeline.save", document=chain(*steps, vars={"v": n})))
    ok(lakes.dispatch("pipeline.run", name="p"))
    held = lakes.dispatch("dataset.fetch_all", table="sales.wide").value
    assert held.schema.field("x").type == type_ and held["x"].to_pylist() == [n] * 2


@pytest.mark.parametrize("mode", ["append", "merge"])
@pytest.mark.parametrize("own", ["99999999999999999999", ":v", "18446744073709551615"])
def test_a_pipeline_with_a_long_constant_goes_on_writing_its_table_of_before(lakes, own, mode):
    """`coalesce` of a BIGINT and 20 digits made a DECIMAL(20,0) all along, exact."""
    before = pa.table({"id": [1], "x": pa.array([Decimal(7)], pa.decimal128(20, 0))})
    ok(lakes.dispatch("dataset.write", before, table="sales.kept"))
    ok(lakes.dispatch("dataset.write", pa.table({"id": [2], "b": [None]}, SPARSE), table="sales.n"))
    keys = {"keys": ["id"]} if mode == "merge" else {}
    made = {"id": "id", "x": f"coalesce(b, {own})"}
    steps = (("lake", {"table": "sales.n"}), ("map", {"columns": made}),
             ("write", {"table": "sales.kept", "mode": mode, **keys}))  # fmt: skip
    ok(
        lakes.dispatch(
            "pipeline.save", document=chain(*steps, vars={"v": 10**19} if ":" in own else {})
        )
    )
    ok(lakes.dispatch("pipeline.run", name="p"))
    held = lakes.dispatch("dataset.fetch_all", table="sales.kept").value.sort_by("id")
    last = 10**19 if ":" in own else int(own)
    assert held["x"].to_pylist() == [Decimal(7), Decimal(last)]


SPARSE = pa.schema([("id", pa.int64()), ("b", pa.int64())])


def test_add_changes_a_column_it_names_where_it_stands(lakes):
    """Each expression reads the columns as they came, not as another entry makes them."""
    got = same(lakes, SMALL, "add", columns={"id": "id * 10", "next": "id + 1"})
    assert got.column_names == ["id", "name", "amount", "next"]
    assert got.column("id").to_pylist() == [10, 20] and got.column("next").to_pylist() == [2, 3]


@pytest.mark.parametrize(
    ("type_", "values", "want", "arrow"),
    [
        ("integer", ["1", " 2 ", None], [1, 2, None], pa.int32()),
        ("bigint", ["9007199254740993", "-1"], [2**53 + 1, -1], pa.int64()),
        ("double", ["0.1", "nan"], [0.1, math.nan], pa.float64()),
        ("decimal(12,2)", ["1.10", "2"], [Decimal("1.10"), Decimal("2.00")], pa.decimal128(12, 2)),
        ("boolean", ["true", "false"], [True, False], pa.bool_()),
        ("date", ["2026-03-01", None], [dt.date(2026, 3, 1), None], pa.date32()),
        ("timestamp", ["2026-03-01 08:00:01"], [dt.datetime(2026, 3, 1, 8, 0, 1)], None),
        ("VARCHAR", [1, None], ["1", None], pa.string()),
        ("integer", [2.5, 3.5, -2.5], [3, 4, -3], pa.int32()),  # rounded, half away from zero
        ("decimal(5,1)", [Decimal("1.25"), Decimal("1.35")], None, None),
    ],
)
def test_cast_gives_the_column_the_type(lakes, type_, values, want, arrow):
    table = pa.table({"n": range(len(values)), "c": pa.array(values)})
    for on_error in ("error", "null"):
        got = same(lakes, table, "cast", columns={"c": type_}, on_error=on_error)
        if want is not None:
            assert repr(got.column("c").to_pylist()) == repr(want)
        else:  # a decimal is rounded away from zero
            assert got.column("c").to_pylist() == [Decimal("1.3"), Decimal("1.4")]
        if arrow is not None:
            assert got.schema.field("c").type == arrow


@pytest.mark.parametrize(
    ("type_", "bad"),
    [("integer", SECRET), ("integer", ""), ("date", "2026-02-30"), ("decimal(4,2)", "123.45"),
     ("integer", 2.0**40), ("bigint", math.nan), ("boolean", "maybe")],
)  # fmt: skip
def test_cast_of_a_value_that_does_not_go(lakes, type_, bad):
    """The step fails, or gives null for that row alone, and says no value."""
    table = pa.table({"n": [1, 2, 3], "c": [None, bad, None]})
    for error in both_refuse(lakes, table, "cast", columns={"c": type_}):
        assert error.code == "CAST_FAILED"
        assert error.message.endswith(f"`columns`, `c`: a value can't be made {type_.upper()}")
        assert (
            'on_error="null"' in error.hint
            and str(bad) not in error.message + error.hint
            or bad == ""
        )
    got = same(lakes, table, "cast", columns={"c": type_}, on_error="null")
    assert got.column("c").to_pylist() == [None, None, None]
    assert got.column("n").to_pylist() == [1, 2, 3]


def test_a_failed_cast_says_how_a_decimal_comma_becomes_a_number(lakes):
    """Half the world writes 409,83: the step that the hint gives is run as it is written."""
    table = pa.table({"amount": ["409,83", None], "due day": ["1,5", "2"]})
    for error in both_refuse(lakes, table, "cast", columns={"amount": "decimal(12,2)"}):
        (step,) = re.findall(r"`add` step in its place: (\{.*\})\.$", error.hint)
    got = same(lakes, table, "add", columns=ast.literal_eval(step))
    assert got["amount"].to_pylist() == [Decimal("409.83"), None]
    for columns in ({"amount": "integer"}, {"due day": "double"}):  # no name an expression can say
        for error in both_refuse(lakes, table, "cast", columns=columns):
            assert "comma" not in error.hint
    numbers = pa.table({"amount": [1234]})  # it has no comma: it is too large
    for error in both_refuse(lakes, numbers, "cast", columns={"amount": "decimal(3,0)"}):
        assert "comma" not in error.hint


MOMENTS = {
    "2026-03-01T23:30:00-05:00": dt.datetime(2026, 3, 2, 4, 30),
    "2026-03-01 23:30:00+0530": dt.datetime(2026, 3, 1, 18),
    "2026-03-01 08:00:00Z": dt.datetime(2026, 3, 1, 8),
    "2026-03-01 08:00:00 America/New_York": dt.datetime(2026, 3, 1, 13),
    "2026-03-01 08:00": dt.datetime(2026, 3, 1, 8),
    " 2026-03-01\t": dt.datetime(2026, 3, 1),
    "2026-03-01 08:00:00.1234567": dt.datetime(2026, 3, 1, 8, 0, 0, 123456),
}


def test_cast_reads_the_whole_of_a_text_as_a_moment(lakes):
    """With its offset, which DuckDB's own cast drops; a day is the moment's in UTC."""
    table = pa.table({"a": [*MOMENTS, None], "b": [*MOMENTS, None]})
    got = same(lakes, table, "cast", columns={"a": "timestamp", "b": "date"})
    assert got["a"].to_pylist() == [*MOMENTS.values(), None]
    assert got["b"].to_pylist() == [*(moment.date() for moment in MOMENTS.values()), None]


@pytest.mark.parametrize("type_", ["timestamp", "date"])
def test_cast_of_a_text_with_more_than_a_moment_in_it_fails(lakes, type_):
    odd = ["2026-03-01 11:30 PM", "2026-03-01 11:30:00 BC", "2026-03-01 11:30 x", "11:30", "x", ""]
    table = pa.table({"a": odd})
    got = same(lakes, table, "cast", columns={"a": type_}, on_error="null")
    assert got["a"].to_pylist() == [None] * len(odd)
    for n in range(len(odd)):
        for error in both_refuse(lakes, table.slice(n, 1), "cast", columns={"a": type_}):
            assert error.code == "CAST_FAILED"


def test_cast_rounds_a_number_the_same_whatever_held_it(lakes):
    """Half away from zero: DuckDB rounds a DOUBLE's half to the even number."""
    halves = ["0.5", "2.5", "-2.5", "3.5", "2.49"]
    table = pa.table(
        {
            "text": halves,
            "double": [float(h) for h in halves],
            "decimal": pa.array([Decimal(h) for h in halves], pa.decimal128(5, 2)),
        }
    )
    got = same(lakes, table, "cast", columns=dict.fromkeys(table.column_names, "integer"))
    assert got.to_pydict() == dict.fromkeys(table.column_names, [1, 3, -3, 4, 2])


def test_cast_takes_a_moment_with_a_time_zone_in_utc(lakes):
    at = dt.datetime(2026, 3, 1, 23, 30, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
    table = pa.table({"at": pa.array([at, None], pa.timestamp("us", tz="America/New_York"))})
    assert same(lakes, table, "cast", columns={"at": "date"})["at"].to_pylist() == [
        dt.date(2026, 3, 2),
        None,
    ]
    moment = same(lakes, table, "cast", columns={"at": "timestamp"})["at"].to_pylist()[0]
    assert moment == dt.datetime(2026, 3, 2, 4, 30)


def test_cast_of_a_type_that_never_goes_names_the_column(lakes):
    table = pa.table({"day": [dt.date(2026, 3, 1)]})
    for on_error in ("error", "null"):
        for error in both_refuse(
            lakes, table, "cast", columns={"day": "double"}, on_error=on_error
        ):
            assert error.message.endswith("`columns`, `day`: DATE can't be made DOUBLE")


@pytest.mark.parametrize("op", ["select", "drop", "reorder", "cast", "rename", "map", "add"])
def test_a_name_with_anything_in_it_is_a_name(lakes, op):
    """A quote, a dot, a space, a line's end, SQL's words, and toft's own helper names."""
    table = pa.table({**ODD, "left": [0]})
    names = list(ODD)
    args: dict[str, Any] = {"columns": names}
    if op == "cast":
        args = {"columns": dict.fromkeys(names, "bigint")}
    elif op == "rename":
        args = {"columns": dict(zip(names, reversed(names), strict=True))}
    elif op in ("map", "add"):
        args = {"columns": {f"{name}+": "left" for name in names}}
    got = same(lakes, table, op, **args)
    assert got.num_rows == 1
    if op == "select":
        assert got.to_pydict() == ODD
    if op == "rename":
        assert got.column_names == [*reversed(names), "left"]


def test_three_hundred_columns(lakes):
    table = pa.table({f"c{n}": [n] for n in range(300)})
    names = [f"c{n}" for n in range(299, -1, -1)]
    assert same(lakes, table, "select", columns=names).column_names == names
    got = same(lakes, table, "add", columns={f"d{n}": f"c{n} + 1" for n in range(300)})
    assert got.num_columns == 600 and got.column("d299").to_pylist() == [300]
    assert "and 280 more." in both_refuse(lakes, table, "drop", columns=["x"])[0].hint


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("select", {"columns": ["name", "id"]}),
        ("drop", {"columns": ["id"]}),
        ("reorder", {"columns": ["name"]}),
        ("rename", {"columns": {"id": "x"}}),
        ("map", {"columns": {"x": "id + 1"}}),
        ("add", {"columns": {"x": "id + 1"}}),
        ("cast", {"columns": {"id": "double"}}),
    ],
)
def test_no_rows_one_row_and_only_nulls(lakes, op, args):
    for table in (
        SMALL.schema.empty_table(),
        SMALL.slice(0, 1),
        pa.table({c: pa.nulls(3, SMALL.schema.field(c).type) for c in SMALL.column_names}),
    ):
        got = same(lakes, table, op, **args)
        assert got.num_rows == table.num_rows


# -- refused as it is written ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("op", "args", "said"),
    [
        ("select", {"columns": []}, "`columns` names no column"),
        ("select", {"columns": ["id", "id"]}, "columns 1 and 2 of `columns` are the same one"),
        ("select", {"columns": ["id", SECRET]}, "column 2 of `columns` is none of its input's"),
        ("select", {"columns": ["ID"]}, "column 1 of `columns` is none of its input's"),
        ("drop", {"columns": ["nam"]}, "column 1 of `columns` is none of its input's"),
        ("drop", {"columns": ["id", "name", "amount"]}, "it drops every column"),
        ("reorder", {"columns": ["nam"]}, "column 1 of `columns` is none of its input's"),
        ("rename", {"columns": {}}, "`columns` names no column"),
        ("rename", {"columns": {"id": " "}}, "`columns`, entry 1: no column can be called so"),
        ("rename", {"columns": {"id": "a\0b"}}, "`columns`, entry 1: no column can be called so"),
        (
            "rename",
            {"columns": {"id": "name"}},
            "`columns`, `id`: another column has that name already",
        ),
        (
            "rename",
            {"columns": {"id": "NAME"}},
            "`columns`, `id`: another column has that name already",
        ),
        (
            "rename",
            {"columns": {"id": "x", "name": "X"}},
            "`columns`, entry 2: `columns`, entry 1 gives a column of the same name",
        ),
        ("map", {"columns": {}}, "`columns` names no column"),
        (
            "map",
            {"columns": {"x": "id"}, "keep": ["nam"]},
            "column 1 of `keep` is none of its input's",
        ),
        (
            "map",
            {"columns": {"id": "id"}, "keep": ["id"]},
            "`columns`, `id`: another column has that name already",
        ),
        (
            "map",
            {"columns": {"x": "id", "X": "id"}},
            "`columns`, entry 2: `columns`, `x` gives a column of the same name",
        ),
        (
            "add",
            {"columns": {"ID": "id"}},
            "`columns`, entry 1: another column has that name already",
        ),
        ("cast", {"columns": {"nam": "date"}}, "column 1 of `columns` is none of its input's"),
        ("cast", {"columns": {"id": "money"}}, "`columns`, `id`: that is no type a cast makes"),
        (
            "cast",
            {"columns": {"id": "decimal(40,2)"}},
            "`columns`, `id`: that is no type a cast makes",
        ),
    ],
)
def test_a_bad_arg_is_refused_as_the_pipeline_is_written(lakes, op, args, said):
    assert all_refuse(lakes, SMALL, op, **args) == said


def test_a_close_column_and_the_columns_there_are_stand_in_the_hint(lakes):
    direct, ran = both_refuse(lakes, SMALL, "select", columns=["nmae"])
    for error in (direct, ran):
        assert "Did you mean `name`? Its input's columns are amount, id, name." in error.hint
    assert "Did you mean `id`?" in both_refuse(lakes, SMALL, "drop", columns=["ID"])[0].hint


def test_an_expression_s_place_is_said(lakes):
    for op in ("map", "add"):
        for error in both_refuse(lakes, SMALL, op, columns={"x": "id", "total": "nmae"}):
            assert "`columns`, `total`: " in error.message and "name" in error.hint
        table = pa.table({"a": [SECRET, "1"]})
        for error in both_refuse(lakes, table, op, columns={"x": "cast(a, 'bigint') / 0.0"}):
            assert "`columns`, `x`: " in error.message


# -- values from outside the document ----------------------------------------------------------


def test_a_calculation_takes_values_of_the_lookups_plugin_and_variables(lakes):
    """In several columns of one step, each of which may name the same one."""
    ok(lakes.dispatch("lookups.set", name="vat_rate", data=0.25))
    ok(lakes.dispatch("lookups.set", name="unit", data=SECRET))
    columns = {
        "vat": "amount * lookup('vat_rate')",
        "gross": "amount * (1 + lookup('vat_rate')) + :fee",
        "unit": "lookup('unit')",
        "kept": "case(amount > :fee, 'yes', 'no')",
    }
    taxed = {"id": "taxed", "op": "add", "args": {"columns": columns}}
    kept = ("filter", {"expr": "gross / lookup('vat_rate') > 8 and kept == 'yes'"})
    source = ("lake", {"table": "sales.orders"})
    res = run(lakes, source, taxed, kept, ("look", {}), vars={"fee": 0.5})
    ok(res)
    found = Look.seen[-1].table.select(["id", "vat", "gross", "unit"]).to_pylist()
    assert found[0] == {"id": 2, "vat": 0.5, "gross": 3.0, "unit": SECRET} and len(found) == 4
    assert SECRET not in json.dumps(res.to_dict())
