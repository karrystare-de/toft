"""The cursors the console holds for its pages (`toft.console.cursors`): who closes one and when,
what a second press does, what a page gets, and what is left of the rows afterwards. The sessions
are made up, each step waiting for the test, so nothing here waits for a time to pass."""

from __future__ import annotations

import gc
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa
import pytest

from toft.console import cursors as module
from toft.console.cursors import AT_ONCE, Cursors, Times
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.dispatch import failed_result
from toft.testing import clock_at

from .conftest import until

WAIT_S = 30  # the longest a test waits before it fails


class Source:
    """A session with one cursor: `batches` of rows, each given when the test lets it (`go`)."""

    def __init__(self, *batches: list[Any], held: bool = False, fails_at: int | None = None):
        self.batches, self.fails_at = list(batches), fails_at
        self.token = new_id()
        self.steps: list[str] = []
        self.params: dict[str, Any] = {}
        self.closed = False
        self.cursor_idle_s = 600.0
        self.waiting = threading.Event()  # a step waits
        self.go = threading.Event()
        if not held:
            self.go.set()
        self.interrupted = threading.Event()
        self.run_id = new_id()
        self.thread: threading.Thread | None = None
        self.warns: tuple[Issue, ...] = ()
        self.says: dict[str, Any] = {}  # what its report has besides
        self.profiles: list[dict[str, Any]] = []  # as the vault has them

    def read(self, operation: str, /, **params: Any) -> ExecutionResult:
        assert operation == "vault.list"
        return ExecutionResult(
            run_id=new_id(), operation=operation, status=Status.SUCCESS,
            report={"profiles": self.profiles},
        )  # fmt: skip

    def _batch(self) -> ExecutionResult:
        self.waiting.set()
        while not self.go.wait(0.002):
            if self.interrupted.is_set():
                raise KeyboardInterrupt
        self.waiting.clear()
        at = sum(step in ("open", "next") for step in self.steps) - 1
        if at == self.fails_at:
            issue = Issue("DB_FAILED", "the server closed the connection", "Run it again.")
            return ExecutionResult(
                run_id=self.run_id, operation="db.fetch_many", status=Status.FAILED,
                errors=(issue,),
            )  # fmt: skip
        done = at == len(self.batches) - 1
        report = {"done": done, "cursor": None if done else self.run_id, **self.says}
        table = pa.table({"a": self.batches[at]})
        return ExecutionResult(
            run_id=self.run_id, operation="db.fetch_many", status=Status.SUCCESS,
            report=report, value=table, warnings=self.warns,
        )  # fmt: skip

    def dispatch(self, operation: str, /, **params: Any) -> ExecutionResult:
        self.thread = threading.current_thread()
        self.steps.append("open")
        self.params = params
        return self._batch()

    def next_batch(self, cursor_id: str, size: int | None = None) -> ExecutionResult:
        assert cursor_id == self.run_id
        self.steps.append("next")
        return self._batch()

    def close_cursor(self, cursor_id: str) -> ExecutionResult:
        assert cursor_id == self.run_id
        self.steps.append("close")
        return ExecutionResult(
            run_id=self.run_id, operation="db.fetch_many", status=Status.SUCCESS,
            report={"done": True, "cursor": None},
        )  # fmt: skip

    def close_released(self) -> None:
        """Nothing of it is on disk."""

    def interrupt(self) -> None:
        self.interrupted.set()

    def close(self) -> None:
        self.closed = True


class Held:
    """The console's cursors over `sources`, one for each that is opened."""

    def __init__(self, *sources: Source, **limits: Any) -> None:
        self.sources = iter(sources)
        self.opened: list[tuple[str, str | None]] = []
        clock = {"wall": limits.pop("wall")} if "wall" in limits else {}
        self.cursors = Cursors(self._open, times=Times(**limits), **clock)

    def _open(self, level: str, environment: str | None) -> Any:
        self.opened.append((level, environment))
        found = next(self.sources)
        if isinstance(found, Exception):
            raise found
        return found

    def start(self, once: str = "1", level: str = "acme", **params: Any) -> str:
        return self.cursors.start(level, None, "db.fetch_many", params, once)

    def at(self, id_: str, have: int = 0, level: str = "acme") -> dict[str, Any]:
        return self.cursors.of(level, id_).told(have)

    def when(self, id_: str, state: str, have: int = 0) -> dict[str, Any]:
        cursor = self.cursors.of("acme", id_)  # once: with a short limit it is soon forgotten
        return until(lambda: (now := cursor.told(have))["state"] == state and now)


