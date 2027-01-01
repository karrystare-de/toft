"""A request that changes something is done once, however often it arrives: its page gives it a key,
and the console gives the same answer again (`toft.console.answered`)."""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import json
import secrets
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import Mock

import pytest

from toft.console import server
from toft.console.answered import KEPT_S, Answered, Said
from toft.console.levels import APART_OF_ONE
from toft.console.screens.base import Action
from toft.console.transfers import SENT
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home

from .conftest import (
    DOCUMENT,
    START_S,
    Browser,
    FakeSession,
    Reply,
    failed,
    kept_under,
    over_own_sessions,
    result,
    until,
)

STATUS = "/api/levels/acme/artifacts/D1/status"
ARCHIVED = {"status": "archived"}
ARCHIVE = "artifacts.set_status"


def key_of(browser: Browser) -> str:
    """The key that a page makes for a request it is about to send."""
    now = browser.get("/api/start").headers["Toft-Now"]
    return f"{now}.{secrets.token_hex(16)}"


def bare(reply: Reply) -> tuple[int, Any]:
    return reply.status, reply.json()


def left_alone(browser: Browser, target: str, body: bytes, **headers: str) -> Callable[[], None]:
    """Send a request whole, and read no answer: what is given breaks the connection."""
    console = browser.console
    con = http.client.HTTPConnection("127.0.0.1", console.port, timeout=START_S)
    con.putrequest("POST", target, skip_host=True, skip_accept_encoding=True)
    known = {"host": console.host, "origin": console.origin, "cookie": browser.cookie or ""}
    given = {"content-type": "application/json", "content-length": str(len(body))} | headers
    for name, value in (known | given).items():
        con.putheader(name.replace("_", "-"), value)
    con.endheaders(body)
    return con.close


# -- one request that arrives twice ---------------------------------------------------------------


def test_one_that_arrives_again_is_not_done_again_and_gets_the_same_answer(start):
    up = start({ARCHIVE: lambda session, **_: result(ARCHIVE, {"n": len(session.dispatched)})})
    key = key_of(up.browser)
    first = up.browser.post(STATUS, ARCHIVED, toft_once=key)
    again = up.browser.post(STATUS, ARCHIVED, toft_once=key)
    assert first.status == 200 and first.json()["runs_made"]
    assert bare(again) == bare(first)
    assert len(up.session("acme").dispatched) == 1


def test_another_press_has_a_key_of_its_own_and_is_done(start):
    up = start()
    for _ in range(2):
        assert up.browser.post(STATUS, ARCHIVED, toft_once=key_of(up.browser)).status == 200
    assert len(up.session("acme").dispatched) == 2


def test_one_without_a_key_is_done_each_time(start):
    up = start()
    for _ in range(2):
        assert up.browser.post(STATUS, ARCHIVED).status == 200
    assert len(up.session("acme").dispatched) == 2


def test_two_at_the_same_moment_are_done_once(start):
    began, may_end = threading.Event(), threading.Event()

    def slow(session, **_):
        began.set()
        assert may_end.wait(START_S)
        return result(ARCHIVE, {"n": len(session.dispatched)})

    up = start({ARCHIVE: slow})
    key = key_of(up.browser)
    with ThreadPoolExecutor(3) as pool:
        asked = [pool.submit(up.browser.post, STATUS, ARCHIVED, toft_once=key) for _ in range(3)]
        assert began.wait(START_S)
        assert up.browser.get("/api/levels").status == 404  # the loop goes on meanwhile
        may_end.set()
        said = [bare(one.result(START_S)) for one in asked]
    assert said[0][0] == 200 and said[1:] == [said[0]] * 2
    assert len(up.session("acme").dispatched) == 1


def test_one_whose_connection_broke_while_it_was_done_is_answered_when_it_comes_again(start):
    began, may_end = threading.Event(), threading.Event()

    def slow(session, **_):
        began.set()
        assert may_end.wait(START_S)
        return result(ARCHIVE, {"n": len(session.dispatched)})

    up = start({ARCHIVE: slow})
    key = key_of(up.browser)
    leave = left_alone(up.browser, STATUS, json.dumps(ARCHIVED).encode(), toft_once=key)
    assert began.wait(START_S)
    leave()
    with ThreadPoolExecutor(1) as pool:
        again = pool.submit(up.browser.post, STATUS, ARCHIVED, toft_once=key)
        may_end.set()
        reply = again.result(START_S)
    assert reply.status == 200 and reply.json()["n"] == 1
    assert len(up.session("acme").dispatched) == 1


