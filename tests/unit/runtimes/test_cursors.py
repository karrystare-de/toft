"""A `fetch_many` cursor run by the runtime executor: it stays open in its worker across calls,
holding the worker, the runtime's use lock and the call's temp scope until it closes, by
`close`, by running out, by its owner dropping it, by its session closing, or by idling for
`cursor_idle_s`. Each step is one request on its channel; every close applies the final result
in main; the idle watch frees the runtime of a cursor nobody asks.

Workers are fake processes over real pipes (`executor_helpers`: the real worker loop on a
thread, or one that misbehaves on purpose), and one real `python -m toft.worker`. No test
sleeps for a fixed time: each waits on a signal, bounded."""

from __future__ import annotations

import contextlib
import gc
import itertools
import os
import sys
import threading
from unittest.mock import ANY

import pytest

from toft.api import Cursor, OperationError
from toft.contracts import Status
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.dispatch import Dispatcher, Handler, ModuleSpec, Outcome, Request
from toft.dispatch import channel as channel_module
from toft.dispatch import planner as planner_module
from toft.runtimes import process as process_module
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.executor import RuntimeExecutor
from toft.storage import procs
from toft.storage.temp_folders import SCOPES
from toft.testing import ctrl_c_at
from toft_echo.handlers import Numbered

from .conftest import acme, err, free, ok
from .executor_helpers import WAIT_S, after, held, shown, temps
from .kernels import session, specs


def ids(table) -> list[int]:
    return table.column("id").to_pylist()


def found(d: Dispatcher) -> list[str]:
    """The echo artifacts registered, what a cursor's effects did (a top-level call: a safe
    point)."""
    return sorted(a["name"] for a in ok(d.dispatch("artifacts.find", type="echo"))["artifacts"])


def batch_files() -> set[str]:
    return {p.name for p in (acme().temp / SCOPES).rglob("value-*.arrow")}


def warned(d: Dispatcher, run_id: str) -> list[str]:
    return [w["code"] for w in shown(d, run_id)["result"]["warnings"]]


def releases(d: Dispatcher, monkeypatch) -> threading.Event:
    """An event set each time something hands this Dispatcher a cursor to close (the idle
    watch does, from its own thread). Set on `d` before its executor is built, which keeps
    the bound method."""
    released = threading.Event()
    release = d.release_cursor

    def releasing(cursor_id, reason=None):
        release(cursor_id, reason)
        released.set()

    monkeypatch.setattr(d, "release_cursor", releasing)
    return released


def open_record(d: Dispatcher, cursor_id: str):
    """The executor's own record of an open cursor (for the edge cases a test drives
    directly)."""
    return d._executor._cursors[cursor_id]


@pytest.fixture
def make_late(monkeypatch):
    """Puts a cursor's idle deadline long past, for a test that plays the watch's wake itself.
    First the cursor's own watch has to sleep: one that a busy machine starts only later would
    find the moved deadline, and close the cursor before the test does."""
    idle_left, sleeps = RuntimeExecutor._idle_left, threading.Event()

    def look(self, record) -> float:
        left = idle_left(self, record)
        if threading.current_thread() is record.watch:
            sleeps.set()  # for as long as `left` says, whatever becomes of the deadline
        return left

    def late(record) -> None:
        assert sleeps.wait(WAIT_S)
        record.last_request -= 10_000

    monkeypatch.setattr(RuntimeExecutor, "_idle_left", look)
    return late


def opened(d: Dispatcher, n: int = 9, **params) -> str:
    """Open a cursor of `n` rows in batches of two; its id."""
    cursor = ok(d.dispatch("echo.fetch_many", n=n, batch=2, size=2, **params))["cursor"]
    assert cursor is not None
    return cursor


# -- opening, stepping and closing through the Dispatcher -------------------------------------


def test_a_cursor_holds_its_worker_runtime_and_scope_until_it_closes(make_d, spawns):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    res = d.dispatch("echo.fetch_many", n=8, batch=2, size=2, register="early")
    report = ok(res)
    cursor = report["cursor"]
    assert (cursor, report["done"]) == (res.run_id, False)
    assert (report["runtime"], report["installed"]) == ("default", "echo")
    assert len(report["ticket_id"]) == 26 and ids(res.value) == [0, 1]
    (proc,) = spawns.started
    assert proc.poll() is None and held() and len(temps()) == 1  # the worker keeps it open
    # a runtime never changes while an open cursor uses it
    e = err(d.dispatch("runtimes.reset", name="default"), "RUNTIME_BUSY")
    assert "1 call or open cursor" in e.message
    assert found(d) == []  # deferred: applied when the cursor closes
    assert shown(d, cursor)["status"] == "running"
    assert ids(d.next_batch(cursor).value) == [2, 3]
    assert ids(d.next_batch(cursor).value) == [4, 5]
    step = d.next_batch(cursor, 1)  # a request names its own size
    assert ids(step.value) == [6] and ok(step)["done"] is False
    closed = d.close_cursor(cursor)
    assert ok(closed)["done"] is True and closed.report["closed"] == 1  # the source closed
    assert closed.report["runtime"] == "default"
    assert found(d) == ["early"]  # the final result, applied once, in main
    run = shown(d, cursor)
    assert run["status"] == "success" and run["result"]["report"]["runtime"] == "default"
    assert run["result"]["metrics"] == {"rows": 7, "batches": 4, "seconds": ANY}
    assert spawns.started == [proc] and proc.gone  # one worker served the whole cursor
    assert d.close_cursor(cursor).errors[0].code == "CURSOR_NOT_FOUND"  # closing twice
    assert found(d) == ["early"]  # ...applies nothing twice
    del res, step, closed
    after()


