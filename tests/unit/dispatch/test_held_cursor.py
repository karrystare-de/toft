"""A cursor main holds (`toft.dispatch.fetch.HeldCursor`): fetch_many of a source that runs in
main, called from main (dataset's lake rows, ADR 0004). Main's Dispatcher serves its batches
from memory, with no runtime, and closes it as it closes a runtime's: when its rows run out,
when it is closed, when it got no request for its module's `cursor_idle_s` (at the next
call), when its source fails, and when the session ends. Each one has a handler of its own."""

from __future__ import annotations

import importlib
import math
import signal
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

import pyarrow as pa
import pytest

from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import RuntimeTenantContext
from toft.dispatch import (
    Dispatcher,
    FetchConfig,
    FetchHandler,
    HandlerContext,
    ModuleSpec,
    fetch,
)
from toft.testing import inline_session

EVENTS: list[str] = []  # what the source and its handlers did, in order


@dataclass(frozen=True, kw_only=True)
class LinesParams(Params):
    n: int = field(default=5, metadata={"help": "How many rows: ids 0 to n-1."})
    fail_at: int | None = field(default=None, metadata={"help": "Fail as it reaches this id."})


class Lines(FetchHandler):
    """Numbered lines, read in main."""

    module = "lines"
    source_cls = LinesParams
    runs_in = "main"

    def on_init(self, context: HandlerContext) -> None:
        EVENTS.append("init")

    def on_shutdown(self) -> None:
        EVENTS.append("shutdown")

    def batches(self, params: LinesParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        self._n = params.n  # this handler's own, as a real source keeps what it read
        where = "runtime" if isinstance(context.tenant, RuntimeTenantContext) else "main"
        EVENTS.append(f"open {params.n} in {where}")
        try:
            for i in range(params.n):
                if params.fail_at == i:
                    raise HandlerError(
                        ErrorCategory.EXTERNAL, "LINE_BROKE", "the line broke", "Mend it."
                    )
                yield pa.record_batch({"id": pa.array([i], pa.int64())})
        finally:
            EVENTS.append(f"close {params.n}")

    def source_report(self) -> dict[str, int]:
        return {"lines": self._n}


LINES = ModuleSpec("lines", FetchConfig, Lines.verbs())


@pytest.fixture(autouse=True)
def events(monkeypatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(f"{__name__}.EVENTS", seen)
    return seen


def ok(res):
    assert res.status is Status.SUCCESS, res.errors
    return res


def ids(res) -> list[int]:
    return res.value.column("id").to_pylist()


def test_a_cursor_from_main_is_served_from_main_s_memory_until_its_rows_run_out(events):
    with inline_session(modules=(LINES,)) as s:
        cur = ok(s.dispatch("lines.fetch_many", n=5, size=2))
        assert (ids(cur), cur.report["done"], cur.report["cursor"]) == ([0, 1], False, cur.run_id)
        assert ids(ok(s.next_batch(cur.run_id, 2))) == [2, 3]
        last = ok(s.next_batch(cur.run_id, 2))
        assert (ids(last), last.report["done"], last.report["lines"]) == ([4], True, 5)
        assert (last.metrics["rows"], last.metrics["batches"]) == (5, 3)
        assert s.next_batch(cur.run_id).errors[0].code == "CURSOR_NOT_FOUND"
        run = ok(s.dispatch("runs.show", run_id=cur.run_id)).report
        assert run["status"] == "success"
    assert events == ["init", "open 5 in main", "close 5", "shutdown"]


def test_a_cursor_s_run_says_how_long_its_source_worked_and_not_how_long_its_reader_did(
    monkeypatch,
):
    """A page shows the first rows while its reader thinks: that is no time of the query's."""
    clock = [100.0]
    monkeypatch.setattr(fetch, "worked_clock", lambda: clock[0])
    rows = Lines.batches

    def slowly(self, *args):
        for batch in rows(self, *args):
            clock[0] += 2
            yield batch

    monkeypatch.setattr(Lines, "batches", slowly)
    with inline_session(modules=(LINES,)) as s:
        cur = ok(s.dispatch("lines.fetch_many", n=5, size=2))
        clock[0] += 600
        ok(s.next_batch(cur.run_id, 2))
        clock[0] += 600
        last = ok(s.next_batch(cur.run_id, 2))
    assert last.metrics["seconds"] == 2 * 5  # a batch for each line


def test_a_cursor_whose_first_batch_holds_every_row_is_closed_at_once(events):
    with inline_session(modules=(LINES,)) as s:
        cur = ok(s.dispatch("lines.fetch_many", n=2, size=5))
        assert (ids(cur), cur.report["done"], cur.report["lines"]) == ([0, 1], True, 2)
        assert events == ["init", "open 2 in main", "close 2", "shutdown"]
        assert s.close_cursor(cur.run_id).errors[0].code == "CURSOR_NOT_FOUND"


def test_closing_a_cursor_closes_its_source_and_says_what_it_read(events):
    with inline_session(modules=(LINES,)) as s:
        cur = ok(s.dispatch("lines.fetch_many", n=5, size=1))
        closed = ok(s.close_cursor(cur.run_id))
        assert (closed.report["lines"], closed.metrics["rows"]) == (5, 1)
        assert events[-2:] == ["close 5", "shutdown"]


def test_a_source_that_fails_in_a_batch_ends_its_cursor_failed_and_closed(events):
    with inline_session(modules=(LINES,)) as s:
        cur = ok(s.dispatch("lines.fetch_many", n=5, fail_at=3, size=2))
        failed = s.next_batch(cur.run_id, 2)
        assert failed.status is Status.FAILED
        assert [e.code for e in failed.errors] == ["LINE_BROKE"]
        assert failed.value.num_rows == 0 and failed.value.column_names == ["id"]
        assert events[-2:] == ["close 5", "shutdown"]
        assert s.next_batch(cur.run_id).errors[0].code == "CURSOR_NOT_FOUND"
        assert ok(s.dispatch("runs.show", run_id=cur.run_id)).report["status"] == "failed"


def test_an_idle_cursor_closes_at_the_next_call_and_its_next_step_says_why(events):
    with inline_session(modules=(LINES,), lines=FetchConfig(cursor_idle_s=0.05)) as s:
        cur = ok(s.dispatch("lines.fetch_many", n=5, size=1))
        time.sleep(0.1)
        ok(s.dispatch("lines.fetch_one", n=1))  # a safe point: the idle cursor goes
        assert events.count("close 5") == 1
        gone = s.next_batch(cur.run_id)
        (error,) = gone.errors
        assert error.code == "CURSOR_NOT_FOUND"
        assert "it got no request for 0.05 s" in error.message
        assert "lines config cursor_idle_s" in error.hint
        run = ok(s.dispatch("runs.show", run_id=cur.run_id)).report
        assert run["status"] == "success"
        assert "CURSOR_IDLE_CLOSED" in [w["code"] for w in run["result"]["warnings"]]


class Clock:
    """A monotonic clock a test moves itself: a held cursor's idle time is counted on it, so
    a slow machine never turns a cursor in use idle."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now


def test_a_cursor_in_use_is_not_idle(events, monkeypatch):
    clock = Clock()
    for counts_idle_time in ("toft.dispatch.fetch", "toft.dispatch._cursors"):
        monkeypatch.setattr(importlib.import_module(counts_idle_time), "time", clock)
    with inline_session(modules=(LINES,), lines=FetchConfig(cursor_idle_s=10)) as s:
        cur = ok(s.dispatch("lines.fetch_many", n=9, size=1))
        for _ in range(4):
            clock.now += 8  # under its idle time since the last request: 32 s in all
            ok(s.next_batch(cur.run_id, 1))  # each request moves its deadline
        assert "close 9" not in events
        clock.now += 10
        ok(s.dispatch("lines.fetch_one", n=1))  # a safe point, once 10 s went by unused
        assert "close 9" in events


def test_a_session_told_to_stop_drops_the_cursors_it_holds(events):
    """A step then ends as with Ctrl-C, and closing them raises nothing."""
    with inline_session(modules=(LINES,)) as s:
        stepped, left = (ok(s.dispatch("lines.fetch_many", n=n, size=1)) for n in (5, 6))
        s.interrupt()
        with pytest.raises(KeyboardInterrupt):
            s.next_batch(stepped.run_id)
        assert events[-2:] == ["close 5", "shutdown"]
    assert events[-2:] == ["close 6", "shutdown"]
    with inline_session(modules=(LINES,)) as s:
        for cur in (stepped, left):
            assert ok(s.dispatch("runs.show", run_id=cur.run_id)).report["status"] == "cancelled"


def test_the_session_s_end_closes_a_cursor_it_holds(events):
    with inline_session(modules=(LINES,)) as s:
        cur = ok(s.dispatch("lines.fetch_many", n=5, size=1))
    assert events[-2:] == ["close 5", "shutdown"]
    assert cur.run_id  # its run was finished as the session closed


@pytest.mark.parametrize("at", ["start", "read", "close"])
def test_what_takes_long_as_one_opens_is_stopped_by_ctrl_c_at_once(events, at):
    def takes_long(where: str) -> None:
        if where == at:
            signal.raise_signal(signal.SIGINT)
            events.append("went on")

    class Slow(Lines):
        def on_init(self, context):
            super().on_init(context)
            takes_long("start")

        def batches(self, params, context):
            takes_long("read")
            yield from super().batches(params, context)

        def source_report(self):
            takes_long("close")
            return super().source_report()

    slow = ModuleSpec("lines", FetchConfig, Slow.verbs())
    with inline_session(modules=(slow,)) as s:
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("lines.fetch_many", n=1)
        assert events == [
            "init",
            *(["open 1 in main", "close 1"] if at == "close" else []),
            "shutdown",
        ]


def test_ctrl_c_as_a_dropped_one_closes_leaves_no_other_open_once_its_dispatcher_closes(
    events, tenant, store
):
    class Stopped(Lines):
        def source_report(self) -> dict[str, int]:
            if self._n == 5:
                raise KeyboardInterrupt
            return super().source_report()

    stopped = ModuleSpec("lines", FetchConfig, Stopped.verbs())
    d = Dispatcher(tenant, {}, store)
    d.register(stopped)
    dropped, _ = (ok(d.dispatch("lines.fetch_many", n=n, size=1)) for n in (5, 6))
    d.release_cursor(dropped.run_id)
    with pytest.raises(KeyboardInterrupt):
        d.close()
    assert events[-4:] == ["close 5", "shutdown", "close 6", "shutdown"]


def test_each_cursor_main_holds_has_a_handler_of_its_own(events):
    """Two cursors open at once each keep their source's state: each run reports its own."""
    with inline_session(modules=(LINES,)) as s:
        a = ok(s.dispatch("lines.fetch_many", n=3, size=1))
        b = ok(s.dispatch("lines.fetch_many", n=4, size=1))
        assert ok(s.close_cursor(a.run_id)).report["lines"] == 3
        assert ok(s.close_cursor(b.run_id)).report["lines"] == 4
    assert events.count("init") == 2 and events.count("shutdown") == 2


@pytest.mark.parametrize("seconds", [0, -1, math.nan, math.inf])
def test_cursor_idle_s_must_be_a_number_of_seconds_above_0(seconds):
    with pytest.raises(HandlerError) as e:
        FetchConfig(cursor_idle_s=seconds)
    assert e.value.code == "INVALID_CONFIG" and "cursor_idle_s" in e.value.message
    assert e.value.hint == "Set `cursor_idle_s` above 0 (default: 600)."