def test_one_that_was_refused_is_refused_again_in_the_same_words_and_a_new_press_tries_it(start):
    answers = [failed(ARCHIVE, "ENTRY_CHANGED", ErrorCategory.CONFLICT, "it was changed"), {}]
    up = start({ARCHIVE: lambda session, **_: answers[len(session.dispatched) - 1]})
    key = key_of(up.browser)
    first = up.browser.post(STATUS, ARCHIVED, toft_once=key)
    assert first.status == 409 and first.error["message"] == "it was changed"
    assert bare(up.browser.post(STATUS, ARCHIVED, toft_once=key)) == bare(first)
    assert up.browser.post(STATUS, ARCHIVED, toft_once=key_of(up.browser)).status == 200


def test_a_bug_is_said_again_too(start):
    def broken(session, **_):
        raise RuntimeError(f"no {len(session.dispatched)}")

    up = start({ARCHIVE: broken})
    key = key_of(up.browser)
    said = [bare(up.browser.post(STATUS, ARCHIVED, toft_once=key)) for _ in range(2)]
    assert said[0] == said[1] and said[0][1]["error"]["code"] == "INTERNAL_ERROR"
    assert len(up.session("acme").dispatched) == 1


def test_one_that_did_not_begin_as_its_page_left_is_done_when_it_comes_again(start):
    """Its connection broke while it waited for its turn: the browser sends it once more."""
    may_end, looks, known = threading.Event(), [], {"known": True}

    def look(session, **_):
        looks.append(session)
        assert may_end.wait(START_S)
        return known

    up = start(open_reader=lambda level: FakeSession(level, {"docs.library_look": look}))
    target, body = "/api/levels/acme/library/look", {"path": "D:/rates.pdf"}
    with ThreadPoolExecutor(APART_OF_ONE) as pool:
        first = [pool.submit(up.browser.post, target, body) for _ in range(APART_OF_ONE)]
        until(lambda: len(looks) == APART_OF_ONE)
        key = key_of(up.browser)
        leave = left_alone(up.browser, target, json.dumps(body).encode(), toft_once=key)
        until(lambda: len(up.console.answering) == APART_OF_ONE + 1)
        leave()
        until(lambda: len(up.console.answering) == APART_OF_ONE)
        may_end.set()
        assert [one.result(START_S).status for one in first] == [200] * APART_OF_ONE
    assert len(looks) == APART_OF_ONE
    reply = up.browser.post(target, body, toft_once=key)
    assert reply.status == 200 and reply.json()["known"] is True


def test_one_whose_page_is_gone_as_it_was_just_read_does_not_begin_either(start, monkeypatch):
    """Nothing tells of a connection that ends between a request's last byte and its answer."""
    may_end, looks, read = threading.Event(), [], threading.Event()

    def look(session, **_):
        looks.append(session)
        assert may_end.wait(START_S)
        return {"known": True}

    up = start(open_reader=lambda level: FakeSession(level, {"docs.library_look": look}))
    target, body = "/api/levels/acme/library/look", {"path": "D:/rates.pdf"}
    with ThreadPoolExecutor(APART_OF_ONE) as pool:
        first = [pool.submit(up.browser.post, target, body) for _ in range(APART_OF_ONE)]
        until(lambda: len(looks) == APART_OF_ONE)
        came = server._Handler.data_received

        def left_then(self, chunk):
            came(self, chunk)
            self.request.connection.stream.close()
            read.set()

        with monkeypatch.context() as patched:
            patched.setattr(server._Handler, "data_received", left_then)
            key = key_of(up.browser)
            leave = left_alone(up.browser, target, json.dumps(body).encode(), toft_once=key)
            assert read.wait(START_S)
        leave()
        until(lambda: len(up.console.answering) == APART_OF_ONE)
        may_end.set()
        assert [one.result(START_S).status for one in first] == [200] * APART_OF_ONE
    assert len(looks) == APART_OF_ONE
    assert up.browser.post(target, body, toft_once=key).status == 200