def test_the_batch_a_source_runs_out_in_closes_the_cursor(d, spawns):
    cursor = opened(d, n=3, register="ran-out")
    last = d.next_batch(cursor)
    assert ok(last)["done"] is True and ids(last.value) == [2]
    assert found(d) == ["ran-out"] and shown(d, cursor)["status"] == "success"
    (proc,) = spawns.started
    assert proc.gone
    assert d.next_batch(cursor).errors[0].code == "CURSOR_NOT_FOUND"
    del last
    after()


def test_an_open_cursor_reports_its_source_with_the_first_batch_where_that_is_whole(
    d, spawns, monkeypatch
):
    monkeypatch.setattr(Numbered, "reports_at_once", True)
    first = d.dispatch("echo.fetch_many", n=5, batch=2, size=2)
    assert (ok(first)["opened"], first.report["closed"], first.report["done"]) == (1, 0, False)
    assert "opened" not in d.next_batch(first.run_id).report
    assert ok(d.close_cursor(first.run_id))["closed"] == 1
    del first
    after()


def test_a_cursor_whose_first_batch_is_its_last_closes_at_once(d, spawns):
    res = d.dispatch("echo.fetch_many", n=2, batch=2, size=5, register="at-once")
    assert ok(res)["done"] is True and ids(res.value) == [0, 1]
    assert res.report["runtime"] == "default"  # where it ran, as any step says
    assert shown(d, res.run_id)["status"] == "success" and found(d) == ["at-once"]
    (proc,) = spawns.started
    assert proc.gone
    del res
    after()


def test_a_cursor_ticket_refused_before_it_opens_gets_its_result_first(d, spawns, monkeypatch):
    """A cursor ticket's first message may be its result: the worker refused it (here main
    runs another toft than the runtime has) before any batch."""
    ok(d.dispatch("echo.say", text="first"))  # default, built for this toft
    monkeypatch.setattr(planner_module, "version", lambda dist: "0.0.0+other")
    res = d.dispatch("echo.fetch_many", n=9, batch=2, size=2)
    e = err(res, "RUNTIME_STALE")
    assert "toft runtimes reset default" in e.hint
    assert res.report["done"] is True and res.value is None
    assert spawns.started[-1].gone
    assert d.next_batch(res.run_id).errors[0].code == "CURSOR_NOT_FOUND"
    after()


def test_a_source_that_fails_before_its_first_batch_keeps_its_effects(d, spawns):
    res = d.dispatch(
        "echo.fetch_many", n=9, batch=2, size=2, register="early", fault="fail", fault_at=0
    )
    err(res, "ECHO_SOURCE_FAILED")
    assert found(d) == ["early"]  # what it deferred until then is still applied
    assert shown(d, res.run_id)["status"] == "failed"
    (proc,) = spawns.started
    assert proc.gone
    after()


def test_a_source_that_fails_mid_cursor_closes_it_failed_with_its_effects(d, spawns):
    cursor = opened(d, register="early", fault="fail")
    e = err(d.next_batch(cursor), "ECHO_SOURCE_FAILED")
    assert e.hint
    assert found(d) == ["early"]
    assert shown(d, cursor)["status"] == "failed"
    (proc,) = spawns.started
    assert proc.gone
    after()


# -- what main refuses, and what stops a cursor --------------------------------------------------


# batch file names that are not a plain name inside the temp scope
outside_the_scope = pytest.mark.parametrize(
    "name",
    ["../value-x.arrow", os.path.abspath("value-x.arrow"), "value-\0x.arrow"],
    ids=["dot-dot", "absolute", "nul"],
)


@outside_the_scope
def test_a_batch_outside_the_temp_scope_is_refused_and_closes_the_cursor(d, spawns, name):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "cursor-bad-batch", name
    res = d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="early")
    assert [x.code for x in res.errors] == ["VALUE_NOT_IN_TEMP"]
    assert res.status is Status.FAILED and res.report["done"] is True and res.value is None
    assert shown(d, res.run_id)["status"] == "failed"
    assert found(d) == ["early"]  # what it deferred until then is still applied
    proc = spawns.started[-1]
    assert proc.gone and proc.poll() == 0  # asked to close, it answered and exited
    after()


