"""The console's cursors (`toft.console.cursors`) over whole sessions, each cursor in a real worker
process (`kernels.session`): what is on disk while one waits for its page, who closes one that
nobody asks for rows, and what becomes of one whose worker answers nothing any more.
`tests/unit/console/test_cursors.py` has the rest, over sessions that are made up."""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Callable, Iterator
from typing import Any

import psutil
import pytest

from toft.console.cursors import Cursor, Cursors, Times
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session
from toft.testing import ok

from ..conftest import started_by
from .executor_helpers import WAIT_S
from .kernels import Kernel, session
from .test_collected_files import NOTHING, left_in_temp, tenant, until

OPEN = {"operation": "echo.fetch_many", "params": {"n": 9, "batch": 2, "size": 2}}


@pytest.fixture
def hold(create, process_watch) -> Iterator[Callable[..., Cursors]]:
    """`hold(idle_s=600, **times)`: the console's cursors over sessions in acme, whose runtimes
    close an idle cursor after `idle_s`."""
    create("acme")
    made: list[Cursors] = []

    def make(idle_s: float = 600, **times: float) -> Cursors:
        configs = {"runtimes": RuntimesConfig(cursor_idle_s=idle_s)}
        made.append(
            Cursors(
                lambda level, environment: session(level, environment, configs=configs),
                times=Times(**times),
            )
        )
        return made[-1]

    yield make
    for cursors in made:
        cursors.stop()
        cursors.closed(time.monotonic() + WAIT_S)


def opened(cursors: Cursors, once: str = "1") -> Cursor:
    """A cursor of nine rows, its first batch there."""
    cursor = cursors.of("acme", cursors.start("acme", None, once=once, **OPEN))
    until(lambda: cursor.told(0)["state"] in ("open", "ended"), "it never opened")
    assert cursor.told(0)["state"] == "open", cursor.told(0)["error"]
    return cursor


def workers() -> list[psutil.Process]:
    """The processes this one started that are workers of toft."""
    found = []
    for pid in started_by(os.getpid()):
        with contextlib.suppress(psutil.NoSuchProcess):
            process = psutil.Process(pid)
            if any("toft.worker" in word for word in process.cmdline()):
                found.append(process)
    return found


def batches() -> list[str]:
    """The files of batches in the level."""
    return sorted(p.name for p in tenant().temp.rglob("value-*.arrow"))


def the_run(cursor: Cursor) -> dict[str, Any]:
    """The cursor's run, as history shows it."""
    with session() as s:
        return dict(ok(s.dispatch("runs.show", run_id=cursor.told(9)["run_id"])).report)


def recorded() -> list[str]:
    """The sessions that are open in acme."""
    with Session("acme", record=False, runs=False) as s:
        return [row["token"] for row in ok(s.dispatch("sessions.list")).report["sessions"]]


def test_no_row_is_in_a_file_while_a_cursor_waits_for_its_page(hold):
    """The worker hands a batch over in a file of the level's temp folder. The console reads it
    whole before the page is told that it is there."""
    cursor = opened(hold())
    assert batches() == [] and len(left_in_temp()[0]) == 1  # its temp scope is there, and empty
    cursor.next(1)
    until(lambda: cursor.told(1)["state"] == "open", "the next batch never came")
    assert cursor.told(1)["batch"]["rows"][0][0] == "2" and batches() == []


def test_what_a_killed_console_had_not_read_goes_with_the_next_session(create, process_watch):
    create("acme")
    kernel = Kernel(process_watch, OPEN["operation"], halts="unread", **OPEN["params"])
    started = kernel.workers()
    assert len(batches()) == 1  # the worker wrote it
    kernel.kill()
    assert all([w.gone_within(WAIT_S) for w in started])
    with session():
        assert batches() == [] and left_in_temp() == NOTHING


def test_the_console_closes_a_cursor_nobody_asks_before_its_runtime_does(hold):
    """Whatever `cursor_idle_s` is: the page is told that it closed, and no error."""
    cursor = opened(hold(idle_s=4, tick_s=0.1))
    until(lambda: cursor.told(1)["state"] == "ended", "it never closed")
    now = cursor.told(1)
    assert (now["how"], now["error"]) == ("idle", None)
    assert now["idle_s"] < 4
    run = the_run(cursor)
    assert run["status"] == "success" and run["result"]["warnings"] == []
    assert left_in_temp() == NOTHING


@pytest.fixture
def stuck() -> Iterator[Callable[[], list[psutil.Process]]]:
    """`stuck()`: the workers there are, none of which answers anything from now on."""
    found: list[psutil.Process] = []

    def suspend() -> list[psutil.Process]:
        for worker in workers():
            worker.suspend()
            found.append(worker)
        assert found
        return found

    yield suspend
    for worker in found:
        with contextlib.suppress(psutil.NoSuchProcess):
            worker.kill()


@pytest.mark.parametrize("why", ["closed", "left"])
def test_a_close_that_nothing_answers_ends_its_worker(hold, stuck, why):
    """A close has a time of its own; then the place is free, whatever the worker does."""
    cursors = hold(tick_s=0.05, close_s=0.5)
    cursor = opened(cursors)
    suspended = stuck()
    before = recorded()
    cursor.end(why)
    until(lambda: cursor.ended, "its close never ended")
    assert psutil.wait_procs(suspended, WAIT_S)[1] == []
    assert the_run(cursor)["status"] == "cancelled"
    assert left_in_temp() == NOTHING and len(recorded()) == len(before) - 1


def test_a_close_that_nothing_answers_can_be_cancelled(hold, stuck):
    cursor = opened(hold())  # whose close has all the time it wants
    suspended = stuck()
    cursor.end("closed")
    until(lambda: cursor.told(1)["state"] == "closing", "it never began to close")
    cursor.end("cancelled")
    until(lambda: cursor.ended, "Cancel did nothing")
    assert cursor.told(1)["how"] == "cancelled" and cursor.told(1)["error"] is None
    assert psutil.wait_procs(suspended, WAIT_S)[1] == []


def test_a_session_told_to_stop_between_two_batches_closes_as_any_other(create):
    """What `Session.interrupt` is for: the session does one thing, is stopped, and closed."""
    create("acme")
    s = session()
    cursor = ok(s.dispatch(OPEN["operation"], **OPEN["params"]))
    s.interrupt()
    s.close()
    assert s.token not in recorded() and workers() == [] and left_in_temp() == NOTHING
    with session() as later:
        run = ok(later.dispatch("runs.show", run_id=cursor.run_id)).report
    assert run["status"] == "cancelled"