# -- a key that is not of this request ------------------------------------------------------------


@pytest.mark.parametrize(
    ("target", "body"),
    [
        (STATUS, {"status": "active"}),
        (STATUS, {"status": "restored"}),  # as long as the first
        ("/api/levels/acme/artifacts/D2/status", ARCHIVED),
        ("/api/levels/beta/artifacts/D1/status", ARCHIVED),
        ("/api/levels/acme/artifacts/D1/tag", {"tags": ["x"]}),
    ],
)
def test_another_request_never_gets_its_answer_and_is_not_done(start, target, body):
    up = start({ARCHIVE: {"title": "of the first"}})
    key = key_of(up.browser)
    assert up.browser.post(STATUS, ARCHIVED, toft_once=key).status == 200
    reply = up.browser.post(target, body, toft_once=key)
    assert reply.status == 409 and reply.error["code"] == "KEY_USED"
    assert "of the first" not in reply.text
    assert [op for _, op, _ in up.calls if op.startswith("artifacts.")].count(ARCHIVE) == 1
    assert not [op for _, op, _ in up.calls if op == "artifacts.tag"]


@pytest.mark.parametrize("key", ["", "x", "0.0.0", "0" * 200, "%s.12", "%s.-1." + "a" * 32])
def test_what_is_no_key_is_refused_and_nothing_is_done(start, key):
    up = start()
    begun = up.browser.get("/api/start").headers["Toft-Now"].partition(".")[0]
    reply = up.browser.post(STATUS, ARCHIVED, toft_once=key.replace("%s", begun))
    assert reply.status == 400 and reply.error["code"] == "INVALID_REQUEST"
    assert up.opened == []


def test_a_browser_that_is_not_let_in_gets_no_answer_of_another(start):
    up = start({ARCHIVE: {"title": "of the first"}})
    key = key_of(up.browser)
    assert up.browser.post(STATUS, ARCHIVED, toft_once=key).status == 200
    # it is refused by its headers, and the connection ends: a text sent after them may break it
    reply = Browser(up.console, "x=y").ask("POST", STATUS, toft_once=key)
    assert reply.status == 403 and reply.error["code"] == "NO_TOKEN"


def test_a_console_that_was_started_again_says_that_it_cannot_tell(start):
    before, now = start(), start()
    key = key_of(before.browser)
    assert before.browser.post(STATUS, ARCHIVED, toft_once=key).status == 200
    reply = now.browser.post(STATUS, ARCHIVED, toft_once=key)
    assert reply.status == 409 and reply.error["code"] == "ANSWER_UNKNOWN"
    assert "may be done" in reply.error["message"] and "Look" in reply.error["hint"]
    assert now.opened == []


# -- what is not kept -----------------------------------------------------------------------------


def test_what_only_reads_is_kept_nowhere_and_reads_again(start):
    up = start({"docs.show": DOCUMENT, "work.read_line": {"title": "typed by the owner"}})
    key, line = key_of(up.browser), {"line": "typed by the owner"}
    for _ in range(2):
        assert up.browser.post("/api/levels/acme/tasks/line", line, toft_once=key).status == 200
    assert up.console.answered.held == 0
    assert [op for _, op, _ in up.session("acme").calls] == ["work.read_line"] * 2


CHANGES = {  # every way that a route has of changing something, or of starting it
    "do": lambda asked: asked.do(ARCHIVE, ref="D1"),
    "start": lambda asked: asked.start(ARCHIVE, {}, "once"),
    "open": lambda asked: asked.open("dataset.fetch_many", {}, "once", None),
    "look": lambda asked: asked.look([], "once", Mock()),
    "session": lambda asked: asked.session,
}
# what only reads, or is the console's own memory of now, where the same again is no more
READS = {
    "backs", "began", "changes", "columns", "cursor", "environment", "file", "given", "kept_as",
    "leaving", "left", "level", "looked", "meant", "modules", "names", "opened", "operations",
    "path", "personal", "read", "read_in", "run_id", "runs_made", "sizes", "started", "starts",
    "taken", "undoing", "untidied", "warnings", "yeses",
}  # fmt: skip


