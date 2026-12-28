"""A kernel that dies with a job running, for the tests of what the next session does with it.

`session` is a whole `toft.session.Session` over the real modules, storage and its catalog
included, whose runtimes are never built: storage's `env_*` operations are the fakes of
conftest.py, and `env_spawn` starts the real worker with this interpreter
(`executor_helpers.Spawns`). `Kernel` is another process with such a session, in the middle
of one call; killing it is what a restarted kernel, or a killed terminal, is."""

from __future__ import annotations

import dataclasses
import functools
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import toft_echo
from toft.artifacts.changes import Link
from toft.core.catalog import Catalog
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import ModuleSpec, Request, calls, channel
from toft.dispatch.channel import write_frame
from toft.dispatch.progress import read_progress
from toft.modules import MODULES
from toft.runtimes.catalog import RuntimeCatalog
from toft.session import Session
from toft.sessions.catalog import SessionsCatalog
from toft.sessions.jobs import JobEffectsApplied, JobEnded, JobTold
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.handlers import RecordRun

from ..conftest import started_by
from .conftest import Defined, FakeStorage, acme
from .executor_helpers import WAIT_S, Spawns, executor_storage

REPO = Path(__file__).resolve().parents[3]


class _Built(FakeStorage):
    """The fake `env_*` operations beside real storage: each runtime real storage made is a
    built one, and one that another session filled holds what the runtimes catalog says."""

    def runtime(self, scope: str) -> Defined:
        if scope not in self.defs:
            self.defs[scope] = self._as_left(scope)
        return self.defs[scope]

    def _as_left(self, scope: str) -> Defined:
        catalog = RuntimeCatalog.existing(acme())
        if catalog is None:
            return Defined()
        with catalog:
            row = catalog.get(scope.removeprefix("runtimes/"))
        if row is None:
            return Defined()
        return Defined(list(row.features), list(row.packages), None, row.built_at)


def specs(worker: str | None = None) -> tuple[ModuleSpec, ...]:
    """Every module main registers and echo, storage with its runtimes faked. `worker`: the
    Python code a worker runs instead of toft's own."""
    spawns = Spawns()
    spawns.mode, spawns.arg = "real", worker
    fakes = executor_storage(_Built(), spawns).handlers
    envs = {h.name: h for h in fakes if h.name.startswith("storage.env_")}

    def faked(spec: ModuleSpec) -> ModuleSpec:
        if spec.name != "storage":
            return spec
        real = tuple(h for h in spec.handlers if h.name not in envs)
        return dataclasses.replace(spec, handlers=(*real, *envs.values()))

    return (*map(faked, MODULES), toft_echo.MODULE)


def session(
    tenant: str = "acme",
    environment: str | None = None,
    *,
    worker: str | None = None,
    modules: tuple[ModuleSpec, ...] | None = None,
    **options: Any,
) -> Session:
    """`modules`: those of another session (`specs`), so that this one finds what that one
    installed in its runtimes."""
    configs = {"vault": VaultConfig(secret_store=MemorySecrets()), **options.pop("configs", {})}
    return Session(tenant, environment, configs=configs, specs=modules or specs(worker), **options)


_KERNEL = """
import contextlib, json, sys
sys.path.insert(0, sys.argv[1])
from tests.unit.runtimes.kernels import halt_at, session, wrote_once
from toft.testing import ctrl_c
call = json.loads(sys.argv[2])
tenant, environment, operation, params, halts, worker, pressed, reads_personal = call
halt_at(halts)
s = session(tenant, environment, worker=worker)
level = s.personal if reads_personal else s
with ctrl_c(wrote_once) if pressed else contextlib.nullcontext():
    result = level.dispatch(operation, **params)
    print(json.dumps([result.status.value, [e.code for e in result.errors]]), flush=True)
"""

# a worker whose start takes as long as a test wants, as under a virus scanner: it is toft's own
# once a file named `begin` is in its temp scope
SLOW_WORKER = """
import pathlib, runpy, sys, time
while not pathlib.Path("begin").exists():
    time.sleep(0.02)
sys.argv[1:] = []
runpy.run_module("toft.worker", run_name="__main__")
"""

