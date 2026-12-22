"""Shared helpers for the runtime executor's tests (`test_executor`, `test_cursors`); their
fixtures (`spawns`, `make_d`, `d`) are in conftest.py.

Storage is the fake one (conftest.py) with the real temp-scope operations, and an
`env_spawn` that starts a `FakeProcess`: the real worker loop (`serve`) on a thread over OS
pipes, or a worker that misbehaves on purpose. With `Spawns.mode = "real"` it starts the real
`python -m toft.worker` instead (this interpreter, which has the echo plugin), as storage
starts it: through `procs.start`, with the clean variables."""

from __future__ import annotations

import _thread
import contextlib
import dataclasses
import itertools
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa

from toft.contracts import (
    BatchMessage,
    Effect,
    ExecutionResult,
    RuntimeResult,
    Status,
    Ticket,
)
from toft.core import processes
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, Handler, Outcome, Request
from toft.dispatch.channel import read_frame, write_frame
from toft.dispatch.jobs import LOG_FILE
from toft.dispatch.values import temp_scope, write_value
from toft.runtimes import locks
from toft.storage import envhandlers as real_env
from toft.storage import envs, procs
from toft.storage import handlers as real
from toft.storage.temp_folders import SCOPES

from .conftest import FakeStorage, acme, fake_storage, free

_PIDS = itertools.count(90001)
WAIT_S = 60  # the longest a test waits on a thread or a process before it fails


