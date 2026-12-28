"""The lookups operations through the Dispatcher: set and get a JSON value under a name, list
and search them, remove one, and every refusal; every one runs in main. Ported from debox
dc3289409f21, `tests/unit/test_registry.py`, where a lookup was a namespace and a key."""

from __future__ import annotations

import datetime
import json
import sqlite3
from contextlib import closing

import pytest

import toft_lookups
from toft.core.errors import ErrorCategory
from toft.core.names import ROW_NAME_RULE
from toft.core.params import MAX_NESTING
from toft.core.tenant import TenantContext, toft_home
from toft.testing import damage_page
from toft_lookups.catalog import MIGRATIONS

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
    assert set(got) == {"name", "value", "tags", "description", "updated_at", "derived_from"}
    assert got["derived_from"] is None  # the tenant's own: no copy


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


@pytest.mark.parametrize("typed", ["doi soat don hang", "HANG don soat doi", "đối soát đơn hàng"])
def test_words_are_found_without_their_marks_in_any_order(s, typed):
    put(s, "said", 1, description="Đối soát đơn hàng")
    put(s, "held", {"đơn hàng": "Đối soát"}, tags=("fx",))
    put(s, "other", "Đối soát")
    found = ok(s.dispatch("lookups.search", text=typed)).report["lookups"]
    assert {r["name"]: r["snippet"] for r in found} == {
        "said": "**Đối** **soát** **đơn** **hàng**",
        "held": '{"**đơn** **hàng**": "**Đối** **soát**"}',
    }


def test_what_has_the_marks_as_they_were_typed_comes_first(s, personal):
    put(s, "doi", "doi doi")
    put(s, "hill", "đồi")
    put(s, "held", ["x", {"y": "một đối tác"}])
    put(personal, "mine", 1, tags=("đối",))

    def names(text: str, **extra) -> list[str]:
        found = ok(s.dispatch("lookups.search", text=text, **extra)).report["lookups"]
        return [r["name"] for r in found]

    first = ["held", "personal:mine"]
    assert names("đối")[:2] == first and set(names("đối")[2:]) == {"doi", "hill"}
    assert names("đối", limit=2) == first
    assert names("doi")[0] == "doi"  # no mark typed: the best first


def from_before() -> None:
    """The level's catalog as it was before its index found a word without its marks."""
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("DROP TABLE lookups_words")
        for trigger in ("add", "drop", "change"):
            con.execute(f"DROP TRIGGER lookups_search_{trigger}")
        con.execute("DROP TABLE lookups")
        con.executescript(MIGRATIONS[0])
        for name, value in (("partner", '"Đối tác"'), ("other", '"tac"')):
            con.execute(
                "INSERT INTO lookups (name, value, tags, updated_at) VALUES (?, ?, '[]', 'now')",
                (name, value),
            )
        con.execute("PRAGMA user_version = 1")


def test_a_catalog_from_before_finds_a_word_without_its_marks(s, monkeypatch):
    put(s, "partner", "Đối tác", description="Đơn")
    from_before()
    with closing(sqlite3.connect(catalog_file())) as con:
        matching = "SELECT count(*) FROM lookups_search WHERE lookups_search MATCH ?"
        assert con.execute(matching, ("đối",)).fetchone() == (1,)

        def stopped(progress: object, n: int) -> None:
            raise KeyboardInterrupt

        with monkeypatch.context() as patched:
            patched.setattr("toft.core.sizes.Progress.add", stopped)
            with pytest.raises(KeyboardInterrupt):
                s.dispatch("lookups.search", text="doi")
        assert con.execute("PRAGMA user_version").fetchone() == (1,)
        assert con.execute(matching, ("đối",)).fetchone() == (1,)
    found = ok(s.dispatch("lookups.search", text="doi tac")).report["lookups"]
    assert [(r["name"], r["snippet"]) for r in found] == [("partner", '"**Đối** **tác**"')]
    assert ok(s.dispatch("lookups.doctor")).report["findings"] == []
    put(s, "third", "đơn")  # and what is set from now on
    assert len(ok(s.dispatch("lookups.search", text="don")).report["lookups"]) == 1


@pytest.mark.parametrize("part", ["data", "idx", "content", "docsize", "config"])
def test_a_damaged_page_in_the_index_from_before_stops_no_step(s, part):
    put(s, "partner", 1)
    from_before()
    damage_page(catalog_file(), f"lookups_search_{part}")
    put(s, "third", "đối")
    found = ok(s.dispatch("lookups.search", text="doi")).report["lookups"]
    assert {r["name"] for r in found} == {"partner", "third"}
    assert ok(s.dispatch("lookups.doctor")).report["findings"] == []


def test_search_stops_at_its_limit(s):
    for n in range(5):
        put(s, f"code-{n}", {"kind": "code"})
    found = ok(s.dispatch("lookups.search", text="code", limit=2)).report["lookups"]
    assert len(found) == 2
    out = refused(s.dispatch("lookups.search", text="code", limit=0), "INVALID_PARAMS")
    assert out.errors[0].message == "`limit` is below 1"