@outside_the_scope
def test_a_later_batch_outside_the_temp_scope_closes_the_cursor_failed(d, spawns, name):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "cursor-bad-second-batch", name
    cursor = opened(d, register="early")
    step = d.next_batch(cursor)
    err(step, "VALUE_NOT_IN_TEMP")
    assert step.report["done"] is True and step.value is None
    assert shown(d, cursor)["status"] == "failed"
    assert found(d) == ["early"]  # its effects still apply
    proc = spawns.started[-1]
    assert proc.gone and proc.poll() == 0  # asked to close, it answered and exited
    assert d.next_batch(cursor).errors[0].code == "CURSOR_NOT_FOUND"
    after()


def test_a_worker_that_dies_mid_cursor_fails_it_and_frees_everything(d, spawns, capfd):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "cursor-crash"
    cursor = opened(d, register="never")
    e = err(d.next_batch(cursor), "RUNTIME_CRASHED")
    assert e.hint.startswith("What the worker printed is above, on stderr")
    assert "toft runtimes reset default" in e.hint
    assert "worker: something broke mid-cursor" in capfd.readouterr().err
    assert shown(d, cursor)["status"] == "failed"
    assert found(d) == [] and spawns.started[-1].gone  # nothing applied
    assert d.next_batch(cursor).errors[0].code == "CURSOR_NOT_FOUND"  # it is closed
    after()


