"""What every unit test may use: a link to a folder, of each kind the system makes, tenants
made as the owner makes them, the runs a tenant recorded (`stored_runs`), and the machine the
notebook module sees, faked for every test (`notebook_machine`), so no unit test starts
JupyterLab or VS Code, opens a browser, or reads main's real packages, lock or PATH. A test
that starts a process watches it (`process_watch`): it says when the process is gone, and
kills it if the test failed first. A test that names something by the first part of its id takes
`ids_apart`. How quick one thing is beside another, and whether it is done in so many seconds on
a slow machine too: `is_quicker`, `is_done_in`. A job's grant record (`job_record`,
`job_grants_text`) and a stand-in for main that starts a worker as the runtime executor does
(`start_main`) are built here once, for every test of jobs and cursors."""

from __future__ import annotations

import contextlib
import dataclasses
import itertools
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from toft.contracts import DeferredGrant, Ticket
from toft.core import ids, jupyter, paths
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.processes import (
    Liveness,
    ProcessIdentity,
    kernel32,
    liveness,
    start_or_empty,
    started_at,
)
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Handler, RunStart
from toft.dispatch.channel import write_frame
from toft.dispatch.jobs import GRANTS_VERSION, STOP_FILE
from toft.notebook import machine
from toft.runs.catalog import RunCatalog, RunHistory, RunsConfig, job_running
from toft.session import Session
from toft.sessions.catalog import JobRecord, JobStatus, SessionsCatalog
from toft.testing import closed, folder_link

# Windows has junctions as well as symlinks; a planted link of either kind must be caught.
LINK_KINDS = ("symlink", "junction") if sys.platform == "win32" else ("symlink",)

WAIT_S = 60  # how long a test waits on a real process before it fails

# the grandchild: prints its pid, then adds a line to the file `ticks` every 50 ms (so a test
# sees it still runs) until it is killed
GRANDCHILD = """
import os, time
print(os.getpid(), flush=True)
while True:
    with open("ticks", "a", encoding="utf-8") as ticks:
        ticks.write("t\\n")
    time.sleep(0.05)
"""
# prints its own pid and the grandchild's, then waits to be killed
PARENT = f"""
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-I", "-c", {GRANDCHILD!r}], stdout=subprocess.PIPE)
print(os.getpid(), child.stdout.readline().decode().strip(), flush=True)
time.sleep(600)
"""


@pytest.fixture
def link() -> Callable[..., None]:
    """`link(path, target, kind="symlink")`: a link at `path` to the folder `target`. `kind`
    is `symlink` or, on Windows, `junction` (also what a symlink falls back to on Windows
    without the right to make one)."""
    return folder_link


@pytest.fixture
def ids_apart(monkeypatch) -> None:
    """Each id this test makes comes from a millisecond of its own, so its first 20 characters
    name it alone. Two ids of one millisecond differ only at their end (`new_id`), and a run and
    its child are often made in one."""
    now = itertools.count(time.time_ns(), 1_000_000)
    monkeypatch.setattr(ids, "_last", ids._last)  # the next test's ids start from the real time
    monkeypatch.setattr(ids, "time", SimpleNamespace(time_ns=lambda: next(now)))


@pytest.fixture(params=LINK_KINDS)
def link_kind(request: pytest.FixtureRequest) -> str:
    """Each kind of link the system makes: a test that takes it runs once per kind."""
    return request.param


