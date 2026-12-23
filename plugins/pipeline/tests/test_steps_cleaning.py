"""The steps that clean, `trim` to `drop_empty_rows`: each one's exact rows, as a saved step and as
a direct function, and what is refused."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal

import pyarrow as pa
import pytest

from .stepping import SECRET, all_refuse, both_refuse, same

# what Python's `str.strip` takes off: a tab, line breaks, no-break, em and ideographic spaces
WHITE = "\t\r\n \u00a0\u2003\u3000"
TEXTS = pa.table({"n": [1, 2, 3, 4], "a": [f"{WHITE}x y{WHITE}", "", WHITE, None], "b": ["b"] * 4})
SMALL = pa.table({"id": [1, 2, 3], "name": ["ann", None, " "], "amount": [0.5, None, -0.0]})


def test_trim_takes_white_space_of_any_kind_off_both_ends(lakes):
    assert same(lakes, TEXTS, "trim").to_pydict() == {
        "n": [1, 2, 3, 4],
        "a": ["x y", "", "", None],
        "b": ["b"] * 4,
    }
    assert same(lakes, TEXTS, "trim", columns=["b"]).column("a").to_pylist()[0].startswith("\t")


def test_trim_takes_off_what_str_strip_does_and_no_more(lakes):
    """A zero-width space shows as nothing and is no white space, to Python or to toft."""
    chars = [chr(n) for n in range(1, 0x3002) if chr(n).isspace()] + ["\u200b", "\ufeff", "-"]
    table = pa.table({"a": [f"{c}x{c}" for c in chars]})
    want = [f"{c}x{c}".strip() for c in chars]
    assert same(lakes, table, "trim").column("a").to_pylist() == want


def test_blank_to_null_makes_a_text_of_white_space_null_and_leaves_the_others(lakes):
    got = same(lakes, TEXTS, "blank_to_null")
    assert got.column("a").to_pylist() == [f"{WHITE}x y{WHITE}", None, None, None]
    only = pa.table({"a": [""], "b": [""]})
    assert same(lakes, only, "blank_to_null", columns=["b"]).to_pylist() == [{"a": "", "b": None}]


@pytest.mark.parametrize(
    ("case", "texts", "want"),
    [
        ("upper", ["straße", "ÉTÉ", None], ["STRA\u1e9eE", "ÉTÉ", None]),
        ("lower", ["ÉTÉ", "A-B", ""], ["été", "a-b", ""]),
        (
            "title",
            [
                "anna-maria o'NEIL",
                "  two  words ",
                "3RD street",
                "élan VITAL",
                "o’brien.x",
                "",
                None,
            ],
            [
                "Anna-Maria O'neil",
                "  Two  Words ",
                "3rd Street",
                "Élan Vital",
                "O’brien.X",
                "",
                None,
            ],
        ),
    ],
)
def test_standardize_case(lakes, case, texts, want):
    table = pa.table({"a": texts, "_word": ["x"] * len(texts), "Cc": ["Dd"] * len(texts)})
    got = same(lakes, table, "standardize_case", columns=["a"], case=case)
    assert got.column("a").to_pylist() == want
    assert got.column("Cc").to_pylist() == ["Dd"] * len(texts)


def test_fill_null_keeps_the_column_s_type(lakes):
    table = pa.table(
        {
            "small": pa.array([1, None], pa.int16()),
            "price": pa.array([Decimal("1.10"), None], pa.decimal128(9, 2)),
            "rate": [0.5, None],
            "ok": [True, None],
            "name": ["x", None],
            "day": [dt.date(2026, 3, 1), None],
            "at": pa.array([None, dt.datetime(2026, 1, 2)], pa.timestamp("ns")),
            "left": [None, 5],
        }
    )
    values = {
        "small": 7, "price": 2.5, "rate": 1, "ok": False, "name": "it's", "day": "2026-04-01",
        "at": "2026-04-01 08:00",
    }  # fmt: skip
    got = same(lakes, table, "fill_null", columns=values)
    assert got.to_pydict() == {
        "small": [1, 7],
        "price": [Decimal("1.10"), Decimal("2.50")],
        "rate": [0.5, 1.0],
        "ok": [True, False],
        "name": ["x", "it's"],
        "day": [dt.date(2026, 3, 1), dt.date(2026, 4, 1)],
        "at": [dt.datetime(2026, 4, 1, 8), dt.datetime(2026, 1, 2)],
        "left": [None, 5],
    }
    assert got.schema.field("small").type == pa.int16()
    assert got.schema.field("price").type == pa.decimal128(9, 2)


@pytest.mark.parametrize(
    ("value", "want"), [("x", ["x"] * 3), (3, [3] * 3), (0.5, [0.5] * 3), (True, [True] * 3)]
)
def test_fill_null_gives_a_column_of_nulls_alone_the_value_s_type(lakes, value, want):
    got = same(lakes, pa.table({"a": pa.nulls(3)}), "fill_null", columns={"a": value})
    assert got.column("a").to_pylist() == want


@pytest.mark.parametrize(
    ("column", "value", "said"),
    [
        (pa.array([1, 2]), "x", "text is no value of a BIGINT column"),
        (pa.array([1, 2]), True, "true or false is no value of a BIGINT column"),
        (pa.array(["a"]), 4111, "a number is no value of a VARCHAR column"),
        (pa.array([True]), 1, "a number is no value of a BOOLEAN column"),
        (pa.array([[1]]), "[4111]", "text is no value of a BIGINT[] column"),
        (pa.array([1], pa.int8()), 4111, "the value is none a TINYINT column can hold"),
        (pa.array([1]), 4111.5, "the value is none a BIGINT column can hold"),
        (
            pa.array([Decimal("1.1")], pa.decimal128(5, 1)),
            4.111,
            "the value is none a DECIMAL(5,1) column can hold",
        ),
        (pa.array([dt.date(2026, 1, 1)]), "4111", "the value is none a DATE column can hold"),
    ],
)
def test_fill_null_refuses_a_value_the_column_can_t_hold_whatever_is_null(
    lakes, column, value, said
):
    """There is no null in these rows: it is refused all the same, not on the day there is one."""
    for error in both_refuse(lakes, pa.table({"a": column}), "fill_null", columns={"a": value}):
        assert error.message.endswith(f"`columns`, `a`: {said}")
        assert error.hint and "4111" not in error.message + error.hint


# -- dedupe ---------------------------------------------------------------------------------------

SEEN = pa.table(
    {
        "k": ["a", "b", "a", None, "b", None, "A"],
        "v": [3, 1, 1, 5, 1, 6, 9],
        "n": [1, 2, 3, 4, 5, 6, 7],
    }
)


@pytest.mark.parametrize(
    ("args", "kept"),
    [
        ({}, [1, 2, 4, 7]),
        ({"order_by": ["v"]}, [2, 3, 4, 7]),  # b's two tie: the one that came in first
        ({"order_by": ["v"], "keep": "last"}, [1, 5, 6, 7]),  # and here the other
        ({"keys": ["k", "v"]}, [1, 2, 3, 4, 6, 7]),
    ],
)
def test_dedupe_keeps_one_row_of_each_key_in_the_order_they_came(lakes, args, kept):
    got = same(lakes, SEEN, "dedupe", **{"keys": ["k"], **args})
    assert got.column("n").to_pylist() == kept
    assert got.column_names == ["k", "v", "n"]


def test_dedupe_takes_a_row_with_no_order_only_when_there_is_no_other(lakes):
    table = pa.table({"k": [1, 1, 1, 2], "v": [None, 5, 4, None], "n": [1, 2, 3, 4]})
    for keep, kept in (("first", [3, 4]), ("last", [2, 4])):
        got = same(lakes, table, "dedupe", keys=["k"], order_by=["v"], keep=keep)
        assert got.column("n").to_pylist() == kept


def test_dedupe_takes_nan_for_nan_and_0_for_minus_0(lakes):
    table = pa.table({"k": [math.nan, 0.0, math.nan, -0.0], "n": [1, 2, 3, 4]})
    got = same(lakes, table, "dedupe", keys=["k"])
    assert got.column("n").to_pylist() == [1, 2] and math.copysign(1, got["k"][1].as_py()) == 1


def test_dedupe_keeps_first_where_a_group_by_would_not_go_in_order(lakes):
    """Many rows on many threads: the row kept is the first, every time."""
    count = 300_000
    table = pa.table(
        {"k": [n % 1000 for n in range(count)], "n": range(count), "_row": [0] * count}
    )
    got = same(lakes, table, "dedupe", keys=["k"])
    assert got.column("n").to_pylist() == list(range(1000)) and got.column_names[2] == "_row"
    last = same(lakes, table, "dedupe", keys=["k"], keep="last", order_by=["n"])
    assert last.column("n").to_pylist() == list(range(count - 1000, count))


def test_keep_last_needs_an_order(lakes):
    said = all_refuse(lakes, SEEN, "dedupe", keys=["k"], keep="last")
    assert said == (
        'keep="last" needs `order_by`: rows have no last one until something orders them'
    )
    for error in both_refuse(lakes, SEEN, "dedupe", keys=["k"], keep="last"):
        assert 'order_by=["updated_at"]' in error.hint


# -- drop_empty_rows ------------------------------------------------------------------------------


def test_drop_empty_rows_drops_those_that_hold_nothing(lakes):
    table = pa.table(
        {
            "n": [None, None, 0, None, None],
            "a": [None, WHITE, None, "x", ""],
            "l": pa.array([None, None, None, None, []], pa.list_(pa.int64())),
        }
    )
    got = same(lakes, table, "drop_empty_rows")
    assert got.to_pydict() == {"n": [0, None, None], "a": [None, "x", ""], "l": [None, None, []]}


# -- all of them ----------------------------------------------------------------------------------

EVERY = [
    ("trim", {}),
    ("blank_to_null", {"columns": ["name"]}),
    ("fill_null", {"columns": {"amount": 0}}),
    ("standardize_case", {"columns": ["name"], "case": "title"}),
    ("dedupe", {"keys": ["name"]}),
    ("dedupe", {"keys": ["name"], "keep": "last", "order_by": ["amount"]}),
    ("drop_empty_rows", {}),
]


@pytest.mark.parametrize(("op", "args"), EVERY)
def test_no_rows_one_row_and_only_nulls(lakes, op, args):
    nulls = pa.table({c: pa.nulls(3, SMALL.schema.field(c).type) for c in SMALL.column_names})
    for table in (SMALL.schema.empty_table(), SMALL.slice(0, 1)):
        assert same(lakes, table, op, **args).num_rows == table.num_rows
    left = {"dedupe": 1, "drop_empty_rows": 0}.get(op, 3)
    assert same(lakes, nulls, op, **args).num_rows == left


@pytest.mark.parametrize(("op", "args"), EVERY)
def test_a_column_of_text_held_as_a_dictionary_is_text(lakes, op, args):
    table = SMALL.set_column(1, "name", SMALL["name"].dictionary_encode())
    got = same(lakes, table, op, **args)
    assert got.schema.field("name").type == pa.string()


@pytest.mark.parametrize(
    ("op", "args", "said"),
    [
        ("trim", {"columns": []}, "`columns` names no column"),
        ("trim", {"columns": ["nam"]}, "column 1 of `columns` is none of its input's"),
        ("blank_to_null", {"columns": ["nam"]}, "column 1 of `columns` is none of its input's"),
        ("fill_null", {"columns": {}}, "`columns` names no column"),
        ("fill_null", {"columns": {"nam": 1}}, "column 1 of `columns` is none of its input's"),
        ("standardize_case", {"columns": [], "case": "upper"}, "`columns` names no column"),
        ("dedupe", {"keys": []}, "`keys` names no column"),
        ("dedupe", {"keys": ["name", SECRET]}, "column 2 of `keys` is none of its input's"),
        (
            "dedupe",
            {"keys": ["name"], "order_by": ["ID"]},
            "column 1 of `order_by` is none of its input's",
        ),
    ],
)
def test_a_bad_arg_is_refused_as_the_pipeline_is_written(lakes, op, args, said):
    assert all_refuse(lakes, SMALL, op, **args) == said


def test_fill_null_takes_no_number_that_json_has_not(lakes):
    direct, _ = both_refuse(lakes, SMALL, "fill_null", columns={"amount": math.inf})
    assert direct.message == "pipeline.fill_null: `columns`, `amount`: that is no finite number"


@pytest.mark.parametrize("op", ["trim", "blank_to_null", "standardize_case"])
def test_a_column_that_is_no_text_is_refused_when_it_is_named(lakes, op):
    args = {
        "columns": ["name", "amount"],
        **({"case": "upper"} if op == "standardize_case" else {}),
    }
    for error in both_refuse(lakes, SMALL, op, **args):
        assert error.message.endswith(
            "column 2 of `columns` holds DOUBLE, and this step works on text"
        )