class FakeProcess:
    """A worker process: `mode` runs on a thread over OS pipes, as a real worker would on
    its stdin, stdout and stderr. "serve" is the real worker loop; the others misbehave
    (`arg` is what a mode needs, such as a batch's file name)."""

    def __init__(self, mode: str, arg: str | None = None) -> None:
        self.mode = mode
        self.arg = arg
        self.pid = next(_PIDS)
        self.returncode: int | None = None
        self.killed = threading.Event()
        self.asked = threading.Event()  # a request came after the first batch
        self._done = threading.Event()
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        err_r, err_w = os.pipe()
        self.stdin = os.fdopen(to_w, "wb")
        self.stdout = os.fdopen(from_r, "rb")
        self.stderr = os.fdopen(err_r, "rb")
        self._in = os.fdopen(to_r, "rb")
        self._out = os.fdopen(from_w, "wb")
        self._err = os.fdopen(err_w, "wb")
        threading.Thread(target=self._main, name="fake-worker", daemon=True).start()

    # -- the process handle main sees -------------------------------------------------------

    def wait(self, timeout: float | None = None) -> int:
        if not self._done.wait(timeout):
            raise subprocess.TimeoutExpired("fake worker", timeout or 0)
        assert self.returncode is not None
        return self.returncode

    def poll(self) -> int | None:
        return self.returncode if self._done.is_set() else None

    def kill(self) -> None:
        self.killed.set()
        if self.mode == "serve":  # the real loop ends when its stdin does, as at a kill
            with contextlib.suppress(OSError):
                self.stdin.close()

    @property
    def gone(self) -> bool:
        """Reaped, with main's ends of its pipes closed."""
        streams = (self.stdin, self.stdout, self.stderr)
        return self.poll() is not None and all(s.closed for s in streams)

    # -- the worker -------------------------------------------------------------------------

    def _main(self) -> None:
        code = 1
        try:
            code = getattr(self, f"_{self.mode.replace('-', '_')}")()
        finally:
            for stream in (self._in, self._out, self._err):
                with contextlib.suppress(OSError):
                    stream.close()
            self.returncode = -9 if self.killed.is_set() and self.mode != "serve" else code
            self._done.set()

    def _serve(self) -> int:
        from toft.worker.__main__ import serve

        return serve(self._in, self._out)

    def _ticket(self) -> Ticket:
        _, raw = read_frame(self._in)
        return Ticket.from_bytes(raw)

    def _until_killed(self) -> int:
        self.killed.wait(WAIT_S)
        return -9

    def _request(self) -> None:
        read_frame(self._in)
        self.asked.set()

    def _crash(self) -> int:
        self._ticket()
        self._err.write(b"worker: something broke\n")
        self._err.flush()
        return 3

    def _ctrl_c(self) -> int:
        self._ticket()
        _thread.interrupt_main()  # Ctrl-C in main while it waits for the result
        return self._until_killed()

    def _ctrl_c_record_lost(self) -> int:
        """Ctrl-C, once the jobs' catalog is lost (deleted): the job's end can't be taken."""
        self._ticket()
        folder = toft_home() / "tenants" / "acme" / "catalogs"
        for path in folder.glob("sessions.sqlite*"):
            path.unlink()
        _thread.interrupt_main()
        return self._until_killed()

    def _linger(self) -> int:
        ticket = self._ticket()
        write_frame(self._out, "result", result_of(ticket).to_bytes())
        return self._until_killed()  # never exits, never closes its stdout

    def _garbage(self) -> int:
        self._ticket()
        self._out.write(b"this is not a frame at all")
        self._out.flush()
        return self._until_killed()

    def _rows(self) -> int:
        ticket = self._ticket()
        write_frame(self._out, "result", result_of(ticket, report={"items": ROWS}).to_bytes())
        return 0

    def _own_keys(self) -> int:
        ticket = self._ticket()
        write_frame(self._out, "result", result_of(ticket, report=OWN_KEYS).to_bytes())
        return 0

    def _batch_for_one_shot(self) -> int:
        """Answers a one-shot ticket with a batch, which only a cursor sends."""
        self._ticket()
        write_frame(self._out, "batch", BatchMessage(rows=0, value_file=None, done=True).to_bytes())
        return 0

    # -- a cursor's worker ------------------------------------------------------------------

    def _first_batch(self, name: str | None = None) -> Ticket:
        """Read the ticket and send a first batch of two rows (`name`: the file it names)."""
        ticket = self._ticket()
        written = write_value(pa.table({"id": [0, 1]}), temp_scope(ticket.temp, writable=True))
        message = BatchMessage(rows=2, value_file=written if name is None else name, done=False)
        write_frame(self._out, "batch", message.to_bytes())
        return ticket

    def _cursor_crash(self) -> int:
        """Dies on the request for the second batch."""
        self._first_batch()
        self._request()
        self._err.write(b"worker: something broke mid-cursor\n")
        self._err.flush()
        return 3

    def _cursor_ctrl_c(self) -> int:
        """Ctrl-C in main while it waits for the second batch."""
        self._first_batch()
        self._request()
        _thread.interrupt_main()
        return self._until_killed()

    def _cursor_bad_batch(self) -> int:
        """A first batch whose file name (`arg`) is not a plain name in the temp scope; it
        answers the close that follows with its result and the effects its ticket allows."""
        ticket = self._first_batch(self.arg)
        self._request()
        write_frame(self._out, "result", with_effects(result_of(ticket), ticket).to_bytes())
        return 0

    def _cursor_bad_second_batch(self) -> int:
        """A good first batch, then one whose file name (`arg`) is not a plain name in the
        temp scope; the close that follows is answered as `_cursor_bad_batch` does."""
        ticket = self._first_batch()
        self._request()
        message = BatchMessage(rows=2, value_file=self.arg, done=False)
        write_frame(self._out, "batch", message.to_bytes())
        self._request()
        write_frame(self._out, "result", with_effects(result_of(ticket), ticket).to_bytes())
        return 0

    def _cursor_result_on_request(self) -> int:
        """Answers the request for its second batch with its final result and the effects its
        ticket allows, as a worker that could not send that batch does."""
        ticket = self._first_batch()
        self._request()
        write_frame(self._out, "result", with_effects(result_of(ticket), ticket).to_bytes())
        return 0

    def _cursor_batch_on_close(self) -> int:
        """Answers the close with a batch where its final result is due."""
        self._first_batch()
        self._request()
        write_frame(self._out, "batch", BatchMessage(rows=0, value_file=None, done=True).to_bytes())
        return 0

    def _cursor_wrong_result(self) -> int:
        """Answers the close with `arg`: "ticket", a final result for another ticket, or
        "call", one for this ticket that names another call; effects and all."""
        ticket = self._first_batch()
        self._request()
        result = with_effects(result_of(ticket), ticket)
        if self.arg == "ticket":
            result = dataclasses.replace(result, ticket_id="other")
        else:
            other = dataclasses.replace(result.outcome, run_id="other")
            result = dataclasses.replace(result, outcome=other)
        write_frame(self._out, "result", result.to_bytes())
        return 0

    def _cursor_hang(self) -> int:
        """Never answers a request, a close included."""
        self._first_batch()
        self._request()
        return self._until_killed()

    def _cursor_slow_close(self) -> int:
        """Takes `arg` seconds to close its source, then answers the close with its result
        and the effects its ticket allows (unless it is killed first)."""
        ticket = self._first_batch()
        self._request()
        if self.killed.wait(float(self.arg or 0)):
            return -9
        write_frame(self._out, "result", with_effects(result_of(ticket), ticket).to_bytes())
        return 0

    # -- a one-shot worker whose value main cannot read ------------------------------------

    def _bad_value(self) -> int:
        """A result whose value file (`arg`) main cannot read, with the effects its ticket
        allows."""
        ticket = self._ticket()
        result = dataclasses.replace(with_effects(result_of(ticket), ticket), value_file=self.arg)
        write_frame(self._out, "result", result.to_bytes())
        return 0


