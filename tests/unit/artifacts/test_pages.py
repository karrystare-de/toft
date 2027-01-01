"""Recent and what is pinned in a level, things and pages of the console alike
(`toft.artifacts.pages`, ticket 155): beside the artifacts, and in no other level."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.cli.main import main
from toft.core.ids import new_id
from toft.core.level_copy import carry_over
from toft.dispatch import Where, Whereabouts
from toft.session import Session
from toft.testing import clock_at

from .conftest import MARKER, THINGS, as_, catalog_bytes, err, ok, reg

FAILED = "runs?status=failed"


def views(s: Session, **kw) -> dict:
    return ok(s.dispatch("artifacts.views", **kw))


def visit(s: Session, page: str, title: str | None = None) -> dict:
    return ok(s.dispatch("artifacts.visit", page=page, title=title))


def menu(s: Session, **kw) -> dict:
    return ok(s.read("artifacts.pages", **kw))


def recent(s: Session, **kw) -> list[str]:
    """What was opened last, each as its address has it, or its artifact's id."""
    return [one["page"] or one["id"] for one in menu(s, **kw)["recent"]]


def by_day(s: Session) -> list[tuple[str, str]]:
    """As "All of them" has it: each with the day that it was open."""
    rows = menu(s, limit=100, by_day=True)["recent"]
    return [(one["page"] or one["id"], one["day"]) for one in rows]


def kept(s: Session) -> list[dict]:
    """What the console keeps of it, to take a forget back."""
    return ok(s.read("artifacts.visits"))["visits"]


def pinned(s: Session) -> list[str]:
    return [one["page"] or one["id"] for one in menu(s)["pins"]]


def set_version(catalog: Path, version: int) -> None:
    """As of an older toft, whose personal no tenant can read, or as of this one again."""
    with sqlite3.connect(catalog) as con:
        con.execute(f"PRAGMA user_version = {version}")
    con.close()


def document(s: Session, name: str, **kw) -> str:
    return reg(s, name, type_="document", who="writer", **kw)


def put_away(s: Session, doc: str, state: Where | None = Where.TRASH) -> None:
    """To the trash, as its module does it; `state`: where that says it is from then on."""
    ok(as_(s, "writer", "artifacts.set_status", id=doc, status="archived", because="gone"))
    THINGS[doc] = None if state is None else Whereabouts(state)


def brought_back(s: Session, doc: str) -> None:
    THINGS[doc] = Whereabouts(Where.THERE)
    ok(as_(s, "writer", "artifacts.set_status", id=doc, status="active"))


# -- Recent ----------------------------------------------------------------------------------------


def test_a_screen_a_list_and_a_thing_are_opened_each_once_the_newest_first(s):
    doc = document(s, "Plan", kind="design")
    for page, title in (
        ("runs", "Runs and jobs"),
        (f"documents/{doc}", "another title"),
        (FAILED, "Runs and jobs: Status failed"),
        ("runs", "Runs and jobs"),
    ):
        visit(s, page, title)
    assert [
        (one["page"], one["id"], one["type"], one["kind"], one["name"]) for one in menu(s)["recent"]
    ] == [
        ("runs", None, "screen", None, "Runs and jobs"),
        (FAILED, None, "list", None, "Runs and jobs: Status failed"),
        (None, doc, "document", "design", "Plan"),  # the thing's own name, whatever was said
    ]


def test_it_counts_at_its_newest_time_by_the_day_it_was_here(s):
    with clock_at(datetime(2027, 1, 1, 9, tzinfo=UTC)) as clock:
        visit(s, "runs")
        clock.move(days=4)
        visit(s, "runs")
    (one,) = menu(s)["recent"]
    assert (one["at"][:16], one["day"]) == ("2027-01-05T09:00", "2027-01-05")


def test_all_of_them_has_a_page_once_for_each_day_it_was_open(s):
    """What was open on Monday is there though it was open on Tuesday too. The menu has it once."""
    with clock_at(datetime(2027, 1, 4, 9).astimezone()) as clock:
        for page in ("runs", "tasks", "runs"):
            visit(s, page)
            clock.move(minutes=1)
        clock.move(days=1)
        for page in ("runs", "inbox", "runs"):
            visit(s, page)
            clock.move(hours=1)
    monday, tuesday = "2027-01-04", "2027-01-05"
    assert by_day(s) == [
        ("runs", tuesday), ("inbox", tuesday), ("runs", monday), ("tasks", monday),
    ]  # fmt: skip
    said = menu(s)
    assert [(one["page"], one["day"]) for one in said["recent"]] == [
        ("runs", tuesday), ("inbox", tuesday), ("tasks", monday),
    ]  # fmt: skip
    assert said["all"] == 4
    assert said["recent"][0]["at"] > said["recent"][1]["at"]  # the newest time that it was open
    assert [one["page"] for one in menu(s, limit=2)["recent"]] == ["runs", "inbox"]
    assert [one["page"] for one in views(s)["recent"]] == ["runs", "inbox", "tasks"]


