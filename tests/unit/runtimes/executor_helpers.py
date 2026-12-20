"""Shared helpers for the runtime executor's tests (`test_executor`, `test_cursors`).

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
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import toft_echo
from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import (
    BatchMessage,
    Effect,
    ExecutionResult,
    RuntimeResult,
    Status,
    Ticket,
)
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, Outcome, Request
from toft.dispatch.channel import read_frame, write_frame
from toft.dispatch.values import temp_scope, write_value
from toft.runs import MODULE as RUNS
from toft.runs.catalog import RunsConfig
from toft.runtimes import MODULE as RUNTIMES
from toft.runtimes import locks
from toft.storage import envhandlers as real_env
from toft.storage import envs, procs
from toft.storage import handlers as real
from toft.storage.temp_folders import SCOPES
from toft.testing import MemorySecrets
from toft.vault import MODULE as VAULT
from toft.vault.configs import VaultConfig

from .conftest import FakeStorage, fake_storage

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

    def _cursor_hang(self) -> int:
        """Never answers a request, a close included."""
        self._first_batch()
        self._request()
        return self._until_killed()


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
    interpreter, isolated, in the call's temp folder with the clean variables."""

    def __init__(self) -> None:
        self.mode = "serve"
        self.arg: str | None = None  # what the mode needs (FakeProcess.arg)
        self.argv: list[list[str]] = []
        self.started: list[Any] = []
        self.hook: Callable[[], None] | None = None  # runs before each start

    def start(self, argv: list[str], folder: Path) -> Any:
        if self.hook is not None:
            self.hook()
        self.argv.append(argv)
        if self.mode == "real":
            env = envs.spawn_variables(folder)
            proc: Any = procs.start([sys.executable, "-I", *argv], cwd=folder, env=env)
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
            proc = spawns.start(list(p.argv), tenant().temp / SCOPES / p.temp)
            return Outcome(report={"scope": p.scope, "temp": p.temp, "pid": proc.pid}, value=proc)

    spec = fake_storage(state)
    temp_ops = (real.TempCreate, real.TempDiscard, real.TempSweep)
    return dataclasses.replace(spec, handlers=(*spec.handlers, *temp_ops, Spawn))


def faked_names(spec) -> set[str]:
    """The operations a fake storage spec has."""
    return {h.name for h in spec.handlers}


def tenant() -> TenantContext:
    return TenantContext.at(toft_home(), "acme")


@pytest.fixture(name="spawns")
def spawns_fixture() -> Spawns:
    return Spawns()


@pytest.fixture(name="make_exec_d")
def make_exec_d_fixture(storage, checkout, tenant, spawns) -> Iterator[Callable[..., Dispatcher]]:
    """make_exec_d(**configs): a Dispatcher for tenant acme with the real runtimes module (and
    its executor), the fake storage, artifacts, run history, the vault (its secrets in
    memory) and the echo plugin."""
    made: list[Dispatcher] = []
    secrets = MemorySecrets()  # shared by its Dispatchers

    def make(**configs: Any) -> Dispatcher:
        configs.setdefault("vault", VaultConfig(secret_store=secrets))  # never the OS keyring
        disp = Dispatcher(tenant, configs, RUNS.run_store(tenant, RunsConfig()))
        for spec in (executor_storage(storage, spawns), RUNTIMES, ARTIFACTS, RUNS, VAULT):
            disp.register(spec)
        disp.register(toft_echo.MODULE)
        made.append(disp)
        return disp

    yield make
    for disp in made:
        disp.close()


@pytest.fixture(name="d")
def exec_d_fixture(make_exec_d) -> Dispatcher:
    return make_exec_d()


def temps() -> list[str]:
    root = tenant().temp / SCOPES
    return sorted(p.name for p in root.iterdir()) if root.is_dir() else []


def shown(d: Dispatcher, run_id: str) -> dict[str, Any]:
    return dict(d.dispatch("runs.show", run_id=run_id).raise_for_error().report)


def free(name: str = "default") -> None:
    """Nothing holds runtime `name`: a change gets it at once."""
    with locks.for_change(locks.folder(tenant(), name), wait_s=0.1) as gate:
        gate.drain()


def held(name: str = "default") -> bool:
    """Whether a call or an open cursor uses runtime `name`."""
    return locks.folder(tenant(), name).held_uses() > 0


def after() -> None:
    """What every call leaves: its temp scope discarded and the runtime free."""
    assert temps() == []
    assert not held()
    free()
