"""The cursors the console holds for its pages (`toft.console.cursors`): who closes one and when,
what a second press does, what a page gets, and what is left of the rows afterwards. The sessions
are made up, each step waiting for the test, so nothing here waits for a time to pass."""

from __future__ import annotations

import gc
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from typing import Any

import pyarrow as pa
import pytest

from toft.console import cursors as module
from toft.console.cursors import AT_ONCE, Cursors, Times
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id

WAIT_S = 30  # the longest a test waits before it fails


def until(what: Callable[[], Any]) -> Any:
    """What `what` gives, as soon as it is something."""
    by = time.monotonic() + WAIT_S
    while not (found := what()):
        assert time.monotonic() < by, "it did not come"
        time.sleep(0.002)
    return found


class Source:
    """A session with one cursor: `batches` of rows, each given when the test lets it (`go`)."""

    def __init__(self, *batches: list[Any], held: bool = False, fails_at: int | None = None):
        self.batches, self.fails_at = list(batches), fails_at
        self.token = new_id()
        self.steps: list[str] = []
        self.params: dict[str, Any] = {}
        self.closed = False
        self.waiting = threading.Event()  # a step waits
        self.go = threading.Event()
        if not held:
            self.go.set()
        self.interrupted = threading.Event()
        self.run_id = new_id()
        self.thread: threading.Thread | None = None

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
        report = {"done": done, "cursor": None if done else self.run_id}
        table = pa.table({"a": self.batches[at]})
        return ExecutionResult(
            run_id=self.run_id, operation="db.fetch_many", status=Status.SUCCESS,
            report=report, value=table,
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
        return until(lambda: (now := self.at(id_, have))["state"] == state and now)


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
    assert cursor.cell(1, 0, 0) == "x" * 1000
    cursor.end("left")
    with pytest.raises(HandlerError):
        cursor.cell(1, 0, 0)
    closes.set()


def test_a_cursor_nobody_asks_for_rows_closes_by_itself(hold):
    source = Source([1], [2])
    held = hold(source, look_s=0.05, tick_s=0.01)
    id_ = held.start()
    until(lambda: source.closed)  # asked nothing
    assert source.steps == ["open", "close"] and id_


def test_asking_how_it_goes_does_not_keep_it_open(hold):
    source = Source([1], [2])
    held = hold(source, look_s=0.1, tick_s=0.01)
    id_ = held.start()
    assert held.when(id_, "ended")["how"] == "idle"  # asked again and again meanwhile
    assert source.steps == ["open", "close"]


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
    held = hold(source, silent_s=0.02, asleep_s=0.4, tick_s=0.01)
    id_ = held.start()
    if batch == 2:
        held.when(id_, "open")
        source.go.clear()
        held.cursors.of("acme", id_).next(after=1)
    assert source.waiting.wait(WAIT_S)
    assert not source.interrupted.wait(0.15)  # far past the time a cursor that waits has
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


def test_a_cut_cell_comes_whole_when_it_is_asked_for(hold):
    held = hold(Source(["x" * 1000, "short"], ["y" * 2000]))
    id_ = held.start()
    cell = held.when(id_, "open")["batch"]["rows"][0][0]
    assert cell["size"] == 1000
    cursor = held.cursors.of("acme", id_)
    assert cursor.cell(1, 0, 0) == "x" * 1000
    cursor.next(after=1)
    held.when(id_, "ended", have=1)
    assert cursor.cell(1, 0, 0) == "x" * 1000 and cursor.cell(2, 0, 0) == "y" * 2000
    for none in ((1, 1, 0), (3, 0, 0)):  # it was not cut; there is none
        with pytest.raises(HandlerError) as refused:
            cursor.cell(*none)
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
    assert cursor.cell(3, 0, 0) == "z" * 1000 and cursor.cell(2, 0, 0) == "y" * 1000
    with pytest.raises(HandlerError) as gone:
        cursor.cell(1, 0, 0)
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