@pytest.fixture
def hold() -> Iterator[Callable[..., Held]]:
    made: list[Held] = []

    def make(*sources: Any, **limits: Any) -> Held:
        made.append(Held(*sources, **limits))
        return made[-1]

    yield make
    for each in made:
        each.cursors.stop()
        each.cursors.closed(time.monotonic() + WAIT_S)


def test_a_cursor_gives_its_batches_one_at_a_time_and_closes_at_the_end(hold):
    source = Source([1, 2], [3])
    held = hold(source)
    id_ = held.start(sql="SELECT 1", binds={"a": 1})
    now = held.when(id_, "open")
    assert now["batch"] == {
        "number": 1, "rows": [["1"], ["2"]],
        "columns": [{"name": "a", "type": "int64", "kind": "number"}],
    }  # fmt: skip
    assert (now["run_id"], now["rows"], now["batches"]) == (source.run_id, 2, 1)
    assert source.params == {"sql": "SELECT 1", "binds": {"a": 1}}
    held.cursors.of("acme", id_).next(after=1)
    now = held.when(id_, "ended", have=1)
    assert now["batch"]["rows"] == [["3"]] and now["batch"]["number"] == 2
    assert (now["how"], now["rows"], now["error"]) == ("done", 3, None)
    until(lambda: source.closed)
    assert source.steps == ["open", "next"]


@pytest.mark.parametrize("rows", [[], [1, 2]])
def test_it_says_which_day_a_date_word_of_the_call_is_also_with_no_row(hold, rows):
    source = Source(rows, [3])
    source.says = {"dates": (dates := [{"name": "d", "word": "@yesterday", "day": "2026-12-28"}])}
    held = hold(source)
    id_ = held.start(binds={"d": "@yesterday"})
    assert held.when(id_, "open")["dates"] == dates
    source.says = {}  # a later one does not (`test_queries_screen.py` has db's own)
    held.cursors.of("acme", id_).next(after=1)
    assert held.when(id_, "ended", have=1)["dates"] == dates


def test_a_call_with_no_date_word_says_no_day(hold):
    held = hold(Source([1]))
    assert held.when(held.start(), "ended")["dates"] == []


def test_a_batch_is_given_again_until_the_page_says_it_has_it(hold):
    """An answer may be lost on its way: the page asks again, and the rows are still there."""
    held = hold(Source([1], [2]))
    id_ = held.start()
    assert held.when(id_, "open")["batch"] == held.at(id_)["batch"]
    assert held.at(id_, have=1)["batch"] is None
    assert held.at(id_, have=0)["batch"] is None  # it said that it had it


def test_a_second_press_while_a_batch_is_on_its_way_asks_for_nothing_more(hold):
    source = Source([1], [2], [3])
    held = hold(source)
    id_ = held.start()
    held.when(id_, "open")
    source.go.clear()
    for _ in range(3):
        held.cursors.of("acme", id_).next(after=1)
    assert source.waiting.wait(WAIT_S) and held.at(id_, 1)["state"] == "reading"
    source.go.set()
    assert held.when(id_, "open", have=1)["batches"] == 2
    held.cursors.of("acme", id_).next(after=1)  # the same request, late
    assert held.at(id_, 2)["state"] == "open" and source.steps == ["open", "next"]


@pytest.mark.parametrize("at", ["before the call", "before a row is shown"])
def test_what_is_another_thing_than_its_page_was_asked_about_shows_no_row(hold, at):
    source = Source([1], [2])
    held = hold(source)
    called = at == "before a row is shown"

    def still(session: Any) -> None:
        assert session is source
        if bool(source.steps) == called:
            raise HandlerError(ErrorCategory.CONFLICT, "PROFILE_CHANGED", "it changed", "Look.")

    id_ = held.cursors.start("acme", None, "db.fetch_many", {}, "1", still=still)
    now = held.when(id_, "ended")
    assert (now["how"], now["error"].code) == ("failed", "PROFILE_CHANGED")
    assert (now["batch"], now["rows"]) == (None, 0)
    assert now["run_id"] == (source.run_id if called else None)
    assert source.steps == (["open", "close"] if called else [])
    until(lambda: source.closed)


