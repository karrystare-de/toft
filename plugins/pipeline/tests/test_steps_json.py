"""The steps for JSON in a text column, `json_explode` and `json_flatten`: each one's exact rows, as
a saved step and as a direct function, and what they say of text they could not read."""

from __future__ import annotations

import hashlib
import json
import re
import warnings
from typing import Any

import pyarrow as pa
import pytest

from .running import Numbers, run
from .stepping import SECRET, all_refuse, both_refuse, same

# `told` reads them
pytestmark = pytest.mark.filterwarnings("ignore:TEXT_NOT_READ", "ignore:TEXT_READ_IN_PART")


def bodies(*texts: str | None) -> pa.Table:
    """Rows with an id, from 1, and each of `texts` in the column `body`."""
    return pa.table({"id": range(1, len(texts) + 1), "body": pa.array(texts, pa.string())})


def rows(table: pa.Table) -> list[tuple]:
    return [tuple(row.values()) for row in table.to_pylist()]


def told(s: Any, table: pa.Table, op: str, **args: Any) -> list[tuple[str, int]]:
    """What a run and a direct function say of the rows of `table` that the step could not read:
    each finding's type and count, once the warnings of both say the same of them."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        getattr(s.pipeline, op)(table, **args)
    Numbers.held = (table,)
    res = run(s, ("numbers", {"n": 1}), {"id": "it", "op": op, "args": args}).raise_for_error()
    direct = [str(one.message) for one in caught]
    assert all(one.filename == __file__ for one in caught)  # it is said of the caller's line
    name = f"step `it` ({op}): "
    assert direct == [
        f"{w.code}: pipeline.{op}: {w.message.removeprefix(name)} (hint: {w.hint})"
        for w in res.warnings
    ]
    assert SECRET not in json.dumps(res.to_dict(), default=str) + "".join(direct)
    found = res.report["steps"][1]["findings"]
    for w in res.warnings:  # a text with nothing at the path was read all the same
        read = "none has anything at `path`" in w.message
        assert w.code == ("TEXT_READ_IN_PART" if read else "TEXT_NOT_READ")
        assert w.message.startswith(name)
    assert len(found) == len(res.warnings) and {one["level"] for one in found} <= {"warn"}
    return [(one["type"], one["violations"]) for one in found]


# -- json_explode -----------------------------------------------------------------------------


def test_json_explode_makes_a_row_of_each_element(lakes):
    table = bodies(
        '{"no": 7, "items": [{"sku": "a", "qty": 2}, {"sku": "b", "qty": 1}]}',
        '{"no": 8, "items": ["plain", 1.5, true, null, [1, 2]]}',
    )
    got = same(lakes, table, "json_explode", column="body", path="$.items")
    assert got.column_names == ["id", "body"] and got.schema.field("body").type == pa.string()
    assert rows(got) == [
        (1, '{"sku":"a","qty":2}'),
        (1, '{"sku":"b","qty":1}'),
        (2, "plain"),
        (2, "1.5"),
        (2, "true"),
        (2, None),
        (2, "[1,2]"),
    ]
    assert told(lakes, table, "json_explode", column="body", path="$.items") == []


def test_json_explode_loses_no_row(lakes):
    """An empty list, a null, nothing at the path and no text at all give a row with a null, as
    `explode` does; so does broken JSON, which is said."""
    texts = ['{"a": []}', '{"a": null}', "{}", "null", None, '{"a": [1]', "", '{"a": [2]}']
    table = bodies(*texts)
    got = same(lakes, table, "json_explode", column="body", path="$.a")
    assert rows(got) == [*((n, None) for n in range(1, 8)), (8, "2")]
    assert told(lakes, table, "json_explode", column="body", path="$.a") == [("valid_json", 2)]
    none = same(lakes, table.slice(0, 0), "json_explode", column="body", path="$.a")
    assert none.num_rows == 0 and none.schema.field("body").type == pa.string()


def test_json_explode_keeps_the_order_of_a_long_list(lakes):
    """Each element stands where the list has it."""
    lists = [[(n * 7919 + i * 104_729) % 100_003 for i in range(5_000)] for n in range(20)]
    table = bodies(*(json.dumps({"a": one}) for one in lists))
    got = same(lakes, table, "json_explode", column="body", path="$.a")
    assert got["body"].to_pylist() == [str(x) for one in lists for x in one]


def test_json_explode_says_what_is_no_list(lakes):
    table = bodies('{"a": {"b": 1}}', '{"a": "' + SECRET + '"}', '{"a": [3]}', '{"a": null}')
    args = {"column": "body", "path": "$.a"}
    assert rows(same(lakes, table, "json_explode", **args)) == [
        (1, None), (2, None), (3, "3"), (4, None),
    ]  # fmt: skip
    assert told(lakes, table, "json_explode", **args) == [("json_list", 2)]


def test_json_explode_says_when_no_row_has_anything_at_the_path(lakes):
    """Most often it is a path with a slip in it."""
    table = bodies('{"items": [1]}', '{"items": [2]}', None)
    args = {"column": "body", "path": "$.itmes"}
    assert rows(same(lakes, table, "json_explode", **args)) == [(1, None), (2, None), (3, None)]
    assert told(lakes, table, "json_explode", **args) == [("json_list", 2)]


def test_json_explode_does_not_choose_between_two_values_of_one_key(lakes):
    table = bodies(
        '{"a": [1], "a": [2]}', '{"b": 1, "b": 2, "a": [3]}', '{"a": [{"c": 1, "c": 2}]}'
    )
    args = {"column": "body", "path": "$.a"}
    assert rows(same(lakes, table, "json_explode", **args)) == [
        (1, None), (2, "3"), (3, '{"c":1,"c":2}'),
    ]  # fmt: skip
    assert told(lakes, table, "json_explode", **args) == [("json_unique_keys", 1)]
    deeper = bodies('{"x": {"a": [1], "a": [2]}}')
    args["path"] = "$.x.a"
    assert rows(same(lakes, deeper, "json_explode", **args)) == [(1, None)]
    assert told(lakes, deeper, "json_explode", **args) == [("json_unique_keys", 1)]


@pytest.mark.parametrize(
    ("path", "document", "elements"),
    [
        ("$", "[1, 2]", ["1", "2"]),
        ("$.a.b", '{"a": {"b": [1]}}', ["1"]),
        ("$.a[1]", '{"a": [[1], [2, 3]]}', ["2", "3"]),
        ("$[0].a", '[{"a": [1]}, {"a": [2]}]', ["1"]),
        ('$."order lines"', '{"order lines": [1]}', ["1"]),
        ('$."a.b"."c\\"d"', '{"a.b": {"c\\"d": [1]}, "a": {"b": [2]}}', ["1"]),
        ('$."a\\\\b"', '{"a\\\\b": [1]}', ["1"]),
        ("$.Đơn", '{"Đơn": [1]}', ["1"]),
        ("$.ĐƠN", '{"Đơn": [1], "ĐƠN": [2]}', ["2"]),
        ('$."0"', '{"0": [1]}', ["1"]),
        ('$."*"', '{"*": [1], "a": [2]}', ["1"]),
        ("$.a-b", '{"a-b": [1]}', ["1"]),
    ],
)
def test_the_paths_json_explode_takes(lakes, path, document, elements):
    got = same(lakes, bodies(document), "json_explode", column="body", path=path)
    assert got["body"].to_pylist() == elements


@pytest.mark.parametrize(
    "path",
    [
        "", "items", "data.items", "/items", "$items", "$.", "$..a", "$.a.", "$.a[*]", "$.*",
        "$.a[-1]", "$.a[]", "$.a[x]", "$.a[1", "$.order lines", '$."a', '$."a"b', '$.""',
        '$."a\\n"', "$.a\0", "$ .a", " $.a", "$.a ", "$.a[?(@.b > 1)]", "$.a[99999999999999999999]",
        "$" + ".a" * 101,
    ],
)  # fmt: skip
def test_another_path_is_refused_as_the_pipeline_is_saved(lakes, path):
    said = all_refuse(lakes, bodies("{}"), "json_explode", column="body", path=path)
    assert said.startswith("`path`")


def test_a_path_is_never_repeated(lakes):
    for error in both_refuse(lakes, bodies("{}"), "json_explode", column="body", path=SECRET):
        assert "$.items" in str(error.hint)


def test_json_is_read_from_text_alone(lakes):
    said = all_refuse(lakes, bodies("{}"), "json_explode", column=SECRET, path="$")
    assert said == "`column` is none of its input's"
    for error in both_refuse(lakes, bodies("{}"), "json_explode", column="id", path="$"):
        assert "`column` holds BIGINT" in error.message


# -- json_flatten -----------------------------------------------------------------------------


def test_json_flatten_adds_a_column_for_each_key(lakes):
    """Of every row's keys, in the order of their names; a key a row has not is null there."""
    table = bodies(
        '{"name": "An", "qty": 2, "paid": true}', '{"qty": 1.5, "note": null, "day": "2026-03-01"}'
    )
    got = same(lakes, table, "json_flatten", column="body")
    assert got.column_names == ["id", "body", "day", "name", "note", "paid", "qty"]
    assert {str(field.type) for field in got.schema} == {"int64", "string"}
    assert [row[2:] for row in rows(got)] == [
        (None, "An", None, "true", "2"),
        ("2026-03-01", None, None, None, "1.5"),
    ]
    assert got.select(["id", "body"]).equals(table)
    assert told(lakes, table, "json_flatten", column="body") == []
    named = same(lakes, table, "json_flatten", column="body", prefix="body_")
    assert named.column_names[2:] == [f"body_{name}" for name in got.column_names[2:]]


