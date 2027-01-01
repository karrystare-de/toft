"""`runs.cancel` of a call that this process runs in main and that waits for a program (ticket 50):
another session of the same process, as the console's pages have, ends the program, and the run is
recorded cancelled, as Ctrl-C in a terminal leaves it."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import sys
import threading
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from queue import Queue
from typing import ClassVar

import pytest

from toft.contracts import ErrorCategory
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.processes import ProcessIdentity, start_or_empty
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, programs
from toft.session import Session
from toft.storage import procs
from toft.storage.projects import spawn_hiding

from .conftest import err, ok, show

WAIT_S = 30
WAITS = "import sys, time; print('up', flush=True); time.sleep(float(sys.argv[1]))"
# as uv starts a project's command: what waits, and writes, is the program that this one started
STARTS = "import subprocess, sys; sys.exit(subprocess.call([sys.executable, '-c', *sys.argv[1:]]))"


@dataclass(frozen=True, kw_only=True)
class SleepParams(Params):
    seconds: float = field(default=60, metadata={"help": "How long the program runs."})


class Program(Handler):
    """Wait for a program, then do more."""

    name = "main.program"
    module = "main"
    safety_tier = "S0"
    params_cls = SleepParams
    starts: ClassVar[tuple[str, ...]]
    began: ClassVar[Queue[str]]
    went_on: ClassVar[list[str]]

    def on_handle(self, request: Request) -> Outcome:
        self.began.put(request.run_id)
        argv = [sys.executable, "-c", *self.starts, WAITS, str(request.params.seconds)]
        code = spawn_hiding(self.context, Path.cwd(), argv, dict(os.environ))
        self.went_on.append(request.run_id)
        return Outcome(report={"code": code})


class Holds(Handler):
    """Run it as a child."""

    name = "main.holds"
    module = "main"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("main.program")
        return Outcome()


@pytest.fixture
def specs(specs) -> tuple[ModuleSpec, ...]:
    return (*specs, ModuleSpec("main", ModuleConfig, (Program, Holds, Keeps, Gap)))


@pytest.fixture(autouse=True)
def program(home) -> None:
    Program.starts, Program.began, Program.went_on = (), Queue(), []


@contextmanager
def running(
    specs: Sequence[ModuleSpec], operation: str = "main.program"
) -> Iterator[tuple[Session, str, list[str]]]:
    """A call in a session of its own, waiting for its program, and another session."""
    ended: list[str] = []

    def run() -> None:
        with Session("acme", specs=specs, opened_by="console") as own:
            try:
                own.dispatch(operation)
            except KeyboardInterrupt:
                ended.append("interrupted")

    thread = threading.Thread(target=run)
    thread.start()
    Program.began.get(timeout=WAIT_S)
    with Session("acme", specs=specs, opened_by="console") as other:
        run_id = ok(other.read("runs.list", operation=operation))["runs"][0]["run_id"]
        while "up" not in (ok(other.read("runs.log", run_id=run_id))["log"] or ""):
            assert thread.is_alive()
        yield other, run_id, ended
        thread.join(WAIT_S)
    assert not thread.is_alive()


@pytest.mark.parametrize("operation", ["main.program", "main.holds"])
def test_the_program_ends_and_the_run_is_recorded_cancelled(operation, specs):
    with running(specs, operation) as (other, run_id, ended):
        assert show(other, run_id)["can_cancel"] is True
        offered = ok(other.read("runs.cancellable"))["runs"]  # by a terminal, for `runs cancel`
        assert [(r["run_id"], r["operation"]) for r in offered] == [(run_id, operation)]
        got = ok(other.dispatch("runs.cancel", run_id=run_id))
        assert (got["run_id"], got["status"], got["ticket_id"]) == (run_id, "cancelled", None)
    assert ended == ["interrupted"] and Program.went_on == []
    with Session("acme", specs=specs) as after:
        shown = show(after, run_id)
        assert shown["status"] == "cancelled" and shown["can_cancel"] is False
        assert ok(after.read("runs.log", run_id=run_id))["log"] == "up\n"
        assert err(after.dispatch("runs.cancel", run_id=run_id)).code == "NOT_A_RUNNING_JOB"


def test_what_the_program_started_ends_with_it(specs):
    """Else the call goes on: what is left holds the pipe that toft reads the output from."""
    Program.starts = (STARTS,)
    with running(specs) as (other, run_id, ended):
        ok(other.dispatch("runs.cancel", run_id=run_id))
    assert ended == ["interrupted"] and Program.went_on == []


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no signal to ask with")
def test_one_that_does_not_end_when_asked_is_ended(monkeypatch, specs):
    monkeypatch.setattr(procs, "STOPS_WITHIN_S", 0.2)
    deaf = "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
    Program.starts = (deaf + STARTS,)
    monkeypatch.setitem(globals(), "WAITS", deaf + WAITS)
    with running(specs) as (other, run_id, ended):
        ok(other.dispatch("runs.cancel", run_id=run_id))
    assert ended == ["interrupted"]


def test_one_that_waits_for_no_program_is_not_stopped(s):
    done = s.dispatch("main.program", seconds=0)
    assert ok(done)["code"] == 0 and Program.went_on == [done.run_id]
    assert not programs.waiting(done.run_id) and not programs.cancel(done.run_id)


def test_a_failure_that_came_of_the_stop_is_the_cancel_and_any_other_is_itself():
    nothing = programs.waits_for("R1", lambda: None)
    with pytest.raises(KeyboardInterrupt), programs.call("R1"), nothing:
        assert programs.cancel("R1") and not programs.cancel("R2")
        raise OSError("the pipe is broken")
    with pytest.raises(OSError), programs.call("R1"), programs.waits_for("R1", lambda: None):
        raise OSError("its own")
    assert not programs.waiting("R1")


def test_a_program_that_is_over_at_once_does_not_let_its_call_go_on():
    """`stop` may return only once the program has ended, and its call was let go by then."""
    began, over, went_on = threading.Event(), threading.Event(), []

    def waits() -> None:
        with contextlib.suppress(KeyboardInterrupt), programs.call("R1"):
            with programs.waits_for("R1", stop):
                began.set()
                assert over.wait(WAIT_S)
            went_on.append("R1")

    def stop() -> None:
        over.set()
        thread.join(WAIT_S)

    thread = threading.Thread(target=waits)
    thread.start()
    assert began.wait(WAIT_S) and programs.cancel("R1")
    thread.join(WAIT_S)
    assert went_on == []


def test_a_cancel_between_two_programs_holds_for_the_call():
    """Each task syncs first, so a call has gaps in which it waits for nothing."""
    ended: list[str] = []
    with pytest.raises(KeyboardInterrupt), programs.call("R1"):
        assert not programs.waiting("R1") and programs.cancel("R1") is None  # none so far
        with programs.waits_for("R1", lambda: ended.append("first")):
            pass
        assert programs.waiting("R1") and programs.cancel("R1") is not None
        with programs.waits_for("R1", lambda: ended.append("second")):
            ended.append("it began")
    assert ended == []


def test_a_program_that_goes_on_to_its_end_is_not_cancelled_nor_what_follows_it():
    with programs.call("R1"):
        with programs.waits_for("R1", pytest.fail, keeps="it would be half made."):
            assert not programs.waiting("R1")
            with pytest.raises(programs.CantCancel, match="half made"):
                programs.cancel("R1")
        with pytest.raises(programs.CantCancel):  # the next one would leave it half made too
            programs.cancel("R1")
        with programs.waits_for("R1", lambda: None):
            assert programs.waiting("R1")


def test_a_process_that_ends_ends_every_program_and_starts_no_other():
    """As the console stops: nobody would follow them, and they hold a project's secrets."""
    ended: list[str] = []

    def waits(run_id: str, began: threading.Event, go: threading.Event) -> None:
        stop = threading.Event()

        def end() -> None:
            ended.append(run_id)
            stop.set()

        program = programs.waits_for(run_id, end, "goes on" if run_id == "R2" else None)
        with contextlib.suppress(KeyboardInterrupt), programs.call(run_id), program:
            began.set()
            stop.wait(WAIT_S)
        go.set()

    def between(began: threading.Event, go: threading.Event) -> None:
        with contextlib.suppress(KeyboardInterrupt), programs.call("R3"):
            with programs.waits_for("R3", lambda: None):
                pass
            began.set()
            go.wait(WAIT_S)
            with programs.waits_for("R3", lambda: None):
                ended.append("R3 went on")

    assert not programs.cancel_all()
    go, threads = threading.Event(), []
    for work, *given in ((waits, "R1"), (waits, "R2"), (between,)):
        began = threading.Event()
        threads.append(threading.Thread(target=work, args=(*given, began, go)))
        threads[-1].start()
        assert began.wait(WAIT_S)
    assert programs.cancel_all()
    for thread in threads:
        thread.join(WAIT_S)
        assert not thread.is_alive()
    assert ended == ["R1", "R2"]


