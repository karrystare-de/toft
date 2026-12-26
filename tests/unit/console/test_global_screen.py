"""What screens 32 and 34 are told of every level (ticket 96): the numbers of `toft tenant
overview`, asked beside the levels' own sessions, and no word of a tenant in any answer."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from toft.console.levels import APART_OF_ONE
from toft.core.level_swap import JOURNAL, RESTORE
from toft.core.tenant import toft_home
from toft.session import Session, TenantCommands

from ..test_overview import WORD, fill
from ..test_reads_only import contents
from .conftest import START_S, TENANTS, FakeSession
from .test_levels import until

ALL = "/api/global"
WEEK = f"{ALL}/week"
MINE = "/api/levels/personal/week"
DAY = "2099-12-24"  # of the entry that acme has
NUMBERS = {
    "documents", "tasks", "open_tasks", "projects", "lake_tables", "runtimes", "scopes", "profiles",
    "queries", "pipelines", "lookups", "entries",
}  # fmt: skip
SIZES = {"bytes", "size", "lake_bytes", "unread_folders"}


def said(reply, status: int = 200) -> dict[str, Any]:
    assert reply.status == status, reply.text
    return reply.json()


@pytest.fixture
def filled(real, tmp_path):
    """The console over acme, which has one of everything, all named with the word, and beta."""
    with Session("acme", opened_by="script") as s:
        s.dispatch("runtimes.list").raise_for_error()
        fill(s, tmp_path)
    return real


def test_every_level_s_numbers_are_those_of_the_command(filled):
    page = said(filled.get(ALL))
    with TenantCommands() as commands:
        report = commands.read("tenant.overview", by=("week", "day", "month")).report
    told = {key: report[key] for key in ("levels", "trends", "unread")}
    assert page == {**told, "at": page["at"], "warnings": []}
    assert [level["name"] for level in page["levels"]] == ["personal", "acme", "beta"]
    acme = page["levels"][1]
    assert acme["documents"] == 3 and acme.keys() >= NUMBERS and not acme.keys() & SIZES
    assert {line["by"] for line in page["trends"]} == {"week", "day", "month"}


def test_what_the_files_take_is_told_of_one_level_at_a_time(filled):
    page = said(filled.get(f"{ALL}/levels/acme"))
    (acme,) = page["levels"]
    assert acme.keys() >= NUMBERS | SIZES and acme["bytes"] > acme["lake_bytes"] > 0
    assert {line["level"] for line in page["trends"]} == {"acme"}
    assert all(line["lake_size"] > 0 for line in page["trends"])


def test_the_week_has_a_tenant_s_times_and_personal_s_entries_in_full(filled):
    with Session("personal", opened_by="script") as s:
        s.dispatch("schedule.create", title="Tax call", day=DAY, at="09:00").raise_for_error()
        s.dispatch("work.create", title="File the taxes", due=DAY).raise_for_error()
    week = said(filled.get(f"{WEEK}?day={DAY}"))
    assert week.keys() == {"from", "to", "now", "busy", "unread", "warnings"}
    (busy,) = week["busy"]  # personal's are with their titles in the other answer
    assert (busy["level"], busy["day"], busy["at"], busy["minutes"]) == ("acme", DAY, "14:30", 60)
    assert busy.keys() == {
        "level", "day", "at", "until", "last_day", "all_day", "minutes", "start", "end",
    }  # fmt: skip
    mine = said(filled.get(f"{MINE}?when={week['from']}..{week['to']}"))
    assert mine.keys() == {"entries", "warnings"}  # and no task that is due
    assert [(one["title"], one["day"]) for one in mine["entries"]] == [("Tax call", DAY)]
    free = said(filled.get(f"{MINE}/free?when={DAY}"))
    assert [(one["at"], one["until"]) for one in free["free"]] == [("10:00", "17:00")]


def test_no_tenant_s_entries_are_told_in_full(filled):
    for what in ("week", "week/free"):  # free hours name the days that a tenant has taken
        reply = filled.get(f"/api/levels/acme/{what}?when={DAY}..{DAY}")
        assert (reply.status, reply.error["code"]) == (403, "ONLY_PERSONAL")
        assert reply.error["hint"] and WORD not in reply.text


def test_the_page_knows_the_tenant_that_the_console_is_held_to(real, monkeypatch):
    """What Personal has on is refused then, so the page doesn't ask for it."""
    assert real.get("/api/start").json()["held_to"] is None
    monkeypatch.setenv("TOFT_TENANT", "acme")
    assert real.get("/api/start").json()["held_to"] == "acme"
    assert real.get(f"{MINE}?when={DAY}").error["code"] == "TENANT_LOCKED"
    assert said(real.get(WEEK))["unread"] == []


def test_the_week_opens_no_session_in_a_level(filled):
    for address in (f"{WEEK}?day={DAY}", f"{MINE}?when={DAY}", f"{MINE}/free?when={DAY}"):
        said(filled.get(address))
        assert not filled.console.levels._workers


