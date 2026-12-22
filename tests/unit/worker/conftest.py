"""What the worker's tests share: a real worker process started as a runtime starts one (no
TOFT_* variable, its temp variables pointing at the ticket's temp scope), the worker loop run
in this process (`serve_here`), and tickets made by hand, as main would hand them to it.

The worker finds the test plugins (`fixtures/plugins`: probe, broken, wrongspec) through its
PYTHONPATH, and this process through `probe_here`: they are never installed. A test module
cannot import this file, so what both test modules use is a fixture."""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from typing import IO

import pytest

from toft.contracts import Call, RuntimeResult, Ticket
from toft.core.ids import new_id
from toft.dispatch.channel import WorkerChannel
from toft.worker import __main__ as worker_main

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
    goes to a file, `stderr()`. It imports the test plugins, and from the paths in `also`."""

    def __init__(
        self,
        tmp_path: Path,
        args: Sequence[str] = ("-m", "toft.worker"),
        also: Sequence[Path] = (),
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
            env=clean_variables(temp, (PLUGINS, *also)),
            cwd=tmp_path,
        )
        self.timed_out = False  # the timer killed it: no test may count that as its end
        self._timer = threading.Timer(TIMEOUT_S, self._time_out)
        self._timer.start()
        self.channel = WorkerChannel(self.process, runtime=runtime)

    def _time_out(self) -> None:
        self.timed_out = True
        self.process.kill()

    def run(self, ticket: Ticket) -> RuntimeResult:
        self.channel.send_ticket(ticket)
        result = self.channel.receive()
        assert isinstance(result, RuntimeResult)
        return result

    def exit_code(self) -> int:
        """Wait for the worker to exit; its exit code. One still running after `TIMEOUT_S`
        fails the test."""
        return self.process.wait(timeout=TIMEOUT_S)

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
    """`start_worker(args=("-m", "toft.worker"), also=(), runtime=None)`: a worker process,
    closed after the test."""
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
def wait_s() -> int:
    """How long a test waits for a process it started itself before it fails (`TIMEOUT_S`)."""
    return TIMEOUT_S


@pytest.fixture
def keep() -> Call:
    """`probe.keep(name="kept")`: the main-side write the probe's calls defer (probe.table's,
    and a Drip source's with `keep="kept"`)."""
    return Call("probe", "probe.keep", {"name": "kept"})


@pytest.fixture
def probe_here(monkeypatch) -> Iterator[None]:
    """The test plugins importable in this process, for the worker loop run here. The probe is
    forgotten after the test, so no later test imports this copy."""
    monkeypatch.syspath_prepend(str(PLUGINS))
    yield
    sys.modules.pop("toft_probe", None)


class _Kept(io.BytesIO):
    def close(self) -> None:  # the worker closes its end: keep the bytes readable
        self.flush()


@pytest.fixture
def serve_here() -> Callable[[IO[bytes]], tuple[int, bytes]]:
    """`serve_here(channel_in)`: the worker loop (`serve`, without the process set-up) run in
    this process on what `channel_in` holds; its exit code, and every byte it sent."""

    def serve(channel_in: IO[bytes]) -> tuple[int, bytes]:
        out = _Kept()
        return worker_main.serve(channel_in, out), out.getvalue()

    return serve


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