@dataclass(frozen=True)
class StoredRuns:
    """The runs a tenant recorded, read with sqlite3 itself: a test of the run path never
    reads run history through the code it checks. `stored_runs()` gives every run, oldest
    first, each its row as a dict; `stored_runs("echo.say")` those of one operation."""

    tenant: str = "t"

    def in_tenant(self, tenant: str) -> StoredRuns:
        """The runs another tenant recorded."""
        return StoredRuns(tenant)

    def _catalog(self) -> Path:
        from toft.core.tenant import toft_home

        return toft_home() / "tenants" / self.tenant / "catalogs" / "runs.sqlite"

    def __call__(self, operation: str | None = None) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(self._catalog())) as con:
            con.row_factory = sqlite3.Row
            rows = [dict(r) for r in con.execute("SELECT * FROM runs ORDER BY started_at, id")]
        return [r for r in rows if operation is None or r["operation"] == operation]

    def of(self, run_id: str) -> dict[str, Any]:
        """Run `run_id`'s row; there must be exactly one."""
        (run,) = [r for r in self() if r["id"] == run_id]
        return run

    def result(self, run_id: str) -> dict[str, Any]:
        """The result stored for run `run_id`."""
        return json.loads(self.of(run_id)["result_json"])

    def children(self, run_id: str, operation: str) -> list[dict[str, Any]]:
        """The `operation` runs whose parent is run `run_id` (its child calls, its effects)."""
        return [r for r in self(operation) if r["parent_run_id"] == run_id]

    def log(self, run_id: str) -> str:
        """The log stored for run `run_id`."""
        with closing(sqlite3.connect(self._catalog())) as con:
            (text,) = con.execute("SELECT text FROM logs WHERE run_id = ?", (run_id,)).fetchone()
        return text


@pytest.fixture
def stored_runs() -> StoredRuns:
    """The runs tenant `t` recorded (see `StoredRuns`)."""
    return StoredRuns()


@pytest.fixture
def id_values() -> Callable[[Any], list[Any]]:
    """`id_values(table)`: a pyarrow table's `id` column as a list."""
    return lambda table: table.column("id").to_pylist()


@pytest.fixture
def create() -> Callable[..., Path]:
    """`create("acme", "beta")`: the tenants (and personal, with the first), made with
    `tenant.create` through a Dispatcher with no tenant, as the owner makes them. Gives
    TOFT_HOME."""
    from toft.contracts import Status
    from toft.core.tenant import toft_home
    from toft.dispatch import Dispatcher, NullRunStore
    from toft.tenants import MODULE as TENANTS

    def make(*names: str) -> Path:
        with Dispatcher(None, {}, NullRunStore()) as tenants:
            tenants.register(TENANTS)
            for name in names:
                result = tenants.dispatch("tenant.create", name=name)
                assert result.status is Status.SUCCESS, result.errors
        return toft_home()

    return make


@dataclass
class Process:
    """A started server process: it runs until it is stopped."""

    pid: int
    returncode: int | None = None
    interrupt: bool = False  # its first wait() raises KeyboardInterrupt, as Ctrl-C does

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self.interrupt:
            self.interrupt = False
            raise KeyboardInterrupt
        self.returncode = 0 if self.returncode is None else self.returncode
        return self.returncode