def test_a_day_begins_at_midnight_where_its_owner_is(s):
    with clock_at(datetime(2027, 1, 4, 23, 58).astimezone()) as clock:
        for _ in range(4):  # 23:58, 23:59, 0:00 and 0:01
            visit(s, "runs")
            clock.move(minutes=1)
    assert by_day(s) == [("runs", "2027-01-05"), ("runs", "2027-01-04")]


SEEN_TWICE = """
from datetime import UTC, datetime
from toft.testing import clock_at, inline_session

with inline_session() as s, clock_at(datetime(2027, 1, 4, 9, 30, tzinfo=UTC)) as clock:
    for _ in range(2):
        s.dispatch("artifacts.visit", page="runs").raise_for_error()
        clock.move(hours=1)
    said = s.read("artifacts.pages", by_day=True).raise_for_error().report["recent"]
print([one["day"] for one in said])
"""


@pytest.mark.parametrize(
    ("zone", "days"),
    [
        ("TST-14", ["2027-01-05", "2027-01-04"]),  # east of Greenwich: 23:30, and 0:30
        ("TST+12", ["2027-01-03"]),
    ],
)
def test_that_day_is_the_computer_s_own_and_not_utc_s(tmp_path, zone, days):
    env = {**os.environ, "TZ": zone, "TOFT_HOME": str(tmp_path / "home")}
    out = subprocess.run([sys.executable, "-c", SEEN_TWICE], env=env, capture_output=True,
                         text=True, timeout=120, check=True)  # fmt: skip
    assert out.stdout.strip() == str(days)


def test_the_last_hundred_can_be_asked_for_with_a_filter_and_the_menu_s_few(s):
    made = [document(s, f"Paper {n}") for n in range(103)]
    for doc in made:
        visit(s, f"documents/{doc}")
    assert recent(s, limit=1000) == made[::-1][:100]
    assert recent(s, limit=8) == made[::-1][:8]
    assert len(recent(s)) == 20
    said = menu(s, limit=5, text="PÀPER 10")
    assert [one["name"] for one in said["recent"]] == [
        "Paper 102", "Paper 101", "Paper 100", "Paper 10",
    ]  # fmt: skip
    assert said["all"] == 100  # that there are, whatever is asked for
    err(s.read("artifacts.pages", limit=0), "INVALID_PARAMS")


def test_a_day_of_a_page_counts_among_the_last_hundred(s):
    days = [f"daily/2026-11-{day:02}" for day in range(1, 31)]
    with clock_at(datetime(2027, 1, 1, 9).astimezone()) as clock:
        for _ in range(4):
            for page in days:
                visit(s, page)
            clock.move(days=1)
    assert recent(s, limit=1000) == days[::-1]
    said = by_day(s)
    assert (len(said), menu(s)["all"]) == (100, 100)
    assert said[-1] == (days[20], "2027-01-01")  # the oldest twenty went


def test_what_is_pinned_is_not_among_the_recent_but_when_all_are_asked_for(s):
    doc = document(s, "Plan")
    for page in ("runs", FAILED, f"documents/{doc}"):
        visit(s, page)
    views(s, action="pin", id=doc)
    views(s, action="pin", page=FAILED, title="Failed")
    assert recent(s) == ["runs"]
    everything = menu(s, by_day=True)
    assert [(one["page"] or one["id"], one["pinned"]) for one in everything["recent"]] == [
        (doc, True), (FAILED, True), ("runs", False),
    ]  # fmt: skip
    views(s, action="unpin", id=doc)
    assert recent(s) == [doc, "runs"]


def test_a_thing_is_one_whatever_address_it_was_opened_at(s):
    doc = document(s, "Plan", kind="design")
    for page in (f"documents/{doc}", f"design/{doc}", f"artifacts/{doc}", "documents/Plan"):
        assert visit(s, page)["id"] == doc
    assert recent(s) == [doc]


def test_each_thing_has_its_address_by_its_name_or_its_id(s):
    """`maker` and `writer` stand in for the modules: the pages are of any type they register."""
    note = reg(s, "n", type_="note")
    assert visit(s, f"artifacts/{note}")["id"] == note
    err(s.dispatch("artifacts.visit", page=f"tasks/{note}"), "PAGE_NOT_FOUND")  # no task
    err(s.dispatch("artifacts.visit", page=f"documents/{new_id()}"), "PAGE_NOT_FOUND")
    assert recent(s) == [note]


def test_a_run_is_named_by_its_operation_and_what_it_was_about(s, home):
    """What it was about is run history's alone: it may be a param of the run."""
    run = s.dispatch("artifacts.find", text="ledger").run_id
    visit(s, f"runs/{run}", "what the page says")
    (one,) = menu(s)["recent"]
    assert (one["page"], one["type"], one["id"]) == (f"runs/{run}", "run", None)
    assert one["name"] == "artifacts.find ledger"
    err(s.dispatch("artifacts.visit", page=f"runs/{new_id()}", title="x"), "PAGE_NOT_FOUND")
    s.close()
    assert b"ledger" in catalog_bytes(home, name="runs")
    assert b"ledger" not in catalog_bytes(home)