class Keeps(Handler):
    """Wait for a program whose end would leave something half changed."""

    name = "main.keeps"
    module = "main"
    safety_tier = "S0"
    began: ClassVar[threading.Event]
    go: ClassVar[threading.Event]

    def on_handle(self, request: Request) -> Outcome:
        with self.context.waits_for(pytest.fail, "it is half made until it ends."):
            self.began.set()
            assert self.go.wait(WAIT_S)
        return Outcome()


def test_a_run_whose_program_goes_on_says_why_and_ends_by_itself(specs):
    Keeps.began, Keeps.go = threading.Event(), threading.Event()
    thread = threading.Thread(target=lambda: _dispatched(specs, "main.keeps"))
    thread.start()
    assert Keeps.began.wait(WAIT_S)
    with Session("acme", opened_by="console", specs=specs) as other:
        run_id = ok(other.read("runs.list", operation="main.keeps"))["runs"][0]["run_id"]
        assert show(other, run_id)["can_cancel"] is False
        e = err(other.dispatch("runs.cancel", run_id=run_id))
        assert (e.code, e.category) == ("NOT_CANCELLABLE", ErrorCategory.CONFLICT)
        assert "it is half made until it ends" in e.message and "ends by itself" in e.hint
        Keeps.go.set()
        thread.join(WAIT_S)
        assert not thread.is_alive() and show(other, run_id)["status"] == "success"