def test_every_way_of_changing_something_says_that_it_did():
    """A new one fails here first: one that says nothing would be done twice."""

    def asked() -> Action:
        place = Mock(environment=None)
        place.backs.call.return_value = Mock(run_id="R1", report={}, warnings=[])
        place.backs.change_of.return_value = None
        return Action(Mock(), {}, {}, place)

    ways = {name for name in dir(asked()) if not name.startswith("_")}
    assert ways == CHANGES.keys() | READS
    for name, way in CHANGES.items():
        one = asked()
        with contextlib.suppress(HandlerError, TypeError, AttributeError):
            way(one)  # what comes of it is not asked here
        assert one.changes, name


def test_what_is_kept_goes_by_itself_after_its_time(start):
    up = start(answered=Answered(kept_s=0.05))
    assert up.browser.post(STATUS, ARCHIVED, toft_once=key_of(up.browser)).status in (200, 409)
    until(lambda: up.console.answered.held == 0)


def test_the_key_and_the_answer_are_nowhere_on_the_disk(acme_and_beta):
    with over_own_sessions() as browser:
        key = key_of(browser)
        create = "/api/levels/acme/tasks/create", {"title": "Reply to the vendor"}
        first = browser.post(*create, toft_once=key)
        assert first.status == 200, first.text
        assert bare(browser.post(*create, toft_once=key)) == bare(first)
        tasks = browser.get("/api/levels/acme/tasks").json()["tasks"]
        assert [task["title"] for task in tasks] == ["Reply to the vendor"]
        assert first.body not in repr(vars(browser.console.answered)).encode()
        held = kept_under(toft_home())
    assert key.rpartition(".")[2].encode() not in held
    assert b"runs_made" not in held


# -- a file ---------------------------------------------------------------------------------------

SEND = "/api/levels/acme/library/send"
FILE = b"%PDF-1.7\n" + bytes(range(256)) * 4000


def file_body(name: str = "rates.pdf", file: bytes = FILE) -> bytes:
    return json.dumps({"name": name}).encode() + b"\n" + file


def test_a_file_that_arrives_twice_is_added_once(real):
    key = key_of(real)
    sent = [real.ask("POST", SEND, file_body(), content_type=SENT, toft_once=key) for _ in range(2)]
    assert sent[0].status == 200 and sent[0].json()["added"] is True
    assert bare(sent[1]) == bare(sent[0])
    for body in (file_body("other.pdf"), file_body(file=FILE + b"and more")):
        other = real.ask("POST", SEND, body, content_type=SENT, toft_once=key)
        assert other.status == 409 and other.error["code"] == "KEY_USED"