def test_json_flatten_goes_as_deep_as_it_is_told(lakes):
    one = '{"no": 1, "customer": {"id": 7, "home": {"city": "Huế", "zip": null}}, "tags": ["a", 1]}'
    table = bodies(one, '{"no": 2, "customer": {"id": 8, "vip": true}}')
    flat = same(lakes, table, "json_flatten", column="body").drop(["id", "body"])
    assert flat.to_pylist() == [
        {
            "customer": '{"id":7,"home":{"city":"Huế","zip":null}}',
            "no": "1",
            "tags": '["a",1]',
        },
        {"customer": '{"id":8,"vip":true}', "no": "2", "tags": None},
    ]
    two = same(lakes, table, "json_flatten", column="body", prefix="", depth=2)
    assert two.drop(["id", "body"]).to_pydict() == {
        "customer.home": ['{"city":"Huế","zip":null}', None],
        "customer.id": ["7", "8"],
        "customer.vip": [None, "true"],
        "no": ["1", "2"],
        "tags": ['["a",1]', None],
    }
    all_ = same(lakes, table, "json_flatten", column="body", prefix="b.", depth=100)
    assert all_.drop(["id", "body"]).to_pydict() == {
        "b.customer.home.city": ["Huế", None],
        "b.customer.home.zip": [None, None],
        "b.customer.id": ["7", "8"],
        "b.customer.vip": [None, "true"],
        "b.no": ["1", "2"],
        "b.tags": ['["a",1]', None],
    }


