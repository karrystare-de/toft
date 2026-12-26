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
NUMBERS = {
    "documents", "tasks", "open_tasks", "projects", "lake_tables", "runtimes", "scopes", "profiles",
    "queries", "pipelines", "lookups",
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
    assert {key: page[key] for key in ("until", "levels", "trends", "unread")} == {
        key: report[key] for key in ("until", "levels", "trends", "unread")
    }
    assert [level["name"] for level in page["levels"]] == ["personal", "acme", "beta"]
    acme = page["levels"][1]
    assert acme["documents"] == 3 and acme.keys() >= NUMBERS and not acme.keys() & SIZES
    assert {line["by"] for line in page["trends"]} == {"week", "day", "month"}


def test_what_the_files_take_is_told_of_one_level_at_a_time(filled):
    page = said(filled.get(f"{ALL}/acme"))
    (acme,) = page["levels"]
    assert acme.keys() >= NUMBERS | SIZES and acme["bytes"] > acme["lake_bytes"] > 0
    assert {line["level"] for line in page["trends"]} == {"acme"}
    assert all(line["lake_size"] > 0 for line in page["trends"])


def test_nothing_else_is_answered_and_nothing_can_be_changed(real):
    assert real.get(f"{ALL}/nope").status == 404
    assert real.get(f"{ALL}?by=day").status == 400
    for address in (ALL, f"{ALL}/acme"):
        assert real.post(address).status == 405


def test_no_word_of_a_tenant_is_in_an_answer_its_headers_or_the_log(filled, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    before = contents()
    for address in (ALL, f"{ALL}/acme", f"{ALL}/beta", "/api/tenants", "/api/start"):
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


@pytest.mark.parametrize("address", [ALL, f"{ALL}/acme"])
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
    reply = up.browser.get(f"{ALL}/acme")
    assert (reply.status, reply.error["code"]) == (503, "LEVEL_BUSY")
    assert "backup.restore" in reply.error["message"] and asked.now == 0