ROWS = [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]
OWN_KEYS = {"text": "hi", "runtime": "theirs", "installed": 7, "ticket_id": None}


def with_effects(result: RuntimeResult, ticket: Ticket) -> RuntimeResult:
    """`result` asking main for one effect under each deferred grant of its ticket."""
    effects = tuple(Effect(call=g.call) for g in ticket.deferred)
    return dataclasses.replace(result, effects=effects)


def result_of(ticket: Ticket, report: dict | None = None) -> RuntimeResult:
    report = {"text": "hi"} if report is None else report
    ran = ExecutionResult(
        run_id=ticket.run_id, operation=ticket.operation, status=Status.SUCCESS, report=report
    )
    return RuntimeResult(ticket_id=ticket.ticket_id, outcome=ran)


class Spawns:
    """What the fake env_spawn starts: a FakeProcess in `mode`, or with "real" this
    interpreter, isolated, in the call's temp folder with the clean variables (`arg`: the
    Python code it runs instead of the worker). `argv` is each argv env_spawn was asked to
    start after the runtime's Python."""

    def __init__(self) -> None:
        self.mode = "serve"
        self.arg: str | None = None  # what the mode needs (FakeProcess.arg)
        self.argv: list[list[str]] = []
        self.jobs: list[bool] = []  # whether each was started as a job's worker
        self.started: list[Any] = []
        self.hook: Callable[[], None] | None = None  # runs before each start
        self.answer = "process"  # what env_spawn answers: "process", or "none" (no process)
        self.ends_with_main = False  # what it says of a job's worker: it ends with main anyway

    def start(self, argv: list[str], folder: Path, *, outlives_main: bool = False) -> Any:
        if self.hook is not None:
            self.hook()
        self.argv.append(argv)
        self.jobs.append(outlives_main)
        if self.mode == "real":  # with `arg`, that Python code instead of the worker
            env = envs.spawn_variables(folder)
            run = argv if self.arg is None else ["-c", self.arg]
            log = folder / LOG_FILE if outlives_main else None
            proc: Any = procs.start(
                [sys.executable, "-I", *run],
                cwd=folder,
                env=env,
                log=log,
                outlive_main=outlives_main,
            )
        else:
            proc = FakeProcess(self.mode, self.arg)
        self.started.append(proc)
        return proc


def executor_storage(state: FakeStorage, spawns: Spawns):
    """The fake storage, with the real temp-scope operations and a fake env_spawn."""

    class Spawn(Handler):
        name = "storage.env_spawn"
        module = "storage"
        params_cls = real_env.EnvSpawnParams
        safety_tier = "S0"
        hidden = True

        def on_handle(self, request: Request) -> Outcome:
            p = request.params
            state.calls.append((self.name, request.caller, {"scope": p.scope, "argv": p.argv}))
            if self.name in state.fail:
                raise state.fail[self.name]
            if spawns.answer == "none":
                return Outcome(report={"scope": p.scope, "temp": p.temp})
            home = self.context.tenant.temp_home or self.context.tenant
            folder = home.temp / SCOPES / p.temp
            proc = spawns.start(list(p.argv), folder, outlives_main=p.outlives_main)
            report = {"scope": p.scope, "temp": p.temp, "pid": proc.pid}
            ends = spawns.ends_with_main or not p.outlives_main
            started = processes.start_or_empty(proc.pid)
            report.update(started=started, job_object=None, ends_with_main=ends)
            if isinstance(proc, procs.RuntimeProcess):
                report.update(
                    job_object=proc.identity().job_object,
                    ends_with_main=ends or proc.ends_with_main,
                )
            return Outcome(report=report, value=proc)

    spec = fake_storage(state)
    temp_ops = (real.TempCreate, real.TempDiscard, real.TempSweep, real.TempTakeOver)
    return dataclasses.replace(spec, handlers=(*spec.handlers, *temp_ops, Spawn))


def faked_names(spec) -> set[str]:
    """The operations a fake storage spec has."""
    return {h.name for h in spec.handlers}


def temps() -> list[str]:
    root = acme().temp / SCOPES
    return sorted(p.name for p in root.iterdir()) if root.is_dir() else []


def shown(d: Dispatcher, run_id: str) -> dict[str, Any]:
    return dict(d.dispatch("runs.show", run_id=run_id).raise_for_error().report)


def held(name: str = "default") -> bool:
    """Whether a call or an open cursor uses runtime `name`."""
    return locks.folder(acme(), name).held_uses() > 0


def after() -> None:
    """What every call leaves: its temp scope discarded and the runtime free."""
    assert temps() == []
    assert not held()
    free()