def test_a_key_that_is_an_object_in_some_rows_loses_no_value(lakes):
    """It has a column of its own for what is no object, and for an empty one. A null makes none."""
    table = bodies('{"c": {"x": 1}}', '{"c": "none"}', '{"c": {}}', '{"c": null}', '{"c": [1]}')
    got = same(lakes, table, "json_flatten", column="body", depth=2).drop(["id", "body"])
    assert got.to_pydict() == {
        "c": [None, "none", "{}", None, "[1]"],
        "c.x": ["1", None, None, None, None],
    }
    objects = same(lakes, table.take([3, 0]), "json_flatten", column="body", depth=2)
    assert objects.drop(["id", "body"]).to_pydict() == {"c.x": [None, "1"]}
    nulls = same(lakes, table.slice(3, 1), "json_flatten", column="body", depth=2)
    assert nulls.drop(["id", "body"]).to_pydict() == {"c": [None]}


def test_json_flatten_goes_on_after_a_row_it_cannot_read(lakes):
    texts = ['{"a": 1', "", None, "null", '[{"b": 1}]', '"' + SECRET + '"', '{"a": 2}']
    table = bodies(*texts, '{"a": 3, "a": 4, "c": 5}', '{"a": {"d": 1, "d": 2}}')
    got = same(lakes, table, "json_flatten", column="body")
    assert got.column_names == ["id", "body", "a"]
    assert got["a"].to_pylist() == [None] * 6 + ["2", None, '{"d":1,"d":2}']
    assert told(lakes, table, "json_flatten", column="body") == [
        ("valid_json", 2), ("json_object", 2), ("json_unique_keys", 1),
    ]  # fmt: skip
    deeper = told(lakes, table, "json_flatten", column="body", depth=2)
    assert deeper[2] == ("json_unique_keys", 2)