def test_it_is_looked_at_as_it_begins_and_no_more(hold):
    source, looks = Source([1], [2]), []
    held = hold(source)
    id_ = held.cursors.start("acme", None, "db.fetch_many", {}, "1", still=looks.append)
    held.when(id_, "open")
    held.cursors.of("acme", id_).next(after=1)
    assert held.when(id_, "ended", have=1)["how"] == "done" and len(looks) == 2


def test_the_same_start_twice_is_one_cursor(hold):
    held = hold(Source([1], [2]))
    assert held.start("k") == held.start("k") and len(held.opened) == 1


def test_a_cursor_is_only_its_level_s(hold):
    held = hold(Source([1], [2]))
    id_ = held.start()
    with pytest.raises(HandlerError) as refused:
        held.at(id_, level="beta")
    assert refused.value.code == "ROWS_NOT_FOUND"


def test_close_closes_it_and_its_session_and_a_second_close_does_nothing(hold):
    source = Source([1], [2])
    held = hold(source)
    id_ = held.start()
    held.when(id_, "open")
    held.cursors.of("acme", id_).end("closed")
    held.cursors.of("acme", id_).end("closed")
    now = held.when(id_, "ended")
    assert now["how"] == "closed" and now["batch"]["rows"] == [["1"]]  # what came still shows
    until(lambda: source.closed)
    assert source.steps == ["open", "close"]
    held.cursors.of("acme", id_).end("cancelled")
    held.cursors.of("acme", id_).next(after=1)
    assert held.at(id_)["how"] == "closed" and source.steps == ["open", "close"]


@pytest.mark.parametrize("batch", ["first", "next"])
def test_cancel_stops_a_batch_that_is_on_its_way(hold, batch):
    source = Source([1], [2], held=batch == "first")
    held = hold(source)
    id_ = held.start()
    if batch == "next":
        held.when(id_, "open")
        source.go.clear()
        held.cursors.of("acme", id_).next(after=1)
    assert source.waiting.wait(WAIT_S)
    held.cursors.of("acme", id_).end("cancelled")
    now = held.when(id_, "ended")
    assert now["how"] == "cancelled" and now["error"] is None
    until(lambda: source.closed)


def test_cancel_before_the_session_is_open_runs_nothing(hold):
    source, opening = Source([1]), threading.Event()
    held = hold(source)
    opened = held.cursors._open_session

    def slow(level: str, environment: str | None) -> Any:
        assert opening.wait(WAIT_S)
        return opened(level, environment)

    held.cursors._open_session = slow
    id_ = held.start()
    held.cursors.of("acme", id_).end("cancelled")
    opening.set()
    assert held.when(id_, "ended")["how"] == "cancelled"
    until(lambda: source.closed)
    assert source.steps == []


def test_leaving_closes_it_and_lets_go_of_its_rows_at_once(hold):
    source = Source(["x" * 1000], [2])
    held = hold(source)
    id_ = held.start()
    held.when(id_, "open")
    held.cursors.of("acme", id_).end("left")
    until(lambda: source.closed)
    assert source.steps == ["open", "close"]
    until(lambda: not held.cursors.kept)  # neither the cursor nor a cell of it
    with pytest.raises(HandlerError):
        held.at(id_)


def test_the_rows_go_as_the_page_does_not_when_the_database_has_closed_the_cursor(hold):
    source = Source(["x" * 1000], [2])
    closes, close_cursor = threading.Event(), source.close_cursor
    source.close_cursor = lambda id_: closes.wait(WAIT_S) and close_cursor(id_)
    held = hold(source)
    id_ = held.start()
    held.when(id_, "open")
    cursor = held.cursors.of("acme", id_)
    assert cursor.cells([(1, 0, 0)]) == ["x" * 1000]
    cursor.end("left")
    with pytest.raises(HandlerError):
        cursor.cells([(1, 0, 0)])
    closes.set()


def test_a_cursor_nobody_asks_for_rows_closes_by_itself(hold):
    source = Source([1], [2])
    held = hold(source, look_s=0.05, tick_s=0.01)
    id_ = held.start()
    until(lambda: source.closed)  # asked nothing
    assert source.steps == ["open", "close"] and id_