def test_ctrl_c_during_a_batch_kills_the_worker_and_cancels_the_run(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "cursor-ctrl-c"
    cursor = opened(d)
    with pytest.raises(KeyboardInterrupt):
        d.next_batch(cursor)
    proc = spawns.started[-1]
    assert proc.killed.is_set() and proc.gone
    assert shown(d, cursor)["status"] == "cancelled"
    assert d.next_batch(cursor).errors[0].code == "CURSOR_NOT_FOUND"  # dropped
    after()


def in_a_thread(call) -> tuple[threading.Thread, list[str]]:
    """`call` in a thread of its own, as the console makes it, and how it ended."""
    ended: list[str] = []

    def run() -> None:
        try:
            call()
            ended.append("returned")
        except BaseException as exc:
            ended.append(type(exc).__name__)

    thread = threading.Thread(target=run)
    thread.start()
    return thread, ended


def test_interrupt_ends_a_batch_that_another_thread_waits_for(d, spawns):
    """As a Ctrl-C does in the main thread, which a signal can't reach any other from."""
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "cursor-hang"
    cursor = opened(d)
    thread, ended = in_a_thread(lambda: d.next_batch(cursor))
    proc = spawns.started[-1]
    assert proc.asked.wait(WAIT_S)
    d.interrupt()
    thread.join(WAIT_S)
    assert ended == ["KeyboardInterrupt"]
    assert proc.killed.is_set() and proc.gone
    assert shown(d, cursor)["status"] == "cancelled"
    after()


def test_interrupt_ends_a_cursor_that_is_being_opened(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "until-killed"
    began = threading.Event()
    spawns.hook = began.set
    thread, ended = in_a_thread(lambda: d.dispatch("echo.fetch_many", n=9, batch=2, size=2))
    assert began.wait(WAIT_S)
    d.interrupt()
    thread.join(WAIT_S)
    assert ended == ["KeyboardInterrupt"]
    assert spawns.started[-1].gone
    (run,) = ok(d.dispatch("runs.list", operation="echo.fetch_many"))["runs"]
    assert run["status"] == "cancelled"
    after()


def test_after_an_interrupt_no_runtime_call_starts(d, spawns):
    """The press may come before there is anything to stop: it is not lost."""
    ok(d.dispatch("echo.say", text="first"))
    started = len(spawns.started)
    d.interrupt()
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("echo.fetch_many", n=9, batch=2, size=2)
    assert len(spawns.started) == started
    ok(d.dispatch("runs.list"))  # what runs in main goes on: the session's own end needs it
    after()


def test_a_session_told_to_stop_between_two_batches_closes_without_a_word(d, spawns):
    """As the console closes one that its owner cancelled: nobody pressed Ctrl-C here, so none is
    raised, and nothing is left for a later sweep."""
    ok(d.dispatch("echo.say", text="first"))
    first, second = opened(d, register="early"), opened(d, n=8, register="early too")
    d.release_cursor(first)  # one of them dropped, the other still held
    d.interrupt()
    assert d.close_cursors() == []
    for cursor, proc in zip((first, second), spawns.started[1:], strict=True):
        assert proc.killed.is_set() and proc.gone
        assert shown(d, cursor)["status"] == "cancelled"
    assert found(d) == []
    after()


BEGAN, GO = threading.Event(), threading.Event()


class Wait(Handler):
    """A call that ends when the test says so."""

    name = "wait.go"
    module = "wait"
    params_cls = Params
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        BEGAN.set()
        assert GO.wait(WAIT_S)
        return Outcome()


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere an open file stops no deletion")
@pytest.mark.parametrize("ends_in", ["its own thread", "the thread of its last call"])
def test_open_files_of_cursors_hold_up_a_session_s_end_once(
    create, process_watch, no_time, ends_in
):
    """Each close of a cursor discards its temp scope, and the sweep looks at what stayed."""
    create("acme")
    BEGAN.clear()
    GO.clear()
    with contextlib.ExitStack() as opened:
        with session(modules=(*specs(), ModuleSpec("wait", ModuleConfig, (Wait,)))) as s:
            for _ in range(2):
                ok(s.dispatch("echo.fetch_many", n=9, batch=2, size=2))
            for scope in (acme().temp / SCOPES).iterdir():
                (scope / "open.txt").touch()
                opened.enter_context((scope / "open.txt").open())
            no_time.waited = 0.0
            last = threading.Thread(target=s.dispatch, args=("wait.go",))
            if ends_in != "its own thread":
                last.start()
                assert BEGAN.wait(WAIT_S)
        if ends_in != "its own thread":
            assert no_time.waited == 0
            GO.set()
            last.join(WAIT_S)
        assert 1.9 < no_time.waited < 2.1


def test_a_step_after_an_interrupt_drops_the_cursor_at_once(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    cursor = opened(d, register="early")
    d.interrupt()
    with pytest.raises(KeyboardInterrupt):
        d.next_batch(cursor)
    assert spawns.started[-1].gone and shown(d, cursor)["status"] == "cancelled"
    assert found(d) == []
    after()


def test_a_request_answered_with_the_final_result_closes_the_cursor(d, spawns):
    """A worker that could not send a batch answers its request with the final result: the
    cursor closes, that result applied."""
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "cursor-result-on-request"
    cursor = opened(d, register="early")
    step = d.next_batch(cursor)
    assert ok(step)["done"] is True and step.value is None
    assert found(d) == ["early"] and shown(d, cursor)["status"] == "success"
    assert spawns.started[-1].gone
    after()


@pytest.mark.parametrize(
    ("mode", "arg"),
    [
        ("cursor-batch-on-close", None),
        ("cursor-wrong-result", "ticket"),
        ("cursor-wrong-result", "call"),
    ],
    ids=["a-batch", "another-ticket", "another-call"],
)
def test_a_close_answered_with_no_result_of_its_own_drops_the_effects(d, spawns, mode, arg):
    """A close is answered with this ticket's final result only: a batch, or a result for
    another ticket or another call, fails the cursor and applies nothing."""
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = mode, arg
    cursor = opened(d, register="never")
    closed = d.close_cursor(cursor)
    e = err(closed, "TICKET_MISMATCH")
    assert e.hint
    assert found(d) == [] and shown(d, cursor)["status"] == "failed"
    assert spawns.started[-1].gone
    after()


def test_a_step_on_a_cursor_that_closed_while_it_waited_finds_it_gone(d, spawns):
    """A step that waits for the cursor's lock while a close holds it finds the cursor
    closed once it gets the lock."""
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "cursor-slow-close", "0.5"
    cursor = opened(d, register="early")
    proc = spawns.started[-1]
    closing = threading.Thread(target=d.close_cursor, args=(cursor,))
    closing.start()
    assert proc.asked.wait(WAIT_S)  # the close holds the cursor's lock now
    with pytest.raises(HandlerError) as e:
        d._executor.next_batch(cursor, None)  # past the Dispatcher, which took the cursor
    assert e.value.code == "CURSOR_NOT_FOUND"
    closing.join(WAIT_S)
    assert not closing.is_alive()
    assert found(d) == ["early"] and shown(d, cursor)["status"] == "success"
    after()


class InterruptedWait:
    """A cursor's lock that another thread holds, with Ctrl-C pressed while main waits for
    it. On Windows Ctrl-C is raised only as a wait for a lock returns, so a wait that got the
    lock would raise with the lock held and nobody to let it go: main may only try for it,
    and any wait is refused here. The second try is where Ctrl-C is felt; later ones (the
    cursor being abandoned) try the lock itself."""

    def __init__(self, lock: threading.Lock) -> None:
        self.lock = lock
        self.tries = 0

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        self.tries += 1
        if self.tries == 2:
            raise KeyboardInterrupt  # Ctrl-C, felt between two tries
        if blocking:
            raise AssertionError("main waited for the cursor's lock instead of trying for it")
        return self.lock.acquire(blocking, timeout)

    def release(self) -> None:
        self.lock.release()


def test_ctrl_c_while_a_step_waits_for_the_cursor_abandons_it(d, spawns):
    """Ctrl-C while a step waits for the cursor's lock, which the idle watch holds while it
    closes the worker side: the cursor is abandoned as at any Ctrl-C of a step (the worker
    killed, which ends the watch's wait, the runtime freed, the scope given back) and its run
    is cancelled."""
    cursor = opened(d)
    record = open_record(d, cursor)
    lock = record.lock
    (proc,) = spawns.started
    holding = threading.Event()

    def hold() -> None:  # the idle watch, waiting on the worker with the lock held
        with lock:
            holding.set()
            proc.killed.wait(WAIT_S)

    holder = threading.Thread(target=hold)
    holder.start()
    assert holding.wait(WAIT_S)
    record.lock = InterruptedWait(lock)
    try:
        with pytest.raises(KeyboardInterrupt):
            d.next_batch(cursor)
    finally:
        record.lock = lock
        holder.join(WAIT_S)
    assert shown(d, cursor)["status"] == "cancelled"
    assert proc.gone and d.next_batch(cursor).errors[0].code == "CURSOR_NOT_FOUND"
    after()


def test_a_released_batch_has_its_file_removed_at_the_next_step(d):
    cur = Cursor(d, d.dispatch("echo.fetch_many", n=40, batch=2, size=2))
    seen = batch_files()
    assert len(seen) == 1
    for _ in range(5):
        cur.fetch_many()  # the cursor lets go of the batch before it
        gc.collect()
        files = batch_files()
        assert len(files) == 2, files  # the released one stays until the next step
        seen |= files
    assert len(seen) == 6  # one file per batch, each gone a step after its release
    cur.close()
    del cur
    after()


# -- a runtime with an open cursor --------------------------------------------------------------


def test_a_runtime_with_an_open_cursor_is_busy_until_it_closes(make_d):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    cursor = opened(d)
    e = err(d.dispatch("runtimes.install", name="default", features=["db"]), "RUNTIME_BUSY")
    assert "in use (1 call or open cursor)" in e.message
    assert "close its open cursors" in e.hint
    ok(d.close_cursor(cursor))
    installed = ok(d.dispatch("runtimes.install", name="default", features=["db"]))
    assert installed["features"] == ["db", "echo"]


# -- closing without close() ----------------------------------------------------------------------


def test_a_dropped_cursor_frees_its_runtime_at_the_next_safe_point(d, spawns):
    """A notebook drops an open cursor: the next safe point closes its source, applies its
    effects, finishes its run, stops its worker and frees the runtime."""
    cur = Cursor(d, d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="early"))
    run_id = cur.run_id
    (proc,) = spawns.started
    del cur
    gc.collect()
    assert proc.poll() is None  # the GC only queued it
    assert found(d) == ["early"]  # the next call is a safe point: closed first
    run = shown(d, run_id)
    assert run["status"] == "success"
    assert run["result"]["report"]["closed"] == 1  # its source was closed
    assert proc.gone
    after()


def test_a_cursor_dropped_as_its_session_closes_frees_its_runtime(make_d, spawns):
    d = make_d()
    cur = Cursor(d, d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="early"))
    run_id = cur.run_id
    del cur
    gc.collect()
    assert d.close() == []  # no other call came: closing is the safe point
    (proc,) = spawns.started
    assert proc.gone
    again = make_d()
    assert shown(again, run_id)["status"] == "success"
    assert found(again) == ["early"]
    after()


def test_closing_the_dispatcher_closes_open_cursors_with_their_effects(make_d, spawns):
    d = make_d()
    cursor = opened(d, register="at-close")
    assert held()
    assert d.close() == []
    (proc,) = spawns.started
    assert proc.gone and not held()
    again = make_d()
    assert shown(again, cursor)["status"] == "success"
    assert found(again) == ["at-close"]
    after()


def test_the_executor_abandons_a_cursor_still_open_when_it_closes(d, spawns):
    """What the Dispatcher did not close before the executor (it closes its cursors first)
    is abandoned: worker stopped, runtime freed, temp scope left to the closing sweep, its
    effects dropped, and nothing raised."""
    cursor = opened(d, register="early")
    d._executor.close()
    (proc,) = spawns.started
    assert proc.gone
    free()
    assert len(temps()) == 1  # the session's closing sweep takes it
    d._executor.close()  # twice does nothing
    assert d.next_batch(cursor).status is Status.FAILED
    assert found(d) == []  # its effects were dropped


def test_closing_the_executor_raises_nothing_when_a_worker_will_not_stop(
    d, spawns, monkeypatch, caplog
):
    cursor = opened(d)
    record = open_record(d, cursor)
    stop = record.worker.channel.stop

    def refusing():
        raise OSError("access denied")

    monkeypatch.setattr(record.worker.channel, "stop", refusing)
    d._executor.close()  # nothing raised: the type is logged
    assert "OSError" in caplog.text and "access denied" not in caplog.text
    free()  # the runtime is freed all the same
    monkeypatch.setattr(record.worker.channel, "stop", stop)  # it stops after all
    record.worker.stop()
    (proc,) = spawns.started
    assert proc.gone  # killed, reaped, and main's ends of its pipes closed


def test_closing_the_executor_does_not_wait_for_ever_for_a_cursor_lock_nobody_holds(
    d, spawns, monkeypatch, caplog
):
    """A cursor's lock still held by a thread that is gone (one Ctrl-C hit the instant it
    got the lock, say) does not hang closing: the wait for it is bounded, and the cursor is
    dropped without it."""
    monkeypatch.setattr(process_module, "JOIN_S", 0.2)
    cursor = opened(d)
    record = open_record(d, cursor)
    gone = threading.Thread(target=record.lock.acquire)
    gone.start()
    gone.join(WAIT_S)
    assert record.lock.locked()  # and nobody will let it go
    closing = threading.Thread(target=d._executor.close, daemon=True)
    closing.start()
    try:
        closing.join(WAIT_S)
        assert not closing.is_alive()
    finally:
        if closing.is_alive():  # hung: let it end, so the session can close after the test
            record.lock.release()
            closing.join(WAIT_S)
    (proc,) = spawns.started
    assert proc.gone
    free()
    assert "still held" in caplog.text and cursor in caplog.text
    assert d.next_batch(cursor).status is Status.FAILED  # the cursor is gone


# -- the idle watch -------------------------------------------------------------------------------


def test_a_cursor_whose_idle_watch_cannot_start_leaves_nothing_running(d, spawns, monkeypatch):
    start = threading.Thread.start

    def refusing(thread):
        if thread.name == "toft-cursor-idle":
            raise RuntimeError("can't start new thread")
        start(thread)

    monkeypatch.setattr(threading.Thread, "start", refusing)
    res = d.dispatch("echo.fetch_many", n=9, batch=2, size=2)
    err(res, "UNEXPECTED_ERROR")
    assert shown(d, res.run_id)["status"] == "failed"
    (proc,) = spawns.started
    assert proc.gone  # stopped as at any other failure to open
    after()  # the runtime is free and the temp scope gone


def test_ctrl_c_just_after_the_idle_watch_starts_ends_it(d, spawns, monkeypatch):
    """Ctrl-C while a cursor opens, its idle watch already started: the open goes as at any
    other Ctrl-C, and the watch ends at once instead of sleeping out cursor_idle_s."""
    start = threading.Thread.start
    watches = []

    def interrupted(thread):
        start(thread)
        if thread.name == "toft-cursor-idle":
            watches.append(thread)
            raise KeyboardInterrupt

    monkeypatch.setattr(threading.Thread, "start", interrupted)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("echo.fetch_many", n=9, batch=2, size=2)
    (watch,) = watches
    watch.join(WAIT_S)
    assert not watch.is_alive()
    (proc,) = spawns.started
    assert proc.gone
    after()


def test_ctrl_c_at_any_step_of_telling_the_idle_watch_leaves_nothing_of_the_cursor(d, spawns):
    """As its close ends the watch. A lock left taken in that event holds up the clean-up after
    this very Ctrl-C, for good: `lets_go` keeps the test from that."""
    for step in itertools.count():
        cursor = opened(d)
        ended, steps = open_record(d, cursor).ended, itertools.count()

        def at(ended=ended, steps=steps, step=step) -> bool:
            frame = sys._getframe()
            while frame is not None and frame.f_code is not threading.Event.set.__code__:
                frame = frame.f_back
            return frame is not None and frame.f_locals["self"] is ended and next(steps) == step

        lets_go = threading.Timer(WAIT_S, ended._cond.release)
        lets_go.start()
        with ctrl_c_at(at, threading) as got:
            closed = d.close_cursor(cursor)
        assert lets_go.is_alive(), f"it hung after a press at {got.pressed}"
        lets_go.cancel()
        assert got.stopped == bool(got.pressed) and spawns.started[-1].gone, got.pressed
        assert shown(d, cursor)["status"] == ("cancelled" if got.pressed else "success")
        after()
        if not got.pressed:
            assert ok(closed)["done"] is True
            break
    assert step > 5


def test_an_idle_cursor_frees_its_runtime_and_closes_at_the_next_safe_point(
    make_d, spawns, monkeypatch
):
    d = make_d(runtimes=RuntimesConfig(cursor_idle_s=0.2))
    released = releases(d, monkeypatch)
    cur = Cursor(d, d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="early"))
    cursor = cur.run_id
    assert released.wait(WAIT_S), "the idle watch never closed the cursor"
    (proc,) = spawns.started
    assert proc.gone  # the worker is gone at once (its secrets with it)...
    assert not held()  # ...and the runtime is free: a change does not wait for it
    other = make_d()  # nothing on the watch's thread applied or recorded anything
    assert shown(other, cursor)["status"] == "running" and found(other) == []
    assert found(d) == ["early"]  # the next safe point applies its effects
    run = shown(d, cursor)
    assert run["status"] == "success"
    assert run["result"]["metrics"] == {"rows": 2, "batches": 1, "seconds": ANY}
    assert warned(d, cursor) == ["CURSOR_IDLE_CLOSED"]
    with pytest.raises(OperationError) as e:
        cur.fetch_many()  # the user's next fetch says what happened
    assert e.value.code == "CURSOR_NOT_FOUND"
    assert "got no request for 0.2 s" in e.value.message
    assert "cursor_idle_s" in e.value.hint and f"toft runs show {cursor}" in e.value.hint
    cur.close()  # closed already: nothing to do, nothing raised
    assert found(d) == ["early"]
    del cur
    after()