def test_a_day_and_a_week_are_named_by_their_date(s):
    visit(s, "daily/2026-12-30", "Daily log, yesterday")
    visit(s, "review/2026-W53", "what the page says")
    assert [(one["type"], one["name"]) for one in menu(s)["recent"]] == [
        ("week", "Weekly review, week 53 of 2026"), ("day", "Daily log, Wed 30 Dec 2026"),
    ]  # fmt: skip


def test_a_thing_that_is_no_artifact_is_called_as_its_page_calls_it(s):
    raw = ok(s.dispatch("storage.create", scope="work/raw", kind="folder"))["id"]
    with ArtifactCatalog(s_catalog()) as cat:  # as if it could not be made then
        cat.execute("DELETE FROM artifacts WHERE id = ?", (raw,))
    visit(s, "storage/scopes/work%2Fraw", "work/raw")
    visit(s, "commands/artifacts.find", "artifacts.find")
    visit(s, "templates/decision", "Decision template")
    assert [(one["page"], one["type"], one["name"], one["gone"]) for one in menu(s)["recent"]] == [
        ("templates/decision", "template", "Decision template", False),
        ("commands/artifacts.find", "operation", "artifacts.find", False),
        ("storage/scopes/work%2Fraw", "scope", "work/raw", False),
    ]
    # a page that found nothing says no title, and what stood in its address is not kept
    err(s.dispatch("artifacts.visit", page="templates/decision"), "PAGE_NOT_FOUND")


@pytest.mark.parametrize("page", ["commands/hunter2", "storage/scopes/hunter2", "queries/hunter2",
                                  "lakes/hunter.two", "lakes/personal:a.b"])  # fmt: skip
def test_what_its_module_does_not_know_is_not_kept_whatever_its_page_calls_itself(s, page):
    err(s.dispatch("artifacts.visit", page=page, title="A page"), "PAGE_NOT_FOUND")
    err(s.dispatch("artifacts.views", action="pin", page=page, title="A page"), "PAGE_NOT_FOUND")


def test_what_became_an_artifact_since_is_opened_and_pinned_as_that(s):
    """A template that toft has built in, until its owner writes their own."""
    with clock_at(datetime(2027, 1, 4, 9).astimezone()):
        visit(s, "templates/decision", "Decision template")
        views(s, action="pin", page="templates/decision", title="Decision template")
        own = reg(s, "decision template", type_="template", who="writer")
        visit(s, "templates/decision", "Decision template")
    assert (pinned(s), recent(s, by_day=True)) == ([own], [own])


def test_it_is_that_on_each_day_it_was_open(s):
    with clock_at(datetime(2027, 1, 4, 9).astimezone()) as clock:
        for _ in range(3):
            visit(s, "templates/decision", "Decision template")
            clock.move(days=1)
        own = reg(s, "decision template", type_="template", who="writer")
        clock.move(days=-1)
        visit(s, f"artifacts/{own}")  # on a day that the page has too
        assert len(by_day(s)) == 4
        clock.move(days=1)
        visit(s, "templates/decision", "Decision template")
    assert by_day(s) == [(own, f"2027-01-0{day}") for day in (7, 6, 5, 4)]


def s_catalog() -> Path:
    from toft.core.tenant import TenantContext, toft_home

    return TenantContext.at(toft_home(), "acme").root / "catalogs" / "artifacts.sqlite"


def test_a_visit_is_no_run_and_refused_where_a_change_is(home):
    with Session("personal") as me:
        mine = reg(me, "mine")
    with Session("acme") as s:
        before = ok(s.read("runs.list", all=True))["runs"]
        visit(s, "runs")
        visit(s, f"artifacts/personal:{mine}")
        assert recent(s) == [f"personal:{mine}", "runs"]
        assert ok(s.read("runs.list", all=True))["runs"] == before
        err(s.personal.dispatch("artifacts.visit", page="runs"), "PERSONAL_READ_ONLY")
    assert main(["tenant", "archive", "acme"]) == 0
    with Session("acme", opened_by="script") as s:
        err(s.dispatch("artifacts.visit", page="tasks"), "TENANT_ARCHIVED")
        assert recent(s) == [f"personal:{mine}", "runs"]  # and it can still be read


# -- pins ------------------------------------------------------------------------------------------


def test_pins_are_in_their_owner_s_order_and_a_new_one_is_last(s):
    doc = document(s, "Plan")
    for given in ({"page": "runs"}, {"id": doc}, {"page": FAILED}, {"page": "runs"}):
        views(s, action="pin", **given)
    assert pinned(s) == ["runs", doc, FAILED]
    assert [one["place"] for one in menu(s)["pins"]] == [1, 2, 3]
    assert views(s, action="move", page=FAILED, place=1)["place"] == 1
    assert pinned(s) == [FAILED, "runs", doc]
    views(s, action="move", page=FAILED, place=2)
    assert pinned(s) == ["runs", FAILED, doc]
    assert views(s, action="move", id="Plan", place=99)["place"] == 3
    views(s, action="move", page="runs", place=99)
    assert pinned(s) == [FAILED, doc, "runs"]
    views(s, action="unpin", page=FAILED)
    views(s, action="pin", page=FAILED, place=2)
    assert pinned(s) == [doc, FAILED, "runs"]
    err(s.dispatch("artifacts.views", action="move", page="tasks", place=1), "VIEW_NOT_FOUND")
    err(s.dispatch("artifacts.views", action="move", page="runs"), "INVALID_PARAMS")
    err(s.dispatch("artifacts.views", action="move", page="runs", place=0), "INVALID_PARAMS")
    err(s.dispatch("artifacts.views", action="move", place=1), "INVALID_PARAMS")


