"""Saved queries at each level: an archived tenant reads them and changes none; a tenant reads
personal's with the `personal:` prefix, changes none and runs none; no tenant sees another's."""

from __future__ import annotations

import json

import pytest

from toft.contracts import Status
from toft.testing import add_profile, inline_session, tenant_command
from toft_query.catalog import MIGRATIONS, QueryCatalog

from .conftest import MODULES, ORDERS, folder, names, ok, refused, save

VERBS = ("fetch_one", "fetch_all", "fetch_many")


def test_a_tenant_lists_and_reads_personal_s_queries_with_the_prefix(s, personal):
    made = save(personal, description="Kept from job to job")
    save(personal, sql="SELECT 2")
    save(s, name="orders", sql="SELECT 'mine'")  # a plain name is always the tenant's own
    save(s, name="zz")
    assert names(s.dispatch("query.list")) == ["orders", "zz", "personal:orders"]
    row = ok(s.dispatch("query.list"))["queries"][-1]
    assert (row["rev"], row["description"]) == (2, "Kept from job to job")
    assert row["id"] == f"personal:{made['id']}"
    assert ok(s.dispatch("query.show", name="orders"))["sql"] == "SELECT 'mine'"
    theirs = ok(s.dispatch("query.show", name="personal:orders", rev=1))
    assert (theirs["name"], theirs["sql"], theirs["count"]) == ("personal:orders", ORDERS, 2)
    assert theirs["id"] == f"personal:{made['id']}"
    diff = ok(s.dispatch("query.diff", name="personal:orders", a=1, b=2))["diff"]
    assert diff.startswith("--- personal:orders revision 1\n")
    save(personal)  # the first text again
    assert names(s.dispatch("query.search", text="amount")) == ["zz", "personal:orders"]
    assert names(s.dispatch("query.search", text="amount", limit=1)) == ["zz"]


def test_a_tenant_changes_none_of_personal_s_queries(s, personal):
    save(personal)
    save(s, name="mine")
    for op, params in (
        ("query.save", {"name": "personal:orders", "sql": "SELECT 2", "engine": "sqlite"}),
        ("query.save", {"name": "personal:new", "sql": "SELECT 2", "engine": "sqlite"}),
        ("query.rename", {"name": "personal:orders", "to": "x"}),
        ("query.rename", {"name": "mine", "to": "personal:mine"}),
    ):
        e = refused(s.dispatch(op, **params), "PERSONAL_READ_ONLY")
        assert "personal session" in e.hint
    res = s.personal.dispatch("query.save", name="orders", sql="SELECT 2", engine="sqlite")
    refused(res, "PERSONAL_READ_ONLY")
    assert ok(s.personal.dispatch("query.show", name="orders"))["sql"] == ORDERS
    assert names(s.personal.dispatch("query.list")) == ["orders"]
    assert names(personal.dispatch("query.list")) == ["orders"]
    assert ok(personal.dispatch("query.show", name="orders"))["count"] == 1


@pytest.mark.parametrize("verb", VERBS)
def test_a_tenant_runs_none_of_personal_s_queries_until_it_has_a_copy(s, personal, local, verb):
    save(personal, sql="SELECT 1 AS n")
    e = refused(
        s.dispatch(f"query.{verb}", name="personal:orders", profile=local), "PERSONAL_NOT_COPIED"
    )
    assert "toft query show personal:orders" in e.hint and "toft query save orders" in e.hint
    # through `s.personal` too, which would read personal's own profiles
    res = s.personal.dispatch(f"query.{verb}", name="orders", profile=local)
    assert "personal:orders" in refused(res, "PERSONAL_NOT_COPIED").message
    # the hint, followed: the query is the tenant's own then, and runs
    theirs = ok(s.dispatch("query.show", name="personal:orders"))
    save(s, name="orders", sql=theirs["sql"], engine=theirs["engine"])
    got = s.dispatch(f"query.{verb}", name="orders", profile=local)
    assert got.ok and got.value.to_pylist() == [{"n": 1}]


def test_personal_runs_its_own_queries(personal, app_db):
    save(personal)
    add_profile(personal, "local", "sqlite", settings={"path": str(app_db)})
    for name in ("orders", "personal:orders"):  # in personal the prefix names its own
        got = personal.dispatch(
            "query.fetch_all", name=name, profile="local", binds={"region": "EU"}
        )
        assert got.ok and got.value.num_rows == 3 and got.report["query"] == "orders"


def test_one_tenant_never_sees_another_s_queries(s):
    save(s, sql=ORDERS)
    with inline_session("other", modules=MODULES) as other:
        assert names(other.dispatch("query.list")) == []
        assert names(other.dispatch("query.search", text="orders")) == []
        e = refused(other.dispatch("query.show", name="orders"), "QUERY_NOT_FOUND")
        assert "Did you mean" not in e.hint
        refused(other.dispatch("query.show", name="t:orders"), "BAD_QUERY_NAME")
        save(other, sql="SELECT 'other'")
    assert ok(s.dispatch("query.show", name="orders"))["sql"] == ORDERS
    assert folder("other").is_dir()