def _dispatched(specs: Sequence[ModuleSpec], operation: str) -> None:
    with Session("acme", opened_by="console", specs=specs) as own:
        ok(own.dispatch(operation))


class Gap(Handler):
    """Wait for a program, then for the test, and make no other wait."""

    name = "main.gap"
    module = "main"
    safety_tier = "S0"
    began: ClassVar[threading.Event]

    def on_handle(self, request: Request) -> Outcome:
        with self.context.waits_for(lambda: None):
            pass
        self.began.set()
        while not programs._CALLS[request.run_id].cancelled:  # until the cancel has come
            threading.Event().wait(0.01)
        return Outcome(report={"done": True})


def test_a_call_that_came_to_its_end_first_is_said_to_have_ended(specs):
    Gap.began = threading.Event()
    thread = threading.Thread(target=lambda: _dispatched(specs, "main.gap"))
    thread.start()
    assert Gap.began.wait(WAIT_S)
    with Session("acme", opened_by="console", specs=specs) as other:
        run_id = ok(other.read("runs.list", operation="main.gap"))["runs"][0]["run_id"]
        got = ok(other.dispatch("runs.cancel", run_id=run_id))
        assert (got["status"], got["stopped"]) == ("success", False)
    thread.join(WAIT_S)
    assert not thread.is_alive()


@pytest.mark.parametrize(
    ("opener", "where"),
    [
        ("console", "in the console"),
        ("cli", "Ctrl-C there"),
        ("notebook", "kernel"),
        ("script", "script"),
    ],
)
def test_a_run_of_another_process_says_where_it_can_be_stopped(s, home, opener, where):
    """Only the process that waits for a program can end it: a terminal's `toft runs cancel` of a
    run of the console's."""
    alive = ProcessIdentity(os.getppid(), start_or_empty(os.getppid()))
    run_id = s.dispatch("main.program", seconds=0).run_id
    with closing(sqlite3.connect(home / "tenants" / "acme" / "catalogs" / "runs.sqlite")) as db, db:
        db.execute(
            "UPDATE runs SET status = 'running', finished_at = NULL, pid = ?, process_started = ?, "
            "opened_by = ? WHERE id = ?",
            (alive.pid, alive.started, opener, run_id),
        )
    e = err(s.dispatch("runs.cancel", run_id=run_id))
    assert e.code == "NOT_A_RUNNING_JOB" and where in e.hint
    assert "runs in another process" in e.message


def test_a_run_that_is_part_of_another_names_that_one(specs):
    with running(specs, "main.holds") as (other, run_id, _):
        child = show(other, run_id)["children"][0]["run_id"]
        e = err(other.dispatch("runs.cancel", run_id=child))
        assert f"is part of run {run_id}" in e.message
        assert f"toft runs cancel {run_id}" in e.hint
        ok(other.dispatch("runs.cancel", run_id=run_id))
