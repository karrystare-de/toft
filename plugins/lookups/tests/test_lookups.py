"""The lookups operations through the Dispatcher: set and get a JSON value under a name, list
and search them, remove one, and every refusal. Ported from debox dc3289409f21,
`tests/unit/test_registry.py`, where a lookup was a namespace and a key."""

from __future__ import annotations

import datetime
import json
import sqlite3

import pytest

from toft.core.errors import ErrorCategory
from toft.core.names import SEGMENT_RULE
from toft.core.tenant import TenantContext, toft_home

from .conftest import CURRENCY, ok, put, refused

MARKER = "hunter2-lookups-marker"  # a secret: it must appear nowhere toft writes


def catalog_file():
    return TenantContext.at(toft_home(), "t").catalog_path("lookups")


def value_of(s, name: str):
    return ok(s.dispatch("lookups.get", name=name)).report["value"]


def test_set_then_get_the_readme_example(s):
    out = put(s, "currency", CURRENCY, tags=("fx",), description="ISO 4217 numeric codes")
    assert out.report["changed"] is True and out.metrics == {"changed": 1}
    got = ok(s.dispatch("lookups.get", name="currency")).report
    assert got["value"] == CURRENCY
    assert (got["name"], got["tags"], got["description"]) == (
        "currency",
        ["fx"],
        "ISO 4217 numeric codes",
    )
    assert set(got) == {"name", "value", "tags", "description", "updated_at"}


@pytest.mark.parametrize(
    "data", ["007", 7, 2.5, True, None, ["a", 1], {"nested": {"list": [1, {"x": None}]}}]
)
def test_any_json_value_comes_back_as_it_was_set(s, data):
    put(s, "v", data)
    assert value_of(s, "v") == data
    assert type(value_of(s, "v")) is type(data)  # "007" stays text, True no 1


def test_setting_again_changes_only_what_differs(s):
    put(s, "k", 1)
    again = put(s, "k", 1)
    assert again.report["changed"] is False and again.metrics == {"changed": 0}
    put(s, "k", 2, tags=("t", "a", "t"), description="two")
    put(s, "k", 3)  # keeps its tags and description
    got = ok(s.dispatch("lookups.get", name="k")).report
    assert (got["value"], got["tags"], got["description"]) == (3, ["a", "t"], "two")
    put(s, "k", 3, tags=(), description="")  # given: they replace
    got = ok(s.dispatch("lookups.get", name="k")).report
    assert (got["tags"], got["description"]) == ([], "")


def test_an_unknown_name_is_refused_with_close_names(s):
    put(s, "currency", CURRENCY)
    put(s, "branch", {"001": 10})
    error = refused(s.dispatch("lookups.get", name="curency"), "LOOKUP_NOT_FOUND").errors[0]
    assert error.category is ErrorCategory.NOT_FOUND
    assert "Did you mean `currency`?" in error.hint and "toft lookups list" in error.hint


def test_list_shows_every_lookup_by_name_and_by_tag(s):
    put(s, "fx.rates", {"usd": 1}, tags=("fx",))
    put(s, "currency", CURRENCY, tags=("fx", "iso"))
    put(s, "branch", {"001": 10})
    rows = ok(s.dispatch("lookups.list")).report["lookups"]
    assert [r["name"] for r in rows] == ["branch", "currency", "fx.rates"]
    assert set(rows[0]) == {"name", "tags", "description", "bytes", "size", "updated_at"}
    assert rows[0]["bytes"] == len(b'{"001": 10}') and rows[0]["size"] == "11 B"
    tagged = ok(s.dispatch("lookups.list", tag="fx")).report["lookups"]
    assert [r["name"] for r in tagged] == ["currency", "fx.rates"]
    assert ok(s.dispatch("lookups.list", tag="nope")).report["lookups"] == []


