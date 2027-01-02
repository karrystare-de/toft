"""`query.overview`: all that the page Queries shows of each query, in one answer."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.testing import inline_session, read_all
from toft_query import overview
from toft_query.overview import SQL_MAX

from .conftest import MODULES, ORDERS, ok, save

VALUE = "kept-of-my-shop"
SHOWN = {
    "name", "id", "engine", "rev", "description", "tags", "sql", "binds", "secret_binds",
    "kept_binds", "kinds", "size", "profile", "environment", "pinned", "runs_30d", "runs",
    "used_by",
}  # fmt: skip


def told(s, **params: Any) -> dict[str, dict[str, Any]]:
    report = ok(s.read("query.overview", **params))
    return {one["name"]: one for one in report["queries"]}


def remember(s, of: str, **params: Any) -> None:
    """As the console's page does, in a session of its own."""
    with inline_session(s.context.name, modules=MODULES, opened_by="console") as page:
        ok(page.dispatch("query.remember", of=of, **params))


def test_it_has_all_that_the_page_shows_of_a_query_and_no_more(s, local):
    made = save(s, description="Of a region", secret=["region"], sql=f"{ORDERS} LIMIT :most")
    ok(s.dispatch("artifacts.tag", id=made["id"], tags=["daily"]))
    given = {"profile": "local", "size": 50, "kinds": {"most": "number"}}
    remember(s, made["id"], values={"most": 9, "region": VALUE}, **given)
    ok(s.dispatch("query.fetch_all", name="orders", profile="local",
                  binds={"region": "EU", "most": 2}))  # fmt: skip
    one = told(s)["orders"]
    assert set(one) == SHOWN
    assert (one["sql"], one["binds"]) == (f"{ORDERS} LIMIT :most", ["region", "most"])
    assert (one["secret_binds"], one["kept_binds"]) == (["region"], ["most"])
    assert (one["kinds"], one["size"], one["profile"]) == ({"most": "number"}, 50, "local")
    assert (one["rev"], one["tags"], one["description"]) == (1, ["daily"], "Of a region")
    assert one["runs_30d"] == 1 and one["runs"][0]["rows"] == 2


def test_it_says_of_each_query_what_show_says_of_one(s, local):
    save(s, "a"), save(s, "b", "SELECT 1 AS n")
    for name, binds in (("a", {"region": "EU"}), ("b", {}), ("a", {"region": "US"})):
        ok(s.dispatch("query.fetch_all", name=name, profile="local", binds=binds))
    for name, one in told(s).items():
        shown = ok(s.read("query.show", name=name))
        assert {key: shown[key] for key in SHOWN - {"kinds", "size"}} == {
            key: one[key] for key in SHOWN - {"kinds", "size"}
        }


def test_one_query_can_be_asked_for_again(s, local):
    save(s, "a"), save(s, "b")
    ok(s.dispatch("query.fetch_all", name="b", profile="local", binds={"region": "EU"}))
    assert told(s, names=["b"]) == {"b": told(s)["b"]}
    assert told(s, names=["none"]) == {} == told(s, names=[])


def test_of_very_many_the_newest_run_alone_is_told_and_it_says_so(s, local, monkeypatch):
    save(s, "a"), save(s, "b")
    for _ in range(3):
        ok(s.dispatch("query.fetch_all", name="a", profile="local", binds={"region": "EU"}))
    assert ok(s.read("query.overview"))["last"] == 5 and len(told(s)["a"]["runs"]) == 3
    monkeypatch.setattr(overview, "EACH_MAX", 1)
    assert ok(s.read("query.overview"))["last"] == 1 and len(told(s)["a"]["runs"]) == 1
    assert told(s)["a"]["runs_30d"] == 3
    assert len(told(s, names=["a"])["a"]["runs"]) == 3


def test_personal_s_come_with_their_text_and_nothing_of_what_was_typed_or_ran(s, personal):
    made = save(personal)
    remember(personal, made["id"], values={"region": VALUE})
    assert told(personal)["orders"]["kept_binds"] == ["region"]
    one = told(s)["personal:orders"]
    assert (one["sql"], one["binds"], one["kept_binds"]) == (ORDERS, ["region"], [])
    assert (one["runs"], one["used_by"], one["runs_30d"], one["kinds"]) == (None, None, None, {})
    assert VALUE not in str(ok(s.read("query.overview")))


def test_a_very_long_text_is_left_to_the_query_s_own_page(s):
    save(s, "long", f"SELECT 1 -- {'x' * SQL_MAX}"), save(s, "short", "SELECT 1")
    assert (told(s)["long"]["sql"], told(s)["short"]["sql"]) == (None, "SELECT 1")
    assert told(s)["long"]["binds"] == []


def test_a_broken_search_index_takes_the_texts_and_says_so(s):
    save(s)
    with closing(sqlite3.connect(toft_home() / "tenants/t/catalogs/query.sqlite")) as con, con:
        con.execute("DROP TABLE query_words")
    result = s.read("query.overview")
    (one,) = result.report["queries"]
    assert (one["sql"], one["binds"]) == (None, ["region"])
    assert "query doctor --repair" in str([w.hint for w in result.warnings])


def test_it_leaves_no_run_and_no_other_trace_of_a_value(s, local):
    made = save(s)
    remember(s, made["id"], values={"region": VALUE})
    before = read_all(toft_home())
    assert told(s)["orders"]["kept_binds"] == ["region"]
    after = read_all(toft_home())
    has = {path.name for path, held in after.items() if VALUE.encode() in held}
    assert has == {path.name for path, held in before.items() if VALUE.encode() in held}
    assert has == {"query.sqlite"}


def test_binds_that_something_else_put_out_of_step_are_read_from_the_text(s):
    save(s)
    with closing(sqlite3.connect(toft_home() / "tenants/t/catalogs/query.sqlite")) as con, con:
        con.execute("UPDATE queries SET bound = NULL")
    assert (told(s)["orders"]["binds"], told(s)["orders"]["kept_binds"]) == (["region"], [])


@pytest.mark.parametrize("names", ["a", [1]])
def test_names_that_are_none_are_refused(s, names):
    assert not s.read("query.overview", names=names).ok
