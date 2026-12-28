"""A real debugpy under `storage.debug`: it waits for VS Code on 127.0.0.1, at the project's
own port, and on no other address of the machine. Run it with `uv run pytest -m e2e`;
debugpy and psutil come from the dev group."""

from __future__ import annotations

import contextlib
import os
import queue
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import projects
from toft.storage.catalog import StorageCatalog
from toft.tenants import MODULE as TENANTS

pytestmark = pytest.mark.e2e

WAIT = 60  # seconds for debugpy to say it listens
LISTENING = "Adapter is accepting incoming client connections on"  # debugpy's log line
SYNC_STEPS = ("sync", "pip")  # toft's own sync: nothing to do here


@dataclass
class RealDebugpy:
    """The debug run's `python -m debugpy ...` run with this Python's debugpy, logging to
    stderr: each line goes to `lines`, so the test waits for the one saying it listens.
    toft's own sync does nothing."""

    process: subprocess.Popen[str] | None = None
    lines: queue.Queue[str] = field(default_factory=queue.Queue)

    def __call__(
        self, argv, *, cwd, env, hide=(), tail=None, stdout=None, waits_for=None, show=None
    ) -> int:
        if argv[1] in SYNC_STEPS:
            return 0
        words = argv[argv.index("--") + 1 :]
        assert words[:3] == ["python", "-m", "debugpy"], argv
        self.process = subprocess.Popen(
            [sys.executable, "-m", "debugpy", "--log-to-stderr", *words[3:]],
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert self.process.stderr is not None
        for line in self.process.stderr:
            self.lines.put(line)
        return self.process.wait()

    def said_listening(self) -> str:
        """debugpy's line saying where it waits for a client; fails after WAIT seconds."""
        deadline = time.monotonic() + WAIT
        while True:
            try:
                line = self.lines.get(timeout=max(deadline - time.monotonic(), 0))
            except queue.Empty:
                pytest.fail(f"debugpy did not say it listens within {WAIT} seconds")
            if LISTENING in line:
                return line


@pytest.fixture
def d(monkeypatch, tmp_path) -> Iterator[Dispatcher]:
    """Tenant acme with storage; uv a stand-in that never runs."""
    uv = tmp_path / "uv-bin" / ("uv.exe" if os.name == "nt" else "uv")
    uv.parent.mkdir()
    uv.write_bytes(b"")
    monkeypatch.setattr(projects, "find_uv", lambda: str(uv))
    with Dispatcher(None, {}, NullRunStore()) as tenants:
        tenants.register(TENANTS)
        assert tenants.dispatch("tenant.create", name="acme").ok
    with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as opened:
        opened.register(STORAGE)
        opened.register(ARTIFACTS)
        yield opened


@pytest.fixture
def debugpy(monkeypatch) -> RealDebugpy:
    real = RealDebugpy()
    monkeypatch.setattr(projects, "spawn", real)
    return real


def listening_on(port: int) -> list[str]:
    """The addresses anything on this machine listens on at `port`."""
    import psutil

    return [
        c.laddr.ip
        for c in psutil.net_connections(kind="inet")
        if c.status == psutil.CONN_LISTEN and c.laddr.port == port
    ]


def answers(address: str, port: int) -> bool:
    """Whether something accepts a connection at `address`:`port`."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(2)
        return probe.connect_ex((address, port)) == 0


def other_addresses() -> list[str]:
    """This machine's IPv4 addresses but loopback's: its name's, and the one its traffic
    leaves from (a UDP socket connected to TEST-NET sends nothing)."""
    found: set[str] = set()
    with contextlib.suppress(OSError):
        found |= {
            info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        }
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe, contextlib.suppress(OSError):
        probe.connect(("192.0.2.1", 9))
        found.add(probe.getsockname()[0])
    return sorted(a for a in found if not a.startswith("127.") and a != "0.0.0.0")


def end_debug_run(pid: int, port: int) -> None:
    """End debugpy's process tree and its adapter. On POSIX the adapter daemonizes (a double
    fork, then setsid), so it is in no tree and no process group of the run's; it keeps the
    stderr it was given, and the run's reader would wait on that pipe for as long as the
    adapter lives. It is found by its own command line: the adapter for `--port PORT`."""
    import psutil

    found: list[psutil.Process] = []
    with contextlib.suppress(psutil.NoSuchProcess):
        root = psutil.Process(pid)
        found = [*root.children(recursive=True), root]
    for process in psutil.process_iter(["cmdline"]):
        argv = process.info["cmdline"] or []  # None when it may not be read
        if "--for-server" in argv and _flag(argv, "--port") == str(port):
            found.append(process)
    for process in found:
        with contextlib.suppress(psutil.NoSuchProcess):
            process.kill()


def _flag(argv: list[str], name: str) -> str | None:
    """The word after flag `name` in `argv`, or None."""
    at = argv.index(name) if name in argv else -1
    return argv[at + 1] if 0 <= at < len(argv) - 1 else None


def test_debugpy_waits_for_vs_code_on_127_0_0_1_at_the_project_s_port_only(d, debugpy):
    tasks = {"probe": "python probe.py"}
    assert d.dispatch("storage.create", scope="p", kind="project", project={"tasks": tasks}).ok
    (toft_home() / "tenants/acme/files/p/probe.py").write_text("print('ran')\n", "utf-8")
    with StorageCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as cat:
        port = cat.debug_port(cat.scope("p").id)
    results: list[ExecutionResult] = []
    thread = threading.Thread(  # a daemon: a run that never ends must not keep pytest open
        target=lambda: results.append(d.dispatch("storage.debug", scope="p", task="probe")),
        daemon=True,
    )
    thread.start()
    try:
        # never a connection to 127.0.0.1: that would be a client attaching
        assert f"127.0.0.1:{port}" in debugpy.said_listening()
        listeners = listening_on(port)
        assert listeners and set(listeners) == {"127.0.0.1"}, listeners
        for address in other_addresses():  # no other address of the machine answers
            assert not answers(address, port), address
        assert results == []  # still waiting for a client
    finally:
        if debugpy.process is not None:
            end_debug_run(debugpy.process.pid, port)
        thread.join(60)
    assert not thread.is_alive()
    (result,) = results  # ended without a client: recorded as it ended
    assert not result.ok and result.errors[0].code == "TASK_FAILED"
