"""Personal's tasks from a tenant, an archived tenant, and an older personal catalog."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager

import pytest

import toft_work
from toft.core import catalog as catalog_module
from toft.testing import inline_session, tenant_command

from .conftest import (
    catalog_file,
    done,
    link,
    listed,
    new,
    ok,
    refused,
    rows,
    runs,
    show,
    start,
    titles,
)


def test_personal_s_tasks_are_read_from_a_tenant(s, personal):
    mine = new(personal, "Buy a gift", due="today", description="A book")
    new(s, "Call", due="today")
    found = {one["title"]: one for one in listed(s)}
    assert set(found) == {"Call", "personal:Buy a gift"}
    line = found["personal:Buy a gift"]
    assert (line["id"], line["level"], line["read_only"]) == (f"personal:{mine}", "personal", True)
    assert titles(s, level="tenant") == ["Call"]
    assert titles(s, level="personal") == ["personal:Buy a gift"]
    for ref in (f"personal:{mine}", "personal:buy a gift"):
        task = show(s, ref)
        assert (task["description"], task["read_only"]) == ("A book", True)
    assert titles(personal) == ["Buy a gift"]
    assert ok(s.dispatch("work.counts"))["open"] == 1
    assert ok(s.dispatch("work.counts", level="personal"))["today"] == 1


def test_no_change_reaches_personal_from_a_tenant(s, personal):
    mine = new(personal, "Buy a gift")
    own = new(s, "Call")
    ref = f"personal:{mine}"
    before = rows("SELECT * FROM tasks", level="personal")
    for operation, params in (
        ("work.create", {"title": "personal:Another"}),
        ("work.create", {"title": "x", "parent": ref}),
        ("work.set_status", {"status": "done", "tasks": [ref]}),
        ("work.set_status", {"status": "done", "tasks": [own, "personal:Buy a gift"]}),
        ("work.update", {"task": ref, "due": "today"}),
        ("work.update", {"task": own, "parent": ref}),
    ):
        refused(s.dispatch(operation, **params), "PERSONAL_READ_ONLY")
    assert rows("SELECT * FROM tasks", level="personal") == before
    assert show(s, own)["status"] == "open"


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("work.create", {"title": "y"}),
        ("work.set_status", {"status": "done", "tasks": ["x"]}),
        ("work.update", {"task": "x", "due": "today"}),
        ("work.undo", {"run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}),
        ("work.doctor", {"repair": True}),
    ],
)
def test_an_archived_tenant_s_tasks_are_read_and_never_changed(operation, params, s):

    new(s, "x")
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=(toft_work.MODULE,)) as archived:
        assert titles(archived) == ["x"] and show(archived, "x")["read_only"] is True
        refused(archived.dispatch(operation, **params), "TENANT_ARCHIVED")
        assert titles(archived) == ["x"]


def test_an_older_personal_catalog_is_left_out_with_how_to_bring_it_in(s, personal):
    new(personal, "Buy a gift")
    new(s, "Call")
    rows("PRAGMA user_version = 0", level="personal")
    result = s.dispatch("work.list")
    assert [one["title"] for one in ok(result)["tasks"]] == ["Call"]
    (warning,) = result.warnings
    assert warning.code == "CATALOG_OUTDATED" and "personal work list" in warning.hint
    refused(s.dispatch("work.list", level="personal"), "CATALOG_OUTDATED")
    parted = s.dispatch("work.list", parent="Call")  # whose subtasks are of its own level
    assert ok(parted)["tasks"] == [] and parted.warnings == ()


def test_the_order_and_the_limit_are_of_both_levels_together(s, personal):
    for session, title, given in (
        (s, "3", {"due": "24 Dec"}), (s, "1", {"due": "today", "priority": "high"}),
        (s, "5", {}), (personal, "2", {"due": "today"}), (personal, "4", {"due": "25 Dec"}),
    ):  # fmt: skip
        new(session, title, **given)
    own = [title.removeprefix("personal:") for title in titles(s)]
    assert own == ["1", "2", "3", "4", "5"]
    report = ok(s.dispatch("work.list", limit=3))
    assert [one["due"][-2:] for one in report["tasks"]] == ["21", "21", "24"]
    assert report["total"] == 5


def test_a_personal_session_has_no_tenant_level(personal):
    for operation in ("work.list", "work.counts"):
        refused(personal.dispatch(operation, level="tenant"), "INVALID_PARAMS")


def test_a_link_to_a_task_shows_from_both_sides(s):
    """A task links to any artifact or run with the fixed link types, and a task page shows the
    links it makes and those made to it."""
    scope = ok(s.dispatch("storage.create", scope="erp"))["id"]
    task, other = new(s, "Load erp"), new(s, "Before it")
    run = rows("SELECT id FROM runs WHERE operation = 'storage.create'", module="runs")[0][0]
    ok(s.dispatch("artifacts.link", source=task, type="references", target=scope))
    ok(s.dispatch("artifacts.link", source=task, type="mentions", target=f"run:{run}"))
    ok(s.dispatch("artifacts.link", source=other, type="part_of", target=task))
    links = {(one["direction"], one["type"], one["id"]) for one in show(s, task)["links"]}
    assert links == {
        ("->", "references", scope),
        ("->", "mentions", f"run:{run}"),
        ("<-", "part_of", other),
    }
    refused(s.dispatch("artifacts.link", source=task, type="about", target=scope), "INVALID_PARAMS")
    assert ("work.show", None) not in runs()


@contextmanager
def unreadable(how: str, level: str, module: str = "runs") -> Iterator[None]:
    """A catalog of a level that this toft can't read, for as long as it lasts."""
    path = catalog_file(level, module)
    (version,) = rows("PRAGMA user_version", level=level, module=module)[0]
    if how == "damaged":
        with closing(sqlite3.connect(path)) as con:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        whole = path.read_bytes()
        path.write_bytes(b"no catalog at all" * 512)
        yield
        path.write_bytes(whole)
    elif how == "busy":
        with closing(sqlite3.connect(path, autocommit=True)) as con:
            con.execute("PRAGMA locking_mode = EXCLUSIVE")
            con.execute("BEGIN EXCLUSIVE")
            con.execute("CREATE TABLE held (a)")
            yield
            con.execute("ROLLBACK")
    else:
        rows(f"PRAGMA user_version = {99 if how == 'too new' else 7}", level=level, module=module)
        yield
        rows(f"PRAGMA user_version = {version}", level=level, module=module)