@pytest.mark.parametrize(
    ("unread", "depth"),
    [
        ('{"b": 1, "b": 2, "A": 3}', 1),
        ('{"b": 1, "b": 2, "id": 3, "": 4, "a\\u0000": 5}', 1),
        (json.dumps(dict.fromkeys(map(str, range(1001)))).replace('"7"', '"8"'), 1),
        ('{"new": 1, "n": {"b": 1, "b": 2}, "A": {"q": 1}}', 2),
        ('{"n": {"o": {"b": 1, "b": 2}}, "id": 3}', 3),
        ('{"a": 5, "b": 1, "b": 2}', 2),
        (json.dumps({"n": {"b": 1, "B": 2}} | {f"k{n}": {"x": n} for n in range(1001)}), 2),
    ],
)
def test_a_row_that_is_not_read_gives_no_column(lakes, unread, depth):
    """Nor does it refuse the others: its keys are nobody's."""
    unread = unread.replace('"B"', '"b"')
    table = bodies('{"a": {"q": 1}}', unread, '{"a": {"q": 2}}')
    args = {"column": "body", "depth": depth}
    got = same(lakes, table, "json_flatten", **args)
    name = "a" if depth == 1 else "a.q"
    assert got.column_names == ["id", "body", name] and got[name].to_pylist()[1] is None
    assert told(lakes, table, "json_flatten", **args) == [("json_unique_keys", 1)]
    alone = same(lakes, table.slice(1, 1), "json_flatten", **args)
    assert alone.column_names == ["id", "body"]


def test_json_flatten_of_no_key_adds_no_column(lakes):
    for table in (bodies(), bodies(None, None), bodies("{}", "null"), bodies("{", "[1]")):
        assert same(lakes, table, "json_flatten", column="body").equals(table)
    unknown = pa.table({"body": pa.nulls(2)})  # a column whose type nothing says
    assert same(lakes, unknown, "json_flatten", column="body").column_names == ["body"]
    assert same(lakes, unknown, "json_explode", column="body", path="$").num_rows == 2


KEYS = [
    "a b", "a.b", 'a"b', "a\\b", "Đơn giá", "*", "0", "$", "'", "a\nb", "/", "~1", "😀", "x" * 300,
]  # fmt: skip


def test_a_key_of_any_characters_is_a_column_s_name(lakes):
    """As it is, and a column of the input keeps its own, whatever the step calls its helpers."""
    text = json.dumps({key: n for n, key in enumerate(KEYS)}, ensure_ascii=False)
    table = pa.table({"_text": [text, "[7]"], "_item": [1, 2], "_values": [3, 4], "k": [5, 6]})
    got = same(lakes, table, "json_flatten", column="_text")
    assert got.column_names == [*table.column_names, *sorted(KEYS)]
    assert got.slice(0, 1).to_pylist()[0] == table.slice(0, 1).to_pylist()[0] | {
        key: str(n) for n, key in enumerate(KEYS)
    }
    assert got.select(["_item", "_values", "k"]).equals(table.select(["_item", "_values", "k"]))
    nested = bodies(json.dumps({"c": {key: n for n, key in enumerate([*KEYS, ""])}}))
    deep = same(lakes, nested, "json_flatten", column="body", depth=2)
    assert deep.column_names[2:] == sorted(f"c.{key}" for key in [*KEYS, ""])
    assert deep["c."].to_pylist() == [str(len(KEYS))]
    exploded = same(lakes, table, "json_explode", column="_text", path='$."Đơn giá"')
    assert exploded["_text"].to_pylist() == [None, None] and exploded["k"].to_pylist() == [5, 6]