def test_an_idle_cursor_is_closed_at_its_own_next_step(make_d, spawns, monkeypatch):
    """The user's next fetch is the safe point: it closes the idle cursor first (effects
    applied, run finished), then says why the cursor is gone, again at each later step."""
    d = make_d(runtimes=RuntimesConfig(cursor_idle_s=0.2))
    released = releases(d, monkeypatch)
    cur = Cursor(d, d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="early"))
    assert released.wait(WAIT_S)
    with pytest.raises(OperationError) as e:
        cur.fetch_many()
    assert e.value.code == "CURSOR_NOT_FOUND" and "cursor_idle_s" in e.value.hint
    assert d.close_cursor(cur.run_id).errors[0].message == e.value.message  # it says so again
    assert shown(d, cur.run_id)["status"] == "success"
    assert found(d) == ["early"]
    del cur
    after()


def test_one_idle_watch_serves_a_cursor_and_each_request_moves_its_deadline(d, make_late):
    cursor = opened(d)
    record = open_record(d, cursor)
    watch = record.watch
    assert watch.is_alive() and watch.name == "toft-cursor-idle"
    for _ in range(2):
        make_late(record)  # the request below moves it to now
        before = record.last_request
        ok(d.next_batch(cursor))
        assert record.last_request > before + 9_000
    assert record.watch is watch  # one thread for the whole cursor, not one per request
    ok(d.close_cursor(cursor))
    watch.join(WAIT_S)
    assert not watch.is_alive()
    after()


