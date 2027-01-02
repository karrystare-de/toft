"""`Cursors` by itself, with no Dispatcher: that the run of a cursor ends once, however that closes
and whoever holds it. `test_held_cursor.py`, `test_execution.py` and `test_interrupted.py` have it
with a Dispatcher, `tests/unit/runtimes/test_cursors.py` with a runtime."""

from __future__ import annotations

import contextlib
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from types import SimpleNamespace

import pyarrow as pa
import pytest

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import (
    FetchConfig,
    FetchHandler,
    HandlerContext,
    Opener,
    Outcome,
    Request,
    _cursors,
)
from toft.dispatch._cursors import Cursors, cursor_outcome
from toft.dispatch._frames import Frame, Frames
from toft.dispatch._history import History
from toft.dispatch._results import result_of
from toft.dispatch.runlog import Capture

from .conftest import Lock, RecordingStore

HOLDERS = ["main", "executor"]
DOWN = HandlerError(ErrorCategory.EXTERNAL, "DOWN", "the source is gone", "Start it.")
OPENER = Opener(kind="script")


class Lines(FetchHandler):
    """Two lines, read in main, one in a batch."""

    module = "lines"
    runs_in = "main"
    as_it_closes: Callable[[], object]
    as_it_runs_out: Callable[[], object]

    def batches(self, params, context) -> Iterator[pa.RecordBatch]:
        for number in range(2):
            yield pa.record_batch({"line": pa.array([number])})
        self.as_it_runs_out()

    def source_report(self) -> dict[str, object]:
        self.as_it_closes()
        return {}


(MANY,) = [verb for verb in Lines.verbs() if verb.name == "lines.fetch_many"]


class Here:
    """Cursors, with a history, calls in progress and an executor: it is that itself, and serves
    each of its cursors two batches too. `as_it_closes`: what any source does as it is closed;
    `as_it_runs_out`: what one in main does then."""

    def __init__(
        self, *, in_runtime: bool = False, lock: AbstractContextManager[object] | None = None
    ) -> None:
        self.store = RecordingStore()
        self.as_it_closes: Callable[[], object] = lambda: None
        self.as_it_runs_out: Callable[[], object] = lambda: None
        self.interrupted = threading.Event()
        self.frames = Frames(lock=Lock(), interrupted=self.interrupted)
        self.drained = 0
        self.shut_down: set[str] = set()  # the runs whose handler in main was: once more is none
        self.cursors = Cursors(
            history=History(
                self.store,
                find=lambda _: MANY,
                tenant=None,
                session_id="S",
                opener=OPENER,
            ),
            frames=self.frames,
            executor=lambda: self,
            interrupted=self.interrupted,
            lock=lock or Lock(),
            in_runtime=in_runtime,
        )

    def opens(self, run: str, holder: str) -> ExecutionResult:
        """What call `run` gives, whose cursor is not kept as yet."""
        if holder == "executor":
            return result_of(run, MANY.name, cursor_outcome(Outcome(cursor=run), run))
        handler = MANY()
        handler.as_it_closes = lambda: self.as_it_closes()
        handler.as_it_runs_out = lambda: self.as_it_runs_out()
        handler.init(HandlerContext(None, FetchConfig(), "lines", None))
        opened = handler.handle(Request(run, MANY.name, MANY.params_cls(size=1)))

        def shut_down() -> tuple[Issue, ...]:
            self.shut_down.add(run)
            return ()

        return result_of(run, MANY.name, self.cursors.hold(run, opened, shut_down=shut_down))

    def keep(self, run: str, result: ExecutionResult, *, recorded: bool = True) -> bool:
        frame = Frame((run,), (run,), Capture(0), "lines", None)
        return self.cursors.keep_if_open(MANY, result, frame, recorded=recorded)

    def open(self, run: str, holder: str) -> None:
        self.keep(run, self.opens(run, holder))
        assert self.cursors.has(run)

    # as the executor

    def next_batch(self, cursor_id: str, size: int | None) -> Outcome:
        return Outcome()  # the second one is the last

    def close_cursor(self, cursor_id: str) -> Outcome:
        self.as_it_closes()
        return Outcome()

    def drain(self) -> None:
        self.drained += 1