def test_nothing_else_is_answered_and_nothing_can_be_changed(real):
    assert real.get(f"{ALL}/levels/nope").status == 404
    assert real.get(f"{ALL}?by=day").status == 400
    assert real.get(f"{WEEK}?day=2026-12-32").status == 400
    for address in (ALL, f"{ALL}/levels/acme", WEEK, MINE, f"{MINE}/free"):
        assert real.post(address).status == 405


def test_no_word_of_a_tenant_is_in_an_answer_its_headers_or_the_log(filled, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    before = contents()
    also = (f"{WEEK}?day={DAY}", f"{MINE}?when={DAY}..{DAY}", "/api/tenants", "/api/start")
    for address in (ALL, f"{ALL}/levels/acme", f"{ALL}/levels/beta", *also):
        reply = filled.get(address)
        assert reply.status == 200 and WORD not in reply.text + str(reply.headers)
    shown = capfd.readouterr()
    assert WORD not in shown.out + shown.err + caplog.text
    assert contents() == before  # and no level has a run of it


def test_a_level_that_is_being_restored_is_said_and_keeps_no_other(filled):
    journal = toft_home() / "tenants" / "beta" / RESTORE / JOURNAL
    journal.parent.mkdir(exist_ok=True)
    journal.write_text("{}")
    page = said(filled.get(ALL))
    assert page["unread"] == [{"level": "beta", "module": None, "code": "LEVEL_BEING_RESTORED"}]
    assert page["levels"][1]["documents"] == 3 and page["levels"][2]["documents"] is None
    assert [warning["code"] for warning in page["warnings"]] == ["LEVEL_NOT_COUNTED"]


# -- beside everything else ------------------------------------------------------------------------


class Asked:
    """Tenant commands that a test holds while they tell the numbers."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.opened: list[FakeSession] = []
        self.now = 0

    def overview(self, session: FakeSession, **params: Any) -> dict[str, Any]:
        self.now += 1
        assert self.go.wait(START_S)
        self.now -= 1
        return {"levels": [], "trends": [], "unread": [], "at": "", "until": ""}

    def open(self) -> FakeSession:
        answers = {"tenant.list": TENANTS, "tenant.overview": self.overview}
        self.opened.append(FakeSession("", answers))
        return self.opened[-1]


@pytest.fixture
def asked():
    asked = Asked()
    yield asked
    asked.go.set()


def test_while_the_numbers_are_read_every_other_page_is_answered(start, asked):
    """They take a second or more, and each request asks which levels there are."""
    up = start(open_commands=asked.open)
    with ThreadPoolExecutor(1) as pool:
        slow = pool.submit(up.browser.get, ALL)
        assert until(lambda: asked.now == 1)
        began = time.monotonic()
        assert up.browser.get("/api/start").status == 200
        assert up.browser.get("/api/levels/acme/runs").status == 200
        assert time.monotonic() - began < 5
        asked.go.set()
        assert slow.result(START_S).status == 200
    assert until(lambda: [one.closed for one in asked.opened].count(True) == 1)


def test_such_reads_take_turns(start, asked):
    up = start(open_commands=asked.open)
    with ThreadPoolExecutor(APART_OF_ONE + 2) as pool:
        all_ = [pool.submit(up.browser.get, ALL) for _ in range(APART_OF_ONE + 2)]
        assert until(lambda: asked.now == APART_OF_ONE)
        time.sleep(0.1)
        assert asked.now == APART_OF_ONE
        asked.go.set()
        assert {one.result(START_S).status for one in all_} == {200}


@pytest.mark.parametrize("address", [ALL, f"{ALL}/levels/acme"])
def test_a_call_that_has_a_level_alone_waits_until_nobody_reads_it(start, asked, address):
    """A restore of acme moves its folder, which Windows refuses while a file in it is open."""
    up = start(open_commands=asked.open)
    levels = up.browser.console.levels
    with ThreadPoolExecutor(2) as pool:
        slow = pool.submit(up.browser.get, address)
        assert until(lambda: asked.now == 1)
        way = pool.submit(levels.give_way, "acme")
        time.sleep(0.2)
        assert not way.done()
        if address != ALL:
            levels.give_way("beta")  # nobody reads that one
        asked.go.set()
        way.result(START_S)
        assert any(one.closed for one in asked.opened)
        assert slow.result(START_S).status == 200


def test_the_numbers_of_a_level_that_a_call_has_alone_are_not_read(start, asked):
    up = start(open_commands=asked.open)
    assert up.browser.get("/api/levels/acme/runs").status == 200
    up.browser.console.levels.worker("acme").alone = "backup.restore"
    reply = up.browser.get(f"{ALL}/levels/acme")
    assert (reply.status, reply.error["code"]) == (503, "LEVEL_BUSY")
    assert "backup.restore" in reply.error["message"] and asked.now == 0
