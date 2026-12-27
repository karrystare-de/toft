"""The names of a profile's tables, as the SQL boxes of Queries ask for them (ticket 126): loaded
once by a button, a table's columns when they are asked for, and forgotten."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.console.yeses import HOLDS_S, Yeses
from toft.core.tenant import toft_home
from toft.testing import add_profile
from toft_db import names as db_names

from .conftest import Browser, over_own_sessions, until
from .test_scratch_screen import ask, computer, run, runs, said_yes, session

__all__ = ["computer"]  # its fixture

NAMES = "/api/levels/acme/names"
LOAD = "db.load_names"
MARKER = "zz_marker_customer_x"
ASKS = "This reads production: `erp-prod` is a profile of prod."


@pytest.fixture
def shop(tmp_path) -> Path:
    path = tmp_path / "data" / "shop.db"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE orders (id INTEGER, region TEXT)")
        db.execute(f"CREATE TABLE {MARKER} (secret_column TEXT)")
        db.execute("CREATE VIEW big AS SELECT id FROM orders")
    return path


@pytest.fixture
def page(shop, computer) -> Iterator[Browser]:
    """A browser in a console on acme: its profiles `erp` and `erp-prod` (of prod) are one file."""
    with session("acme") as s:
        add_profile(s, "erp", "sqlite", settings={"path": str(shop)}, environment="dev")
        add_profile(s, "erp-prod", "sqlite", settings={"path": str(shop)}, environment="prod")
        add_profile(s, "files", "sftp", settings={"host": "h", "user": "u"})
    with session("personal") as mine:
        add_profile(mine, "own", "sqlite", settings={"path": str(shop)})
    with over_own_sessions(session, open_in=session) as browser:
        browser.console.yeses = Yeses(lambda: computer.on, lambda: computer.time)
        yield browser


_ONCE = iter(range(10**6))


def told(page: Browser, profile: str = "erp", **given: Any) -> dict[str, Any]:
    query = "&".join(f"{key}={value}" for key, value in given.items())
    reply = page.get(f"{NAMES}/{profile}?{query}")
    assert reply.status == 200, reply.text
    return reply.json()


def post(page: Browser, what: str, profile: str = "erp", **given: Any) -> dict[str, Any]:
    once = {} if what == "forget" else {"once": f"n{next(_ONCE)}"}
    reply = page.post(f"{NAMES}/{profile}/{what}", {**once, **given})
    assert reply.status == 200, reply.text
    return reply.json()


def over(page: Browser, begun: dict[str, Any]) -> dict[str, Any]:
    """How the call that began has ended."""
    assert begun["started"], begun

    def now() -> dict[str, Any] | None:
        found = page.get(f"/api/levels/acme/started/{begun['started']}").json()
        assert "ended" in found, found
        return found if found["ended"] else None

    return until(now)


def loaded(page: Browser, profile: str = "erp", **given: Any) -> dict[str, Any]:
    ended = over(page, post(page, "load", profile, **given))
    assert ended["status"] == "success", ended
    return told(page, profile)


def number(names: dict[str, Any], table: str) -> int:
    return next(one["number"] for one in names["tables"] if one["name"] == table)


def of(names: dict[str, Any]) -> list[tuple[str, str, Any]]:
    return [(one["name"], one["type"], one["columns"]) for one in names["tables"]]


# -- loaded, told, forgotten -----------------------------------------------------------------------


def test_nothing_is_there_until_it_is_loaded_and_to_look_loads_nothing(page):
    none = told(page)
    assert (none["state"], none["count"], none["tables"]) == ("none", 0, [])
    assert (none["loaded_at"], none["mark"], none["loading"]) == (None, None, None)
    assert runs("db.load_names") == runs("db.names") == []
    assert not list(toft_home().rglob("db.sqlite"))


def test_the_names_are_loaded_once_with_how_many_and_when(page):
    now = loaded(page)
    assert (now["state"], now["count"], now["more"]) == ("kept", 3, False)
    assert of(now) == [("big", "view", None), ("orders", "table", None), (MARKER, "table", None)]
    assert all(one["own"] for one in now["tables"]) and now["loaded_at"].endswith("+00:00")
    assert runs("db.load_names") == ["dev"]


def test_a_page_that_has_them_hears_only_that_they_are_the_same(page):
    mark = loaded(page)["mark"]
    same = told(page, mark=mark)
    assert (same["whole"], same["tables"], same["count"]) == (False, [], 3)
    assert told(page, mark="999.0")["whole"] is True  # of another list


def test_the_columns_of_a_table_come_alone(page):
    before = loaded(page)
    begun = post(page, "columns", table=number(before, "orders"))
    assert over(page, begun)["status"] == "success"
    new = told(page, mark=before["mark"])
    columns = [["id", "INTEGER"], ["region", "TEXT"]]
    assert (new["whole"], of(new)) == (False, [("orders", "table", columns)])
    assert runs("db.load_columns") == ["dev"]


def test_columns_that_are_there_are_not_asked_of_the_server_again(page):
    before = loaded(page)
    one = number(before, "orders")
    over(page, post(page, "columns", table=one))
    again = post(page, "columns", table=one)  # another page, which has not looked since
    assert (again["started"], again["asks"]) == (None, [])
    assert len(runs("db.load_columns")) == 1


def test_what_can_t_be_typed_is_left_out_and_counted(page, shop):
    with closing(sqlite3.connect(shop)) as db, db:
        db.execute('CREATE TABLE "a\nb" (x INTEGER)')
        db.execute('CREATE TABLE odd ("\t" INTEGER)')
    before = loaded(page)
    assert (before["count"], before["left_out"], before["more"]) == (4, 1, False)
    assert not any("left_out" in one for one in before["tables"])  # said of those that lack some
    odd = number(before, "odd")
    assert over(page, post(page, "columns", table=odd))["status"] == "success"
    (row,) = told(page, mark=before["mark"])["tables"]
    assert (row["columns"], row["left_out"]) == ([], 1)
    assert post(page, "columns", table=odd)["started"] is None  # they are read, though none shows


@pytest.mark.parametrize("table", [None, "orders", True, 1.5, 0])
def test_a_table_is_asked_for_by_its_number_alone(page, table):
    reply = page.post(f"{NAMES}/erp/columns", {"table": table, "once": "x"})
    assert (reply.status, reply.json()["error"]["code"]) == (400, "INVALID_REQUEST")


def test_a_table_of_an_older_list_is_told_apart(page):
    one = number(loaded(page), "orders")
    loaded(page)
    reply = page.post(f"{NAMES}/erp/columns", {"table": one, "once": "x"})
    assert (reply.status, reply.json()["error"]["code"]) == (409, "NAMES_CHANGED")
    assert runs("db.load_columns") == []


def test_one_press_forgets_them(page):
    loaded(page)
    assert post(page, "forget")["forgotten"] == 3
    assert told(page)["state"] == "none"


def test_a_load_that_runs_is_found_by_any_page_and_not_started_twice(page, monkeypatch):
    begun = post(page, "load")
    beside = post(page, "load")
    over(page, begun), over(page, beside)
    assert told(page)["loading"] is None
    calls = page.console.starts
    alike = [one.alike for one in calls.followed() if one.operation == "db.load_names"]
    assert len(set(alike)) == 1
    running = next(one for one in calls._started.values() if one.operation == "db.load_names")
    monkeypatch.setattr(running, "result", None)
    monkeypatch.setattr(running, "failure", None)
    monkeypatch.setattr(running, "gone", False)
    assert told(page)["loading"] == running.id
    assert post(page, "load")["started"] == running.id


def test_a_profile_that_points_elsewhere_says_so_and_offers_nothing(page, shop):
    orders = number(loaded(page), "orders")
    other = shop.with_name("other.db")
    other.write_bytes(shop.read_bytes())
    with session("acme") as s:
        s.dispatch("vault.edit", name="erp", settings={"path": str(other)}).raise_for_error()
    now = told(page)
    assert (now["state"], now["count"], now["tables"]) == ("elsewhere", 3, [])
    reply = page.post(f"{NAMES}/erp/columns", {"table": orders, "once": "x"})
    assert (reply.status, reply.json()["error"]["code"]) == (409, "NAMES_CHANGED")


def test_a_load_of_another_level_s_profile_of_that_name_is_not_this_one_s(page, monkeypatch):
    over(page, post(page, "load"))
    call = next(one for one in page.console.starts._started.values() if one.operation == LOAD)
    for gone in ("result", "failure"):
        monkeypatch.setattr(call, gone, None)
    monkeypatch.setattr(call, "gone", False)
    assert told(page)["loading"] == call.id
    monkeypatch.setattr(call, "level", "personal")
    assert told(page)["loading"] is None


def test_a_load_that_came_too_late_says_that_newer_names_are_kept(page, monkeypatch):
    """They are forgotten from a terminal while it reads."""
    loaded(page)
    write = db_names.write_progress

    def forgets(request: Any, progress: Any) -> None:
        write(request, progress)
        with session("acme") as s:
            s.dispatch("db.forget_names", profile="erp").raise_for_error()

    monkeypatch.setattr(db_names, "write_progress", forgets)
    ended = over(page, post(page, "load"))
    assert ended["status"] == "success" and ended["errors"] == []
    assert [one["code"] for one in ended["warnings"]] == ["NAMES_NOT_KEPT"]
    assert told(page)["state"] == "none"


def test_after_an_edit_a_new_load_begins_beside_the_one_that_runs(page, shop, monkeypatch):
    """The one of before the edit reads what the profile was then: it keeps nothing."""
    other = shop.with_name("other.db")
    other.write_bytes(shop.read_bytes())
    write, reads, goes_on = db_names.write_progress, threading.Event(), threading.Event()

    def waits(request: Any, progress: Any) -> None:
        write(request, progress)
        reads.set()
        assert goes_on.wait(30)

    monkeypatch.setattr(db_names, "write_progress", waits)
    try:
        old = post(page, "load")
        assert reads.wait(30) and told(page)["loading"] == old["started"]
        with session("acme") as s:
            s.dispatch("vault.edit", name="erp", settings={"path": str(other)}).raise_for_error()
        assert told(page)["loading"] is None
        new = post(page, "load")
        assert new["started"] != old["started"] and told(page)["loading"] == new["started"]
    finally:
        goes_on.set()
    assert over(page, new)["warnings"] == []
    assert [one["code"] for one in over(page, old)["warnings"]] == ["NAMES_NOT_KEPT"]
    assert told(page)["state"] == "kept"


def test_columns_that_could_not_be_read_are_no_failure_of_the_day_and_a_load_is(page, shop):
    """The list in the box has said it, of a table that nobody asked for with a button."""

    def failures() -> list[str]:
        today = page.get("/api/levels/acme/today/failures").json()["failures"]
        return [one["operation"] for one in today["runs"]]

    orders = number(loaded(page), "orders")
    shop.unlink()
    assert over(page, post(page, "columns", table=orders))["status"] == "failed"
    assert runs("db.load_columns") == ["dev"]  # it is in Runs
    assert failures() == []
    assert over(page, post(page, "load"))["status"] == "failed"
    assert failures() == [LOAD]


@pytest.mark.parametrize("name", ["files", "nobody", "@last", "own"])
def test_what_is_no_profile_of_a_database_here_has_no_names(page, name):
    for reply in (
        page.get(f"{NAMES}/{name}"),
        page.post(f"{NAMES}/{name}/load", {"once": "x"}),
        page.post(f"{NAMES}/{name}/forget", {}),
    ):
        assert (reply.status, reply.json()["error"]["code"]) == (404, "PROFILE_NOT_FOUND")


def test_personal_s_profile_keeps_none(page):
    at = "/api/levels/personal"
    refused = page.get(f"{at}/names/own")
    assert refused.json()["error"]["code"] == "NAMES_NOT_AT_PERSONAL"
    begun = page.post(f"{at}/names/own/load", {"once": "x"}).json()

    def ended() -> Any:
        now = page.get(f"{at}/started/{begun['started']}").json()
        return now if now["ended"] else None

    assert until(ended)["errors"][0]["code"] == "NAMES_NOT_AT_PERSONAL"
    assert not list(toft_home().rglob("db.sqlite"))


# -- production ------------------------------------------------------------------------------------


def test_production_asks_before_its_names_are_loaded(page):
    asked = post(page, "load", "erp-prod")
    assert (asked["asks"], asked["started"]) == ([ASKS], None)
    assert (asked["yes"]["left_s"], asked["yes"]["holds_s"]) == (None, HOLDS_S)
    assert runs("db.load_names") == []
    now = loaded(page, "erp-prod", yes=asked["yes"]["id"], said=True)
    assert now["count"] == 3 and runs("db.load_names") == ["prod"]


def test_a_column_of_production_is_read_while_the_yes_holds_and_no_longer(page, computer):
    asked = post(page, "load", "erp-prod")
    yes = asked["yes"]["id"]
    now = loaded(page, "erp-prod", yes=yes, said=True)
    computer.later(HOLDS_S - 1)
    begun = post(page, "columns", "erp-prod", table=number(now, "orders"), yes=yes)
    assert over(page, begun)["status"] == "success" and begun["yes"]["left_s"] == 1
    computer.later(1)
    late = post(page, "columns", "erp-prod", table=number(now, "big"), yes=yes)
    assert (late["started"], late["asks"]) == (None, [ASKS])
    assert len(runs("db.load_columns")) == 1


def test_columns_that_another_page_read_cost_no_yes(page, computer):
    asked = post(page, "load", "erp-prod")
    yes = asked["yes"]["id"]
    orders = number(loaded(page, "erp-prod", yes=yes, said=True), "orders")
    over(page, post(page, "columns", "erp-prod", table=orders, yes=yes))
    computer.later(60)
    again = post(page, "columns", "erp-prod", table=orders, yes=yes)
    assert (again["started"], again["asks"]) == (None, [])
    assert again["yes"] == {"id": yes, "left_s": HOLDS_S - 60, "holds_s": HOLDS_S}
    computer.later(HOLDS_S)
    over_now = post(page, "columns", "erp-prod", table=orders, yes=yes)
    assert (over_now["asks"], over_now["yes"]) == ([], None)  # nothing is read, so nothing asked


def test_a_yes_to_the_names_alone_opens_no_run(page):
    asked = post(page, "load", "erp-prod")
    yes = asked["yes"]["id"]
    loaded(page, "erp-prod", yes=yes, said=True)
    for claim in ({"yes": yes}, {"yes": yes, "said": True}):
        begun = run(page, **claim)
        assert (begun["asks"], begun["started"]) == ([ASKS], None)
    assert (
        page.post("/api/levels/acme/scratch", {"profile": "erp-prod", "yes": yes}).json()["left_s"]
        is None
    )
    assert runs() == []


def test_on_the_scratch_page_one_yes_is_for_the_runs_and_the_names(page):
    yes = said_yes(page)
    now = loaded(page, "erp-prod", yes=yes)
    begun = post(page, "columns", "erp-prod", table=number(now, "orders"), yes=yes)
    assert begun["started"]
    over(page, begun)
    # and the other way round: the question that the button asked there
    page.post("/api/levels/acme/scratch/ask_again", {"yes": yes})
    asked = post(page, "load", "erp-prod", runs=True)
    loaded(page, "erp-prod", yes=asked["yes"]["id"], said=True, runs=True)
    assert run(page, yes=asked["yes"]["id"])["started"]


def test_it_is_ended_as_any_yes_is(page):
    yes = post(page, "load", "erp-prod")["yes"]["id"]
    loaded(page, "erp-prod", yes=yes, said=True)
    page.post("/api/levels/acme/scratch/ask_again", {"yes": yes})
    assert post(page, "load", "erp-prod", yes=yes)["asks"] == [ASKS]


# -- what is said of them stays there --------------------------------------------------------------


def test_no_name_of_a_table_is_in_a_run_an_address_or_what_the_console_holds(page):
    now = loaded(page)
    begun = post(page, "columns", table=number(now, MARKER))
    ended = over(page, begun)
    post(page, "forget")
    assert MARKER not in json.dumps(ended) and "secret_column" not in json.dumps(ended)
    assert MARKER not in repr(page.console.starts.followed())
    with session("acme") as s:
        for run_ in s.read("runs.list", all=True, wide=True).report["runs"]:
            shown = s.read("runs.show", run_id=run_["run_id"]).report
            assert MARKER not in json.dumps(shown, default=str)
    assert ask(page, on="erp").status == 200  # the page goes on