@pytest.fixture
def here() -> Here:
    return Here()


def code_of(result: ExecutionResult) -> str:
    return result.errors[0].code


CLOSES: dict[str, Callable[[Cursors], object]] = {
    "its owner closes it": lambda c: c.close("C"),
    "its owner drops it": lambda c: (c.release("C"), c.close_released()),
    "all are closed": lambda c: c.close_all(),
    "all are, and it was dropped": lambda c: (c.release("C"), c.close_all()),
}


LOOKS: dict[str, Callable[[Here], object]] = {
    "has": lambda here: here.cursors.has("C"),
    "next": lambda here: here.cursors.next("C", 1),
    "close": lambda here: here.cursors.close("C"),
    "close_released": lambda here: here.cursors.close_released(),
    "close_all": lambda here: here.cursors.close_all(),
    "abandon_all": lambda here: here.cursors.abandon_all(),
    "keep_if_open": lambda here: here.keep("D", here.opens("D", "main")),
}


@pytest.mark.parametrize("closes", CLOSES)
@pytest.mark.parametrize("holder", HOLDERS)
def test_however_it_closes_its_run_ends_once_and_it_is_gone(here, holder, closes):
    here.open("C", holder)
    CLOSES[closes](here.cursors)
    assert here.store.events == [("finished", "C", Status.SUCCESS)]
    assert not here.cursors.has("C")
    for again in CLOSES.values():
        again(here.cursors)
    assert code_of(here.cursors.next("C", None)) == "CURSOR_NOT_FOUND"
    assert len(here.store.events) == 1


@pytest.mark.parametrize("holder", HOLDERS)
def test_the_batch_that_empties_it_ends_its_run_and_no_close_does_after_it(here, holder):
    here.open("C", holder)
    last = here.cursors.next("C", None)
    assert last.ok and last.report["done"]
    for closes in CLOSES.values():
        closes(here.cursors)
    assert here.store.events == [("finished", "C", Status.SUCCESS)]


@pytest.mark.parametrize("holder", HOLDERS)
def test_two_threads_that_close_one_end_its_run_once(here, holder):
    """The second asks while the source of the first is being closed, and is not kept waiting."""
    closing, asked = threading.Event(), threading.Event()

    def as_it_closes() -> None:
        closing.set()
        assert asked.wait(60)

    here.as_it_closes = as_it_closes
    here.open("C", holder)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(here.cursors.close, "C")
        assert closing.wait(60)
        second = here.cursors.close("C")
        assert here.cursors.close_all() == [] and here.store.events == []
        asked.set()
        assert first.result(60).ok
    assert code_of(second) == "CURSOR_NOT_FOUND"
    assert here.store.events == [("finished", "C", Status.SUCCESS)]


@pytest.mark.parametrize(
    ("error", "code"), [(DOWN, "DOWN"), (RuntimeError("hunter2"), "UNEXPECTED_ERROR")]
)
@pytest.mark.parametrize("closes", CLOSES)
@pytest.mark.parametrize("holder", HOLDERS)
def test_one_whose_close_fails_ends_its_run_failed_and_is_gone(here, holder, closes, error, code):
    def fails() -> None:
        raise error

    here.as_it_closes = fails
    here.open("C", holder)
    CLOSES[closes](here.cursors)
    assert here.store.events == [("finished", "C", Status.FAILED)]
    assert code_of(here.store.results["C"]) == code
    assert "hunter2" not in repr(here.store.given)
    assert not here.cursors.has("C") and here.cursors.close_all() == []
    assert here.shut_down == ({"C"} if holder == "main" else set())


def test_a_bug_in_a_batch_ends_its_run_failed_with_its_source_closed(here):
    def fails() -> None:
        raise RuntimeError("hunter2")

    here.as_it_runs_out = fails
    here.open("C", "main")
    assert here.cursors.next("C", None).value.num_rows == 1  # what it read before that is given
    assert code_of(here.cursors.next("C", None)) == "UNEXPECTED_ERROR"
    assert here.shut_down == {"C"} and not here.cursors.has("C")
    assert here.store.events == [("finished", "C", Status.FAILED)]