def test_a_thirteenth_is_refused_with_the_reason(s):
    made = [document(s, f"d{n}") for n in range(14)]
    for doc in made[:12]:
        views(s, action="pin", id=doc)
    for given in ({"id": made[12]}, {"page": "runs"}, {"page": "runs", "dry_run": True}):
        refused = err(s.dispatch("artifacts.views", action="pin", **given), "PINS_FULL")
        assert "at most 12" in refused.message and "unpin" in refused.hint
    assert pinned(s) == made[:12]
    views(s, action="pin", id=made[3])  # it is there: nothing changes, and nothing is refused
    views(s, action="unpin", id=made[0])
    views(s, action="pin", id=made[12])
    assert pinned(s) == made[1:13]


def test_only_what_is_in_sight_takes_one_of_the_twelve_places(s):
    made = [document(s, f"d{n}") for n in range(13)]
    for doc in made[:12]:
        views(s, action="pin", id=doc)
    put_away(s, made[0])
    views(s, action="pin", id=made[12])
    assert pinned(s) == made[1:]
    brought_back(s, made[0])
    assert pinned(s) == made  # it has its place again, and a fourteenth is refused
    err(s.dispatch("artifacts.views", action="pin", page="runs"), "PINS_FULL")


def test_only_the_pin_of_a_filtered_list_takes_a_name(s):
    doc = document(s, "Plan")
    said = "Runs and jobs: Status failed"
    views(s, action="pin", page=FAILED, title=said)
    (one,) = menu(s)["pins"]
    assert (one["name"], one["own_name"], one["type"]) == (said, None, "list")
    views(s, action="rename", page=FAILED, name="  What broke ")
    (one,) = menu(s)["pins"]
    assert (one["name"], one["own_name"], one["page"]) == ("What broke", "What broke", FAILED)
    visit(s, FAILED, "Runs and jobs: Status went wrong")  # as a later toft calls that filter
    assert menu(s)["pins"][0]["name"] == "What broke"
    views(s, action="rename", page=FAILED)  # left empty: its page and its filter again
    assert menu(s)["pins"][0]["name"] == "Runs and jobs: Status went wrong"
    for given in ({"page": "runs"}, {"id": doc}):
        views(s, action="pin", **given)
        refused = err(s.dispatch("artifacts.views", action="rename", name="x", **given),
                      "INVALID_PARAMS")  # fmt: skip
        assert "filter" in refused.message
        err(s.dispatch("artifacts.views", action="pin", name="x", **given), "INVALID_PARAMS")
    for name in ("x" * 61, "two\nlines"):
        err(s.dispatch("artifacts.views", action="rename", page=FAILED, name=name),
            "INVALID_PARAMS")  # fmt: skip
    err(s.dispatch("artifacts.views", action="rename", page=FAILED, name=f"password={MARKER}"),
        "SECRET_IN_TEXT")  # fmt: skip
    views(s, action="pin", page="tasks?due=late", name="Late")
    assert menu(s)["pins"][-1]["name"] == "Late"


def test_a_dry_run_says_what_then_happens_and_changes_nothing(s):
    doc = document(s, "Plan")
    visit(s, "tasks")
    views(s, action="pin", page="runs")
    for given in (
        {"action": "pin", "page": FAILED, "title": "Failed"},
        {"action": "pin", "id": doc, "place": 1},
        {"action": "move", "page": FAILED, "place": 1},
        {"action": "rename", "page": FAILED, "name": "Broken"},
        {"action": "unpin", "page": FAILED},
        {"action": "visit", "page": "lakes", "title": "Lakes"},
        {"action": "forget"},
    ):
        before = menu(s)
        said = views(s, **given, dry_run=True)
        assert said["dry_run"] is True and menu(s) == before, given
        assert views(s, **given) == {**said, "dry_run": False} and menu(s) != before, given


def test_forget_empties_recent_and_leaves_the_pins(s, home):
    visit(s, "runs", "Runs and jobs")
    visit(s, FAILED, "a title to forget")
    views(s, action="pin", page="runs")
    assert views(s, action="forget") == {"action": "forget", "dry_run": False, "forgotten": 2}
    said = menu(s, by_day=True)
    assert (said["recent"], said["all"], len(said["pins"])) == ([], 0, 1)
    s.close()
    assert b"a title to forget" not in catalog_bytes(home)


