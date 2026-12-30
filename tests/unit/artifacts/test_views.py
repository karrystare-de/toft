"""Saved views, pins and recent artifacts, kept per level (ticket 13, criterion 6)."""

from __future__ import annotations

from functools import partial
from importlib import import_module
from itertools import count

from toft.artifacts.catalog import ArtifactCatalog
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session

from .conftest import as_, err, ok, reg


def views(s, **kw) -> dict:
    return ok(s.dispatch("artifacts.views", **kw))


def test_a_view_is_saved_listed_and_deleted(s):
    assert views(s) == {"views": [], "pins": [], "recent": []}
    saved = views(
        s, action="save", name="weekly", filter={"type": "report", "tags": ["q3"]},
        columns=["name", "stage", "updated_at"], sort="-updated_at",
    )  # fmt: skip
    assert saved["name"] == "weekly"
    (view,) = views(s)["views"]
    assert view["name"] == "weekly"
    assert view["filter"] == {"type": "report", "tags": ["q3"]}
    assert (view["columns"], view["sort"]) == (["name", "stage", "updated_at"], "-updated_at")
    views(s, action="save", name="weekly", filter={"status": "archived"})  # saved again: replaced
    (view,) = views(s)["views"]
    assert view["filter"] == {"status": "archived"} and view["columns"] == []
    views(s, action="delete", name="weekly")
    assert views(s)["views"] == []
    e = err(s.dispatch("artifacts.views", action="delete", name="weekly"), "VIEW_NOT_FOUND")
    assert "toft artifacts views" in e.hint


def test_deleting_a_view_says_all_it_held_and_a_dry_run_what_it_holds(s):
    held = {"name": "weekly", "filter": {"type": "report"}, "columns": ["name"], "sort": "-name"}
    views(s, action="save", **held)
    said = views(s, action="delete", name="weekly", dry_run=True)
    assert said == {"action": "delete", "dry_run": True, **held, "pinned": False}
    assert len(views(s)["views"]) == 1
    for dry_run in (True, False):
        gone = s.dispatch("artifacts.views", action="delete", name="weekyl", dry_run=dry_run)
        assert "Did you mean `weekly`?" in err(gone, "VIEW_NOT_FOUND").hint
    assert views(s, action="delete", name="weekly") == {**said, "dry_run": False}
    assert views(s)["views"] == []


def test_a_dry_run_of_each_action_changes_nothing_and_says_what_then_happens(s):
    a, b = reg(s, "a"), reg(s, "b")
    views(s, action="save", name="old")
    views(s, action="pin", id=b)
    for given in (
        {"action": "save", "name": "new", "filter": {"type": "report"}},
        {"action": "save", "name": "old", "filter": {"type": "report"}},
        {"action": "pin", "name": "old"},
        {"action": "unpin", "name": "old"},
        {"action": "pin", "id": a},
        {"action": "unpin", "id": b},
        {"action": "visit", "id": a},
    ):
        before = views(s)
        said = views(s, **given, dry_run=True)
        assert views(s) == before
        assert views(s, **given) == {**said, "dry_run": False} and views(s) != before
    e = err(s.dispatch("artifacts.views", action="unpin", id=b, dry_run=True), "VIEW_NOT_FOUND")
    assert "not pinned" in e.message


def test_a_view_is_checked_before_it_is_saved(s):
    e = err(s.dispatch("artifacts.views", action="save", name="v", filter={"tpye": "report"}),
            "INVALID_PARAMS")  # fmt: skip
    assert "Did you mean `type`?" in e.hint
    e = err(s.dispatch("artifacts.views", action="save", name="v", columns=["nmae"]),
            "INVALID_PARAMS")  # fmt: skip
    assert "Did you mean `name`?" in e.hint
    err(s.dispatch("artifacts.views", action="save", name="v", sort="-size"), "INVALID_PARAMS")
    err(s.dispatch("artifacts.views", action="save", name="v", sort="links"), "INVALID_PARAMS")
    e = err(s.dispatch("artifacts.views", action="save"), "INVALID_PARAMS")
    assert "NAME" in e.hint
    e = err(s.dispatch("artifacts.views", action="pin", filter={"type": "x"}), "INVALID_PARAMS")
    assert "--id" in e.hint
    assert views(s)["views"] == []