@pytest.mark.parametrize(
    ("texts", "args", "code", "said"),
    [
        (['{"id": 1}'], {}, "DUPLICATE_COLUMNS", "`id`, and there is one"),
        (['{"ID": 1}'], {}, "DUPLICATE_COLUMNS", "`ID`, and there is one"),
        (['{"body": 1}'], {}, "DUPLICATE_COLUMNS", "`body`, and there is one"),
        (['{"a": 1}', '{"A": 1}'], {}, "DUPLICATE_COLUMNS", "`A` and `a`"),
        (['{"a": {"b": 1}, "a.b": 2}'], {"depth": 2}, "DUPLICATE_COLUMNS", "`a.b` and `a.b`"),
        (['{"": 1}'], {}, "COLUMN_NOT_NAMED", "no column can be called so"),
        (['{" ": 1}'], {}, "COLUMN_NOT_NAMED", "no column can be called so"),
        (['{"a\\u0000b": 1}'], {"prefix": "x"}, "COLUMN_NOT_NAMED", "no column can be called so"),
        ([json.dumps({"k" * 1001: 1})], {}, "JSON_TOO_WIDE", "a key of over 1,000 characters"),
        (
            [json.dumps({"k" * 600: {"l" * 600: 1}})],
            {"depth": 2},
            "JSON_TOO_WIDE",
            "make a name of over 1,000 characters",
        ),
        (
            [json.dumps(dict.fromkeys(map(str, range(1001))))],
            {},
            "JSON_TOO_WIDE",
            "over 1,000 keys",
        ),
    ],
)
def test_keys_that_can_be_no_columns_are_refused(lakes, texts, args, code, said):
    table = bodies(*texts)
    for error in both_refuse(lakes, table, "json_flatten", column="body", **args):
        assert error.code == code and said in error.message and error.hint
    prefix = re.search(r'such as "(\w+)"', str(error.hint))
    if prefix and "\\u0000" not in texts[0]:  # the way out that is told is one
        assert same(lakes, table, "json_flatten", column="body", prefix=prefix[1]).num_columns == 3


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({"column": SECRET}, "`column` is none of its input's"),
        ({"column": "body", "depth": 0}, "`depth`"),
        ({"column": "body", "depth": 101}, "`depth`"),
        ({"column": "body", "prefix": "a\0"}, "`prefix`"),
    ],
)
def test_wrong_args_of_json_flatten_are_refused_as_the_pipeline_is_saved(lakes, args, said):
    assert all_refuse(lakes, bodies("{}"), "json_flatten", **args).startswith(said)


TOKEN = "gh" + "p_" + "a1B2" * 9  # no secret: it only has the shape of one


@pytest.mark.parametrize("texts", [[{TOKEN: 1, TOKEN.lower(): 2}], [{"ID": 1, TOKEN: 2}]])
def test_a_key_that_looks_like_a_credential_stands_in_no_message(lakes, texts):
    """A program that puts tokens where names belong finds none of them in its run history."""
    table = bodies(*map(json.dumps, texts)).rename_columns([TOKEN.upper(), "body"])
    for error in both_refuse(lakes, table, "json_flatten", column="body"):
        assert error.code == "DUPLICATE_COLUMNS" and "one with other signs than" in error.message
        assert TOKEN.lower() not in f"{error.message}{error.hint}".lower()


def test_a_thousand_keys_are_columns_and_one_more_is_refused(lakes):
    """In whichever row, and beside rows that hold something else than an object at a place."""
    wide = json.dumps(dict.fromkeys(range(1000), 1))
    more = ["[1]", "5", '{"0": [1]}']
    got = same(lakes, bodies(wide, *more), "json_flatten", column="body")
    assert got.num_columns == 1002 and got["999"].to_pylist() == ["1", None, None, None]
    places = {f"p{n}": {"k": 1} if n % 2 else {} for n in range(700)}
    others = {f"p{n}": 5 for n in range(700)}
    for texts in (
        [wide, *more, '{"new": 1}'],
        [json.dumps(places), json.dumps(others | {f"q{n}": 1 for n in range(301)})],
        [json.dumps({"o": dict.fromkeys(range(1001))}), '{"o": 5}'],
    ):
        for error in both_refuse(lakes, bodies(*texts), "json_flatten", column="body", depth=2):
            assert error.code == "JSON_TOO_WIDE" and "over 1,000 keys" in error.message


@pytest.mark.parametrize(
    ("held", "args", "said", "mended"),
    [
        ({"k" * 999: 1}, {"prefix": "p_"}, "`prefix`", {"prefix": "p"}),
        ({"k" * 600: {"l" * 398: 1}}, {"prefix": "p_", "depth": 2}, "`prefix`", {"prefix": "p"}),
        ({"k" * 600: {"l" * 400: 1}}, {"prefix": "p_", "depth": 2}, "`depth`", {"depth": 1}),
    ],
)
def test_a_name_that_is_too_long_is_told_what_makes_it_so(lakes, held, args, said, mended):
    table = bodies(json.dumps(held))
    for error in both_refuse(lakes, table, "json_flatten", column="body", **args):
        assert error.code == "JSON_TOO_WIDE" and said in str(error.hint)
        assert ("`prefix`" in error.message) == (said == "`prefix`")
    assert same(lakes, table, "json_flatten", column="body", **args | mended).num_columns == 3


