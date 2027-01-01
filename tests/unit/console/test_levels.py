"""Each level has a session of its own (ticket 46, criteria 1, 3, 4 and 8): opened the first
time the level is used, kept while the console runs, one request at a time, and never the
process's current one."""

from __future__ import annotations

import asyncio
import http.client
import json
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

import toft
from toft.cli.main import main
from toft.console.levels import APART, APART_OF_ONE, Levels
from toft.console.pages import Pages
from toft.console.server import Console, Limits
from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError, Place
from toft.core.tenant import TenantContext, toft_home
from toft.session import TenantCommands, current_session
from toft.sessions import catalog as sessions_catalog

from .conftest import PAGES, START_S, TENANTS, FakeSession, Reply, Setup, failed


def until(true: Callable[[], bool]) -> bool:
    """Whether `true` comes to say so in time."""
    by = time.monotonic() + START_S
    while not (said := true()) and time.monotonic() < by:
        time.sleep(0.01)
    return said


def runs(level: str) -> str:
    return f"/api/levels/{level}/runs"


def test_a_levels_session_opens_the_first_time_it_is_used_and_stays(start):
    up = start()
    assert up.browser.get("/").status == 200 and up.browser.get("/api/start").status == 200
    assert up.opened == []  # no page load opens one: a request that names a level does
    for level in ("acme", "acme", "personal", "acme"):
        assert up.browser.get(runs(level)).status == 200
    assert [s.level for s in up.opened] == ["acme", "personal"]
    assert not any(s.closed for s in up.opened)
    assert len(up.session("acme").calls) == 3 and len(up.session("personal").calls) == 1


def test_the_switcher_lists_personal_and_every_tenant(start):
    up = start()
    said = up.browser.get("/api/start").json()
    assert [level["name"] for level in said["levels"]] == ["personal", "acme", "beta"]
    assert said["version"] == toft.__version__
    assert said["built"] == PAGES.built
    assert "root" not in said["levels"][1]  # where toft's folders are is not the page's to know


def test_another_page_is_another_build():
    changed = Pages({"/index.html": (b"<!doctype html><title>toft</title><p>", "text/html")})
    assert changed.built != PAGES.built and PAGES.built == Pages(PAGES.files).built


def test_the_level_chosen_at_the_start_is_the_one_the_page_opens_at(start):
    assert start(selected="beta").browser.get("/api/start").json()["selected"] == "beta"
    assert start().browser.get("/api/start").json()["selected"] is None


@pytest.mark.parametrize("level", ["nobody", "ACME", "..", "acme%2f..", "%00", "%20acme", "global"])
def test_a_level_that_is_not_there_is_not_found_and_opens_nothing(start, level):
    up = start()
    reply = up.browser.get(runs(level))
    assert reply.status == 404 and reply.error["code"] == "LEVEL_NOT_FOUND"
    assert "toft tenant list" in reply.error["hint"]
    assert up.opened == []


def test_two_levels_answer_at_once_each_with_its_own_data(start):
    """acme's answer waits until beta's is given: neither waits for the other's session, and
    neither sees the other's rows."""
    both = threading.Barrier(2, timeout=START_S)

    def answer(session, **params):
        both.wait()
        return {"runs": [{"run_id": f"{session.level}'s"}]}

    up = start({"runs.list": answer})
    with ThreadPoolExecutor(2) as pool:
        for _ in range(5):
            acme, beta = pool.map(lambda level: up.browser.get(runs(level)), ["acme", "beta"])
            assert acme.json()["runs"] == [{"run_id": "acme's"}]
            assert beta.json()["runs"] == [{"run_id": "beta's"}]


def test_requests_to_one_level_run_one_at_a_time_on_one_thread(start):
    busy, most, threads = [], [], set()

    def answer(session, **params):
        busy.append(1)
        most.append(len(busy))
        threads.add(threading.get_ident())
        busy.pop()
        return {"runs": []}

    up = start({"runs.list": answer})
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(lambda _: up.browser.get(runs("acme")), range(24)))
    assert {r.status for r in replies} == {200}
    assert len(up.opened) == 1 and max(most) == 1 and len(threads) == 1