# one that ran its job, and keeps its result once a file named `begin` is in its temp scope
HELD_WORKER = """
import pathlib, runpy, sys, time
from toft.dispatch import jobs
keep = jobs.write_result
def held(temp, payload):
    while not pathlib.Path("begin").exists():
        time.sleep(0.02)
    keep(temp, payload)
jobs.write_result = held
sys.argv[1:] = []
runpy.run_module("toft.worker", run_name="__main__")
"""


def halt_at(step: str | None) -> None:
    """This process goes no further than `step`, and says "halted" there. Of starting a worker:
    `unrecorded` (the worker runs, its job has no grant record yet), `unsent` (its ticket is
    still to be sent), `half` (half of the ticket is) or `unread` (the worker wrote its cursor's
    first batch, which is still to be read). Of telling how its job ended: a step of `TELLING`. What
    it is then, main killed there or only slow, is the test's to say. None: it never halts."""

    def halt(*_: Any, **__: Any) -> None:
        print("halted", flush=True)
        time.sleep(600)

    def half(stream: Any, kind: Any, payload: bytes) -> None:
        whole = io.BytesIO()
        write_frame(whole, kind, payload)
        stream.write(whole.getvalue()[: len(whole.getvalue()) // 2])
        stream.flush()
        halt()

    if step == "unrecorded":
        SessionsCatalog.job_started = halt  # type: ignore[method-assign, assignment]
    elif step == "unread":
        calls.read_value = halt  # type: ignore[assignment]
    elif step in TELLING:
        owner, name, after = TELLING[step]
        real = getattr(owner, name)

        def at_the_end(*args: Any, **kwargs: Any) -> Any:
            told = isinstance(args[-1], Request) and vars(args[-1].params).get("status")
            if told == "running":  # `RecordRun` is told that a run begins, too
                return real(*args, **kwargs)
            if after:
                real(*args, **kwargs)
            return halt()

        setattr(owner, name, at_the_end)
    elif step is not None:
        channel.write_frame = {"unsent": halt, "half": half}[step]


# Each step from a job's end to where all that keeps how it ended was told: what does it, and
# whether main is to halt after it or before it
TELLING: dict[str, tuple[Any, str, bool]] = {
    "taken": (JobEnded, "on_handle", True),
    "effect done": (JobEffectsApplied, "on_handle", False),
    "effect kept": (JobEffectsApplied, "on_handle", True),
    "untold": (RecordRun, "on_handle", False),
    "indexed": (PipelineCatalog, "end_run", True),
    "unlinked": (Link, "on_handle", False),
    "linked": (RecordRun, "on_handle", True),
    "all told": (JobTold, "on_handle", False),
    "marked": (JobTold, "on_handle", True),
}


def wrote_once() -> bool:
    """Whether a job that runs says that its first write is done, and is in its next step."""
    try:
        with SessionsCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as catalog:
            folders = [job.temp_folder for job in catalog.running_jobs()]
    except HandlerError:  # its session is writing there: asked again
        return False
    return any(len((read_progress(f) or {}).get("steps", ())) == 2 for f in folders)


class Kernel:
    """A process with a session in `tenant`, running `operation`; with `halts` no further than
    a step of its worker's start or of telling its end (`halt_at`), with `worker` that code as its
    worker, with `pressed` stopped by Ctrl-C after the job's first write, and with
    `reads_personal` a call through `s.personal`. `watch` (the `process_watch` fixture) ends it,
    and the workers it is asked for (`workers`), if the test fails first."""

    def __init__(
        self,
        watch: Callable[[int], Any],
        operation: str,
        *,
        tenant: str = "acme",
        environment: str | None = None,
        halts: str | None = None,
        worker: str | None = None,
        pressed: bool = False,
        reads_personal: bool = False,
        **params: Any,
    ) -> None:
        how: Sequence[Any] = (halts, worker, pressed, reads_personal)
        call: Sequence[Any] = (tenant, environment, operation, params, *how)
        self._process = subprocess.Popen(
            [sys.executable, "-c", _KERNEL, str(REPO), json.dumps(call)],
            env=dict(os.environ),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._watch = watch
        watch(self._process.pid)

    def workers(self) -> list[Any]:
        """The processes it started, watched, once it halts (`halts`): on Windows a venv's
        Python is two, a launcher and the real one, the kernel's own too."""
        assert self._process.stdout is not None
        with _ended_late(self._process) as late:
            said = self._process.stdout.readline()
        assert said == "halted\n", "".join((*late, said, *self._rest()))
        return [self._watch(pid) for pid in started_by(self._process.pid)]

    @property
    def said(self) -> str | None:
        """What it said of its call, or its error, once it is gone; None while it runs."""
        return None if self._process.poll() is None else "".join(self._rest())

    def kill(self) -> None:
        self._process.kill()
        self._rest()

    def _rest(self) -> tuple[str, str]:
        """What it said that was not read yet, once it is gone."""
        return self._process.communicate(timeout=WAIT_S)


@contextmanager
def _ended_late(process: subprocess.Popen[str]) -> Iterator[list[str]]:
    """End `process` when the block still waits for what it says after `WAIT_S`, so that no test
    waits for ever. Gives what to say of that: nothing while it is in time."""
    said: list[str] = []

    def end() -> None:
        said.append(f"it was ended after {WAIT_S} s: ")
        process.kill()

    late = threading.Timer(WAIT_S, end)
    late.start()
    try:
        yield said
    finally:
        late.cancel()


_COLLECTOR = """
import os, sys
sys.path.insert(0, sys.argv[1])
import pytest
from tests.unit.runtimes.kernels import session
from toft.testing import on_each_move
on_each_move(pytest.MonkeyPatch(), lambda _, name: name == sys.argv[2] and os._exit(9))
session()
"""


def collector_killed_before(name: str, watch: Callable[[int], Any]) -> None:
    """A session in another process that opens, finishing the jobs left to it, and dies there
    just before it moves file `name` into place."""
    argv = [sys.executable, "-c", _COLLECTOR, str(REPO), name]
    collector = subprocess.Popen(argv, stderr=subprocess.PIPE, text=True)
    watch(collector.pid)
    with _ended_late(collector) as late:
        _, said = collector.communicate()
    assert collector.returncode == 9, "".join((*late, said))


class Died(BaseException):
    """What a step of a process that is gone raises (`dying`)."""


@contextmanager
def dying(at: int) -> Iterator[list[str]]:
    """Every change this process makes on disk or in a catalog is a step; before step `at` it
    dies: that step and each later one fails, so nothing changes any more, as after a kill.
    Gives the steps so far. A lock file is no step: the system frees a killed process's
    locks."""

    def before(steps: list[str], change: Callable[[], Any]) -> Any:
        if len(steps) >= at:
            raise Died
        return change()

    with _each_step(before) as steps:
        yield steps


@contextmanager
def stopped(at: int) -> Iterator[list[str]]:
    """As `dying`, but Ctrl-C right after step `at`: the process goes on, and cleans up."""

    def after(steps: list[str], change: Callable[[], Any]) -> Any:
        done = change()
        if len(steps) == at:
            raise KeyboardInterrupt
        return done

    with _each_step(after) as steps:
        yield steps


@contextmanager
def pressed(at: int, times: int = 3) -> Iterator[list[str]]:
    """As `stopped`, but with the signal itself, so that it waits where toft has it wait; and
    pressed again after each of the next steps, `times` in all: those of the clean-up."""

    def after(steps: list[str], change: Callable[[], Any]) -> Any:
        done = change()
        if at <= len(steps) < at + times:
            signal.raise_signal(signal.SIGINT)
        return done

    with _each_step(after) as steps:
        yield steps


@contextmanager
def _each_step(take: Callable[[list[str], Callable[[], Any]], Any]) -> Iterator[list[str]]:
    steps: list[str] = []

    def step(what: str, change: Callable[[], Any]) -> Any:
        steps.append(what)
        return take(steps, change)

    def wrapped(real: Callable[..., Any], name: str) -> Callable[..., Any]:
        def call(path: Any, *args: Any, **kwargs: Any) -> Any:
            change = functools.partial(real, path, *args, **kwargs)
            return change() if str(path).endswith(".lock") else step(name, change)

        return call

    def execute(self: Catalog, sql: str, *args: Any, **kwargs: Any) -> Any:
        change = functools.partial(ran, self, sql, *args, **kwargs)
        words = sql.split()
        written = words[0] in ("INSERT", "UPDATE", "DELETE")
        return step(" ".join(words[:3]), change) if written else change()

    ran = Catalog.execute
    with pytest.MonkeyPatch.context() as patched:
        for name in ("rename", "replace", "link", "unlink", "remove", "rmdir"):
            patched.setattr(os, name, wrapped(getattr(os, name), name))
        patched.setattr(Catalog, "execute", execute)
        yield steps