def test_it_closes_before_the_runtime_would_close_it(hold):
    """However short the time is that a runtime gives a cursor: its page is told how long it was."""
    source = Source([1], [2])
    source.cursor_idle_s = 0.2
    # the wall's clock stands still: the time is measured by the one that is looked at here
    held = hold(source, wall=lambda: 1_000.0, tick_s=0.01)
    started = time.monotonic()
    id_ = held.start()
    now = held.when(id_, "ended")
    assert (now["how"], now["error"]) == ("idle", None) and 0 < now["idle_s"] < 0.2
    assert time.monotonic() - started >= now["idle_s"]


def test_one_that_its_runtime_closed_first_ended_as_well_as_any(hold):
    """A computer that slept past the time of both: the runtime may look at the clock first."""
    source = Source([1], [2])
    gone = HandlerError(ErrorCategory.NOT_FOUND, "CURSOR_NOT_FOUND", "it was closed", "Again.")
    source.close_cursor = lambda id_: failed_result("db.fetch_many", gone)
    held = hold(source)
    id_ = held.start()
    held.when(id_, "open")
    held.cursors.of("acme", id_).end("closed")
    now = held.when(id_, "ended")
    assert (now["how"], now["error"]) == ("closed", None)


def test_a_late_press_after_the_computer_slept_closes_it_and_reads_nothing(hold):
    clock = [1_000.0]
    source = Source([1], [2])
    held = hold(source, wall=lambda: clock[0])  # whose watch looks in 5 seconds
    id_ = held.start()
    held.when(id_, "open")
    clock[0] += 3600
    held.cursors.of("acme", id_).next(after=1)
    now = held.when(id_, "ended")
    assert (now["how"], now["error"]) == ("idle", None)
    assert source.steps == ["open", "close"]


def test_the_watch_looks_again_after_the_first_cursors_went(hold):
    first, second = Source([1], [2]), Source([1], [2])
    held = hold(first, second, look_s=0.05, silent_s=0.05, tick_s=0.01)
    for once, source in (("a", first), ("b", second)):
        held.start(once)
        until(lambda source=source: source.closed)
        until(lambda: not held.cursors.kept and not held.cursors._watched)


def test_the_rows_of_one_that_ended_go_too_when_nobody_looks_at_them(hold):
    held = hold(Source(["x" * 1000]), look_s=0.05, tick_s=0.01)
    id_ = held.start()
    cursor = held.cursors.of("acme", id_)
    held.when(id_, "ended")
    until(lambda: not held.cursors.kept)
    with pytest.raises(HandlerError) as gone:
        cursor.cells([(1, 0, 0)])
    assert gone.value.code == "CELL_NOT_KEPT"


def test_asking_how_it_goes_does_not_keep_it_open(hold):
    source = Source([1], [2])
    held = hold(source, look_s=0.1, tick_s=0.01)
    id_ = held.start()
    assert held.when(id_, "ended")["how"] == "idle"  # asked again and again meanwhile
    assert source.steps == ["open", "close"]


def test_a_copy_of_whole_texts_keeps_it_open(hold):
    """Who copies looks at the rows, as who asks for more of them does."""
    clock, looks = [1_000.0], []

    def wall() -> float:
        looks.append(1)  # the watch reads it at each of its looks
        return clock[0]

    held = hold(Source(["x" * 1000], [2]), look_s=600, tick_s=0.01, wall=wall)
    id_ = held.start()
    held.when(id_, "open")
    for _ in range(2):  # 800 seconds in all
        clock[0] += 400
        assert held.cursors.of("acme", id_).cells([(1, 0, 0)]) == ["x" * 1000]
        seen = len(looks)
        until(lambda seen=seen: len(looks) > seen + 2)
        assert held.at(id_)["state"] == "open"
    clock[0] += 700
    assert held.when(id_, "ended")["how"] == "idle"


def test_a_batch_that_takes_longer_than_the_limit_is_no_idle_time(hold):
    source = Source([1], [2], held=True)
    held = hold(source, look_s=0.05, tick_s=0.01)
    id_ = held.start()
    assert source.waiting.wait(WAIT_S)
    time.sleep(0.15)  # three times the limit
    assert held.at(id_)["state"] == "opening"
    source.go.set()
    assert held.when(id_, "ended")["how"] == "idle"