def test_list_gives_a_typed_table_in_a_notebook(s):
    empty = s.lookups.list().to_arrow()
    assert empty.num_rows == 0
    assert str(empty.schema.field("tags").type) == "list<item: string>"
    put(s, "currency", CURRENCY, tags=("fx",))
    table = s.lookups.list().to_arrow()
    assert table.column("name").to_pylist() == ["currency"]
    assert str(table.schema.field("bytes").type) == "int64"


def test_search_follows_changes_and_reads_input_literally(s):
    put(s, "ora-errors", {"ORA-01031": "insufficient privileges"}, description="grant missing")
    put(s, "currency", CURRENCY, tags=("fx",))

    def names(text: str, **extra) -> list[str]:
        found = ok(s.dispatch("lookups.search", text=text, **extra)).report["lookups"]
        return [r["name"] for r in found]

    assert names("ORA-01031") == ["ora-errors"]  # not read as FTS syntax
    assert names("VND") == ["currency"]  # values are searchable
    assert names("fx") == ["currency"]  # tags
    assert names("grant") == ["ora-errors"]  # descriptions
    assert names("currency") == ["currency"]  # names
    assert names('NEAR "privileges') == []  # FTS words and a lone quote are plain words
    put(s, "currency", {"978": "EUR"})
    assert names("VND") == [] and names("EUR") == ["currency"]
    ok(s.dispatch("lookups.remove", name="ora-errors"))
    assert names("grant") == []
    hit = ok(s.dispatch("lookups.search", text="EUR")).report["lookups"][0]
    assert "**EUR**" in hit["snippet"]
    refused(s.dispatch("lookups.search", text="   "), "INVALID_PARAMS")


def test_search_stops_at_its_limit(s):
    for n in range(5):
        put(s, f"code-{n}", {"kind": "code"})
    found = ok(s.dispatch("lookups.search", text="code", limit=2)).report["lookups"]
    assert len(found) == 2
    refused(s.dispatch("lookups.search", text="code", limit=0), "INVALID_PARAMS")


def test_remove_deletes_one(s):
    put(s, "currency", CURRENCY)
    put(s, "branch", {"001": 10})
    gone = ok(s.dispatch("lookups.remove", name="currency")).report
    assert (gone["name"], gone["value"]) == ("currency", CURRENCY)
    refused(s.dispatch("lookups.get", name="currency"), "LOOKUP_NOT_FOUND")
    refused(s.dispatch("lookups.remove", name="currency"), "LOOKUP_NOT_FOUND")
    assert value_of(s, "branch") == {"001": 10}


def test_a_value_given_as_json_text_is_read_as_json(s):
    put(s, "fx", '{"704": "VND"}', json_value=True)
    assert value_of(s, "fx") == {"704": "VND"}
    put(s, "code", "007")  # without it, text stays text
    assert value_of(s, "code") == "007"
    error = refused(
        s.dispatch("lookups.set", name="x", data="{oops", json_value=True), "INVALID_VALUE"
    )
    assert "{oops" not in error.errors[0].message
    refused(s.dispatch("lookups.set", name="x", data=[1], json_value=True), "INVALID_PARAMS")


@pytest.mark.parametrize(
    "data",
    [
        float("nan"),
        float("inf"),
        [1, float("-inf")],
        {"when": {1, 2}},  # a set
        [b"bytes"],
        {"k": {7: "not a text key"}},
        "x" * (1024 * 1024),  # over 1 MiB as JSON, with its quotes
    ],
)
def test_a_value_that_is_not_json_or_too_big_is_invalid_value(s, data):
    error = refused(s.dispatch("lookups.set", name="v", data=data), "INVALID_VALUE").errors[0]
    assert error.hint
    refused(s.dispatch("lookups.get", name="v"), "LOOKUP_NOT_FOUND")  # nothing was written


def test_a_value_of_exactly_1_mib_is_kept(s):
    data = "x" * (1024 * 1024 - 2)  # with its two quotes, 1 MiB of JSON
    put(s, "big", data)
    assert value_of(s, "big") == data