def test_each_call_of_a_function_warns_of_its_own_rows(lakes):
    """In a loop too: Python shows a warning once for a line, so the nulls of the second table came
    without a word. What the caller sets for warnings still holds."""
    tables = [bodies('{"a": 1}', "broken"), bodies("broken", '{"a": 2}')]

    def go(op: str, **args: Any) -> list[tuple[str, str, int]]:
        with warnings.catch_warnings(record=True) as seen:
            warnings.resetwarnings()  # Python's own: once for a line
            warnings.filterwarnings("ignore", module="somebody.else")
            for table in tables:
                getattr(lakes.pipeline, op)(table, column="body", **args)
        return [(str(one.message)[:13], one.filename, one.lineno) for one in seen]

    line = go.__code__.co_firstlineno + 5
    assert go("json_flatten") == [("TEXT_NOT_READ", __file__, line)] * 2
    assert go("json_explode", path="$") == [("TEXT_NOT_READ", __file__, line)] * 4
    with warnings.catch_warnings(record=True) as seen:
        warnings.resetwarnings()
        warnings.filterwarnings("ignore", message="TEXT_NOT_READ", module=re.escape(__name__))
        lakes.pipeline.json_flatten(tables[0], column="body")
        assert not seen
        warnings.simplefilter("error")
        with pytest.raises(UserWarning, match="TEXT_NOT_READ"):
            lakes.pipeline.json_flatten(tables[0], column="body")


# -- json_flatten with keys --------------------------------------------------------------------

KEPT = ["no", "customer.id", "customer", '"a.b"', 'customer."home town".zip', "gone.away"]


def test_json_flatten_with_keys_makes_these_columns_whatever_the_rows_hold(lakes):
    """In the order they are given, each value a text with all its digits. A key a row has not is
    null, and so is each of a row that can't be read, which is counted; other keys are left out."""
    table = bodies(
        '{"other": 1, "customer": {"id": 7, "home town": {"zip": 0.12345678901234567890}},"no": 1}',
        '{"no": "A-2", "a.b": true, "a": {"b": "no"}, "customer": "none", "ID": 1}',
        "broken",
        '{"no": 3, "no": 4}',
        "[1]",
        None,
        "{}",
    )
    args = {"column": "body", "keys": KEPT}
    got = same(lakes, table, "json_flatten", **args)
    names = ["no", "customer.id", "customer", "a.b", "customer.home town.zip", "gone.away"]
    assert got.column_names == ["id", "body", *names]
    town = '{"zip":0.12345678901234567890}'
    assert [row[2:] for row in rows(got)] == [
        ("1", "7", f'{{"id":7,"home town":{town}}}', None, "0.12345678901234567890", None),
        ("A-2", None, "none", "true", None, None),
        *[(None,) * 6] * 5,
    ]
    counted = [("valid_json", 1), ("json_object", 1), ("json_unique_keys", 1)]
    assert told(lakes, table, "json_flatten", **args) == counted
    for other in (bodies(), bodies(None), bodies("{", "[]"), bodies('{"new": {"no": 1}}')):
        nothing = same(lakes, other, "json_flatten", **args, prefix="p_")
        assert nothing.column_names == ["id", "body", *(f"p_{name}" for name in names)]
        assert nothing.select(names and nothing.column_names[2:]).to_pylist() == [
            dict.fromkeys(nothing.column_names[2:])
        ] * len(other)


def test_a_key_twice_beside_the_keys_that_are_asked_for_is_a_row_not_read(lakes):
    """In an object that the step looks into, as without `keys`; in another it is not looked for."""
    table = bodies('{"no": 1, "x": 1, "x": 2}', '{"no": 2, "o": {"x": 1, "x": 2}}')
    got = same(lakes, table, "json_flatten", column="body", keys=["no"])
    assert got["no"].to_pylist() == [None, "2"]
    deeper = same(lakes, table, "json_flatten", column="body", keys=["no", "o.y"])
    assert deeper["no"].to_pylist() == [None, None]


