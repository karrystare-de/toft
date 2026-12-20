"""A `fetch_many` cursor run by the runtime executor: it keeps its worker, its runtime's use
lock and its temp scope until it closes; each step is one request on its channel; every close
applies the final result in main; the idle watch frees the runtime of a cursor nobody asks.
Workers are fake processes over real pipes (`executor_helpers`), and one real
`python -m toft.worker`. No test sleeps for a fixed time: each waits on a signal, bounded."""

from __future__ import annotations

import threading

import pytest

from toft.contracts import Status
from toft.dispatch import Dispatcher
from toft.dispatch import channel as channel_module
from toft.runtimes.configs import RuntimesConfig

from .conftest import err, ok
from .executor_helpers import (  # noqa: F401 - the *_fixture names are fixtures
    WAIT_S,
    after,
    exec_d_fixture,
    held,
    make_exec_d_fixture,
    shown,
    spawns_fixture,
    temps,
)


def registered(d: Dispatcher) -> list[str]:
    """The names of the echo artifacts registered: what a cursor's effects did."""
    found = ok(d.dispatch("artifacts.find", type="echo"))["artifacts"]
    return sorted(a["name"] for a in found)


def ids(res) -> list[int]:
    return res.value.column("id").to_pylist()


@pytest.fixture
def released(monkeypatch) -> threading.Event:
    """Set when an executor puts a cursor on the Dispatcher's release queue (the idle
    watch); patched before any executor is built, which keeps the bound method."""
    event = threading.Event()
    real = Dispatcher.release_cursor

    def release(self, cursor_id, reason=None):
        real(self, cursor_id, reason)
        if reason is not None:
            event.set()

    monkeypatch.setattr(Dispatcher, "release_cursor", release)
    return event


def test_a_cursor_holds_its_worker_runtime_and_scope_until_it_closes(make_exec_d, spawns):
    d = make_exec_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    opened = d.dispatch("echo.fetch_many", n=7, batch=2, size=2, register="kept")
    assert opened.ok and opened.report["done"] is False and ids(opened) == [0, 1]
    assert opened.report["runtime"] == "default" and opened.report["ticket_id"]
    (proc,) = spawns.started
    assert proc.poll() is None and held() and len(temps()) == 1
    # a runtime never changes while an open cursor uses it
    e = err(d.dispatch("runtimes.reset", name="default"), "RUNTIME_BUSY")
    assert "1 call or open cursor" in e.message
    batch = d.next_batch(opened.run_id)  # one request on the same worker
    assert batch.ok and ids(batch) == [2, 3] and spawns.started == [proc]
    assert registered(d) == []  # its effects wait for the close
    closed = d.close_cursor(opened.run_id)
    assert closed.ok and closed.report["done"] is True and closed.report["runtime"] == "default"
    assert registered(d) == ["kept"]  # the final result, applied in main
    assert proc.gone
    run = shown(d, opened.run_id)
    assert run["status"] == "success" and run["result"]["report"]["runtime"] == "default"
    after()


def test_the_batch_a_source_runs_out_in_closes_the_cursor(d, spawns):
    opened = d.dispatch("echo.fetch_many", n=3, batch=2, size=2, register="ran-out")
    last = d.next_batch(opened.run_id)
    assert last.ok and last.report["done"] is True and ids(last) == [2]
    assert registered(d) == ["ran-out"] and spawns.started[0].gone
    del opened, last
    after()


def test_a_worker_that_dies_closes_the_cursor_failed_with_nothing_applied(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "cursor-crash"
    opened = d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="never")
    assert opened.report["done"] is False
    e = err(d.next_batch(opened.run_id), "RUNTIME_CRASHED")
    assert "toft runtimes doctor default, then toft runtimes reset default" in e.hint
    assert shown(d, opened.run_id)["status"] == "failed"
    assert registered(d) == [] and spawns.started[-1].gone
    err(d.next_batch(opened.run_id), "CURSOR_NOT_FOUND")  # it is closed
    after()