def test_what_was_forgotten_comes_back_at_its_times_behind_what_was_opened_since(s):
    """What is in the trash too; but not what is gone for good since, and no day twice."""
    plan, thrown, gone = (document(s, name) for name in ("Plan", "Thrown", "Gone"))
    with clock_at(datetime(2027, 1, 4, 9).astimezone()) as clock:
        for page in ("runs", "tasks", *(f"documents/{one}" for one in (plan, thrown, gone))):
            visit(s, page, page.title())
            clock.move(minutes=1)
        put_away(s, thrown)
        clock.move(days=1)
        visit(s, FAILED, "Failed")
        was, rows = menu(s, by_day=True)["recent"], kept(s)
        assert [one["id"] or one["page"] for one in rows] == [
            FAILED, gone, thrown, plan, "tasks", "runs",
        ]  # fmt: skip
        views(s, action="forget")
        assert kept(s) == []
        ok(as_(s, "writer", "artifacts.remove", id=gone))
        clock.move(minutes=1)
        visit(s, FAILED, "Failed again")
        visit(s, "tasks", "Tasks")
        assert ok(s.dispatch("artifacts.visit_again", visits=rows)) == {"visits": 4}
    tuesday, monday = "2027-01-05", "2027-01-04"
    assert by_day(s) == [
        ("tasks", tuesday), (FAILED, tuesday), (plan, monday), ("tasks", monday), ("runs", monday),
    ]  # fmt: skip
    assert menu(s)["recent"][1]["name"] == "Failed again"
    assert menu(s, by_day=True)["recent"][2:] == [one for one in was[1:] if one["id"] != gone]
    brought_back(s, thrown)
    assert (thrown, monday) in by_day(s)
    assert ok(s.dispatch("artifacts.visit_again", visits=rows)) == {"visits": 0}  # each is there


def test_what_comes_back_is_no_more_than_the_last_hundred(s):
    for page in (f"daily/2026-{month:02}-{day:02}" for month in (8, 10) for day in range(1, 32)):
        visit(s, page)
    rows = kept(s)
    views(s, action="forget")
    for day in range(1, 32):
        visit(s, f"daily/2026-12-{day:02}")
        visit(s, f"daily/2026-05-{day:02}")
    assert ok(s.dispatch("artifacts.visit_again", visits=rows)) == {"visits": 38}
    said = [page for page, _ in by_day(s)]
    assert len(said) == 100
    assert said[61:63] == ["daily/2026-12-01", "daily/2026-10-31"]
    assert said[-1] == "daily/2026-08-25"


@pytest.mark.parametrize(
    "given",
    [
        {"page": f"runs?text={MARKER}"},
        {"page": f"{MARKER}"},
        {"id": MARKER},
        {"page": "runs", "title": f"password={MARKER}"},
        {"page": "runs", "day": MARKER},
        {"page": "runs", "at": MARKER},
        {"page": "runs", "id": new_id()},
        {},
    ],
)
def test_what_comes_back_is_held_to_what_can_be_kept(s, home, given):
    row = {"title": "x", "at": "2027-01-04T09:00:00.000+00:00", "day": "2027-01-04", **given}
    said = s.dispatch("artifacts.visit_again", visits=[row])
    assert MARKER not in str(said)
    assert [one.code for one in said.errors] in ([], ["INVALID_PARAMS"], ["SECRET_IN_TEXT"])
    assert kept(s) == []
    s.close()
    for name in ("artifacts", "runs"):
        assert MARKER.encode() not in catalog_bytes(home, name=name)


def test_personal_s_things_come_back_with_no_name_though_it_can_t_be_read(home):
    with Session("personal") as me:
        mine = document(me, "What only I call it")
    with Session("acme", opened_by="script") as s:
        err(s.personal.read("artifacts.visits"), "PAGES_OF_PERSONAL")
        visit(s, f"documents/personal:{mine}")
        rows = kept(s)
        assert [(one["id"], one["title"]) for one in rows] == [(f"personal:{mine}", "")]
        views(s, action="forget")
    catalog = home / "tenants" / "personal" / "catalogs" / "artifacts.sqlite"
    set_version(catalog, 1)
    with Session("acme", opened_by="script") as s:
        assert ok(s.dispatch("artifacts.visit_again", visits=rows)) == {"visits": 1}
    set_version(catalog, len(ArtifactCatalog.MIGRATIONS))
    with Session("acme", opened_by="script") as s:
        assert recent(s) == [f"personal:{mine}"]
    assert b"What only I" not in catalog_bytes(home)


# -- what goes, and comes back ---------------------------------------------------------------------


def test_what_is_in_the_trash_is_in_neither_list_and_comes_back_with_its_restore(s):
    kept, gone = document(s, "Kept"), document(s, "Thrown")
    for doc in (kept, gone):
        visit(s, f"documents/{doc}")
    views(s, action="pin", id=gone)
    views(s, action="pin", id=kept)
    for state in (Where.TRASH, None):  # its module can't say: it is no less gone
        put_away(s, gone, state)
        assert (pinned(s), recent(s, by_day=True)) == ([kept], [kept])
    brought_back(s, gone)
    assert (pinned(s), recent(s, by_day=True)) == ([gone, kept], [gone, kept])