def test_pins_and_recent_artifacts_are_kept(s):
    a, b = reg(s, "a"), reg(s, "b")
    views(s, action="pin", id=a)
    views(s, action="pin", id="b")  # by name, kept by id
    views(s, action="pin", id=a)  # pinned again: nothing changes
    assert [p["id"] for p in views(s)["pins"]] == [b, a]  # the newest pin first
    views(s, action="unpin", id=a)
    assert [(p["id"], p["name"]) for p in views(s)["pins"]] == [(b, "b")]
    err(s.dispatch("artifacts.views", action="unpin", id=a), "VIEW_NOT_FOUND")
    for aid in (a, b, a):
        views(s, action="visit", id=aid)
    assert [r["id"] for r in views(s)["recent"]] == [a, b]  # once each, the newest first


def test_pins_and_recent_artifacts_say_what_a_screen_opens_them_by(s):
    """A page that opens by its name opens none that is archived, and a design has its own."""
    old, plan = reg(s, "old"), reg(s, "plan", kind="design")
    for aid in (old, plan):
        views(s, action="pin", id=aid)
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    said = [(p["id"], p["status"], p["kind"]) for p in ok(s.read("artifacts.saved"))["pins"]]
    assert said == [(plan, "active", "design"), (old, "archived", None)]


def test_a_pin_of_personals_says_so_when_what_it_names_is_gone(home):
    with Session("personal") as p:
        theirs = reg(p, "theirs")
    with Session("acme") as s:
        views(s, action="pin", id=f"personal:{theirs}")
        (pin,) = ok(s.read("artifacts.saved"))["pins"]
        assert (pin["id"], pin["name"]) == (f"personal:{theirs}", "personal:theirs")
        with ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), "personal")) as catalog:
            catalog.delete(theirs)  # a tenant's pin is not in the catalog it goes from
        (pin,) = ok(s.read("artifacts.saved"))["pins"]
        assert pin["id"] == f"personal:{theirs}"
        assert (pin["type"], pin["status"], pin["kind"]) == ("-", "missing", None)
        gone = {"action": "unpin", "id": f"personal:{theirs}", "name": "(gone)", "dry_run": False}
        said = views(s, action="unpin", id=f"personal:{theirs}", dry_run=True)
        assert said == {**gone, "dry_run": True}  # and it is there yet, for the next call
        # or it would stay for good
        assert views(s, action="unpin", id=f"personal:{theirs}") == gone
        assert ok(s.read("artifacts.saved"))["pins"] == []
        err(s.dispatch("artifacts.views", action="unpin", id=f"personal:{theirs}"),
            "ARTIFACT_NOT_FOUND")  # fmt: skip


def test_the_one_looked_at_last_is_the_first_though_the_clock_was_put_back(s, monkeypatch):
    made = [reg(s, f"r{n}") for n in range(23)]
    for clock, some in (("Z", made[:21]), ("A", made[21:])):  # a row's id has its time in front
        ids = (f"{clock}{n:025}" for n in count())
        monkeypatch.setattr(import_module("toft.artifacts.views"), "new_id", partial(next, ids))
        for aid in some:
            views(s, action="visit", id=aid)
            views(s, action="pin", id=aid)
    assert [r["id"] for r in views(s)["recent"]] == made[::-1][:20]
    assert [r["id"] for r in views(s)["pins"]] == made[::-1]


def test_recent_artifacts_keep_the_newest_twenty(s):
    made = [reg(s, f"r{n}") for n in range(23)]
    for aid in made:
        views(s, action="visit", id=aid)
    assert [r["id"] for r in views(s)["recent"]] == made[::-1][:20]


def test_views_are_per_level(home):
    with Session("personal") as p:
        ok(p.dispatch("artifacts.views", action="save", name="mine", filter={"type": "note"}))
    with Session("acme") as s:
        assert views(s)["views"] == []  # the tenant's own
        assert [v["name"] for v in views(s.personal)["views"]] == ["mine"]  # read from personal
        e = err(s.personal.dispatch("artifacts.views", action="save", name="x"),
                "PERSONAL_READ_ONLY")  # fmt: skip
        assert "personal session" in e.hint
    with Session("beta") as s:
        assert views(s)["views"] == []


