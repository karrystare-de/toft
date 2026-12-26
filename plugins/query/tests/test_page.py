"""What a page that shows and edits a query asks for beyond the CLI: a save that never goes over
another one unseen, what each revision changed, and reads that are no run."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from unittest.mock import ANY

import pytest

from toft.core.tenant import toft_home
from toft.testing import act_before, inline_session
from toft_query.catalog import MIGRATIONS, QueryCatalog

from .conftest import MODULES, files, names, ok, refused, save

FIRST = "SELECT id\nFROM orders\nWHERE region = 'EU'\n"
SECOND = "SELECT id, amount\nFROM orders\nWHERE region = :region\n"


def shown(s, name: str = "orders") -> dict:
    return ok(s.dispatch("query.show", name=name))


# -- a save made from a revision -------------------------------------------------------------------


def test_a_save_made_from_the_latest_revision_is_kept(s):
    save(s, sql="SELECT 1")
    assert save(s, sql="SELECT 2", after=1)["rev"] == 2


def test_a_save_made_from_an_older_one_is_refused_and_keeps_nothing(s):
    """Two editors on one query: the second to save is told, and has its text still."""
    save(s, sql="SELECT 1")
    save(s, sql="SELECT 'theirs'", after=1)
    before = files()
    error = refused(
        s.dispatch("query.save", name="orders", sql="SELECT 3", engine="sqlite", after=1),
        "QUERY_CHANGED",
    )
    assert "revision 2" in error.message and "theirs" not in error.message + error.hint
    assert "query diff orders 1 2" in error.hint
    assert files() == before and shown(s)["latest"] == 2


def test_a_save_of_the_text_that_is_the_latest_by_now_is_no_conflict(s):
    save(s, sql="SELECT 1")
    save(s, sql="SELECT 2")
    report = save(s, sql="SELECT 2", after=1)
    assert (report["rev"], report["new"]) == (2, False)


def test_the_check_is_made_under_the_lock_of_the_save(s, monkeypatch):
    save(s, sql="SELECT 1")
    with inline_session(modules=MODULES) as other:
        act_before(monkeypatch, QueryCatalog, "transaction", lambda: save(other, sql="SELECT 2"))
        call = {"name": "orders", "sql": "SELECT 3", "engine": "sqlite", "after": 1}
        refused(s.dispatch("query.save", **call), "QUERY_CHANGED")
    assert shown(s)["latest"] == 2


def test_a_new_query_is_refused_when_there_is_one_of_that_name(s):
    save(s, sql="SELECT 1")
    call = {"name": "orders", "sql": "SELECT 2", "engine": "sqlite", "after": 0}
    refused(s.dispatch("query.save", **call), "QUERY_EXISTS")
    assert shown(s)["count"] == 1
    assert save(s, "other", sql="SELECT 2", after=0)["rev"] == 1


def test_a_save_made_from_a_query_that_is_gone_makes_no_other(s):
    """It was renamed while its page was open: its old name must not come back as a new query."""
    save(s, sql="SELECT 1")
    ok(s.dispatch("query.rename", name="orders", to="orders-now"))
    call = {"name": "orders", "sql": "SELECT 2", "engine": "sqlite", "after": 1}
    refused(s.dispatch("query.save", **call), "QUERY_NOT_FOUND")
    assert names(s.dispatch("query.list")) == ["orders-now"]


@pytest.mark.parametrize("after", [-1, 2**63])
def test_a_revision_that_can_be_none_is_refused(s, after):
    save(s, sql="SELECT 1")
    call = {"name": "orders", "sql": "SELECT 2", "engine": "sqlite", "after": after}
    refused(s.dispatch("query.save", **call), "INVALID_PARAMS" if after < 0 else "QUERY_CHANGED")


# -- what a revision changed -----------------------------------------------------------------------


def test_each_revision_says_what_it_changed_in_the_one_before(s):
    save(s, sql=FIRST)
    save(s, sql=SECOND)
    save(s, sql=SECOND.replace("WHERE region = :region\n", ""))
    three, two, one = shown(s)["revisions"]
    assert (one["added"], one["removed"], one["changed"]) == (None, None, None)
    assert (two["added"], two["removed"], two["changed"]) == (2, 2, "SELECT id, amount")
    assert (three["added"], three["removed"]) == (0, 1)
    assert three["changed"] == "WHERE region = :region"  # nothing came: the line that went


def test_a_long_changed_line_is_cut_and_an_empty_one_is_passed_over(s):
    save(s, sql="SELECT 1\n")
    save(s, sql="SELECT 1\n\n   , '" + "x" * 500 + "'")
    changed = shown(s)["revisions"][0]["changed"]
    assert changed.startswith(", 'xxx") and len(changed) == 120 and changed.endswith("…")


def test_a_damaged_revision_before_it_stops_no_save(s):
    save(s, sql=FIRST)
    next((toft_home() / "tenants/t/files/query").rglob("1.sql")).unlink()
    assert save(s, sql=SECOND)["rev"] == 2
    assert shown(s)["revisions"][0]["changed"] is None


def test_a_wide_list_and_search_say_the_last_change(s):
    save(s, sql=FIRST)
    save(s, sql=SECOND)
    (plain,) = ok(s.dispatch("query.list"))["queries"]
    assert "changed" not in plain
    (listed,) = ok(s.dispatch("query.list", wide=True))["queries"]
    (hit,) = ok(s.dispatch("query.search", text="amount", wide=True))["queries"]
    assert hit.pop("snippet")
    assert listed == hit == {**plain, "added": 2, "removed": 2, "changed": "SELECT id, amount"}


@pytest.mark.parametrize("version", [1, 2])
def test_a_catalog_from_before_has_its_queries_and_says_nothing_of_their_changes(s, version):
    made = save(s, sql=FIRST)
    path = toft_home() / "tenants" / "t" / "catalogs" / "query.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE drafts")
        db.execute("DROP TABLE remembered")
        for column in ("added", "removed", "changed") if version == 1 else ():
            db.execute(f"ALTER TABLE revisions DROP COLUMN {column}")
        db.execute("CREATE TEMP TABLE texts AS SELECT rowid AS num, sql FROM query_search")
        db.execute("DROP TABLE query_search")
        db.execute(
            "CREATE VIRTUAL TABLE query_search USING fts5(sql, tokenize = "
            "'unicode61 remove_diacritics 2')"
        )
        db.execute("INSERT INTO query_search (rowid, sql) SELECT num, sql FROM texts")
        db.execute(f"PRAGMA user_version = {version}")
    assert len(MIGRATIONS) == 4
    assert ok(s.dispatch("query.search", text="orders"))["queries"][0]["snippet"]
    (line,) = ok(s.dispatch("query.list", wide=True))["queries"]
    assert ok(s.dispatch("query.typed", of=made["id"]))["sql"] is None
    assert (line["rev"], line["changed"]) == (1, None)
    save(s, sql=SECOND)
    assert shown(s)["revisions"][0]["added"] == 2


# -- reads -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operation", "params"),
    [("query.show", {"name": "orders"}), ("query.diff", {"name": "orders", "a": 1, "b": 2})],
)
def test_a_page_reads_a_query_without_a_run(s, operation, params):
    save(s, sql=FIRST)
    save(s, sql=SECOND)
    before = ok(s.dispatch("runs.counts"))["counts"][0]
    assert ok(s.read(operation, **params))["name"] == "orders"
    assert ok(s.dispatch("runs.counts"))["counts"][0] == before


def test_a_fetch_says_the_id_of_the_query_it_ran_which_a_rename_leaves(s, local):
    made = save(s, sql="SELECT 1 AS a")
    result = s.dispatch("query.fetch_one", name="orders", profile=local)
    assert ok(result)["id"] == made["id"]
    ok(s.dispatch("query.rename", name="orders", to="orders-now"))
    assert ok(s.dispatch("runs.latest", operations=["query.fetch_one"], key="id"))["latest"] == [
        {"value": made["id"], "run_id": result.run_id, "operation": "query.fetch_one"}
        | {"status": "success", "started_at": ANY, "opened_by": ANY, "parent_operation": None}
        | {"finished_at": ANY, "codes": [], "report": {}}
    ]