def test_one_whose_module_says_no_more_than_that_it_is_not_there_is_marked_till_it_is(s):
    """A notebook whose file is not there: its module has no trash."""
    aid = reg(s, "sales.ipynb")
    visit(s, f"artifacts/{aid}")
    views(s, action="pin", id=aid)
    status = ("maker", "artifacts.set_status")
    ok(as_(s, *status, id=aid, status="archived", because="gone"))
    assert [(one["id"], one["gone"]) for one in menu(s)["pins"]] == [(aid, True)]
    assert recent(s, by_day=True) == []
    ok(as_(s, *status, id=aid, status="active"))
    assert [(one["id"], one["gone"]) for one in menu(s)["pins"]] == [(aid, False)]
    assert recent(s, by_day=True) == [aid]


def test_each_day_of_a_thing_goes_to_the_trash_with_it_and_for_good(s):
    doc = document(s, "Plan")
    with clock_at(datetime(2027, 1, 4, 9).astimezone()) as clock:
        for _ in range(2):
            visit(s, f"documents/{doc}")
            clock.move(days=1)
    was = by_day(s)
    assert was == [(doc, "2027-01-05"), (doc, "2027-01-04")]
    put_away(s, doc)
    assert (by_day(s), menu(s)["all"]) == ([], 0)
    brought_back(s, doc)
    assert by_day(s) == was
    ok(as_(s, "writer", "artifacts.remove", id=doc))
    assert by_day(s) == []


def test_a_renamed_thing_has_its_new_name(s):
    doc = document(s, "Plan")
    visit(s, f"documents/{doc}")
    views(s, action="pin", id=doc)
    ok(as_(s, "writer", "artifacts.rename", id=doc, name="Roadmap"))
    said = menu(s, by_day=True)
    assert [one["name"] for one in (*said["pins"], *said["recent"])] == ["Roadmap", "Roadmap"]
    assert recent(s, text="plan", by_day=True) == []


@pytest.mark.parametrize("how", ["its row stays", "its row goes"])
def test_what_is_gone_for_good_leaves_the_list_and_its_pin_says_so_until_it_is_taken_off(s, how):
    doc, after = document(s, "Plan"), document(s, "After")
    for one in (doc, after):
        visit(s, f"documents/{one}")
        views(s, action="pin", id=one)
    ok(as_(s, "writer", "artifacts.rename", id=doc, name="Roadmap"))
    put_away(s, doc, Where.GONE)
    if how == "its row goes":
        ok(as_(s, "writer", "artifacts.remove", id=doc))
    assert recent(s, by_day=True) == [after]
    said = menu(s)["pins"]
    assert [(one["name"], one["type"], one["gone"]) for one in said] == [
        ("Roadmap", "document", True), ("After", "document", False),
    ]  # fmt: skip
    assert views(s)["pins"] == said  # and it stays so, however often one looks
    assert views(s, action="unpin", id=doc)["name"] == "Roadmap"
    assert pinned(s) == [after]


def test_a_run_that_was_deleted_is_gone_for_good(s):
    runs = [s.dispatch("artifacts.find", text=text).run_id for text in "ab"]
    for run in runs:
        visit(s, f"runs/{run}")
        views(s, action="pin", page=f"runs/{run}")
    with sqlite3.connect(s_catalog().with_name("runs.sqlite")) as con:
        con.execute("DELETE FROM runs WHERE id = ?", (runs[0],))
    con.close()
    assert recent(s, by_day=True) == [f"runs/{runs[1]}"]
    assert [(one["page"], one["name"], one["gone"]) for one in menu(s)["pins"]] == [
        (f"runs/{runs[0]}", "artifacts.find", True), (f"runs/{runs[1]}", "artifacts.find b", False),
    ]  # fmt: skip


def test_the_initiative_of_a_filter_is_called_by_its_name_now(s):
    billing = reg(s, "Billing", type_="note")
    page = f"tasks?initiative={billing}"
    visit(s, page, f"Tasks: Initiative {billing}")
    views(s, action="pin", page=page, title=f"Tasks: Initiative {billing}")
    assert menu(s)["pins"][0]["name"] == "Tasks: Initiative Billing"
    ok(as_(s, "maker", "artifacts.rename", id=billing, name="Invoices"))
    assert menu(s, by_day=True)["recent"][0]["name"] == "Tasks: Initiative Invoices"
    ok(as_(s, "maker", "artifacts.remove", id=billing))
    assert menu(s)["pins"][0]["name"] == "Tasks: Initiative (gone)"


def test_personal_s_things_keep_no_name_in_a_tenant(home):
    with Session("personal") as me:
        mine = document(me, "What only I call it")
    with Session("acme") as s:
        visit(s, f"documents/personal:{mine}", "What only I call it")
        views(s, action="pin", id=f"personal:{mine}")
        (one,) = menu(s)["pins"]
        assert (one["id"], one["name"]) == (f"personal:{mine}", "personal:What only I call it")
    assert b"What only I" not in catalog_bytes(home)
    with Session("personal") as me:
        ok(as_(me, "writer", "artifacts.remove", id=mine))
    with Session("acme", opened_by="script") as s:
        assert recent(s, by_day=True) == []
        (one,) = menu(s)["pins"]
        assert (one["name"], one["gone"], one["type"]) == ("(gone)", True, "document")