def test_a_view_can_be_pinned_and_comes_first(s):
    for name in ("a", "b", "c"):
        views(s, action="save", name=name)
    assert views(s, action="pin", name="c") == {"action": "pin", "name": "c", "dry_run": False}
    views(s, action="pin", name="c")  # again: nothing changes
    assert [(v["name"], v["pinned"]) for v in views(s)["views"]] == [
        ("c", True), ("a", False), ("b", False),
    ]  # fmt: skip
    views(s, action="save", name="c", filter={"type": "note"})  # saved again: still pinned
    assert views(s)["views"][0]["pinned"] is True
    views(s, action="unpin", name="c")
    assert [v["name"] for v in views(s)["views"]] == ["a", "b", "c"]
    err(s.dispatch("artifacts.views", action="unpin", name="c"), "VIEW_NOT_FOUND")
    e = err(s.dispatch("artifacts.views", action="pin", name="aa"), "VIEW_NOT_FOUND")
    assert "Did you mean `a`?" in e.hint
    e = err(s.dispatch("artifacts.views", action="pin"), "INVALID_PARAMS")
    assert "--id" in e.hint and "NAME" in e.hint


def test_a_view_holds_every_filter_and_no_sort_of_find(s):
    given = {"kind": "table", "level": "all", "since": "7d", "text": "q3", "stage": "designed"}
    views(s, action="save", name="v", filter=given, sort="-name")
    assert views(s)["views"][0]["filter"] == given
    for key, value in (("sort", "name"), ("wide", "true")):
        e = err(s.dispatch("artifacts.views", action="save", name="v", filter={key: value}),
                "INVALID_PARAMS")  # fmt: skip
        assert key in e.message


def test_the_console_reads_the_same_and_how_many_each_view_shows(s):
    a = reg(s, "a")
    reg(s, "n", type_="note")
    views(s, action="save", name="notes", filter={"type": "note"})
    views(s, action="pin", id=a)
    views(s, action="visit", id=a)
    saved = ok(s.read("artifacts.saved"))
    assert [view.pop("valid") for view in saved["views"]] == [True]  # and it could be saved again
    assert saved == views(s)
    (view,) = ok(s.read("artifacts.saved", counted=True))["views"]
    assert view["artifacts"] == 1
    assert s.read("artifacts.views").errors[0].code == "NOT_A_READ"  # it may change something


def test_a_view_says_how_many_it_shows_with_what_is_in_the_trash_or_without(s):
    """The Knowledge home lists the trash by itself, and Artifacts among what is archived."""
    _, thrown, old, here = (
        reg(s, name, type_="document", who="writer") for name in ("plan", "thrown", "old", "here")
    )
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    ok(as_(s, "writer", "artifacts.set_status", id=thrown, status="archived", because="gone"))
    views(s, action="save", name="all of them", filter={"type": "document", "status": "all"})
    counted = [
        ok(s.read("artifacts.saved", counted=True, **more))["views"][0]["artifacts"]
        for more in ({}, {"trash": True}, {"trash": False})
    ]
    assert counted == [4, 4, 3]
    for one in (thrown, here):
        views(s, action="pin", id=one)
    assert {one["name"]: one["gone"] for one in views(s)["pins"]} == {"thrown": True, "here": False}


def test_a_visit_is_recorded_as_no_run_and_refused_where_a_change_is(home):
    with Session("personal") as me:
        mine = reg(me, "mine")
    with Session("acme") as s:
        aid = reg(s, "a")
        before = ok(s.read("runs.list", all=True))["runs"]
        said = {"id": aid, "name": "a"}
        assert ok(s.dispatch("artifacts.visit", id=aid)) == {**said, "pinned": False}
        views(s, action="pin", id=aid)
        assert ok(s.dispatch("artifacts.visit", id=aid)) == {**said, "pinned": True}
        views(s, action="unpin", id=aid)
        ok(s.dispatch("artifacts.visit", id=f"personal:{mine}"))
        after = ok(s.read("runs.list", all=True))["runs"]
        assert [r for r in after if r["operation"] != "artifacts.views"] == before
        recent = [(r["id"], r["name"]) for r in ok(s.read("artifacts.saved"))["recent"]]
        assert recent == [(f"personal:{mine}", "personal:mine"), (aid, "a")]
        err(s.personal.dispatch("artifacts.visit", id=mine), "PERSONAL_READ_ONLY")
    with Session("beta") as other:
        assert ok(other.read("artifacts.saved"))["recent"] == []


def test_a_view_may_show_the_columns_of_a_wide_list(s):
    views(s, action="save", name="v", columns=["name", "links", "level", "broken"])
    (view,) = views(s)["views"]
    assert view["columns"] == ["name", "links", "level", "broken"]
