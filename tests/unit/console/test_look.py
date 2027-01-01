"""Which look the console's pages get (ticket 132): the one that Personal keeps for every level, as
the page that is served has it already, so none shows white first."""

from __future__ import annotations

import asyncio
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing
from typing import Any

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.console.look import FIRST_S, LATER_S, Look
from toft.console.pages import LOOKS, Pages
from toft.core.tenant import TenantContext, toft_home
from toft.session import as_it_stands

from .conftest import PAGES, Browser, over_own_sessions, until

EVERYWHERE = "/api/levels/personal/screens/everywhere"
COMPUTER = "light dark"  # as the computer has it


def written(browser: Browser, address: str = "/") -> str:
    """The look in the page that is served at `address`, as its first bytes say it."""
    reply = browser.get(address)
    assert reply.status == 200 and reply.headers["Cache-Control"] == "no-store"
    (found,) = re.findall(r'<meta name="color-scheme" content="([^"]*)"', reply.text)
    return found


def keep(browser: Browser, look: str) -> None:
    assert browser.post(EVERYWHERE, {"changed": {"look": look}}).status == 200


def catalog() -> Any:
    return TenantContext.at(toft_home(), "personal").catalog_path("artifacts")


def test_a_page_has_the_look_that_was_picked_before_anything_of_it_is_loaded(real):
    assert (written(real), real.get("/api/start").json()["look"]) == (COMPUTER, "")
    for look in ("dark", "light"):
        keep(real, look)
        for address in ("/", "/l/acme/runs", "/l/beta/today", "/global"):
            assert written(real, address) == look
        assert real.get("/api/start").json()["look"] == look
    real.post(EVERYWHERE, {"changed": {"folded": "yes"}})
    assert written(real) == "light"  # the menu is folded beside it
    keep(real, "")
    assert (written(real), real.get("/api/start").json()["look"]) == (COMPUTER, "")


def test_what_is_no_look_is_as_the_computer_has_it(real):
    """A later toft's, say: and nothing of it is written into the page."""
    keep(real, 'dark"><script>')
    assert (written(real), real.get("/api/start").json()["look"]) == (COMPUTER, "")
    assert "script" not in real.get("/").text


def test_another_console_shows_it_too_with_its_next_page(acme_and_beta):
    with over_own_sessions() as one, over_own_sessions() as other:
        assert written(other) == COMPUTER
        keep(one, "dark")
        assert (written(other), other.get("/api/start").json()["look"]) == ("dark", "dark")


def test_a_console_that_is_held_to_a_tenant_has_personals_look(real, monkeypatch):
    keep(real, "dark")
    monkeypatch.setenv("TOFT_TENANT", "acme")
    assert (written(real), real.get("/api/start").json()["look"]) == ("dark", "dark")


def _version() -> int:
    with closing(sqlite3.connect(catalog())) as con:
        return con.execute("PRAGMA user_version").fetchone()[0]


@pytest.mark.parametrize("locked", [None, "acme"])
def test_after_an_update_no_page_but_personals_brings_its_catalog_up_to_date(
    acme_and_beta, monkeypatch, locked
):
    """That goes one way, so it waits until Personal is opened. The look is the computer's till
    then: this console never read another."""
    with over_own_sessions() as before:
        keep(before, "dark")
    was, later = _version(), "CREATE TABLE of_a_later_toft (id TEXT PRIMARY KEY)"
    monkeypatch.setattr(ArtifactCatalog, "MIGRATIONS", (*ArtifactCatalog.MIGRATIONS, later))
    if locked:
        monkeypatch.setenv("TOFT_TENANT", locked)
    with over_own_sessions() as browser:
        for address in ("/", "/l/acme/runs", "/global", "/l/personal/runs"):
            assert written(browser, address) == COMPUTER
        assert browser.get("/api/start").json()["look"] is None  # not known: the page keeps its own
        assert browser.get("/api/levels/acme/screens/menu").status == 200
        assert _version() == was
        if locked:
            return
        assert browser.get("/api/levels/personal/screens/runs").status == 200
        assert (written(browser), browser.get("/api/start").json()["look"]) == ("dark", "dark")
        assert _version() == was + 1


def test_a_console_without_a_personal_yet_makes_none():
    with over_own_sessions() as browser:
        assert written(browser) == COMPUTER
        assert browser.get("/api/start").json()["look"] is None
    assert not (toft_home() / "tenants" / "personal").exists()


def _locked(then: Callable[[], None]) -> None:
    with closing(sqlite3.connect(catalog(), isolation_level=None)) as other:
        other.execute("PRAGMA locking_mode = EXCLUSIVE")
        other.execute("BEGIN EXCLUSIVE")
        then()
        other.execute("ROLLBACK")


def _of_a_later_toft(then: Callable[[], None]) -> None:
    now = _version()
    with closing(sqlite3.connect(catalog())) as con:
        con.execute(f"PRAGMA user_version = {now + 1}")
        then()
        con.execute(f"PRAGMA user_version = {now}")