def test_a_computer_that_slept_past_the_limit_closes_it_as_it_wakes(hold):
    """Sleep stops the clock a process counts by on some systems: the wall's goes on."""
    clock = [1_000.0]
    source = Source([1], [2])
    held = hold(source, look_s=600, tick_s=0.01, wall=lambda: clock[0])
    id_ = held.start()
    held.when(id_, "open")
    clock[0] += 3600
    assert held.when(id_, "ended")["how"] == "idle"


def test_that_time_is_toft_s_one_clock(hold):
    with clock_at(datetime(2031, 5, 6, 9, tzinfo=UTC)) as clock:
        held = hold(Source([1], [2]), look_s=600, tick_s=0.01)
        id_ = held.start()
        held.when(id_, "open")
        clock.move(minutes=10)
        assert held.when(id_, "ended")["how"] == "idle"


def test_a_page_that_goes_without_a_word_is_taken_to_have_left_once_it_asks_nothing(hold):
    """A browser that crashes, or ends a page without telling it. A page that is there asks how
    its cursor goes at least once a minute."""
    source = Source([1], [2])
    held = hold(source, silent_s=0.2, tick_s=0.01)
    id_ = held.start()
    held.when(id_, "open")
    by = time.monotonic() + 0.6  # three times the limit
    while time.monotonic() < by:
        assert held.at(id_)["state"] == "open"
        time.sleep(0.01)
    until(lambda: source.closed)  # asked nothing more
    assert source.steps == ["open", "close"]
    until(lambda: not held.cursors.kept)
    with pytest.raises(HandlerError) as caught:
        held.at(id_)
    assert "sleeps" in (caught.value.hint or "")  # what a page that wakes up is told


@pytest.mark.parametrize("batch", [1, 2])
def test_a_batch_on_its_way_to_a_silent_page_is_stopped_but_later(hold, batch):
    """A browser may let the tab of a long query sleep, so silence says less there."""
    source = Source([1], [2], held=batch == 1)
    held = hold(source, silent_s=0.2, asleep_s=1.2, tick_s=0.01)
    id_ = held.start()
    if batch == 2:
        held.when(id_, "open")
        source.go.clear()
        held.cursors.of("acme", id_).next(after=1)
    assert source.waiting.wait(WAIT_S)
    assert not source.interrupted.wait(0.6)  # far past the time a cursor that waits has
    assert source.interrupted.wait(WAIT_S)
    until(lambda: source.closed)
    until(lambda: not held.cursors.kept)


def test_a_computer_that_slept_says_nothing_of_its_pages(hold):
    clock = [1_000.0]
    source = Source([1], [2])
    held = hold(source, silent_s=150, tick_s=0.01, wall=lambda: clock[0])
    id_ = held.start()
    held.when(id_, "open")
    clock[0] += 300  # it slept for longer than a page may say nothing
    time.sleep(0.1)
    assert held.at(id_)["state"] == "open"


def test_a_failed_batch_ends_it_with_the_error_and_keeps_what_came(hold):
    source = Source([1], [2], fails_at=1)
    held = hold(source)
    id_ = held.start()
    held.when(id_, "open")
    held.cursors.of("acme", id_).next(after=1)
    now = held.when(id_, "ended", have=1)
    assert now["how"] == "failed" and now["error"].code == "DB_FAILED"
    assert (now["rows"], now["batches"]) == (1, 1)
    until(lambda: source.closed)


def test_a_session_that_does_not_open_and_a_bug_are_said(hold):
    refused = HandlerError(ErrorCategory.PERMISSION, "TENANT_ARCHIVED", "it is archived", "Do.")
    held = hold(refused, ValueError("SELECT 'secret'"))
    first, second = held.start("a"), held.start("b")
    assert held.when(first, "ended")["error"].code == "TENANT_ARCHIVED"
    error = held.when(second, "ended")["error"]
    assert error.code == "INTERNAL_ERROR" and "secret" not in error.message


def test_two_pages_have_a_cursor_each_and_a_slow_one_holds_back_no_other(hold):
    slow, quick = Source([1], held=True), Source([2], [3])
    held = hold(slow, quick)
    first = held.start("a")
    assert slow.waiting.wait(WAIT_S)
    second = held.start("b")
    assert held.when(second, "open")["batch"]["rows"] == [["2"]]
    assert held.at(first)["state"] == "opening"
    slow.go.set()
    held.when(first, "ended")


