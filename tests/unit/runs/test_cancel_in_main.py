"""`runs.cancel` of a call that this process runs in main and that waits for a program (ticket 50):
another session of the same process, as the console's pages have, ends the program, and the run is
recorded cancelled, as Ctrl-C in a terminal leaves it."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from queue import Queue
from typing import ClassVar

import pytest

from toft import modules
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, programs
from toft.session import Session
from toft.storage import procs
from toft.storage.projects import spawn_hiding

from .conftest import PROBE, err, ok, show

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


@pytest.fixture(autouse=True)
def program(home, monkeypatch) -> None:
    spec = ModuleSpec("main", ModuleConfig, (Program, Holds))
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, PROBE, spec), raising=False)
    Program.starts, Program.began, Program.went_on = (), Queue(), []


@contextmanager
def running(operation: str = "main.program") -> Iterator[tuple[Session, str, list[str]]]:
    """A call in a session of its own, waiting for its program, and another session."""
    ended: list[str] = []

    def run() -> None:
        with Session("acme", opened_by="console") as own:
            try:
                own.dispatch(operation)
            except KeyboardInterrupt:
                ended.append("interrupted")

    thread = threading.Thread(target=run)
    thread.start()
    Program.began.get(timeout=WAIT_S)
    with Session("acme", opened_by="console") as other:
        run_id = ok(other.read("runs.list", operation=operation))["runs"][0]["run_id"]
        while "up" not in (ok(other.read("runs.log", run_id=run_id))["log"] or ""):
            assert thread.is_alive()
        yield other, run_id, ended
        thread.join(WAIT_S)
    assert not thread.is_alive()


@pytest.mark.parametrize("operation", ["main.program", "main.holds"])
def test_the_program_ends_and_the_run_is_recorded_cancelled(operation):
    with running(operation) as (other, run_id, ended):
        assert show(other, run_id)["can_cancel"] is True
        got = ok(other.dispatch("runs.cancel", run_id=run_id))
        assert (got["run_id"], got["status"], got["ticket_id"]) == (run_id, "cancelled", None)
    assert ended == ["interrupted"] and Program.went_on == []
    with Session("acme") as after:
        shown = show(after, run_id)
        assert shown["status"] == "cancelled" and shown["can_cancel"] is False
        assert ok(after.read("runs.log", run_id=run_id))["log"] == "up\n"
        assert err(after.dispatch("runs.cancel", run_id=run_id)).code == "NOT_A_RUNNING_JOB"


def test_what_the_program_started_ends_with_it():
    """Else the call goes on: what is left holds the pipe that toft reads the output from."""
    Program.starts = (STARTS,)
    with running() as (other, run_id, ended):
        ok(other.dispatch("runs.cancel", run_id=run_id))
    assert ended == ["interrupted"] and Program.went_on == []


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no signal to ask with")
def test_one_that_does_not_end_when_asked_is_ended(monkeypatch):
    monkeypatch.setattr(procs, "STOPS_WITHIN_S", 0.2)
    deaf = "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
    Program.starts = (deaf + STARTS,)
    monkeypatch.setitem(globals(), "WAITS", deaf + WAITS)
    with running() as (other, run_id, ended):
        ok(other.dispatch("runs.cancel", run_id=run_id))
    assert ended == ["interrupted"]


def test_one_that_waits_for_no_program_is_not_stopped(s):
    done = s.dispatch("main.program", seconds=0)
    assert ok(done)["code"] == 0 and Program.went_on == [done.run_id]
    assert not programs.waiting(done.run_id) and not programs.cancel(done.run_id)


def test_a_failure_that_came_of_the_stop_is_the_cancel_and_any_other_is_itself():
    with pytest.raises(KeyboardInterrupt), programs.waits_for("R1", lambda: None):
        assert programs.cancel("R1") and not programs.cancel("R2")
        raise OSError("the pipe is broken")
    with pytest.raises(OSError), programs.waits_for("R1", lambda: None):
        raise OSError("its own")
    assert not programs.waiting("R1")
