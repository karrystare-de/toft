"""A kernel that dies with a job running, for the tests of what the next session does with it.

`session` is a whole `toft.session.Session` over the real modules, storage and its catalog
included, whose runtimes are never built: storage's `env_*` operations are the fakes of
conftest.py, and `env_spawn` starts the real worker with this interpreter
(`executor_helpers.Spawns`). `Kernel` is another process with such a session, in the middle
of one call; killing it is what a restarted kernel, or a killed terminal, is."""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import toft_echo
from toft.core.catalog import Catalog
from toft.dispatch import ModuleSpec
from toft.modules import MODULES
from toft.session import Session
from toft.testing import MemorySecrets
from toft.vault.configs import VaultConfig

from .conftest import Defined, FakeStorage
from .executor_helpers import Spawns, executor_storage

REPO = Path(__file__).resolve().parents[3]


class _Built(FakeStorage):
    """The fake `env_*` operations beside real storage: each runtime real storage made is a
    built one."""

    def runtime(self, scope: str) -> Defined:
        return self.defs.setdefault(scope, Defined())


def specs() -> tuple[ModuleSpec, ...]:
    """Every module main registers and echo, storage with its runtimes faked."""
    spawns = Spawns()
    spawns.mode = "real"
    fakes = executor_storage(_Built(), spawns).handlers
    envs = {h.name: h for h in fakes if h.name.startswith("storage.env_")}

    def faked(spec: ModuleSpec) -> ModuleSpec:
        if spec.name != "storage":
            return spec
        real = tuple(h for h in spec.handlers if h.name not in envs)
        return dataclasses.replace(spec, handlers=(*real, *envs.values()))

    return (*map(faked, MODULES), toft_echo.MODULE)


def session(tenant: str = "acme", environment: str | None = None, **options: Any) -> Session:
    configs = {"vault": VaultConfig(secret_store=MemorySecrets())}
    return Session(tenant, environment, configs=configs, specs=specs(), **options)


_KERNEL = """
import json, sys
sys.path.insert(0, sys.argv[1])
from tests.unit.runtimes.kernels import session
tenant, environment, operation, params = json.loads(sys.argv[2])
result = session(tenant, environment).dispatch(operation, **params)
print(json.dumps([result.status.value, [e.code for e in result.errors]]), flush=True)
"""


class Kernel:
    """A process with a session in `tenant`, running `operation`. `watch` (the `process_watch`
    fixture) ends it if the test fails first."""

    def __init__(
        self,
        watch: Callable[[int], Any],
        operation: str,
        *,
        tenant: str = "acme",
        environment: str | None = None,
        **params: Any,
    ) -> None:
        call: Sequence[Any] = (tenant, environment, operation, params)
        self._process = subprocess.Popen(
            [sys.executable, "-c", _KERNEL, str(REPO), json.dumps(call)],
            env=dict(os.environ),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        watch(self._process.pid)

    @property
    def said(self) -> str | None:
        """What it said of its call, or its error, once it is gone; None while it runs."""
        return None if self._process.poll() is None else "".join(self._process.communicate())

    def kill(self) -> None:
        self._process.kill()
        self._process.communicate()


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
    _, said = collector.communicate()
    assert collector.returncode == 9, said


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