@pytest.mark.parametrize("step", ["next", "close"])
@pytest.mark.parametrize("holder", HOLDERS)
def test_one_whose_run_history_does_not_keep_has_no_end_there(here, holder, step):
    here.keep("C", here.opens("C", holder), recorded=False)
    ended = here.cursors.next("C", None) if step == "next" else here.cursors.close("C")
    assert ended.ok and ended.report["done"] and not here.cursors.has("C")
    assert here.store.events == []


@pytest.mark.parametrize("holder", HOLDERS)
def test_ctrl_c_as_all_are_closed_stops_one_and_the_rest_close(here, holder):
    stops = iter([KeyboardInterrupt()])

    def as_it_closes() -> None:
        for stop in stops:
            raise stop

    here.as_it_closes = as_it_closes
    here.open("C", holder)
    here.open("D", holder)
    with pytest.raises(KeyboardInterrupt):
        here.cursors.close_all()
    assert here.store.events == [
        ("cancelled", "C", "KeyboardInterrupt"), ("finished", "D", Status.SUCCESS),
    ]  # fmt: skip
    assert not here.cursors.has("C") and not here.cursors.has("D")


def test_one_whose_call_failed_once_its_source_was_open_is_closed_and_never_open(here):
    here.opens("C", "main")
    assert not here.keep("C", ExecutionResult.failed("C", MANY.name, Issue.from_error(DOWN)))
    assert here.shut_down == {"C"} and not here.cursors.has("C")
    assert here.store.events == []  # its call ends its run


def test_what_a_stopped_close_left_open_main_lets_go_of_and_the_executor_its_own(here):
    for run, holder in zip("CD", HOLDERS, strict=True):
        here.open(run, holder)
    here.as_it_closes = lambda: pytest.fail("nobody asks a source that is dropped for its report")
    here.cursors.abandon_all()
    assert here.shut_down == {"C"}
    assert not here.cursors.has("C") and not here.cursors.has("D")


@pytest.mark.parametrize("stopped", [True, False])
def test_a_batch_that_ends_after_another_thread_closed_it_ends_no_run_again(here, stopped):
    """It was the last one, or `interrupt` ended its wait: the run has its end by then."""
    asked, closed = threading.Event(), threading.Event()

    def next_batch(cursor_id: str, size: int | None) -> Outcome:
        asked.set()
        assert closed.wait(60)
        if stopped:
            raise KeyboardInterrupt
        return Outcome()

    here.next_batch = next_batch
    here.open("C", "executor")
    with ThreadPoolExecutor(1) as pool:
        batch = pool.submit(here.cursors.next, "C", None)
        assert asked.wait(60)
        here.cursors.close("C")
        closed.set()
        with pytest.raises(KeyboardInterrupt) if stopped else contextlib.nullcontext():
            batch.result(60)
    assert here.store.events == [("finished", "C", Status.SUCCESS)]


@pytest.mark.parametrize("step", ["close_released", "next", "close"])
def test_the_executor_gives_back_what_it_held_at_each_safe_point(here, step):
    here.open("C", "executor")
    LOOKS[step](here)
    assert here.drained == 1


# -- what is said of it ---------------------------------------------------------------------------

LOOSE = Issue("LOOSE", "its source was slow to close", "Nothing to do.", ErrorCategory.EXTERNAL)


@pytest.mark.parametrize("dropped", [True, False])
@pytest.mark.parametrize("says", ["error", "warning"])
def test_what_a_close_that_nobody_waits_for_says_is_told(here, caplog, says, dropped):
    """`close_all` gives it, of the dropped ones too; a safe point logs it."""
    issue = Issue.from_error(DOWN) if says == "error" else LOOSE
    status = Status.FAILED if says == "error" else Status.SUCCESS
    here.close_cursor = lambda _: Outcome(status, **{f"{says}s": (issue,)})
    here.open("C", "executor")
    if dropped:
        here.cursors.release("C")
    assert [i.code for i in here.cursors.close_all()] == [issue.code]
    here.open("D", "executor")
    here.cursors.release("D")
    here.cursors.close_released()
    (logged,) = caplog.messages
    assert "dropped cursor D" in logged and issue.code in logged and issue.message in logged