def test_only_so_many_are_open_at_once_and_one_that_ended_makes_room(hold):
    sources = [Source([1], [2]) for _ in range(AT_ONCE + 1)]
    held = hold(*sources)
    ids = [held.start(str(i)) for i in range(AT_ONCE)]
    for id_ in ids:
        held.when(id_, "open")
    with pytest.raises(HandlerError) as refused:
        held.start("more")
    assert refused.value.code == "TOO_MANY_CURSORS" and str(AT_ONCE) in refused.value.message
    held.cursors.of("acme", ids[0]).end("closed")
    until(lambda: sources[0].closed and sources[0].thread and held.at(ids[0])["state"] == "ended")
    held.when(held.start("more"), "open")


def test_those_that_wait_for_their_page_give_way_to_a_call_that_needs_the_level_alone(hold):
    waits, reads, others = Source([1], [2]), Source([1], held=True), Source([1], [2])
    held = hold(waits, reads, others)
    open_ = held.start("1")
    held.when(open_, "open")
    going = held.start("2")
    until(reads.waiting.is_set)
    beta = held.start("3", level="beta")
    until(lambda: held.at(beta, level="beta")["state"] == "open")
    held.cursors.give_way("acme")  # its session is closed as this comes back
    now = held.at(open_)
    assert (now["state"], now["how"], now["rows"]) == ("ended", "restore", 1)
    assert waits.steps == ["open", "close"] and waits.closed
    assert now["batch"] is not None  # its rows stay with its page
    # a batch on its way is a call that runs, and the level next door is another
    assert held.at(going)["state"] == "opening" and not reads.closed
    assert held.at(beta, level="beta")["state"] == "open"
    reads.go.set()
    assert held.when(going, "ended")["how"] == "done"


def test_the_console_stopping_closes_every_one_and_opens_no_more(hold):
    idle, busy = Source([1], [2]), Source([1], held=True)
    held = hold(idle, busy)
    held.when(held.start("a"), "open")
    held.start("b")
    assert busy.waiting.wait(WAIT_S)
    held.cursors.stop()
    held.cursors.closed(time.monotonic() + WAIT_S)
    assert idle.closed and busy.closed and idle.steps == ["open", "close"]
    with pytest.raises(HandlerError) as refused:
        held.start("c")
    assert refused.value.code == "CONSOLE_STOPPING"


def closing_for_ever(source: Source) -> Source:
    """`source`, whose close waits until it is interrupted."""

    def close_cursor(cursor_id: str) -> ExecutionResult:
        source.steps.append("close")
        source.interrupted.wait(WAIT_S)
        raise KeyboardInterrupt

    source.close_cursor = close_cursor  # type: ignore[method-assign]
    return source


@pytest.mark.parametrize("why", ["closed", "left"])
def test_a_close_that_is_not_answered_has_a_time_of_its_own(hold, why):
    source = closing_for_ever(Source([1], [2]))
    held = hold(source, close_s=0.05, tick_s=0.01)
    id_ = held.start()
    held.when(id_, "open")
    cursor = held.cursors.of("acme", id_)
    cursor.end(why)
    until(lambda: cursor.ended and source.closed)  # its place is free


def test_the_console_waits_so_long_for_a_close_and_then_ends_it(hold):
    source = closing_for_ever(Source([1], [2]))
    held = hold(source)
    held.when(held.start(), "open")
    held.cursors.stop()
    held.cursors.closed(time.monotonic() + 0.05)
    assert source.closed and source.interrupted.is_set()


def test_the_console_closes_a_session_that_does_not_stop(hold):
    """What it waits for is no runtime: the session is told that it closes all the same."""
    source = Source([1], held=True)
    source.interrupt = lambda: None  # type: ignore[method-assign]
    held = hold(source)
    held.start()
    assert source.waiting.wait(WAIT_S)
    held.cursors.stop()
    held.cursors.closed(time.monotonic() + 0.05)
    assert source.closed
    source.go.set()


def test_a_session_whose_close_is_interrupted_ends_its_cursor_too(hold):
    """`Session.close` raises no such thing, but a thread that dies of it would keep its place."""
    source = Source([1])

    def close() -> None:
        raise KeyboardInterrupt

    source.close = close  # type: ignore[method-assign]
    held = hold(source)
    held.when(held.start(), "ended")


