"""What the worker's tests share: a real worker process started as a runtime starts one (no
TOFT_* variable, its temp variables pointing at the ticket's temp scope), and tickets made by
hand, as main would hand them to it.

The worker finds the test plugins (`fixtures/plugins`: probe, broken, wrongspec) through its
PYTHONPATH: they are never installed."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

import pytest

from toft.contracts import RuntimeResult, Ticket
from toft.core.ids import new_id
from toft.dispatch.channel import WorkerChannel

FIXTURES = Path(__file__).parent / "fixtures"
PLUGINS = FIXTURES / "plugins"
TIMEOUT_S = 120  # a hung worker is killed, so the test fails instead of hanging


def clean_variables(temp: Path, paths: Sequence[Path] = ()) -> dict[str, str]:
    """The variables a runtime starts the worker with: no TOFT_*, the temp variables at the
    ticket's temp scope, and `paths` (the test plugins) to import from."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TOFT_")}
    env.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
    env.pop("PYTHONPATH", None)
    if paths:
        env["PYTHONPATH"] = os.pathsep.join(str(p) for p in paths)
    return env


class Worker:
    """A worker started as a runtime starts one, with main's end of its channel. Its stderr
    goes to a file, `stderr()`."""

    def __init__(
        self,
        tmp_path: Path,
        args: Sequence[str] = ("-m", "toft.worker"),
        paths: Sequence[Path] = (PLUGINS,),
        runtime: str | None = None,
    ) -> None:
        temp = tmp_path / "temp"
        temp.mkdir(exist_ok=True)
        self.err_path = tmp_path / "worker.err"
        self._err = self.err_path.open("wb")
        self.process = subprocess.Popen(
            [sys.executable, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._err,
            env=clean_variables(temp, paths),
            cwd=tmp_path,
        )
        self._timer = threading.Timer(TIMEOUT_S, self.process.kill)
        self._timer.start()
        self.channel = WorkerChannel(self.process, runtime=runtime)

    def run(self, ticket: Ticket) -> RuntimeResult:
        self.channel.send_ticket(ticket)
        result = self.channel.receive()
        assert isinstance(result, RuntimeResult)
        return result

    def stderr(self) -> str:
        if not self._err.closed:
            self._err.flush()
        return self.err_path.read_text(encoding="utf-8", errors="replace")

    def close(self) -> None:
        self._timer.cancel()
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        for stream in (self.process.stdin, self.process.stdout):
            if stream is not None:
                with contextlib.suppress(OSError):  # the worker is gone: a broken pipe
                    stream.close()
        self._err.close()


@pytest.fixture
def start_worker(tmp_path) -> Iterator[Callable[..., Worker]]:
    """`start_worker(args=("-m", "toft.worker"), paths=(PLUGINS,), runtime=None)`: a worker
    process, closed after the test."""
    started: list[Worker] = []

    def start(**kwargs) -> Worker:
        worker = Worker(tmp_path, **kwargs)
        started.append(worker)
        return worker

    yield start
    for worker in started:
        worker.close()


@pytest.fixture
def worker(start_worker) -> Worker:
    return start_worker()


@pytest.fixture
def runtime_variables(tmp_path) -> dict[str, str]:
    """The variables a runtime starts a worker with (`clean_variables`, the test plugins on
    PYTHONPATH), for a test that starts its own process (a stand-in for main)."""
    temp = tmp_path / "temp"
    temp.mkdir(exist_ok=True)
    return clean_variables(temp, (PLUGINS,))


@pytest.fixture
def make_ticket(tmp_path) -> Callable[..., Ticket]:
    """`make_ticket(operation="echo.say", params=None, **changes)`: a ticket made by hand, as
    main hands one to a runtime: tenant `t`, its temp scope the test's `temp/`, toft's own
    version, and `params` `{"text": "hi"}` unless given."""

    def make(operation: str = "echo.say", params: dict | None = None, **changes) -> Ticket:
        temp = tmp_path / "temp"
        temp.mkdir(exist_ok=True)
        fields = {
            "ticket_id": new_id(),
            "toft_version": version("toft"),
            "tenant": "t",
            "run_id": new_id(),
            "operation": operation,
            "params": {"text": "hi"} if params is None else params,
            "features": (operation.split(".")[0],),
            "temp": str(temp),
            "planned_at": datetime.now().astimezone(),
        }
        return Ticket(**{**fields, **changes})

    return make