def test_what_personal_has_is_not_gone_while_it_can_t_be_read(home):
    with Session("personal") as me:
        mine = document(me, "Mine")
    with Session("acme") as s:
        visit(s, f"documents/personal:{mine}")
        views(s, action="pin", id=f"personal:{mine}")
    catalog = home / "tenants" / "personal" / "catalogs" / "artifacts.sqlite"
    set_version(catalog, 1)
    with Session("acme", opened_by="script") as s:
        said = s.read("artifacts.pages", by_day=True)
        assert [one.code for one in said.warnings] == ["CATALOG_OUTDATED"]
        for one in (*said.report["pins"], *said.report["recent"]):
            assert (one["id"], one["gone"], one["status"]) == (f"personal:{mine}", False, "unread")


# -- of one level ----------------------------------------------------------------------------------


def test_each_level_has_its_own_and_none_can_ask_for_another_s(home):
    with Session("personal") as me:
        visit(me, "inbox", "Inbox")
        views(me, action="pin", page="today")
    with Session("acme") as s:
        visit(s, "runs", "Runs and jobs")
        err(s.personal.read("artifacts.pages"), "PAGES_OF_PERSONAL")
        listed = ok(s.personal.dispatch("artifacts.views"))
        assert (listed["pins"], listed["recent"]) == ([], [])
        for page in ("tenants/beta", "l/beta/runs", "global", "global/tasks", "/l/acme/runs"):
            refused = err(s.dispatch("artifacts.visit", page=page, title="x"), "INVALID_PARAMS")
            assert "beta" not in str(refused)
        visit(s, "tenants/acme", "acme")
        assert recent(s) == ["tenants/acme", "runs"]
        views(s, action="forget")
    with Session("beta") as other:
        assert menu(other) == {"pins": [], "recent": [], "all": 0}
    with Session("personal", opened_by="script") as me:
        assert (recent(me), pinned(me)) == (["inbox"], ["today"])


@pytest.mark.parametrize(
    "page",
    [
        f"runs?text={MARKER}",
        f"runs?status=failed&where={MARKER}",
        f"runs/{'0' * 26}?{MARKER}=1",
        f"lakes/sales.orders?tab=rows&where={MARKER}",
        f"artifacts?text={MARKER}",
        f"search?text={MARKER}",
        f"schedule?when={MARKER}",
        f"{MARKER}",
        f"runs#{MARKER}",
        f"daily/{MARKER}",
        f"review/{MARKER}",
        f"runs/{MARKER}",
        f"runs?status={'x' * 3000}{MARKER}",
        f"runs?status=a%0A{MARKER}",
        "",
        "documents",
        "tasks/",
    ],
)
def test_an_address_with_what_is_not_kept_is_refused_and_is_in_no_file(s, home, page):
    for call in ("artifacts.visit", "artifacts.views"):
        more = {"action": "pin"} if call == "artifacts.views" else {}
        refused = s.dispatch(call, page=page, title="x", **more)
        assert refused.errors[0].code in ("INVALID_PARAMS", "PAGE_NOT_FOUND"), page
        assert refused.errors[0].hint
        assert MARKER not in str(refused)
    assert menu(s) == {"pins": [], "recent": [], "all": 0}
    s.close()
    for name in ("artifacts", "runs"):
        assert MARKER.encode() not in catalog_bytes(home, name=name)


def test_a_secret_is_refused_in_a_filter_and_in_a_title(s, home):
    for given in (
        {"page": f"queries?tag=password%3D{MARKER}", "title": "x"},
        {"page": "runs", "title": f"password={MARKER}"},
        {"page": f"lakes/password%3D{MARKER}", "title": "x"},
    ):
        err(s.dispatch("artifacts.visit", **given), "SECRET_IN_TEXT")
        refused = s.dispatch("artifacts.views", action="pin", **given)
        err(refused, "SECRET_IN_TEXT")
        assert MARKER not in str(refused)
    s.close()
    for name in ("artifacts", "runs"):
        assert MARKER.encode() not in catalog_bytes(home, name=name)


def test_an_address_is_kept_in_one_way_however_it_is_written(s):
    assert visit(s, "queries?tag=a%20b%2Fc", "Q")["page"] == "queries?tag=a%20b%2Fc"
    assert visit(s, "queries?tag=a+b/c", "Q")["page"] == "queries?tag=a%20b%2Fc"
    visit(s, "runs?module=docs&status=failed", "R")
    visit(s, "runs?status=failed&module=docs&runtime=", "R")
    assert recent(s) == ["runs?status=failed&module=docs", "queries?tag=a%20b%2Fc"]


def test_run_history_has_no_address_and_no_title_of_a_page(s, home):
    views(s, action="pin", page="queries?tag=whose-tag", title="whose title")
    visit(s, "queries?tag=whose-tag", "whose title")
    rows = kept(s)
    views(s, action="forget")
    ok(s.dispatch("artifacts.visit_again", visits=rows))
    s.close()
    history = catalog_bytes(home, name="runs")
    assert not [word for word in (b"whose-tag", b"whose title") if word in history]


# -- two at once, a backup, an older catalog ------------------------------------------------------