def test_the_file_of_a_batch_is_given_back_before_its_page_is_told(hold):
    source = Source([1], [2])
    held = hold(source)
    told: list[int] = []  # the batches its page knew of, each time

    def close_released() -> None:
        told.append(held.cursors.kept[0].told(0)["batches"])

    source.close_released = close_released  # type: ignore[method-assign]
    id_ = held.start()
    held.when(id_, "open")
    held.cursors.of("acme", id_).next(after=1)
    held.when(id_, "ended", have=1)
    assert told == [0, 1]


def test_a_cut_cell_comes_whole_when_it_is_asked_for(hold):
    held = hold(Source(["x" * 1000, "short"], ["y" * 2000]))
    id_ = held.start()
    cell = held.when(id_, "open")["batch"]["rows"][0][0]
    assert cell["size"] == 1000
    cursor = held.cursors.of("acme", id_)
    assert cursor.cells([(1, 0, 0)]) == ["x" * 1000]
    cursor.next(after=1)
    held.when(id_, "ended", have=1)
    assert cursor.cells([(1, 0, 0)]) == ["x" * 1000] and cursor.cells([(2, 0, 0)]) == ["y" * 2000]
    for none in ((1, 1, 0), (3, 0, 0)):  # it was not cut; there is none
        with pytest.raises(HandlerError) as refused:
            cursor.cells([none])
        assert refused.value.code == "CELL_NOT_KEPT"


def test_the_whole_texts_kept_have_a_limit_and_the_oldest_go_first(hold, monkeypatch):
    monkeypatch.setattr(module, "WHOLE_MAX", 2500)
    held = hold(Source(["x" * 1000], ["y" * 1000], ["z" * 1000]))
    id_ = held.start()
    cursor = held.cursors.of("acme", id_)
    for have in (1, 2):
        held.when(id_, "open", have=have - 1)
        cursor.next(after=have)
        until(lambda have=have: held.at(id_, have)["batches"] == have + 1)
    assert cursor.cells([(3, 0, 0)]) == ["z" * 1000] and cursor.cells([(2, 0, 0)]) == ["y" * 1000]
    with pytest.raises(HandlerError) as gone:
        cursor.cells([(1, 0, 0)])
    assert gone.value.code == "CELL_NOT_KEPT" and "Run it again" in gone.value.hint


def test_the_params_are_let_go_of_once_the_call_is_made(hold):
    """A bound value stays in no object of the console's longer than its call."""

    class Bound:
        """A value that tells when nothing holds it any more."""

    source = Source([1], [2])
    dispatch = source.dispatch

    def forgetful(operation: str, /, **params: Any) -> ExecutionResult:
        assert isinstance(params["binds"], Bound)
        result = dispatch(operation)
        return result

    source.dispatch = forgetful  # type: ignore[method-assign]
    held = hold(source)
    value = Bound()
    gone = weakref.ref(value)
    id_ = held.start(binds=value)
    del value
    held.when(id_, "open")
    gc.collect()
    assert gone() is None


def test_the_last_batch_never_says_that_there_are_more(hold):
    """Its session is still closing while the page asks: no moment of it looks open."""
    source, closing = Source([1]), threading.Event()
    source.close = lambda: closing.wait(WAIT_S)  # type: ignore[method-assign,assignment]
    held = hold(source)
    id_ = held.start()
    now = until(lambda: (now := held.at(id_))["batch"] and now)
    assert now["state"] == "closing"
    closing.set()
    assert held.when(id_, "ended")["how"] == "done"


def test_what_a_batch_warns_of_comes_to_the_page_with_it(start):
    source = Source([1], [2])
    source.warns = (Issue("RUNTIME_BUILT", "runtime default was built", "Nothing to do."),)
    row = {"name": "local", "platform": "sqlite", "environment": None}
    source.profiles = [row]
    up = start({"vault.list": {"profiles": [row]}}, open_in=lambda level, environment: source)
    body = {"profile": "local", "size": 200, "binds": [], "once": "1", "sql": "SELECT 1"}
    began = up.browser.post("/api/levels/acme/query/orders/rows", body).json()
    at = f"/api/levels/acme/cursors/{began['started']}"
    said = until(lambda: s if (s := up.browser.get(at).json())["state"] == "open" else None)
    assert [w["code"] for w in said["warnings"]] == ["RUNTIME_BUILT"]