def test_a_snippet_is_a_few_words_around_the_match_never_the_whole_value(s):
    put(s, "big", ["VND", "z" * (1024 * 1024 - 20)])
    put(s, "spread", "!" * 5000 + " VND " + "?" * 5000)  # what lies between words, too
    for hit in ok(s.dispatch("lookups.search", text="VND")).report["lookups"]:
        assert "**VND**" in hit["snippet"] and len(hit["snippet"]) < 200, hit["name"]


def test_a_lookup_named_by_the_words_ranks_above_values_that_hold_them(s):
    put(s, "currency", CURRENCY)
    put(s, "rates", {"usd": "VND VND", "note": "VND per USD"}, description="VND rates")
    put(s, "vnd", {"code": 704})
    found = ok(s.dispatch("lookups.search", text="vnd")).report["lookups"]
    assert [r["name"] for r in found][0] == "vnd"


def test_remove_deletes_one(s):
    put(s, "currency", CURRENCY)
    put(s, "branch", {"001": 10})
    gone = ok(s.dispatch("lookups.remove", name="currency")).report
    assert (gone["name"], gone["value"]) == ("currency", CURRENCY)
    refused(s.dispatch("lookups.get", name="currency"), "LOOKUP_NOT_FOUND")
    refused(s.dispatch("lookups.remove", name="currency"), "LOOKUP_NOT_FOUND")
    assert value_of(s, "branch") == {"001": 10}


def test_a_dry_run_says_which_lookup_would_go_and_how_much_is_in_it(s):
    put(s, "currency", CURRENCY, tags=["money"])
    put(s, "rate", 7)
    said = ok(s.dispatch("lookups.remove", name="currency", dry_run=True)).report
    assert said["dry_run"] is True and "value" not in said  # it may be 1 MiB
    assert (said["name"], said["values"], said["tags"]) == ("currency", len(CURRENCY), ["money"])
    assert ok(s.dispatch("lookups.remove", name="rate", dry_run=True)).report["values"] == 1
    assert value_of(s, "currency") == CURRENCY
    for dry_run in (True, False):
        gone = s.dispatch("lookups.remove", name="currencies", dry_run=dry_run)
        assert "currency" in refused(gone, "LOOKUP_NOT_FOUND").errors[0].hint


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


def stored_anywhere(s, marker: str) -> bool:
    """Whether `marker` is in the catalog's file or in run history (every run, shown)."""
    runs = ok(s.dispatch("runs.list", limit=100)).report["runs"]
    shown = [ok(s.dispatch("runs.show", run_id=r["run_id"])).report for r in runs]
    in_file = catalog_file().is_file() and marker.encode() in catalog_file().read_bytes()
    return in_file or marker in json.dumps(shown, default=str)


@pytest.mark.parametrize(
    "data, where",
    [
        (f"postgresql://app:{MARKER}@db1/sales", "the value holds"),
        ({"erp": {"dsn": f"scott/{MARKER}@db1"}}, "the value at `erp.dsn` holds"),
        ([1, f"Bearer {MARKER}xyz"], "the value at `[1]` holds"),
    ],
)
def test_a_value_that_holds_a_credential_is_refused_and_kept_nowhere(s, data, where):
    out = s.dispatch("lookups.set", name="conn", data=data)
    error = refused(out, "SECRET_IN_SETTINGS").errors[0]
    assert error.message.startswith(f"a lookup never holds a secret, and {where} a credential")
    assert MARKER not in error.message + error.hint and "toft vault add" in error.hint
    assert not stored_anywhere(s, MARKER)


@pytest.mark.parametrize(
    "key", [f"api_key ghp_{'A' * 36}", "password=Hunter2xyz", f"https://u:{MARKER}@h"]
)
def test_a_key_that_holds_a_credential_is_refused_without_naming_it(s, key):
    out = s.dispatch("lookups.set", name="conn", data={"ok": {key: 1}})
    error = refused(out, "SECRET_IN_SETTINGS").errors[0]
    assert error.message == "a lookup never holds a secret, and a key in it holds a credential"
    for part in ("ghp_", "Hunter2xyz", MARKER):
        assert part not in error.message + error.hint
        assert not stored_anywhere(s, part)


def test_run_history_keeps_no_value_of_a_set(s):
    plain = "plain-lookups-marker-7"
    put(s, "note", {"text": plain, "n": 1})
    put(s, "n", 7)  # a number has no length: it counts as one
    runs = ok(s.dispatch("runs.list", limit=100)).report["runs"]
    shown = [ok(s.dispatch("runs.show", run_id=r["run_id"])).report for r in runs]
    assert plain not in json.dumps(shown, default=str)
    kept = sorted(r["params"]["data"] for r in shown if r["operation"] == "lookups.set")
    assert kept == ["<1 not recorded>", "<2 not recorded>"]


def test_a_secret_named_key_lists_every_key_once(s):
    data = [{"password": 1}, {"password": 2, "nested": {"pwd": 3}}]
    error = refused(s.dispatch("lookups.set", name="x", data=data), "SECRET_IN_SETTINGS")
    assert "`password`, `pwd`" in error.errors[0].message