@pytest.mark.parametrize("how", ["close", "run-out", "crash", "ctrl-c", "abandon", "idle"])
def test_the_idle_watch_ends_however_its_cursor_closes(make_d, spawns, monkeypatch, how):
    d = make_d(runtimes=RuntimesConfig(cursor_idle_s=0.2 if how == "idle" else 600))
    released = releases(d, monkeypatch)
    spawns.mode = {"crash": "cursor-crash", "ctrl-c": "cursor-ctrl-c"}.get(how, "serve")
    cursor = opened(d, n=3 if how == "run-out" else 9)
    watch = open_record(d, cursor).watch
    assert watch.is_alive()
    if how == "close":
        ok(d.close_cursor(cursor))
    elif how == "run-out":
        assert ok(d.next_batch(cursor))["done"] is True
    elif how == "crash":
        err(d.next_batch(cursor), "RUNTIME_CRASHED")
    elif how == "ctrl-c":
        with pytest.raises(KeyboardInterrupt):
            d.next_batch(cursor)
    elif how == "abandon":
        d._executor.close()
    else:
        assert released.wait(WAIT_S)
    watch.join(WAIT_S)
    assert not watch.is_alive()


def test_a_step_keeps_the_cursor_from_idling(make_d, monkeypatch):
    d = make_d(runtimes=RuntimesConfig(cursor_idle_s=30))
    released = releases(d, monkeypatch)
    cursor = opened(d)
    assert ids(d.next_batch(cursor).value) == [2, 3]
    assert not released.is_set() and held()
    ok(d.close_cursor(cursor))
    after()