def test_a_request_that_waits_too_long_for_its_level_says_so_and_does_nothing(start):
    began, go = threading.Event(), threading.Event()

    def answer(session, **params):
        began.set()
        assert go.wait(START_S)
        return {"runs": []}

    up = start({"runs.list": answer}, limits=Limits(busy_s=0.2))
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(up.browser.get, runs("acme"))
        try:
            assert began.wait(START_S)
            late = up.browser.post(f"{runs('acme')}/R1/cancel")
            assert late.status == 503 and late.error["code"] == "LEVEL_BUSY"
        finally:
            go.set()
        assert first.result(START_S).status == 200  # one that runs is waited for
    assert [op for _, op, _ in up.calls] == ["runs.list"]


@pytest.mark.parametrize("level", ["personal", "acme"])
def test_a_busy_level_says_how_to_see_what_runs_without_the_console(start, capsys, level):
    """Its own screens wait for the level too: the hint is a command that works meanwhile."""
    began, go = threading.Event(), threading.Event()

    def answer(session, **params):
        began.set()
        assert go.wait(START_S)
        return {"runs": []}

    main(["tenant", "create", "acme"])
    up = start({"runs.list": answer}, limits=Limits(busy_s=0.2))
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(up.browser.get, runs(level))
        try:
            assert began.wait(START_S)
            hint = up.browser.get(f"{runs(level)}/counts").error["hint"]
        finally:
            go.set()
        first.result(START_S)
    program, *command = hint.partition(": ")[2].split()
    assert program == "toft"
    capsys.readouterr()
    assert main([*command, "--json"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["operation"] == "runs.list" and said["report"]["runs"] == []


def test_requests_still_there_when_the_console_stops_are_answered(start):
    """One that runs gets its answer; one that waits for its turn was not done, and says so."""
    began, go = threading.Event(), threading.Event()

    def answer(session, **params):
        began.set()
        assert go.wait(START_S)
        return {"runs": []}

    up = start({"runs.list": answer})
    with ThreadPoolExecutor(7) as pool:
        runs_now = pool.submit(up.browser.get, runs("acme"))
        try:
            assert began.wait(START_S)
            waiting = [pool.submit(up.browser.post, f"{runs('acme')}/R1/cancel") for _ in range(5)]
            worker = up.console.levels._workers["acme"]
            assert until(lambda: worker._asked.qsize() == len(waiting))
            stopping = pool.submit(up.stop)
            assert until(lambda: worker._stopping)
        finally:
            go.set()
        stopping.result(START_S)
        assert runs_now.result(START_S).status == 200
        for one in waiting:
            reply = one.result(START_S)
            assert reply.status == 503 and reply.error["code"] == "CONSOLE_STOPPING"
            assert "not done" in reply.error["message"] and "toft console" in reply.error["hint"]
    assert [op for _, op, _ in up.calls] == ["runs.list"]


def test_a_level_that_changed_its_status_gets_another_session_and_the_old_one_is_closed(start):
    status = {"acme": "active"}

    def tenants(session, **params):
        return {"tenants": [{"name": n, "status": s} for n, s in status.items()]}

    up = start(tenants=tenants)
    assert up.browser.get(runs("acme")).status == 200
    status["acme"] = "archived"
    assert up.browser.get(runs("acme")).status == 200
    assert up.browser.get(runs("acme")).status == 200
    assert len(up.opened) == 2 and until(lambda: up.opened[0].closed)
    assert not up.opened[1].closed


def test_a_session_that_does_not_open_says_why_and_is_tried_again(start):
    tried = []

    def open_session(level):
        tried.append(level)
        raise HandlerError(ErrorCategory.CONFLICT, "TENANT_LOCKED", "held to beta", "Unset it.")

    up = start(open_session=open_session)
    for _ in range(2):
        reply = up.browser.get(runs("acme"))
        assert reply.status == 409
        assert reply.error == {"code": "TENANT_LOCKED", "message": "held to beta",
                               "hint": "Unset it."}  # fmt: skip
    assert tried == ["acme", "acme"]


def test_the_levels_that_cannot_be_read_are_an_error_with_its_fix(start):
    up = start(tenants=failed("tenant.list", "CATALOG_LOCKED", ErrorCategory.RESOURCE))
    for target in ("/api/start", runs("acme")):
        reply = up.browser.get(target)
        assert reply.status == 500 and reply.error["code"] == "CATALOG_LOCKED"


def test_a_page_is_told_where_in_its_text_an_error_is(start):
    wrong = Issue(
        "NO_SUCH_COLUMN", "line 3: no", category=ErrorCategory.INVALID_INPUT, at=Place(3, 8, 5)
    )
    up = start(tenants=ExecutionResult.failed("R", "tenant.list", wrong))
    assert up.browser.get("/api/start").error == {
        "code": "NO_SUCH_COLUMN", "message": "line 3: no", "hint": None,
        "at": {"line": 3, "column": 8, "length": 5},
    }  # fmt: skip


def test_a_console_that_stops_closes_its_sessions(start):
    up = start()
    up.browser.get(runs("acme"))
    up.browser.get(runs("personal"))
    up.stop()
    assert all(s.closed for s in up.opened) and up.commands.closed


class Archiving:
    """The list of the tenants, in which acme is archived from the first `archive` on."""

    def __init__(self) -> None:
        self.archived = False
        self.fails = 0  # how many of the next listings do

    def __call__(self, session: FakeSession, **params: Any) -> Any:
        if self.fails:
            self.fails -= 1
            return failed("tenant.list", "CATALOG_BUSY", ErrorCategory.RESOURCE)
        status = {"acme": "archived"} if self.archived else {}
        return {
            "tenants": [t | {"status": status.get(t["name"], "active")} for t in TENANTS["tenants"]]
        }

    def archive(self, up: Setup, fails: int = 0) -> Reply:
        self.archived, self.fails = True, fails
        return up.browser.post("/api/tenants/acme/archive")


def test_the_session_of_a_level_that_is_archived_is_closed_and_the_next_request_opens_another(
    start,
):
    """Its own opened while acme was active, and would go on as if it still were."""
    tenants = Archiving()
    up = start(tenants=tenants)
    up.browser.get(runs("acme"))
    up.browser.get(runs("beta"))
    assert tenants.archive(up).status == 200
    assert up.browser.get(runs("acme")).status == 200
    first, beta, now = up.opened
    assert [s.level for s in up.opened] == ["acme", "beta", "acme"]
    assert until(lambda: first.closed) and not beta.closed and not now.closed


def test_a_level_archived_during_its_last_call_does_not_hold_the_stop_either(start):
    began, go = threading.Event(), threading.Event()

    def answer(session, **params):
        began.set()
        go.wait(START_S)
        return {"runs": []}

    tenants = Archiving()
    up = start({"runs.list": answer}, tenants=tenants, limits=Limits(close_s=0.2))
    with ThreadPoolExecutor(1) as pool:
        asked = pool.submit(up.browser.get, runs("acme"))
        try:
            assert began.wait(START_S)
            assert tenants.archive(up).status == 200
            assert up.browser.get(COUNTS).status == 200  # by another one
            assert len(up.opened) == 2 and not up.opened[0].closed  # it still answers
            up.stop()
            assert all(s.closed for s in up.opened) and not go.is_set()
        finally:
            go.set()
            asked.exception(START_S)


def test_a_level_with_a_session_is_answered_while_the_tenants_cannot_be_listed(start):
    tenants = Archiving()
    up = start(tenants=tenants)
    up.browser.get(runs("acme"))
    assert tenants.archive(up, fails=1).status == 200
    assert up.browser.get(runs("acme")).status == 200 and len(up.opened) == 1
    assert up.browser.get(runs("acme")).status == 200 and len(up.opened) == 2  # it is known now
    assert until(lambda: up.opened[0].closed)


def test_a_call_that_still_runs_does_not_hold_the_stop(start):
    """A call that waits for a job may take hours. The job goes on without the console."""
    began, go = threading.Event(), threading.Event()

    def answer(session, **params):
        began.set()
        go.wait(START_S)
        return {"runs": []}

    up = start({"runs.list": answer}, limits=Limits(close_s=0.2))
    with ThreadPoolExecutor(1) as pool:
        asked = pool.submit(up.browser.get, runs("acme"))
        try:
            assert began.wait(START_S)
            up.stop()
            assert up.session("acme").closed and not go.is_set()
        finally:
            go.set()
            asked.exception(START_S)


def test_a_console_told_to_stop_before_it_serves_ends_as_it_starts():
    """Ctrl-C the moment after `toft console`."""
    commands = FakeSession("", {})
    console = Console(
        specs=(),
        open_session=pytest.fail,
        open_reader=pytest.fail,
        open_passing=pytest.fail,
        open_in=pytest.fail,
        open_commands=lambda: commands,
        pages=PAGES,
    )
    console.stop()
    asyncio.run(asyncio.wait_for(console.serve(), 5))


# -- real sessions --------------------------------------------------------------------------------


def test_the_processs_current_session_is_never_used(real):
    with toft.init(tenant="acme") as mine:
        for level in ("beta", "acme", "personal"):
            assert real.get(runs(level)).status == 200
            listed = real.get(f"/api/levels/{level}/sessions").json()["sessions"]
            (own,) = [s for s in listed if s["current"]]
            assert own["tenant"] == level and own["token"] != mine.token
            assert own["opened_by"] == "console"
        assert current_session() is mine and mine.current().tenant == "acme"
    assert current_session() is None


def test_opening_a_level_finishes_its_expired_sessions(real, monkeypatch, gone_session):
    token = gone_session("acme")
    later = sessions_catalog.now() + sessions_catalog.IDLE * 2
    monkeypatch.setattr(sessions_catalog, "now", lambda: later)
    listed = real.get("/api/levels/acme/sessions").json()["sessions"]
    assert [s["token"] for s in listed if not s["current"]] == [], token


COUNTS = "/api/levels/acme/runs/counts"


def test_counting_a_levels_runs_opens_no_session_of_it(real, monkeypatch, gone_session):
    """Global counts the runs of every level: one that is only counted stays as it was."""
    token = gone_session("acme")
    later = sessions_catalog.now() + sessions_catalog.IDLE * 2
    monkeypatch.setattr(sessions_catalog, "now", lambda: later)

    def files() -> dict[str, tuple[int, int]]:
        root = TenantContext.at(toft_home(), "acme").root
        return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*")}

    before = files()
    assert real.get(COUNTS).json()["counts"] == [{"filter": "total", "value": None, "runs": 0}]
    assert files() == before
    # the page of the level is what opens one, which finishes the expired one
    listed = real.get("/api/levels/acme/sessions").json()["sessions"]
    assert [s["current"] for s in listed] == [True], token


def test_a_level_whose_folder_is_gone_says_so_until_it_is_back(real, tmp_path):
    folder, away = TenantContext.at(toft_home(), "acme").root, tmp_path / "away"
    folder.rename(away)
    # through its session, and through a reader beside it
    for path in ("runs", "tasks/counts", "runs/counts", "runs"):
        reply = real.get(f"/api/levels/acme/{path}")
        assert reply.error["code"] == "LEVEL_MISSING", path
        assert str(folder) in reply.error["hint"]
    assert [level["name"] for level in real.get("/api/start").json()["levels"]] == [
        "personal", "acme", "beta"
    ]  # fmt: skip
    assert not folder.exists()
    away.rename(folder)
    assert real.get(runs("acme")).status == 200


def test_global_names_the_level_whose_folder_is_gone_and_tells_the_others(real, tmp_path):
    folder = TenantContext.at(toft_home(), "acme").root
    folder.rename(tmp_path / "away")
    gone = {"level": "acme", "module": None, "code": "LEVEL_MISSING"}
    told = real.get("/api/global").json()
    tasks = {level["name"]: level["tasks"] for level in told["levels"]}
    assert tasks == {"personal": 0, "acme": None, "beta": 0}  # not known, never 0
    assert told["unread"] == [gone]
    assert str(folder) not in str(told["warnings"]) and "acme" in str(told["warnings"])
    assert real.get("/api/global/week").json()["unread"] == [gone]
    sizes = real.get("/api/global/levels/acme")
    assert sizes.status == 200 and sizes.json()["unread"] == [gone]
    assert not folder.exists()


def test_a_level_with_a_session_is_counted_through_it(start):
    readers = []

    def open_reader(level: str) -> FakeSession:
        readers.append(FakeSession(level, {}))
        return readers[-1]

    up = start(open_reader=open_reader)
    assert up.browser.get(COUNTS).status == 200
    assert up.opened == [] and [r.level for r in readers] == ["acme"]
    assert until(lambda: readers[0].closed)  # by its own thread, once it answered
    assert up.browser.get(runs("acme")).status == 200
    assert up.browser.get(COUNTS).status == 200
    assert len(readers) == 1 and [c[1] for c in up.calls] == ["runs.list", "runs.counts"]
    assert up.browser.get("/api/levels/acne/runs/counts").error["code"] == "LEVEL_NOT_FOUND"


# -- reads beside a level's session ----------------------------------------------------------------

BESIDE = "lakes/count"  # a route that is answered `apart`, with the one call `storage.list`


class Held:
    """Reads that go on until they may end, and how many of each level do."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.now: list[str] = []
        self.ever: list[str] = []
        self.sessions: list[FakeSession] = []

    def answer(self, session: FakeSession, **params: Any) -> dict[str, Any]:
        self.now.append(session.level)
        self.ever.append(session.level)
        assert self.go.wait(START_S)
        self.now.remove(session.level)
        return {"scopes": []}

    def reader(self, level: str) -> FakeSession:
        self.sessions.append(FakeSession(level, {"storage.list": self.answer}))
        return self.sessions[-1]


@pytest.fixture
def held() -> Iterator[Held]:
    held = Held()
    yield held
    held.go.set()


def test_one_level_leaves_turns_to_the_others_and_all_have_so_many(start, held):
    """A page that is opened again and again, of a table whose log takes long to read, had every
    turn there was: another level's Lakes waited for all of them."""
    up = start(open_reader=held.reader)
    with ThreadPoolExecutor(16) as pool:
        asked = [pool.submit(up.browser.get, f"/api/levels/acme/{BESIDE}") for _ in range(8)]
        assert until(lambda: held.now == ["acme"] * APART_OF_ONE)
        asked += [pool.submit(up.browser.get, f"/api/levels/beta/{BESIDE}") for _ in range(4)]
        assert until(lambda: held.now.count("beta") == APART - APART_OF_ONE > 0)
        time.sleep(0.1)
        assert len(held.now) == APART  # and no more begin, of any level
        held.go.set()
        assert [one.result(START_S).status for one in asked] == [200] * 12
    assert until(lambda: all(session.closed for session in held.sessions))


def test_a_read_whose_page_is_gone_does_not_start(start, held):
    up = start(open_reader=held.reader)
    target = f"/api/levels/acme/{BESIDE}"
    with ThreadPoolExecutor(APART_OF_ONE) as pool:
        first = [pool.submit(up.browser.get, target) for _ in range(APART_OF_ONE)]
        assert until(lambda: len(held.now) == APART_OF_ONE)
        for _ in range(5):
            left = http.client.HTTPConnection("127.0.0.1", up.browser.console.port)
            left.request("GET", target, headers={"cookie": up.browser.cookie or ""})
            time.sleep(0.05)  # it waits for its turn
            left.close()
        time.sleep(0.1)
        held.go.set()
        assert [one.result(START_S).status for one in first] == [200] * APART_OF_ONE
        assert up.browser.get(target).status == 200  # the next one has its turn at once
    assert len(held.ever) == APART_OF_ONE + 1


def test_a_read_that_waits_too_long_for_its_turn_says_so_and_does_not_start(start, held):
    up = start(open_reader=held.reader, limits=Limits(busy_s=0.2))
    target = f"/api/levels/acme/{BESIDE}"
    with ThreadPoolExecutor(APART_OF_ONE) as pool:
        first = [pool.submit(up.browser.get, target) for _ in range(APART_OF_ONE)]
        assert until(lambda: len(held.now) == APART_OF_ONE)
        late = up.browser.get(target)
        assert (late.status, late.error["code"]) == (503, "LEVEL_BUSY")
        assert "other reads" in late.error["message"] and late.error["hint"]
        held.go.set()
        assert [one.result(START_S).status for one in first] == [200] * APART_OF_ONE
        assert up.browser.get(target).status == 200
    assert len(held.ever) == APART_OF_ONE + 1


def test_the_readers_are_closed_as_the_console_stops(start, held):
    up = start(open_reader=held.reader, limits=Limits(close_s=0.2))
    with ThreadPoolExecutor(1) as pool:
        asked = pool.submit(up.browser.get, f"/api/levels/acme/{BESIDE}")
        assert until(lambda: held.now == ["acme"])
        up.stop()
        assert held.sessions[0].closed and not held.go.is_set()
        held.go.set()
        asked.exception(START_S)


def test_a_call_that_has_the_level_alone_waits_until_its_readers_are_closed(start):
    """Not until they have answered: a session that closes still has the level's files open."""
    closing = threading.Event()

    class Slow(FakeSession):
        def close(self) -> None:
            closing.set()
            time.sleep(0.3)
            super().close()

    readers: list[Slow] = []

    def open_reader(level: str) -> Slow:
        readers.append(Slow(level, {}))
        return readers[-1]

    up = start(open_reader=open_reader)
    assert up.browser.get(f"/api/levels/acme/{BESIDE}").status == 200
    assert closing.wait(START_S) and not readers[0].closed
    up.browser.console.levels.give_way("acme")
    assert readers[0].closed


def test_a_call_that_has_one_level_alone_waits_for_no_other_levels_readers(start, held):
    up = start(open_reader=held.reader)
    with ThreadPoolExecutor(1) as pool:
        asked = pool.submit(up.browser.get, f"/api/levels/beta/{BESIDE}")
        assert until(lambda: held.now == ["beta"])
        began = time.monotonic()
        up.browser.console.levels.give_way("acme")
        assert time.monotonic() - began < 5 and not held.sessions[0].closed
        held.go.set()
        assert asked.result(START_S).status == 200


def test_a_console_that_stopped_opens_no_reader():
    """A look that was asked just before: the list of the levels was answered as it stopped."""
    commands = FakeSession("", {"tenant.list": TENANTS})
    levels = Levels(pytest.fail, pytest.fail, pytest.fail, lambda: commands, busy_s=1, alone_s=1)

    async def look() -> None:
        listed = levels.listed

        async def stops() -> Any:
            found = await listed()
            levels.close(1)
            return found

        levels.listed = stops  # type: ignore[method-assign]
        await levels.apart("acme", pytest.fail, asyncio.get_running_loop().create_future())

    with pytest.raises(HandlerError) as stopped:
        asyncio.run(look())
    assert stopped.value.code == "CONSOLE_STOPPING"


def test_pages_come_from_a_folder_read_once(web):
    pages = Pages.read(web)
    assert pages.files["/assets/app-1.js"] == (b"export {}", "text/javascript")
    assert set(pages.files) == {"/index.html", "/assets/app-1.js"}


def test_a_tenant_archived_while_the_console_runs_is_read_only_at_once_and_back_again(real):
    """Its session was opened when it was not, and goes by what it found then."""
    at = "/api/levels/acme/"

    def status(change: str) -> None:
        with TenantCommands() as commands:
            commands.dispatch(f"tenant.{change}", name="acme").raise_for_error()

    assert real.post(f"{at}documents/new", {"title": "one"}).status == 200
    status("archive")
    assert real.post(f"{at}documents/new", {"title": "two"}).error["code"] == "TENANT_ARCHIVED"
    (one,) = real.get(f"{at}documents").json()["documents"]
    assert real.get(f"{at}documents/{one['id']}").json()["read_only"] is True
    status("unarchive")
    assert real.post(f"{at}documents/new", {"title": "two"}).status == 200