@dataclass
class FakeJupyter:
    """JupyterLab's processes and HTTP API (`jupyter.Processes`): every start (its command
    line, folder, variables and config file), every stop, and what the next start does:
    answer (the default), exit at once writing `log` first, or never answer (`hang`). A
    start reading no config (`JUPYTER_NO_CONFIG`) makes the blank config folder jupyter_core
    makes, in its process's temporary folder. A server in `silent` gives no answer, and its
    process goes on; one in `crashed` gives none as its process is gone. `pages`: in how many
    pages each notebook is open."""

    starts: list[dict[str, Any]] = field(default_factory=list)
    stopped: list[int] = field(default_factory=list)
    silent: set[int] = field(default_factory=set)
    crashed: set[int] = field(default_factory=set)
    ended: list[int] = field(default_factory=list)  # those whose process was ended
    pages: dict[str, int] = field(default_factory=dict)
    exit_code: int | None = None  # the next start exits with it instead of answering
    log: str = ""  # what the next start writes to its log
    interrupt: bool = False  # the next start's wait() is stopped by Ctrl-C
    hang: bool = False  # the next start never writes its runtime file
    next_pid: int = 77

    def popen(self, argv: list[str], *, cwd: Path, env: Any, log: Path | None) -> Process:
        (config_word,) = [w for w in argv if w.startswith("--config=")]
        config = json.loads(Path(config_word.removeprefix("--config=")).read_text("utf-8"))
        server = config["ServerApp"]
        start = {"argv": argv, "cwd": Path(cwd), "env": env, "log": log, "config": config}
        self.starts.append(start)
        if env.get("JUPYTER_NO_CONFIG"):
            temp = env.get("TMPDIR") or env.get("TEMP") or env.get("TMP")
            tempfile.mkdtemp(prefix="jupyter-clean-cfg-", dir=temp)
        if log is not None and self.log:
            log.write_text(self.log, encoding="utf-8")
        pid, self.next_pid = self.next_pid, self.next_pid + 1
        if self.exit_code is not None:
            return Process(pid, returncode=self.exit_code)
        if self.hang:
            return Process(pid)
        port = server.get("port", 8888)
        info = {
            "pid": pid,
            "port": port,
            "url": f"http://127.0.0.1:{port}/",
            "token": config["IdentityProvider"]["token"],
            "root_dir": server["root_dir"],
        }
        runtime = Path(env["JUPYTER_RUNTIME_DIR"])
        (runtime / f"jpserver-{pid}.json").write_text(json.dumps(info), encoding="utf-8")
        return Process(pid, interrupt=self.interrupt)

    def alive(self, server: jupyter.Server) -> bool:
        return self.started(server.pid) != "" and server.pid not in self.silent

    def opened(self, server: jupyter.Server) -> dict[str, int]:
        if server.pid in self.silent:
            raise TimeoutError("timed out")
        return dict(self.pages)

    def shutdown(self, server: jupyter.Server) -> None:
        if server.pid in self.silent:
            raise TimeoutError("timed out")
        if self.started(server.pid) == "":
            raise ConnectionRefusedError("nobody listens there")
        self.stopped.append(server.pid)

    def started(self, pid: int) -> str:
        gone = {*self.stopped, *self.crashed, *self.ended}
        return "" if pid in gone or pid >= self.next_pid else f"process {pid} began"

    def liveness(self, process: ProcessIdentity) -> Liveness:
        now = self.started(process.pid)
        if not now or process.started not in ("", now):
            return Liveness.GONE
        return Liveness.RUNNING if process.started else Liveness.UNKNOWN

    def end(self, process: ProcessIdentity) -> bool:
        if self.liveness(process) is not Liveness.RUNNING:
            return False
        self.ended.append(process.pid)
        return True


@dataclass
class FakeCode:
    """VS Code's `code` command: each launch's argv and folder; `path` None when it is not
    installed."""

    path: str | None = "/opt/vscode/bin/code"
    exit_code: int = 0
    launches: list[dict[str, Any]] = field(default_factory=list)

    def launch(self, argv: list[str], *, cwd: Path) -> int:
        self.launches.append({"argv": argv, "cwd": cwd})
        return self.exit_code


@dataclass
class FakeMachine:
    """The machine the notebook module sees (`toft.notebook.machine.Machine`): JupyterLab,
    ipykernel and VS Code installed (`missing` names what is not), main's packages as its
    lock holds them, and each page opened in the browser."""

    jupyter: FakeJupyter = field(default_factory=FakeJupyter)
    code: FakeCode = field(default_factory=FakeCode)
    missing: set[str] = field(default_factory=set)
    installed: dict[str, str] = field(default_factory=lambda: {"toft": "0.1.0"})
    lock_data: dict[str, Any] | None = field(
        default_factory=lambda: {
            "manifest": {"members": ["toft"]},
            "package": [{"name": "toft", "version": "0.1.0", "source": {"editable": "."}}],
        }
    )
    opened: list[Path] = field(default_factory=list)

    @property
    def processes(self) -> jupyter.Processes:
        return self.jupyter

    def importable(self, name: str) -> bool:
        return name not in self.missing

    def find_code(self) -> str | None:
        return self.code.path

    def launch(self, argv: list[str], *, cwd: Path) -> int:
        return self.code.launch(argv, cwd=cwd)

    def open_browser(self, page: Path) -> None:
        self.opened.append(page)

    def packages(self) -> dict[str, str]:
        return dict(self.installed)

    def lock(self) -> dict[str, Any] | None:
        return self.lock_data


@pytest.fixture(autouse=True)
def notebook_machine() -> Iterator[FakeMachine]:
    """The machine every unit test's notebook module sees: a fake one."""
    fake = FakeMachine()
    real = machine.use(fake)
    yield fake
    machine.use(real)