def test_an_idle_wake_during_a_step_does_nothing(d, spawns, make_late):
    cursor = opened(d)
    record = open_record(d, cursor)
    make_late(record)
    with record.lock:  # a step is in progress
        woke = threading.Thread(target=d._executor._on_idle, args=(record,))
        woke.start()
        woke.join(WAIT_S)
        assert not woke.is_alive()  # it did not wait for the step
    assert record.kept is None  # nothing closed
    (proc,) = spawns.started
    assert proc.poll() is None
    step = d.next_batch(cursor)
    assert ok(step)["done"] is False and ids(step.value) == [2, 3]
    assert d._executor._on_idle(record) is False  # the step moved the deadline: a stale wake
    assert record.kept is None and proc.poll() is None
    ok(d.close_cursor(cursor))
    del step
    after()


def test_a_step_that_finds_its_cursor_idled_leaves_it_to_the_release_queue(d, spawns, make_late):
    """The idle watch closed the worker side between the step's safe point and the step: the
    step says so and queues the cursor again (the watch's entry may have been drained before
    the Dispatcher held the cursor), and the queue closes it once."""
    cursor = opened(d, register="early")
    record = open_record(d, cursor)
    make_late(record)
    assert d._executor._on_idle(record) is True  # the watch's wake, on this thread
    (proc,) = spawns.started
    assert proc.gone and record.kept is not None and not held()
    kept = record.kept
    assert d._executor._on_idle(record) is True and record.kept is kept  # a second does nothing
    step = d._executor.next_batch(cursor, None)  # past the Dispatcher's safe point
    assert step.status is Status.FAILED and step.cursor == cursor  # still the queue's to close
    assert step.errors[0].code == "CURSOR_NOT_FOUND" and "cursor_idle_s" in step.errors[0].hint
    assert found(d) == ["early"]  # the queue's close applied it
    assert shown(d, cursor)["status"] == "success"
    record.watch.join(WAIT_S)
    assert not record.watch.is_alive()
    after()