@pytest.mark.parametrize("level", ["personal", "t"])
@pytest.mark.parametrize(
    ("how", "code", "mends"),
    [
        ("older", "CATALOG_OUTDATED", "toft --tenant personal runs list"),
        ("damaged", "CATALOG_CORRUPT", "toft backup restore NAME"),
        ("too new", "CATALOG_TOO_NEW", "upgrade toft"),
        ("busy", "CATALOG_BUSY", "try again"),
    ],
)
def test_a_history_that_can_t_be_read_takes_no_list_down(
    s, personal, clock, monkeypatch, level, how, code, mends
):
    """What moved last is then told by when things were linked, and which history it is is said."""
    if (level, how) == ("t", "older"):
        pytest.skip("a tenant's own is brought up to date as it is opened")
    monkeypatch.setattr(catalog_module, "BUSY_TIMEOUT_MS", 50)
    monkeypatch.setattr(catalog_module, "MIGRATE_WAIT_S", 0)
    billing = start(s, "Billing")
    mine, own = new(personal, "Read the book"), new(s, "Load erp")
    clock.move(seconds=1)
    link(s, billing, f"personal:{mine}", own)
    run = rows("SELECT max(id) FROM runs", module="runs")[0][0]
    clock.move(seconds=1)
    link(s, billing, f"run:{run}")
    clock.move(seconds=1)
    done(personal, mine)
    done(s, own)
    with unreadable(how, level):
        page = s.read("work.initiative_show", initiative=billing)
        many = s.read("work.initiatives")
    whose = "personal's run history" if level == "personal" else "t's run history"
    for said in (page, many):
        (warning,) = said.warnings
        assert warning.code == code and warning.message.startswith(f"{whose} is left out:")
        assert mends in warning.hint
    (line,) = ok(many)["initiatives"]
    assert line["moved"] == ok(page)["moved"]
    what = [move["what"] for move in ok(page)["moves"]]
    # only the other level's runs are there, and every link
    assert ("“Read the book” is done" in what) == (level == "t")
    assert ("“Load erp” is done" in what) == (level == "personal")
    assert "“Read the book” and 1 more belong to it now" in what
    (linked,) = ok(page)["runs"]
    assert (linked["run_id"], linked["status"]) == (run, "unread" if level == "t" else "success")
    assert [task["title"] for task in ok(page)["tasks"]] and len(ok(page)["tasks"]) == 2


def test_personal_s_tasks_that_can_t_be_read_take_no_page_down(s, personal):
    billing = start(s, "Billing")
    link(s, billing, f"personal:{new(personal, 'Read the book')}", new(s, "Load erp"))
    with unreadable("damaged", "personal", "work"):
        page = s.read("work.initiative_show", initiative=billing)
        many = s.read("work.initiatives", level="tenant")
    assert [task["title"] for task in ok(page)["tasks"]] == ["Load erp"]
    assert ok(many)["initiatives"][0]["tasks_open"] == 1
    assert {one.code for one in (*page.warnings, *many.warnings)} == {"CATALOG_CORRUPT"}


def test_the_commands_that_are_named_do_bring_personal_up_to_date(s, personal, clock, typed):
    """A home of the toft before, whose owner only worked in the tenant since."""
    billing = start(s, "Billing")
    clock.move(seconds=1)
    mine = f"personal:{new(personal, 'Read the book')}"
    clock.move(seconds=1)
    link(s, billing, mine)
    personal.close()
    touched = ("TABLE touched", "TRIGGER runs_touched_new", "TRIGGER runs_touched_ended")
    for name in ("INDEX runs_of", *touched):
        rows(f"DROP {name}", level="personal", module="runs")
    rows("ALTER TABLE runs DROP COLUMN typed", level="personal", module="runs")
    rows("PRAGMA user_version = 7", level="personal", module="runs")
    rows("DROP TABLE initiatives", level="personal")
    rows("PRAGMA user_version = 1", level="personal")
    page = s.read("work.initiative_show", initiative=billing)
    assert [move["what"] for move in ok(page)["moves"]] == [
        "“Read the book” belongs to it now", "Made",
    ]  # fmt: skip
    named = {
        re.findall(r"toft (--tenant personal [a-z ]+[a-z])", warning.hint)[0]
        for warning in (*page.warnings, *s.read("work.initiatives").warnings)
    }
    assert named == {"--tenant personal runs list", "--tenant personal work list"}
    for command in named:
        typed(*command.split())
    assert s.read("work.initiatives").warnings == ()
    page = s.read("work.initiative_show", initiative=billing)
    assert page.warnings == () and [task["id"] for task in ok(page)["tasks"]] == [mine]
    assert [move["what"] for move in ok(page)["moves"]] == [
        "“Read the book” belongs to it now", "“Read the book” was added", "Made",
    ]  # fmt: skip