def both(do: list) -> None:
    """Each in a session of its own, in a thread of its own, at the same moment."""
    gate, failed = threading.Barrier(len(do)), []

    def one(call) -> None:
        try:
            with Session("acme", opened_by="script") as own:
                gate.wait(20)
                call(own)
        except BaseException as exc:
            failed.append(exc)

    threads = [threading.Thread(target=one, args=(call,)) for call in do]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert failed == []


def test_two_that_pin_at_once_take_no_more_than_twelve_places(s):
    for n in range(11):
        views(s, action="pin", id=document(s, f"d{n}"))
    results = []
    both([
        lambda own, page=page: results.append(
            own.dispatch("artifacts.views", action="pin", page=page)
        )
        for page in ("runs", "tasks", "lakes")
    ])  # fmt: skip
    assert sorted(one.status.value for one in results) == ["failed", "failed", "success"]
    assert {one.errors[0].code for one in results if one.errors} == {"PINS_FULL"}
    assert len(pinned(s)) == 12
    assert [one["place"] for one in menu(s)["pins"]] == list(range(1, 13))


def test_two_that_visit_and_move_at_once_lose_nothing(s):
    pages = ["runs", "tasks", "lakes", "inbox"]
    for page in pages:
        views(s, action="pin", page=page)

    def busy(own: Session, mine: str, other: str) -> None:
        for n in range(8):
            views(own, action="move", page=mine, place=n % 4 + 1)
            visit(own, mine)
            visit(own, "daily")  # which the two open at once
            visit(own, other)

    with clock_at(datetime(2027, 1, 4, 9).astimezone()):
        both([lambda own: busy(own, "runs", "tasks"), lambda own: busy(own, "lakes", "inbox")])
    assert sorted(pinned(s)) == sorted(pages)
    assert [one["place"] for one in menu(s)["pins"]] == [1, 2, 3, 4]
    assert sorted(recent(s, by_day=True)) == sorted([*pages, "daily"])


def test_a_backup_has_both_lists_and_a_restore_brings_them_back(s, home, tmp_path):
    visit(s, FAILED, "Failed")
    views(s, action="pin", page="tasks?due=late", name="Late")
    catalogs = home / "tenants" / "acme" / "catalogs"
    s.close()
    shutil.copytree(catalogs, tmp_path / "staged")
    with Session("acme", opened_by="script") as now:
        views(now, action="forget")
        views(now, action="unpin", page="tasks?due=late")
    assert carry_over(tmp_path / "staged", catalogs, {"artifacts": ArtifactCatalog}) == []
    shutil.copy(tmp_path / "staged" / "artifacts.sqlite", catalogs / "artifacts.sqlite")
    with Session("acme", opened_by="script") as then:
        assert recent(then) == [FAILED]
        assert [one["name"] for one in menu(then)["pins"]] == ["Late"]


def test_the_pins_and_recents_of_an_older_toft_are_there(s, home, monkeypatch):
    """Its newest pin was shown first, and it had no limit: each stays where it was."""
    made = [document(s, f"d{n}") for n in range(15)]
    views(s, action="save", name="mine", filter={"type": "report"})
    views(s, action="pin", name="mine")
    s.close()
    catalog = home / "tenants" / "acme" / "catalogs" / "artifacts.sqlite"
    rows = [(f"P{n:02}", "pin", doc) for n, doc in enumerate(made)]
    opened = [*made[:3], "personal:" + "A" * 26]
    rows += [(f"R{n:02}", "recent", doc) for n, doc in enumerate(opened)]

    class Older(ArtifactCatalog):
        MIGRATIONS = ArtifactCatalog.MIGRATIONS[:9]

    older = catalog.with_name("older.sqlite")
    with Older(older) as cat, ArtifactCatalog(catalog) as now:
        for row in now.query("SELECT * FROM artifacts"):
            names = ", ".join(row)
            marks = ", ".join("?" * len(row))
            cat.execute(f"INSERT INTO artifacts ({names}) VALUES ({marks})", tuple(row.values()))
        at = datetime(2026, 12, 20, 0, 30).astimezone().isoformat()  # a day of the owner's own
        for id_, kind, artifact in rows:
            cat.execute(
                "INSERT INTO views (id, kind, artifact, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (id_, kind, artifact, at, at),
            )
        cat.execute(
            "INSERT INTO views (id, kind, name, filter, pinned, created_at, updated_at) "
            "VALUES ('V', 'view', 'mine', ?, 1, ?, ?)", (json.dumps({"type": "report"}), at, at),
        )  # fmt: skip
    for left in catalog.parent.glob("artifacts.sqlite*"):
        left.unlink()
    older.rename(catalog)
    with Session("acme", opened_by="script") as now:
        assert pinned(now) == made[::-1]
        # each once, by the day it was opened last; and personal's is not there
        assert by_day(now) == [(doc, "2026-12-20") for doc in made[:3][::-1]]
        assert menu(now)["pins"][0]["name"] == "d14"
        (view,) = views(now)["views"]
        assert (view["name"], view["pinned"], view["filter"]) == ("mine", True, {"type": "report"})
        err(now.dispatch("artifacts.views", action="pin", page="runs"), "PINS_FULL")
        ok(as_(now, "writer", "artifacts.remove", id=made[0]))
        assert menu(now)["pins"][-1]["name"] == "d0"