class ProcessWatch:
    """Says when process `pid` is gone, by a handle opened while it runs (Windows: a pid can
    be reused at once) or by its identity (POSIX, `toft.core.processes`: a dead process left
    as a zombie counts as gone, and so does one whose pid another process now has). `end()`
    kills it if it is still there, so a failed test leaves nothing running."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self._handle: int | None = None
        if sys.platform == "win32":
            self._handle = kernel32().OpenProcess(0x00100000 | 0x0001, False, pid)  # SYNCHRONIZE
            assert self._handle, "the process to watch is already gone"  # and TERMINATE
        self._identity = ProcessIdentity(pid, start_or_empty(pid))

    def gone_within(self, seconds: float) -> bool:
        if self._handle is not None:
            return kernel32().WaitForSingleObject(self._handle, int(seconds * 1000)) == 0
        deadline = time.monotonic() + seconds
        while not self._gone():
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        return True

    def end(self) -> None:
        if self._handle is not None:
            k32 = kernel32()
            if k32.WaitForSingleObject(self._handle, 0) != 0:
                k32.TerminateProcess(self._handle, 1)
            k32.CloseHandle(self._handle)
            self._handle = None
        elif not self._gone():
            import signal

            with contextlib.suppress(OSError):  # gone meanwhile
                os.kill(self.pid, signal.SIGKILL)

    def _gone(self) -> bool:
        return liveness(self._identity) is Liveness.GONE


@contextlib.contextmanager
def watched() -> Iterator[Callable[[int], ProcessWatch]]:
    """`process_watch` for a block: what one fixture makes for many tests has its own."""
    made: list[ProcessWatch] = []

    def watch(pid: int) -> ProcessWatch:
        made.append(ProcessWatch(pid))
        return made[-1]

    try:
        yield watch
    finally:
        for w in made:
            w.end()


@pytest.fixture
def process_watch() -> Iterator[Callable[[int], ProcessWatch]]:
    """`process_watch(pid)`: a `ProcessWatch` on a process a test started (a worker, a
    stand-in for main); each one still running after the test is killed."""
    with watched() as watch:
        yield watch


def started_by(pid: int) -> list[int]:
    """The processes that running process `pid` started and that still run, and those they
    started: how a test finds a worker whose pid nobody was told."""
    parents = _windows_parents() if sys.platform == "win32" else _posix_parents()
    found, look = [], [pid]
    while look:
        parent = look.pop()
        children = [p for p, its in parents.items() if its == parent and _is_child(p, parent)]
        found += children
        look += children
    return found


def ticks_after(folder: Path) -> None:
    """Wait until the grandchild adds a line to `ticks` (PARENT): it still runs now."""
    ticks = folder / "ticks"
    before = ticks.stat().st_size if ticks.exists() else 0
    deadline = time.monotonic() + WAIT_S
    while not ticks.exists() or ticks.stat().st_size <= before:
        assert time.monotonic() < deadline, "the grandchild stopped"
        time.sleep(0.05)


def _is_child(pid: int, parent: int) -> bool:
    """Whether `parent` is the very process that started `pid`. Windows keeps the id of a
    parent that is gone, which a later process may have by now. One that Windows shows nothing
    of (an installer that runs as administrator, say) is none that a test started."""
    if sys.platform != "win32":  # a process whose parent is gone has another
        return True
    born, parents = start_or_empty(pid), started_at(parent)
    return bool(born) and parents is not None and int(parents) <= int(born)


def _posix_parents() -> dict[int, int]:
    """Each process's parent, but for the `ps` that is asked: a test started none."""
    with subprocess.Popen(["ps", "-A", "-o", "pid=,ppid="], stdout=subprocess.PIPE) as ps:
        listed, _ = ps.communicate()
    assert ps.returncode == 0
    found = {int(pid): int(parent) for pid, parent in map(bytes.split, listed.splitlines())}
    return {pid: parent for pid, parent in found.items() if pid != ps.pid}