def test_an_idle_close_that_breaks_frees_the_runtime_and_fails_the_cursor(
    d, spawns, monkeypatch, make_late
):
    """A bug in the idle watch's close has nobody to raise to: the worker is stopped all the
    same, and the cursor fails with the bug's type only when the release queue closes it."""
    cursor = opened(d, register="never")
    record = open_record(d, cursor)

    def broken(**kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(record.worker, "final", broken)
    make_late(record)
    assert d._executor._on_idle(record) is True
    (proc,) = spawns.started
    assert proc.gone and not held()
    assert found(d) == []  # the safe point closed it: nothing applied
    run = shown(d, cursor)
    assert run["status"] == "failed"
    assert [e["code"] for e in run["result"]["errors"]] == ["UNEXPECTED_ERROR"]
    assert "secret detail" not in str(run) and "RuntimeError" in str(run)
    after()


@pytest.mark.parametrize("how", ["close", "session"])
def test_a_slow_close_is_waited_for_and_keeps_its_effects(make_d, spawns, monkeypatch, how):
    """Only the idle watch's close is bounded (it must free the runtime): a user's close, or
    a session's, waits for the worker's answer as a one-shot call does."""
    monkeypatch.setattr(channel_module, "EXIT_WAIT_S", 0.2)
    d = make_d()
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "cursor-slow-close", "0.8"  # four exit waits
    cursor = opened(d, register="early")
    if how == "close":
        ok(d.close_cursor(cursor))
    else:
        d.close()
        d = make_d()
    assert found(d) == ["early"]
    assert shown(d, cursor)["status"] == "success"
    after()


def test_a_slow_idle_close_is_cut_off_and_drops_its_effects(make_d, spawns, monkeypatch):
    monkeypatch.setattr(channel_module, "EXIT_WAIT_S", 0.2)
    d = make_d(runtimes=RuntimesConfig(cursor_idle_s=0.1))
    released = releases(d, monkeypatch)
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "cursor-slow-close", str(WAIT_S)
    cursor = opened(d, register="early")
    assert released.wait(WAIT_S)
    proc = spawns.started[-1]
    assert proc.gone and proc.poll() == -9  # killed while it was still closing
    assert found(d) == []  # a safe point: the close applied nothing
    run = shown(d, cursor)
    assert [e["code"] for e in run["result"]["errors"]] == ["CURSOR_NOT_CLOSED"]
    after()


def test_an_idle_worker_that_does_not_answer_its_close_is_stopped(make_d, spawns, monkeypatch):
    """The idle close's wait for the final result is bounded: a worker that does not answer
    is killed, its effects are dropped, and the run fails saying so."""
    monkeypatch.setattr(channel_module, "EXIT_WAIT_S", 0.2)
    d = make_d(runtimes=RuntimesConfig(cursor_idle_s=0.2))
    released = releases(d, monkeypatch)
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "cursor-hang"
    cursor = opened(d)
    assert released.wait(WAIT_S), "the idle watch never closed the cursor"
    proc = spawns.started[-1]
    assert proc.killed.is_set() and proc.gone and not held()
    err(d.next_batch(cursor), "CURSOR_NOT_FOUND")
    run = shown(d, cursor)
    assert run["status"] == "failed"
    assert [e["code"] for e in run["result"]["errors"]] == ["CURSOR_NOT_CLOSED"]
    after()


# -- the real worker ------------------------------------------------------------------------------


def test_a_real_worker_serves_a_cursor(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "real"
    cur = Cursor(d, d.dispatch("echo.fetch_many", n=7, batch=2, size=2, register="real"))
    proc = spawns.started[-1]
    assert isinstance(proc, procs.RuntimeProcess) and proc.poll() is None and held()
    assert ids(cur.to_arrow()) == [0, 1]
    assert ids(cur.fetch_many()) == [2, 3]
    assert ids(cur.fetch_many(3)) == [4, 5, 6]
    cur.close()
    assert proc.poll() == 0 and found(d) == ["real"]
    assert shown(d, cur.run_id)["result"]["metrics"] == {"rows": 7, "batches": 3, "seconds": ANY}
    del cur
    after()


def test_a_real_worker_serves_a_cursor_until_its_source_runs_out(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "real"
    first = d.dispatch("echo.fetch_many", n=5, batch=2, size=2, register="real")
    got = ids(first.value)
    proc = spawns.started[-1]
    assert proc.poll() is None and held()
    while True:
        batch = d.next_batch(first.run_id)
        assert batch.ok, batch.errors
        got += ids(batch.value)
        if batch.report["done"]:
            break
    assert got == [0, 1, 2, 3, 4] and found(d) == ["real"]
    assert proc.poll() == 0
    del first, batch
    after()