@pytest.mark.parametrize(
    ("args", "said"),
    [
        ({"keys": []}, "`keys` names no key"),
        ({"keys": ["no", "x", "no"]}, "`keys`, entry 3: `keys`, entry 1 gives a column"),
        ({"keys": ["no", "NO"]}, "`keys`, entry 2: `keys`, entry 1 gives a column"),
        ({"keys": ["a.b", '"a.b"']}, "`keys`, entry 2: `keys`, entry 1 gives a column"),
        ({"keys": ["no", "id"]}, "`keys`, entry 2: another column has that name already"),
        ({"keys": ["Body"]}, "`keys`, entry 1: another column has that name already"),
        ({"keys": ["y"], "prefix": "bod"}, "`keys`, entry 1: another column has that name already"),
        ({"keys": ["no"], "depth": 2}, "`depth` goes with no `keys`"),
        ({"keys": ["k" * 1001]}, "`keys`, entry 1: the column's name has over 1,000 characters"),
        ({"keys": ["k" * 999], "prefix": "p_"}, "`keys`, entry 1: the column's name has over"),
        ({"keys": [f"k{n}" for n in range(1001)]}, "`keys` has over 1,000 entries"),
        ({"keys": ['" "']}, "`keys`, entry 1: no column can be called so"),
        *(
            ({"keys": ["no", key]}, "`keys`, entry 2 is no key")
            for key in (
                "", ".no", "a.", "a..b", "$.no", "$", "home town", "a[0]", "[0]", "*", "a.*", '""',
                '"a', "a\0", SECRET + "!", ".".join("a" * 101),
            )
        ),
    ],
)  # fmt: skip
def test_keys_that_make_no_columns_are_refused_as_the_pipeline_is_saved(lakes, args, said):
    assert all_refuse(lakes, bodies("{}"), "json_flatten", column="body", **args).startswith(said)


# -- values -----------------------------------------------------------------------------------

NUMBERS = {
    "0": "0", "-1": "-1", "1.0": "1.0", "1.50": "1.5", "0.1": "0.1", "1e2": "100.0",
    "9007199254740993": "9007199254740993",
    "123456789012345678901234567890123456789012": "123456789012345678901234567890123456789012",
    "9007199254740993.0": "9007199254740993.0",
    "19.990000000000000000001": "19.990000000000000000001",
    "-0.3333333333333333333333333333333333333333": "-0.3333333333333333333333333333333333333333",
    "0.30000000000000004": "0.30000000000000004",
    "1.2345678901234567890E-5": "1.2345678901234567890E-5",
    "1e400": "1e400", "-1e-400": "-1e-400", "2.5e+0300": "2.5e+0300",
}  # fmt: skip


def test_no_number_loses_a_digit(lakes):
    """Wherever it stands: a value of its own, in an object or a list that stays JSON, or beside a
    text that looks like one."""
    texts = [json.dumps(f'"{written}", {written}, ') for written in NUMBERS]
    each = list(zip(NUMBERS, texts, strict=True))
    table = bodies(*(f'{{"t": {t}, "n" : {n} , "o": {{"n": {n}, "t": {t}}}}}' for n, t in each))
    got = same(lakes, table, "json_flatten", column="body").to_pydict()
    assert got["n"] == list(NUMBERS.values()) and got["t"] == [json.loads(t) for t in texts]
    kept = zip(NUMBERS.values(), texts, strict=True)
    assert got["o"] == [f'{{"n":{n},"t":{t}}}' for n, t in kept]
    listed = bodies(*(f'{{"l": [{n}, {t}, [{n}]]}}' for n, t in each))
    got = same(lakes, listed, "json_explode", column="body", path="$.l")["body"].to_pylist()
    assert got[::3] == list(NUMBERS.values()) and got[1::3] == [json.loads(t) for t in texts]
    assert got[2::3] == [f"[{n}]" for n in NUMBERS.values()]


def test_each_of_many_long_numbers_in_one_value_keeps_its_digits(lakes):
    one, two = "0.2222222222222222222222", "-3.3333333333333333333333"
    inside = f'{{"a":{one},"b":[{two},{one},{two}],"t":"{one}","c":{two}}}'
    table = bodies(f'{{"o": {inside}, "l": [{inside}, [{one},{two}]]}}')
    got = same(lakes, table, "json_flatten", column="body").to_pylist()[0]
    assert (got["o"], got["l"]) == (inside, f"[{inside},[{one},{two}]]")
    listed = same(lakes, table, "json_explode", column="body", path="$.l")
    assert listed["body"].to_pylist() == [inside, f"[{one},{two}]"]