def _windows_parents() -> dict[int, int]:
    """Each process's parent, as Windows keeps it, but no console's host: that is Windows'
    own, and ends with the process it serves."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = wintypes.HANDLE(k32.CreateToolhelp32Snapshot(0x2, 0))  # TH32CS_SNAPPROCESS
    entry = Entry()
    entry.dwSize = ctypes.sizeof(entry)
    parents = {}
    more = k32.Process32FirstW(snap, ctypes.byref(entry))
    while more:
        if entry.szExeFile.lower() != "conhost.exe":
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
        more = k32.Process32NextW(snap, ctypes.byref(entry))
    k32.CloseHandle(snap)
    return parents


# -- jobs: the grant record main writes as a job starts, and a stand-in for main -------------


def job_grants_text(
    *deferred: DeferredGrant,
    caller: str | None = None,
    planned_at: str = "2026-12-21T10:00:00+00:00",
    schema_version: int = GRANTS_VERSION,
) -> str:
    """A job's grants as its grant record keeps them (`toft.dispatch.jobs.job_grants`)."""
    grants = {
        "schema_version": schema_version,
        "caller": caller,
        "planned_at": planned_at,
        "deferred": [g.to_dict() for g in deferred],
    }
    return json.dumps(grants, sort_keys=True)


def job_record(
    *, temp: Path, worker: ProcessIdentity, main: ProcessIdentity | None = None, **fields: Any
) -> JobRecord:
    """A running job's grant record as `sessions.job_started` writes it: its temp scope's
    folder `temp`, its worker `worker` and its main `main` (the worker's identity when none
    is given: a main as gone as it is); `fields` set the rest (its run, session, grants)."""
    main = main or worker
    job = JobRecord(
        ticket_id=new_id(),
        run_id=new_id(),
        operation="echo.register",
        session="a-killed-kernel",
        started_by="a-killed-kernel",
        tenant="acme",
        environment=None,
        runtime="default",
        installed="",
        temp_scope=temp.name,
        temp_folder=str(temp),
        grants=job_grants_text(),
        ends_with_main=False,
        pid=worker.pid,
        process_started=worker.started,
        job_object=None,
        main_pid=main.pid,
        main_started=main.started,
        status=JobStatus.RUNNING,
        started_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    return dataclasses.replace(job, **fields)


# a job's worker, as far as a cancel sees one: it ends once the stop file is in its folder
STOPS_WHEN_TOLD = (
    "import pathlib, sys, time\n"
    "stop = pathlib.Path(sys.argv[1]) / sys.argv[2]\n"
    "while not stop.exists():\n"
    "    time.sleep(0.05)\n"
)


@pytest.fixture
def start_job(tmp_path, process_watch) -> Callable[..., JobRecord]:
    """`start_job(session)`: a job of a session that runs (its worker waits to be told to
    stop), its run `running`."""
    return job_starter(tmp_path, process_watch)


def job_starter(
    folder: Path, watch: Callable[[int], ProcessWatch]
) -> Callable[[Session], JobRecord]:
    """What `start_job` is, with the jobs' temp folders in `folder`."""

    def start(session: Session) -> JobRecord:
        temp = folder / f"t-{new_id()}"
        temp.mkdir()
        worker = subprocess.Popen([sys.executable, "-c", STOPS_WHEN_TOLD, str(temp), STOP_FILE])
        watch(worker.pid)
        started = started_at(worker.pid)
        assert started is not None
        job = job_record(
            temp=temp,
            worker=ProcessIdentity(worker.pid, started),
            tenant=session.context.name,
            session=str(session.token),
            started_by=str(session.token),
            runtime="etl",
            installed="dataset",
        )
        tenant = TenantContext.at(toft_home(), session.context.name)
        RunHistory(tenant, RunsConfig()).started(
            RunStart(
                run_id=job.run_id,
                operation=job.operation,
                module="echo",
                safety_tier="S1",
                caller=None,
                parent_run_id=None,
                tenant=tenant.name,
                level="tenant",
                environment=None,
                session_id=str(session.token),
                params={},
            )
        )
        with SessionsCatalog.for_tenant(tenant) as catalog:
            catalog.job_started(job)
        with RunCatalog.for_tenant(tenant) as runs:  # as the executor says of each job
            job_running(runs, job.run_id, job.worker, job.runtime)
        return job

    return start


# A stand-in for main as the runtime executor starts a worker, through `procs.start`: a
# cursor's (argv[1] "cursor": it ends with main), a job's ("job": it outlives main, its stderr
# to the job's log) or that of a job that ends with main ("tied": `--ends-with-main`, as for a
# deferred write that holds a secret). It hands the worker the ticket frame it reads on its
# stdin, prints the worker's pid and waits to be killed, never reading the worker's output.
def opens(handler: type[Handler]) -> bool:
    """Whether an operation has params to read. A kit that isn't ready for toft yet has none, and
    says so when it is opened (KIT_NOT_READY); anything else wrong with one fails here."""
    try:
        return handler.params_cls is not None
    except HandlerError as exc:
        if exc.code != "KIT_NOT_READY":
            raise
        return False


MAIN_STAND_IN = """
import os, sys, time
from pathlib import Path
from toft.contracts import Ticket
from toft.dispatch.channel import WorkerChannel, read_frame, worker_argv
from toft.dispatch.jobs import LOG_FILE
from toft.storage import procs
kind = sys.argv[1]
ticket = Ticket.from_bytes(read_frame(sys.stdin.buffer)[1])
temp = Path(ticket.temp)
job = kind != "cursor"
worker = procs.start(
    worker_argv(sys.executable, ends_with_main=kind == "tied"),
    cwd=temp if job else Path.cwd(),
    env=dict(os.environ),
    log=temp / LOG_FILE if job else None,
    outlive_main=kind == "job",
)
WorkerChannel(worker).send_ticket(ticket)
print(worker.pid, flush=True)
time.sleep(600)
"""


def start_main(
    kind: str, ticket: Ticket, env: Mapping[str, str], cwd: Path
) -> subprocess.Popen[bytes]:
    """`MAIN_STAND_IN` started for a worker of `kind` (`cursor`, `job` or `tied`), handed
    `ticket`; it prints the worker's pid on its stdout."""
    main = subprocess.Popen(
        [sys.executable, "-c", MAIN_STAND_IN, kind],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=dict(env),
        cwd=cwd,
    )
    assert main.stdin is not None
    write_frame(main.stdin, "ticket", ticket.to_bytes())
    main.stdin.close()
    return main


def is_quicker(
    work: Callable[[], object], times: float, other: Callable[[], object], *, spare_s: float = 0.0
) -> bool:
    """Whether `work` takes less than `times` the time of `other`, and `spare_s` more.

    By what this thread itself works: a clock on the wall also counts the time it waits for a
    processor that other tests have. The two take turns, and the best of each counts, as a slow
    moment of the computer, or a round of Python's garbage collector, can fall into one of them. It
    takes three of those to call a quick one slow; a slow one is slow each time. The clock moves in
    steps, 16 ms on Windows."""

    def worked_s(what: Callable[[], object]) -> float:
        began = time.thread_time()
        what()
        return time.thread_time() - began

    best = its_best = math.inf
    for _ in range(3):
        best, its_best = min(best, worked_s(work)), min(its_best, worked_s(other))
        if best < times * its_best + spare_s:
            return True
    return False


_LINE = "2026-12-24 03:48 INFO toft.run loaded 4711 rows, scope=raw path=/x/orders.csv\n" * 20_000
_NAMED = re.compile(r"(?<![\w.-])[\w.-]{1,64}[ \t]*[:=]")
_NAMED_S = 0.09  # what it takes on the computer that the bounds of the tests were tried on


def is_done_in(work: Callable[[], object], seconds: float) -> bool:
    """Whether `work` takes less than `seconds`, as the computer counts them that the bounds were
    tried on: on a machine that is four times as slow at reading a text, four times as many. A
    bound by the clock breaks there with nothing wrong, and one wide enough for it sees less."""
    return is_quicker(work, seconds / _NAMED_S, lambda: _NAMED.findall(_LINE))


@pytest.fixture
def no_time(monkeypatch):
    """A clock that only a wait moves: how long toft waited for a file, and not one second of it
    is waited here. `no_time.then` is done at the first wait."""
    clock = SimpleNamespace(now=1000.0, waited=0.0, then=lambda: None)

    def sleep(seconds: float) -> None:
        clock.then()
        clock.now += seconds
        clock.waited += seconds

    its = SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep, time_ns=time.time_ns)
    monkeypatch.setattr(paths, "time", its)
    return clock


@pytest.fixture
def close() -> Iterator[Callable[[Path], None]]:
    """`close(path)`: until the test ends this account may not read `path`, nor what is in it."""
    with contextlib.ExitStack() as stack:

        def shut(path: Path) -> None:
            if not stack.enter_context(closed(path)):
                pytest.skip("this account may read what is closed to others")

        yield shut