@pytest.mark.parametrize("size", [True, 0, -1, 1.0, "2"])
def test_a_size_that_is_no_whole_number_from_one_is_refused_as_its_run_s(here, size):
    here.open("C", "main")
    refused = here.cursors.next("C", size)
    assert code_of(refused) == "INVALID_PARAMS" and refused.run_id == "C"
    assert here.cursors.has("C") and here.store.events == []


def test_one_unused_too_long_closes_at_the_very_next_safe_point_and_says_why(here, monkeypatch):
    here.open("C", "main")
    later = time.monotonic() + 10 * FetchConfig().cursor_idle_s
    monkeypatch.setattr(_cursors, "time", SimpleNamespace(monotonic=lambda: later))
    here.cursors.close_released()
    assert not here.cursors.has("C") and here.shut_down == {"C"}
    assert "it got no request for" in here.cursors.next("C", None).errors[0].message


def test_a_call_stopped_once_its_cursor_is_kept_closes_nothing(here):
    """`let_go` is for one that its call was still opening."""
    here.open("C", "main")
    here.cursors.let_go("C")
    assert here.shut_down == set() and here.cursors.has("C")


def test_a_runtime_keeps_what_a_step_writes_in_its_ticket_s_log_and_no_cursor_of_a_failed_call():
    here = Here(in_runtime=True)
    opened = ExecutionResult(run_id="C", operation=MANY.name, status="success")
    frame = Frame(("C",), ("C",), Capture(1000), "lines", None, owns_log=True)
    here.cursors.keep_if_open(MANY, opened, frame, recorded=True)
    with here.cursors.serving("C"):
        print("read one more", file=sys.stderr)
    assert "read one more" in frame.log().text
    here.keep("D", ExecutionResult.failed("D", MANY.name, Issue.from_error(DOWN)))
    assert not here.cursors.has("D")


# -- its lock ------------------------------------------------------------------------------------


@pytest.mark.parametrize("holder", HOLDERS)
def test_a_release_waits_for_nobody_and_only_queues(holder):
    """The garbage collector makes it, in the middle of anything and on any thread."""
    lock = threading.RLock()
    here = Here(lock=lock)
    here.open("C", holder)
    with ThreadPoolExecutor(1) as pool, lock:  # the lock is let go of first, whatever comes
        pool.submit(here.cursors.release, "C").result(30)
    assert here.cursors.has("C") and here.store.events == []
    here.cursors.close_released()
    assert not here.cursors.has("C")


@pytest.mark.parametrize("looks", LOOKS)
def test_each_look_at_the_open_ones_takes_the_lock_that_it_was_given(looks):
    lock = Lock()
    here = Here(lock=lock)
    here.open("C", "executor")
    before = lock.taken
    here.cursors.release("nobody's")
    assert lock.taken == before
    LOOKS[looks](here)
    assert lock.taken > before


@pytest.mark.parametrize("asks", ["has", "close", "next"])
def test_a_thread_that_looks_for_one_may_ask_again_meanwhile(asks):
    """Python runs code of its own accord in the middle of a look, a `__del__` or the answer to a
    signal, and that may use the same session."""
    here, heard = Here(lock=threading.RLock()), []

    class Asked(str):
        """An id that asks for another one when a table looks it up, so while the lock is held."""

        def __hash__(self) -> int:
            heard.append(here.cursors.has("D"))
            return super().__hash__()

    here.open("D", "executor")
    ask = {"has": here.cursors.has, "close": here.cursors.close}.get(asks)
    given = (Asked("C"),) if ask else (Asked("C"), None)
    thread = threading.Thread(target=ask or here.cursors.next, args=given, daemon=True)
    thread.start()
    thread.join(30)
    assert not thread.is_alive() and heard and all(heard)


def test_in_a_runtime_a_cursor_is_its_ticket_s_call_which_the_ticket_closes():
    """Main has its run."""
    here = Here(in_runtime=True)
    opened = ExecutionResult(run_id="C", operation=MANY.name, status="success")
    assert not here.keep("C", opened)
    with here.cursors.serving("C"):
        assert here.frames.now().runs == ("C",)
    assert here.frames.now() is None
    assert here.cursors.close_all() == [] and here.cursors.has("C")
    assert here.store.events == []
    with pytest.raises(HandlerError, match="no cursor D is open"), here.cursors.serving("D"):
        pass