@pytest.mark.parametrize("name", ["Bad Name", "", "a/b", "personal:", "-x", "x" * 101])
def test_a_bad_name_is_refused_with_the_name_rule_in_the_hint(s, name):
    for op, params in (
        ("lookups.set", {"data": 1}),
        ("lookups.get", {}),
        ("lookups.remove", {}),
    ):
        error = refused(s.dispatch(op, name=name, **params), "INVALID_NAME").errors[0]
        assert ROW_NAME_RULE in error.hint and "Windows" not in error.hint, op
        if name:
            assert name not in error.message


@pytest.mark.parametrize("name", ["aux.codes", "x.", "con", "nul.txt", "com1"])
def test_a_name_is_no_file_so_windows_file_rules_never_refuse_it(s, name):
    put(s, name, 1)
    assert ok(s.dispatch("lookups.get", name=name)).report["value"] == 1


@pytest.mark.parametrize(
    "params",
    [{"name": "k", "data": 1, "colour": "red"}, {"name": "k"}, {"data": 1}],
)
def test_unknown_and_missing_params_are_invalid_params(s, params):
    refused(s.dispatch("lookups.set", **params), "INVALID_PARAMS")


@pytest.mark.parametrize(
    "data, holds",
    [
        ({1: "a"}, "it holds a mapping key that is no text (an int)"),
        ({"k": {7: "a"}}, "it holds a mapping key that is no text (an int)"),
        ([datetime.date(2026, 12, 22)], "it holds a date"),
        ({"when": {1, 2}}, "it holds a set"),
        (float("nan"), "it is a number JSON cannot hold (NaN or infinity)"),
    ],
)
def test_a_value_json_cannot_hold_is_invalid_value_at_the_top_as_inside(s, data, holds):
    error = refused(s.dispatch("lookups.set", name="v", data=data), "INVALID_VALUE").errors[0]
    assert error.message == f"the value is not JSON: {holds}"
    assert error.hint.startswith("A lookup holds text, numbers")


@pytest.mark.parametrize("data", [datetime.date(2026, 12, 22), {1, 2}, b"bytes"])
def test_a_value_of_no_params_type_is_refused_by_the_params_check_naming_the_types(s, data):
    """A params field is never `Any` (toft.core.params), so a value of no JSON type at the
    top stops at the params check: its hint names the types, never a list's shape."""
    error = refused(s.dispatch("lookups.set", name="v", data=data), "INVALID_PARAMS").errors[0]
    assert "Set `data` to a value of type str | int | float | bool | None" in error.hint


def nested(levels: int):
    """`levels` lists, one inside another, around a 1."""
    value = 1
    for _ in range(levels):
        value = [value]
    return value


def test_a_value_nested_deeper_than_core_s_limit_is_refused_in_core_s_words(s):
    """Core's params check refuses `data` nested deeper than its limit; JSON text given with
    json_value, which that check sees as text, is refused the same way once it is read."""
    put(s, "deep", nested(MAX_NESTING))  # exactly the limit is kept
    assert value_of(s, "deep") == nested(MAX_NESTING)
    deeper = nested(MAX_NESTING + 1)
    texts = (json.dumps(deeper), "[" * 100_000 + "]" * 100_000)  # Python can't read the last
    for params in ({"data": deeper}, *({"data": t, "json_value": True} for t in texts)):
        error = refused(s.dispatch("lookups.set", name="v", **params), "INVALID_PARAMS")
        e = error.errors[0]
        assert e.message == f"SetParams: `data`: lists or mappings nested deeper than {MAX_NESTING}"
        assert e.hint.startswith(f"Give `data` at most {MAX_NESTING} lists or mappings one inside")


def test_a_value_over_1_mib_says_both_sizes_exactly(s):
    out = s.dispatch("lookups.set", name="big", data="x" * (1024 * 1024 - 1))
    error = refused(out, "INVALID_VALUE").errors[0]
    assert error.message == (
        "the value is 1,048,577 bytes as JSON, and a lookup holds at most 1,048,576 (1 MiB)"
    )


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


def test_every_operation_runs_in_main():
    assert {h.name: h.runs_in for h in toft_lookups.MODULE.handlers} == dict.fromkeys(
        ("lookups.set", "lookups.get", "lookups.list", "lookups.search", "lookups.remove",
         "lookups.copy", "lookups.doctor", "lookups.tally"),
        "main",
    )  # fmt: skip


def test_a_real_session_runs_them_all_without_a_runtime(main, capfd):
    ok(main.dispatch("lookups.set", name="currency", data=CURRENCY, tags=("fx",)))
    assert ok(main.dispatch("lookups.get", name="currency")).report["value"] == CURRENCY
    ok(main.dispatch("lookups.list"))
    ok(main.dispatch("lookups.search", text="VND"))
    ok(main.dispatch("lookups.doctor"))
    ok(main.dispatch("lookups.remove", name="currency"))
    assert ok(main.dispatch("runtimes.list")).report["runtimes"] == []
    assert not (TenantContext.at(toft_home(), "t").files_root / "runtimes").exists()
    assert capfd.readouterr().err == ""  # no progress line