@pytest.mark.parametrize(
    "data, keys",
    [
        ({"db": {"password": MARKER}}, "`password`"),
        ([{"api_key": MARKER}, {"client_secret": MARKER, "token": MARKER}], "`api_key`"),
    ],
)
def test_a_key_that_names_a_secret_is_refused_naming_the_key_never_the_value(s, data, keys):
    out = s.dispatch("lookups.set", name="conn", data=data)
    error = refused(out, "SECRET_IN_SETTINGS").errors[0]
    assert keys in error.message and MARKER not in error.message + error.hint
    assert "toft vault add" in error.hint
    runs = ok(s.dispatch("runs.list", limit=100)).report["runs"]
    shown = [ok(s.dispatch("runs.show", run_id=r["run_id"])).report for r in runs]
    assert MARKER not in json.dumps(shown, default=str)


def test_a_secret_named_key_lists_every_key_once(s):
    data = [{"password": 1}, {"password": 2, "nested": {"pwd": 3}}]
    error = refused(s.dispatch("lookups.set", name="x", data=data), "SECRET_IN_SETTINGS")
    assert "`password`, `pwd`" in error.errors[0].message


@pytest.mark.parametrize("name", ["Bad Name", "", "a/b", "personal:", "-x", "x."])
def test_a_bad_name_is_refused_with_the_name_rule_in_the_hint(s, name):
    for op, params in (
        ("lookups.set", {"data": 1}),
        ("lookups.get", {}),
        ("lookups.remove", {}),
    ):
        error = refused(s.dispatch(op, name=name, **params), "INVALID_NAME").errors[0]
        assert SEGMENT_RULE in error.hint, op
        if name:
            assert name not in error.message


@pytest.mark.parametrize(
    "params",
    [{"name": "k", "data": 1, "colour": "red"}, {"name": "k"}, {"data": 1}],
)
def test_unknown_and_missing_params_are_invalid_params(s, params):
    refused(s.dispatch("lookups.set", **params), "INVALID_PARAMS")


@pytest.mark.parametrize("data", [datetime.date(2026, 12, 22), {1, 2}, b"bytes"])
def test_a_value_no_params_type_holds_is_refused_before_the_handler(s, data):
    """A type no params field takes is refused by the params check, which lists the JSON
    types; inside a list or a mapping, the same type is INVALID_VALUE (above)."""
    error = refused(s.dispatch("lookups.set", name="v", data=data), "INVALID_PARAMS").errors[0]
    assert "`data`: expected str | int | float | bool | None" in error.message


def test_reading_before_any_set_makes_no_catalog(s):
    assert ok(s.dispatch("lookups.list")).report["lookups"] == []
    assert ok(s.dispatch("lookups.search", text="x")).report["lookups"] == []
    refused(s.dispatch("lookups.get", name="x"), "LOOKUP_NOT_FOUND")
    refused(s.dispatch("lookups.remove", name="x"), "LOOKUP_NOT_FOUND")
    assert not catalog_file().exists()
    put(s, "x", 1)
    assert catalog_file().is_file()


def test_a_failed_write_leaves_the_lookup_and_its_search_as_they_were(s):
    put(s, "k", "before")
    con = sqlite3.connect(catalog_file())
    con.execute(
        "CREATE TRIGGER boom AFTER UPDATE ON lookups BEGIN SELECT RAISE(ABORT, 'boom-text'); END"
    )
    con.commit()
    con.close()
    out = s.dispatch("lookups.set", name="k", data="after")
    assert "boom-text" not in out.errors[0].message  # SQLite's text never comes back
    assert value_of(s, "k") == "before"
    found = ok(s.dispatch("lookups.search", text="before")).report["lookups"]
    assert [r["name"] for r in found] == ["k"]
    assert ok(s.dispatch("lookups.search", text="after")).report["lookups"] == []