def test_a_file_that_came_by_half_is_taken_when_it_comes_again(real):
    key, body = key_of(real), file_body()
    con = http.client.HTTPConnection("127.0.0.1", real.console.port, timeout=START_S)
    with contextlib.closing(con):
        con.putrequest("POST", SEND, skip_host=True, skip_accept_encoding=True)
        for name, value in {
            "host": real.console.host, "origin": real.console.origin, "cookie": real.cookie or "",
            "content-type": SENT, "content-length": str(len(body)), "toft-once": key,
        }.items():  # fmt: skip
            con.putheader(name, value)
        con.endheaders(body[: len(body) // 2])
        until(lambda: real.console.coming)
        with ThreadPoolExecutor(1) as pool:  # it comes again before the console knows of the break
            again = pool.submit(real.ask, "POST", SEND, body, content_type=SENT, toft_once=key)
            until(lambda: len(real.console.answering) > 1)
            con.close()
            reply = again.result(START_S)
    assert reply.status == 200 and reply.json()["added"] is True


# -- how much is kept, and how long ---------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def key_in(answered: Answered) -> str:
    return f"{answered.now()}.{secrets.token_hex(16)}"


def says(body: bytes, times: list[bytes], **more: Any) -> Callable[[], Awaitable[Said]]:
    async def work() -> Said:
        times.append(body)
        return Said(200, body, **more)

    return work


def test_one_that_comes_late_is_not_done_again_though_its_answer_is_gone():
    async def main() -> None:
        clock, times = Clock(), []
        answered = Answered(clock)
        key = key_in(answered)
        await answered.once(key, b"a", says(b"1", times))
        clock.now += KEPT_S - 1
        assert (await answered.once(key, b"a", says(b"2", times))).body == b"1"
        clock.now += 2
        with pytest.raises(HandlerError) as why:
            await answered.once(key, b"a", says(b"3", times))
        assert why.value.code == "ANSWER_UNKNOWN" and answered.held == 0 and times == [b"1"]
        await answered.once(key_in(answered), b"a", says(b"4", times))
        assert times == [b"1", b"4"]

    asyncio.run(main())


@pytest.mark.parametrize("more", [{"most": 3}, {"most_size": 300}])
def test_no_more_than_so_much_is_kept_and_what_had_to_go_is_not_done_again(more):
    async def main() -> None:
        clock, times = Clock(), []
        answered = Answered(clock, **more)
        keys = []
        for n in range(6):
            clock.now += 1
            keys.append(key_in(answered))
            await answered.once(keys[-1], b"a", says(bytes([n]) * 100, times))
        assert answered.held == 3
        for n, key in enumerate(keys):
            if n < 3:
                with pytest.raises(HandlerError) as why:
                    await answered.once(key, b"a", says(b"again", times))
                assert why.value.code == "ANSWER_UNKNOWN"
            else:
                said = await answered.once(key, b"a", says(b"again", times))
                assert said.body == bytes([n]) * 100
        assert len(times) == 6

    asyncio.run(main())


def test_one_that_still_runs_is_remembered_however_long_it_takes():
    async def main() -> None:
        clock, times = Clock(), []
        answered = Answered(clock, most=1)
        may_end = asyncio.Event()

        async def long() -> Said:
            times.append(b"long")
            await may_end.wait()
            return Said(200, b"at last")

        key = key_in(answered)
        first = asyncio.create_task(answered.once(key, b"a", long))
        await asyncio.sleep(0)
        clock.now += 3 * KEPT_S
        for _ in range(3):
            clock.now += 1
            await answered.once(key_in(answered), b"b", says(b"short", []))
        again = asyncio.create_task(answered.once(key, b"a", long))
        await asyncio.sleep(0)
        may_end.set()
        assert (await first).body == (await again).body == b"at last" and times == [b"long"]

    asyncio.run(main())


def test_one_that_gives_up_waiting_takes_the_answer_from_nobody():
    async def main() -> None:
        answered, times, may_end = Answered(), [], asyncio.Event()

        async def long() -> Said:
            times.append(b"long")
            await may_end.wait()
            return Said(200, b"at last")

        key = key_in(answered)
        first, gives_up, waits = (
            asyncio.create_task(answered.once(key, b"a", long)) for _ in range(3)
        )
        await asyncio.sleep(0)
        gives_up.cancel()
        await asyncio.wait([gives_up])
        may_end.set()
        assert gives_up.cancelled() and times == [b"long"]
        assert (await first).body == (await waits).body == b"at last"

    asyncio.run(main())


def test_those_that_wait_for_one_that_ends_without_an_answer_are_let_go():
    async def main() -> None:
        answered = Answered()

        async def long() -> Said:
            await asyncio.Event().wait()
            raise AssertionError

        key = key_in(answered)
        first, waits = (asyncio.create_task(answered.once(key, b"a", long)) for _ in range(2))
        await asyncio.sleep(0)
        first.cancel()  # the console stops
        await asyncio.wait([waits], timeout=1)
        assert waits.cancelled() and answered.held == 0

    asyncio.run(main())


def test_what_was_not_begun_is_done_by_the_next_and_by_one_of_them_alone():
    async def main() -> None:
        answered, times = Answered(), []
        may_end = asyncio.Event()

        async def left() -> Said:
            await may_end.wait()
            return Said(500, b"its page left", again=True)

        key = key_in(answered)
        first = asyncio.create_task(answered.once(key, b"a", left))
        await asyncio.sleep(0)
        others = [
            asyncio.create_task(answered.once(key, b"a", says(b"done", times))) for _ in range(3)
        ]
        await asyncio.sleep(0)
        may_end.set()
        assert (await first).body == b"its page left"
        assert [(await one).body for one in others] == [b"done"] * 3 and times == [b"done"]

    asyncio.run(main())