def test_an_archived_tenant_reads_its_queries_and_changes_none(s):
    with inline_session("old", modules=MODULES) as old:
        made = save(old)
        ok(old.dispatch("query.draft", of=made["id"], sql="SELECT 1"))
    tenant_command("tenant.archive", name="old")
    with inline_session("old", modules=MODULES) as old:
        res = old.dispatch("query.save", name="orders", sql="SELECT 2", engine="sqlite")
        refused(res, "TENANT_ARCHIVED")
        refused(old.dispatch("query.rename", name="orders", to="x"), "TENANT_ARCHIVED")
        for op, params in (
            ("query.draft", {"of": made["id"], "sql": "SELECT 2"}),
            ("query.draft", {"of": "new", "sql": "SELECT 2"}),
            ("query.draft", {"of": made["id"], "discard": True, "base": 1}),
            ("query.remember", {"of": made["id"], "size": 50}),
        ):
            refused(old.dispatch(op, **params), "TENANT_ARCHIVED")
        assert ok(old.dispatch("query.typed", of=made["id"]))["sql"] == "SELECT 1"
        assert names(old.dispatch("query.list")) == ["orders"]
        assert ok(old.dispatch("query.show", name="orders"))["sql"] == ORDERS


def test_a_draft_stays_at_its_own_level(s, personal):
    made = save(personal)
    ok(personal.dispatch("query.draft", of=made["id"], sql="SELECT 1"))
    ok(personal.dispatch("query.draft", of="new", sql="SELECT 2"))
    assert ok(s.dispatch("query.drafts"))["drafts"] == []
    assert ok(s.dispatch("query.typed", of="new"))["sql"] is None
    ref = f"personal:{made['id']}"
    ok(s.dispatch("query.draft", of="new", sql="SELECT 'mine'"))
    refused(s.dispatch("query.typed", of="personal:new"), "QUERY_NOT_FOUND")  # not the tenant's
    e = refused(s.dispatch("query.typed", of=ref), "QUERY_NOT_FOUND")
    assert "toft --tenant personal query drafts" in e.hint
    for op, params in (
        ("query.draft", {"sql": "SELECT 3", "base": 1}),
        ("query.draft", {"discard": True, "base": 1}),
        ("query.remember", {"size": 50}),
    ):
        refused(s.dispatch(op, of=ref, **params), "PERSONAL_READ_ONLY")
        refused(s.personal.dispatch(op, of=made["id"], **params), "PERSONAL_READ_ONLY")
    assert ok(personal.dispatch("query.typed", of=ref))["sql"] == "SELECT 1"


def test_personal_names_its_new_query_with_the_prefix_too(personal):
    new = {"sql": "SELECT 1", "name": "orders", "engine": "oracle", "description": "All"}
    ok(personal.dispatch("query.draft", of="personal:new", **new))
    (one,) = ok(personal.dispatch("query.drafts"))["drafts"]
    assert (one["of"], one["name"], one["engine"]) == ("new", "orders", "oracle")
    told = refused(
        personal.dispatch("query.draft", of="personal:new", sql="", rev=1), "INVALID_PARAMS"
    )
    assert "only a query that is there has `rev`" in told.message


def test_a_read_makes_nothing(s):
    assert ok(s.dispatch("query.drafts"))["drafts"] == []
    assert ok(s.dispatch("query.typed", of="new"))["edit"] == 0
    assert names(s.dispatch("query.list")) == []
    assert names(s.dispatch("query.search", text="x")) == []
    refused(s.dispatch("query.show", name="orders"), "QUERY_NOT_FOUND")
    refused(s.dispatch("query.show", name="personal:orders"), "QUERY_NOT_FOUND")
    for level in ("t", "personal"):
        assert not folder(level).exists()
        assert not (folder(level).parents[1] / "catalogs" / "query.sqlite").exists()


def test_a_name_near_one_of_personal_s_says_so(s, personal):
    save(personal)
    e = refused(s.dispatch("query.show", name="orders"), "QUERY_NOT_FOUND")
    assert "Did you mean `personal:orders`?" in e.hint
    e = refused(s.dispatch("query.show", name="personal:order"), "QUERY_NOT_FOUND")
    assert "Did you mean `personal:orders`?" in e.hint


def test_an_outdated_personal_is_left_out_with_a_warning(s, personal, monkeypatch):
    save(personal)
    save(s, name="mine")
    newer = (*MIGRATIONS, "CREATE TABLE later (id TEXT) STRICT")
    monkeypatch.setattr(QueryCatalog, "MIGRATIONS", newer)
    save(s, name="mine", sql="SELECT 2")  # the tenant's own is brought up to date by a write
    for op, params in (("query.list", {}), ("query.search", {"text": "mine"})):
        res = s.dispatch(op, **params)
        assert res.status is Status.SUCCESS
        assert [r["name"] for r in res.report["queries"]] == ["mine"]
        assert [w.code for w in res.warnings] == ["CATALOG_OUTDATED"]
        assert "toft --tenant personal query list" in res.warnings[0].hint
    refused(s.dispatch("query.show", name="personal:orders"), "CATALOG_OUTDATED")


def test_a_run_of_a_read_of_personal_s_names_none_of_its_artifacts(s, personal):
    save(personal)
    res = s.dispatch("query.show", name="personal:orders")
    assert ok(res) and res.artifacts == ()
    assert "personal:orders" in json.dumps(ok(s.dispatch("runs.show", run_id=res.run_id)))


def test_a_read_of_personal_s_is_made_again(s, personal):
    save(personal)
    first = s.dispatch("query.show", name="personal:orders").run_id
    assert ok(s.dispatch("runs.rerun", run_id=first))["sql"] == ORDERS