def test_what_toft_puts_round_a_long_number_can_stand_in_a_text(lakes):
    """So nothing that a row holds is taken for it, beside a long number either."""
    long, held = "0.12345678901234567890", ["\1toft:5", "\1toft:hello", '"\1toft:5"', "\1", "\1\1"]
    held += [hashlib.md5(b"5").hexdigest() + "5"]
    texts = [json.dumps({"v": v, "o": {"v": v}}) for v in held]
    texts += [f'{text[:-1]}, "n": {long}, "l": [{long}]}}' for text in texts]
    got = same(lakes, bodies(*texts), "json_flatten", column="body").to_pydict()
    assert (
        got["v"] == held * 2 and [json.loads(o) for o in got["o"]] == [{"v": v} for v in held] * 2
    )
    assert got["n"] == [None] * len(held) + [long] * len(held)
    assert got["l"] == [None] * len(held) + [f"[{long}]"] * len(held)


HELPERS = ("_whole", "_text", "_mark", "_exact", "_item", "_values", "_opened")


@pytest.mark.parametrize("args", [{}, {"depth": 2}, {"keys": ["n", "o.n"]}, {"path": "$.l"}])
def test_the_names_a_step_uses_inside_can_be_the_input_s(lakes, args):
    """Its own column too, and in another case."""
    long = "0.12345678901234567890"
    text = f'{{"n": {long}, "o": {{"n": {long}}}, "l": [{long}]}}'
    called = [*HELPERS, "_EXACT_2"]
    table = pa.table({"id": [1, 2]} | {name: [text, '{"o": 1}'] for name in called})
    op = "json_explode" if "path" in args else "json_flatten"
    plain = same(lakes, bodies(text, '{"o": 1}'), op, column="body", **args)
    for name in called:
        got = same(lakes, table, op, column=name, **args)
        assert got.column_names[:9] == ["id", *called]
        others = [other for other in called if other != name]
        rows_of = [text] * (got.num_rows - 1) + ['{"o": 1}']
        assert all(got[other].to_pylist() == rows_of for other in others)
        assert got[name].to_pylist() == plain["body"].to_pylist()
        assert got.select(got.column_names[9:]).equals(plain.select(plain.column_names[2:]))


def test_a_text_is_read_as_it_is(lakes):
    texts = {
        "plain": "a",
        "line": "x\ny\t",
        "quote": 'a"b\\',
        "wide": "Đơn 😀",
        "empty": "",
        "nul": "\0",
    }
    got = same(lakes, bodies(json.dumps(texts)), "json_flatten", column="body").to_pylist()[0]
    assert {key: got[key] for key in texts} == texts


def test_what_is_json_and_what_is_not(lakes):
    """As the standard has it: DuckDB takes `NaN`, `Infinity` and a comma after the last too, and a
    cast would make a number of them that is none. In a text they are a text."""
    read = [' {"a": 1}\n', '{"a": "\\ud83d\\ude00"}', '{"a": "NaN, inf,]", "nan": [1, 2], "x": {}}']
    read += ['{"a": "\\"nan,}\\\\"}', '{"a": "info", "b":"b","c":["c","d"]}']
    broken = [
        '{"a": 1,}', '{"a": [1 , ]}', '{"a": [1,\n]}', '{"a": NaN}', '{"a": [-Infinity]}',
        '{"a": "nan", "b": iNf}', '{"a": "x", "b": -nan}', '\ufeff{"a": 1}',
    ]  # fmt: skip
    broken += ['{"a": "\\ud83d"}', "{'a': 1}", '{"a": 1} {"a": 2}', '{"a": 01}', '{"a": "\1"}', "a"]
    table = bodies(*read, *broken)
    got = same(lakes, table, "json_flatten", column="body")["a"].to_pylist()
    assert got == ["1", "😀", "NaN, inf,]", '"nan,}\\', "info"] + [None] * len(broken)
    assert told(lakes, table, "json_flatten", column="body") == [("valid_json", len(broken))]


def test_a_column_of_json_s_own_type_is_read_too(lakes):
    """`to_json` in an `add` step makes one, which is how a list or a struct gets here."""
    table = pa.table({"tags": [["a", "b"], None]})
    made = lakes.pipeline.add(table, {"tags": "to_json(tags)"})
    assert same(lakes, made, "json_explode", column="tags", path="$")["tags"].to_pylist() == [
        "a", "b", None,
    ]  # fmt: skip
    for error in both_refuse(lakes, table, "json_explode", column="tags", path="$"):
        assert "`column` holds VARCHAR[]" in error.message and "to_json(" in str(error.hint)