@pytest.mark.parametrize("unread", [_locked, _of_a_later_toft])
def test_a_personal_that_can_t_be_read_flips_no_look_and_holds_up_no_page(real, unread):
    """Another process has it, or a later toft: a page keeps the look it has."""
    keep(real, "dark")
    assert written(real) == "dark"

    def then() -> None:
        before = time.perf_counter()
        assert (written(real), real.get("/api/start").json()["look"]) == ("dark", None)
        assert time.perf_counter() - before < 4  # a change would wait 5 s for the file, each

    unread(then)
    assert real.get("/api/start").json()["look"] == "dark"


def test_the_first_page_waits_a_moment_for_it_and_later_ones_hardly(acme_and_beta, monkeypatch):
    """A console that has just started takes a while to read anything, and its first page would
    turn from one look to the other else."""
    with over_own_sessions() as browser:
        keep(browser, "dark")
    assert LATER_S <= 0.3 < FIRST_S <= 1.5  # so long a page may be blank
    go = threading.Event()
    waits = iter([2 * LATER_S])  # of the first read: each that follows waits for `go`

    def slow(level: str, specs: Any) -> Any:
        go.wait(next(waits, 60))
        return as_it_stands(level, specs)

    monkeypatch.setattr("toft.console.look.as_it_stands", slow)
    monkeypatch.setattr("toft.console.look.LATER_S", LATER_S)
    with over_own_sessions() as browser:
        assert written(browser) == "dark"
        keep(browser, "light")
        assert written(browser) == "dark"  # as it was read last
        monkeypatch.setattr("toft.console.look.LATER_S", 30)
        go.set()
        assert written(browser) == "light"


def test_a_look_that_comes_late_is_that_of_the_next_page_and_nothing_waits_long_for_it(
    start, monkeypatch
):
    go, asked = threading.Event(), 0

    async def late() -> str:
        nonlocal asked
        asked += 1
        if asked > 1:
            await asyncio.Event().wait()  # whatever is asked after the first says nothing
        while not go.is_set():
            await asyncio.sleep(0.01)
        return "dark"

    up = start(look=Look(late))
    monkeypatch.setattr("toft.console.look.FIRST_S", FIRST_S)
    assert written(up.browser) == COMPUTER
    go.set()
    until(lambda: up.console.look.last)
    monkeypatch.setattr("toft.console.look.FIRST_S", 30)
    monkeypatch.setattr("toft.console.look.LATER_S", LATER_S)
    before = time.perf_counter()
    assert written(up.browser) == "dark"
    assert time.perf_counter() - before < 15


def test_a_catalog_that_another_program_holds_is_not_waited_for_once_the_page_went(
    real, monkeypatch
):
    """Of the few turns that Personal has for its reads, each page that opens would take one."""
    reading = threading.Semaphore(0)

    def told(level: str, specs: Any) -> Any:
        there = as_it_stands(level, specs)
        close = there.close
        monkeypatch.setattr(there, "close", lambda: (close(), reading.release()))
        return there

    monkeypatch.setattr("toft.console.look.as_it_stands", told)

    def then() -> None:
        assert written(real) == COMPUTER
        assert reading.acquire(timeout=4), "it still waits for the catalog"  # not the 5 s

    _locked(then)


def test_the_levels_and_the_look_are_read_side_by_side(start, monkeypatch):
    """The page asks for them again and again, and the one takes as long as the other."""
    up = start(look=Look(lambda: beside("look", "levels", "dark")))
    asked = {"look": asyncio.Event(), "levels": asyncio.Event()}
    waits: list[str] = []

    async def beside(this: str, other: str, says: Any) -> Any:
        asked[this].set()
        try:
            await asyncio.wait_for(asked[other].wait(), 5)
        except TimeoutError:
            waits.append(f"{other} waits for {this}")
        return says

    asked["levels"].set()  # this time nobody asks for them so
    levels = up.browser.get("/api/start").json()["levels"]
    for one in asked.values():
        one.clear()
    monkeypatch.setattr(up.console.levels, "listed", lambda: beside("levels", "look", levels))
    assert up.browser.get("/api/start").json()["look"] == "dark"
    assert waits == []


def test_who_is_not_let_in_hears_nothing_of_it(real):
    """That page has no file of the console's: it goes by the computer, and by nothing that is
    kept here."""
    keep(real, "dark")
    for cookie in (None, "toft=wrong"):
        reply = real.get("/", cookie=cookie)
        assert reply.status == 403
        assert f'<meta name="color-scheme" content="{COMPUTER}">' in reply.text


def test_only_a_look_is_written_into_a_page():
    assert set(LOOKS) == {"", "light", "dark"}
    assert Pages.read().page_in("") == Pages.read().index
    assert PAGES.page_in("dark")[0].count(b'content="dark"') == 1


async def _never() -> str:
    raise RuntimeError("a bug")


def test_a_bug_in_reading_it_leaves_the_page_as_the_computer_has_it(start):
    up = start(look=Look(_never))
    assert written(up.browser) == COMPUTER
    assert up.browser.get("/api/start").json()["look"] is None