def test_a_batch_main_cannot_read_closes_the_cursor_failed_its_effects_applied(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "cursor-bad-batch", "../outside.arrow"
    opened = d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="still")
    assert opened.status is Status.FAILED
    assert [x.code for x in opened.errors] == ["VALUE_NOT_IN_TEMP"]
    assert registered(d) == ["still"] and spawns.started[-1].gone
    after()


def test_ctrl_c_during_a_step_drops_the_cursor_and_frees_everything(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "cursor-ctrl-c"
    opened = d.dispatch("echo.fetch_many", n=9, batch=2, size=2)
    with pytest.raises(KeyboardInterrupt):
        d.next_batch(opened.run_id)
    assert shown(d, opened.run_id)["status"] == "cancelled"
    assert spawns.started[-1].gone
    err(d.next_batch(opened.run_id), "CURSOR_NOT_FOUND")
    after()


def test_an_idle_cursor_frees_its_runtime_and_closes_at_the_next_safe_point(
    make_exec_d, spawns, released
):
    d = make_exec_d(runtimes=RuntimesConfig(cursor_idle_s=0.2))
    opened = d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="idled")
    assert released.wait(WAIT_S), "the idle watch never closed the cursor"
    assert not held() and spawns.started[0].gone  # freed at once, on the watch's thread
    later = d.next_batch(opened.run_id)  # a safe point: the cursor is closed first
    e = err(later, "CURSOR_NOT_FOUND")
    assert "got no request for 0.2 s" in e.message
    assert f"toft runs show {opened.run_id}" in e.hint and "cursor_idle_s" in e.hint
    run = shown(d, opened.run_id)
    assert run["status"] == "success" and registered(d) == ["idled"]
    assert [w["code"] for w in run["result"]["warnings"]] == ["CURSOR_IDLE_CLOSED"]
    assert d.close_cursor(opened.run_id).errors[0].message == e.message  # it says so again
    after()


def test_a_step_keeps_the_cursor_from_idling(make_exec_d, released):
    d = make_exec_d(runtimes=RuntimesConfig(cursor_idle_s=30))
    opened = d.dispatch("echo.fetch_many", n=9, batch=2, size=2)
    assert ids(d.next_batch(opened.run_id)) == [2, 3]
    assert not released.is_set() and held()
    assert d.close_cursor(opened.run_id).ok
    after()


def test_a_worker_that_does_not_answer_the_idle_close_is_killed(
    make_exec_d, spawns, released, monkeypatch
):
    d = make_exec_d(runtimes=RuntimesConfig(cursor_idle_s=0.2))
    ok(d.dispatch("echo.say", text="first"))
    monkeypatch.setattr(channel_module, "EXIT_WAIT_S", 0.2)
    spawns.mode = "cursor-hang"
    opened = d.dispatch("echo.fetch_many", n=9, batch=2, size=2)
    assert opened.report["done"] is False
    assert released.wait(WAIT_S), "the idle watch never closed the cursor"
    assert spawns.started[-1].killed.is_set() and not held()
    err(d.next_batch(opened.run_id), "CURSOR_NOT_FOUND")
    run = shown(d, opened.run_id)
    assert run["status"] == "failed"
    assert [x["code"] for x in run["result"]["errors"]] == ["CURSOR_NOT_CLOSED"]
    after()


def test_closing_the_dispatcher_closes_an_open_cursor_and_frees_its_runtime(make_exec_d):
    d = make_exec_d()
    opened = d.dispatch("echo.fetch_many", n=9, batch=2, size=2, register="at-close")
    assert held()
    assert d.close() == []
    assert not held()
    assert shown(make_exec_d(), opened.run_id)["status"] == "success"


def test_a_real_worker_serves_a_cursor(d, spawns, capfd):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "real"
    opened = d.dispatch("echo.fetch_many", n=5, batch=2, size=2, register="real")
    got = ids(opened)
    proc = spawns.started[-1]
    assert proc.poll() is None and held()
    while True:
        batch = d.next_batch(opened.run_id)
        assert batch.ok, batch.errors
        got += ids(batch)
        if batch.report["done"]:
            break
    assert got == [0, 1, 2, 3, 4] and registered(d) == ["real"]
    assert proc.poll() is not None
    del opened, batch
    after()
