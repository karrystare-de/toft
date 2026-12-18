"""A project's life from main, through storage: a debug run VS Code attaches to
(`storage.debug`), where the project stands (`project_status`), a rebuilt venv
(`project_reset`), its distributions (`build`), main's escape hatch (`command`) and opening
it in VS Code (`open`). A recorder stands in for uv (`projects.spawn`), except where a real
process proves a rule (debugpy listening on 127.0.0.1 alone). Approving secrets is
`test_project_secrets.py`'s; `project_update` is `test_project_update.py`'s.

Each test gets its own TOFT_HOME, a copy of one made once for the worker (`made`)."""

from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import ExecutionResult, Status
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore, RunLog, RunStart
from toft.storage import MODULE as STORAGE
from toft.storage import projects, template

from .conftest import err, ok
from .test_project_runs import SYNC_STEPS, Recorder, task_words
from .test_project_uv import OUTDATED, FakeUv, venv_python

TASKS = {"load": "python -m p --all", "probe": "python probe.py", "check": "ruff check ."}


@pytest.fixture
def uv(monkeypatch, tmp_path) -> Path:
    """The uv toft uses: a stand-in in a folder of its own, never run."""
    folder = tmp_path / "uv-bin"
    folder.mkdir()
    exe = folder / ("uv.exe" if os.name == "nt" else "uv")
    exe.write_bytes(b"")
    monkeypatch.setattr(projects, "find_uv", lambda: str(exe))
    return exe


@pytest.fixture
def home(made, create, uv) -> Path:
    """TOFT_HOME with tenant acme, its project `p` (with tasks of its own) and folder `f`
    (a copy)."""

    def make() -> None:
        create("acme")
        with Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore()) as d:
            d.register(STORAGE)
            d.register(ARTIFACTS)
            ok(d.dispatch("storage.create", scope="p", kind="project", project={"tasks": TASKS}))
            ok(d.dispatch("storage.create", scope="f"))

    return made.copy("acme-p-lifecycle", make)


@pytest.fixture
def project(home) -> Path:
    return home / "tenants/acme/files/p"


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as opened:
        opened.register(STORAGE)
        opened.register(ARTIFACTS)
        yield opened


@pytest.fixture
def spawned(monkeypatch) -> Recorder:
    recorder = Recorder()
    monkeypatch.setattr(projects, "spawn", recorder)
    return recorder


@dataclass
class Store:
    """A run store that keeps what it is told."""

    max_log_bytes: int = 0
    started_runs: list[RunStart] = field(default_factory=list)
    results: list[ExecutionResult] = field(default_factory=list)

    def started(self, run: RunStart) -> None:
        self.started_runs.append(run)

    def finished(self, result: ExecutionResult, *, log: RunLog | None = None) -> None:
        self.results.append(result)

    def cancelled(self, run_id: str, reason: str, *, log: RunLog | None = None) -> None:
        raise AssertionError("nothing is cancelled here")


@pytest.fixture
def recorded(home) -> Iterator[tuple[Dispatcher, Store]]:
    store = Store()
    with Dispatcher(TenantContext.at(home, "acme"), {}, store) as opened:
        opened.register(STORAGE)
        opened.register(ARTIFACTS)
        yield opened, store


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def port(monkeypatch) -> int:
    """The port a debug run waits on: a free one, as no test may rely on a fixed port."""
    chosen = free_port()
    monkeypatch.setattr(template, "DEBUG_PORT", chosen)
    return chosen


# -- storage.debug -------------------------------------------------------------------------------


def debugpy_words(listen: str) -> list[str]:
    return ["python", "-m", "debugpy", "--listen", listen, "--wait-for-client"]


@pytest.mark.parametrize(
    ("task", "args", "words"),
    [
        ("test", (), ["-m", "pytest"]),
        ("test", ("-k", "rates"), ["-m", "pytest", "-k", "rates"]),
        ("load", ("--day", "1"), ["-m", "p", "--all", "--day", "1"]),
        ("probe", (), ["probe.py"]),
        ("check", (), ["-m", "ruff", "check", "."]),
    ],
)
def test_debug_runs_the_task_under_debugpy_on_127_0_0_1_waiting_for_a_client(
    d, project, uv, spawned, port, task, args, words
):
    report = ok(d.dispatch("storage.debug", scope="p", task=task, args=args))
    *syncs, run = spawned.calls
    assert [c.argv[1] for c in syncs] == ["sync", "pip", "sync"]  # toft's own sync first
    listen = f"127.0.0.1:{port}"
    assert task_words(run, project, uv) == [*debugpy_words(listen), *words]
    assert report == {
        "scope": "p",
        "task": task,
        "command": ({**TASKS, **template.DEFAULT_TASKS})[task],
        "listen": listen,
        "exit_code": 0,
    }


def test_debug_says_where_vs_code_attaches(d, project, spawned, port, capsys):
    capsys.readouterr()
    ok(d.dispatch("storage.debug", scope="p", task="test"))
    shown = capsys.readouterr().err
    assert f"127.0.0.1:{port}" in shown and "Attach to a debug run toft started" in shown


def test_a_debug_run_and_its_exit_code_are_recorded(recorded, spawned, port):
    d, store = recorded
    ok(d.dispatch("storage.debug", scope="p", task="load", args=("--token", "s3cret-word")))
    spawned.exit_code = 3
    failed = d.dispatch("storage.debug", scope="p", task="test")
    e = err(failed, "TASK_FAILED")
    assert "3" in e.message and "toft storage debug p test" in e.hint and "debugpy" in e.hint
    assert failed.report["exit_code"] == 3
    passed_run, failed_run = store.results
    assert dict(passed_run.report) == {
        "task": "load",
        "listen": f"127.0.0.1:{port}",
        "exit_code": 0,
    }
    assert dict(failed_run.report)["exit_code"] == 3
    assert store.started_runs[0].params["args"] == "<2 not recorded>"
    assert "s3cret" not in repr(store.started_runs) + repr(store.results)


def test_debug_refuses_a_busy_port_before_anything_starts(d, spawned, port):
    with socket.socket() as held:
        held.bind(("127.0.0.1", port))
        held.listen()
        e = err(d.dispatch("storage.debug", scope="p", task="test"), "DEBUG_PORT_BUSY")
    assert str(port) in e.message and "127.0.0.1" in e.message and "Attach" in e.hint
    assert not spawned.calls


def test_debug_needs_a_task_it_has(d, spawned, port):
    e = err(d.dispatch("storage.debug", scope="p"), "TASK_REQUIRED")
    assert "load" in e.hint
    e = err(d.dispatch("storage.debug", scope="p", task="tset"), "TASK_NOT_FOUND")
    assert "Did you mean `test`?" in e.hint
    assert not spawned.calls


@pytest.fixture
def real_debugpy(monkeypatch) -> dict[str, subprocess.Popen]:
    """The debug run's `python` is this Python, whose debugpy runs for real; toft's own sync
    does nothing. The process is kept, so the test can look at it and end it."""
    started: dict[str, subprocess.Popen] = {}

    def uv(argv, *, cwd, env, **kwargs):
        if argv[1] in SYNC_STEPS:
            return 0
        words = argv[argv.index("--") + 1 :]
        assert words[0] == "python", argv
        process = subprocess.Popen(
            [sys.executable, *words[1:]],
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        started["process"] = process
        return process.wait()

    monkeypatch.setattr(projects, "spawn", uv)
    return started


def listening(pid: int) -> list[tuple[str, int]]:
    """The addresses process `pid` and the processes it started listen on."""
    import psutil

    try:
        root = psutil.Process(pid)
        tree = [root, *root.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []
    found = []
    for process in tree:
        try:
            connections = process.net_connections(kind="inet")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        found += [(c.laddr.ip, c.laddr.port) for c in connections if c.status == "LISTEN"]
    return found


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
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            found.add(probe.getsockname()[0])
        except OSError:
            pass
    return sorted(a for a in found if not a.startswith("127.") and a != "0.0.0.0")


def end_tree(pid: int) -> None:
    import psutil

    try:
        root = psutil.Process(pid)
        tree = [*root.children(recursive=True), root]
    except psutil.NoSuchProcess:
        return
    for process in tree:
        with contextlib.suppress(psutil.NoSuchProcess):
            process.kill()


def test_debugpy_waits_for_a_client_on_127_0_0_1_and_no_other_address(
    d, project, port, real_debugpy
):
    (project / "probe.py").write_text("print('ran')\n", encoding="utf-8")
    results: list[ExecutionResult] = []
    thread = threading.Thread(
        target=lambda: results.append(d.dispatch("storage.debug", scope="p", task="probe"))
    )
    thread.start()
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and not answers("127.0.0.1", port):
            time.sleep(0.2)
        assert answers("127.0.0.1", port)  # it waits for VS Code to attach
        for address in other_addresses():  # and nowhere else
            assert not answers(address, port), address
        # where the system lets a test see a process's sockets: every one is loopback's
        seen = listening(real_debugpy["process"].pid)
        assert {ip for ip, _ in seen} <= {"127.0.0.1"}, seen
        assert results == []  # still waiting for a client
    finally:
        if "process" in real_debugpy:
            end_tree(real_debugpy["process"].pid)
        thread.join(60)
    (result,) = results
    assert result.status is Status.FAILED and result.errors[0].code == "TASK_FAILED"
    assert result.report["exit_code"] != 0  # ended without a client: recorded as it ended


# -- the template's attach configuration and button ---------------------------------------------


def test_vs_code_attaches_to_the_port_debug_waits_on(project):
    launch = json.loads((project / ".vscode/launch.json").read_text("utf-8"))
    (attach,) = [c for c in launch["configurations"] if c["request"] == "attach"]
    assert attach["name"] == "Attach to a debug run toft started"
    assert attach["type"] == "debugpy"
    assert attach["connect"] == {"host": "127.0.0.1", "port": template.DEBUG_PORT}
    assert "env" not in attach  # never a value toft holds


def test_the_debug_button_asks_for_the_task(project):
    tasks = json.loads((project / ".vscode/tasks.json").read_text("utf-8"))
    (debug,) = [t for t in tasks["tasks"] if t["label"] == "toft: debug"]
    assert debug["args"][-3:] == ["debug", "p", "${input:task}"]
    (asks,) = [i for i in tasks["inputs"] if i["id"] == "task"]
    assert asks["type"] == "promptString" and asks["default"] == "test"


# -- storage.project_status ----------------------------------------------------------------------

LOCK = """version = 1
requires-python = ">=3.12"

[[package]]
name = "p"
version = "0.1.0"
source = { editable = "." }

[[package]]
name = "six"
version = "1.16.0"
source = { registry = "https://pypi.org/simple" }
"""
POLARS = """
[[package]]
name = "polars"
version = "1.9.0"
source = { registry = "https://pypi.org/simple" }
"""


@pytest.fixture
def fake(monkeypatch) -> FakeUv:
    recorder = FakeUv()
    monkeypatch.setattr(projects, "spawn", recorder)
    return recorder


def git_says(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8"
    )
    return done.stdout.strip()


def synced(root: Path, version: str = "3.12.4") -> None:
    """The project as a sync leaves it: a venv of Python `version`, and its uv.lock."""
    venv_python(root)
    (root / ".venv/pyvenv.cfg").write_text(
        f"home = C:/Python\nimplementation = CPython\nversion_info = {version}\n",
        encoding="utf-8",
    )
    (root / "uv.lock").write_text(LOCK, encoding="utf-8", newline="\n")


def test_status_shows_python_packages_outdated_git_and_last_results(d, project, fake):
    synced(project)
    fake.writes["pip list"] = json.dumps(OUTDATED[:1]).encode()
    report = ok(d.dispatch("storage.project_status", scope="p"))
    assert report == {
        "scope": "p",
        "python": {"pinned": (project / ".python-version").read_text("utf-8").strip(),
                   "venv": "3.12.4"},
        "packages": [{"name": "six", "version": "1.16.0"}],
        "outdated": [{"name": "six", "installed": "1.16.0", "newest": "1.17.0"}],
        "git": {"branch": git_says(project, "branch", "--show-current"),
                "changes": ["?? uv.lock"]},
        "last": {"lint": None, "test": None},
    }  # fmt: skip


def test_status_stays_right_after_a_package_added_from_vs_code_s_terminal(d, project, fake):
    """`uv add polars` in VS Code's terminal changes pyproject.toml, uv.lock and the venv;
    status reads them, not what toft last did."""
    synced(project)
    ok(d.dispatch("storage.project_status", scope="p"))
    git_says(project, "add", "uv.lock")
    with (project / "uv.lock").open("a", encoding="utf-8", newline="\n") as lock:
        lock.write(POLARS)
    pyproject = project / "pyproject.toml"
    text = pyproject.read_text("utf-8")
    pyproject.write_text(
        text.replace("dependencies = []", 'dependencies = ["polars>=1.9"]'),
        encoding="utf-8",
        newline="\n",
    )
    report = ok(d.dispatch("storage.project_status", scope="p"))
    assert report["packages"] == [
        {"name": "polars", "version": "1.9.0"},
        {"name": "six", "version": "1.16.0"},
    ]
    assert sorted(report["git"]["changes"]) == [" M pyproject.toml", "AM uv.lock"]


def test_status_shows_the_last_lint_and_test_toft_ran(recorded, project, fake):
    d, store = recorded
    synced(project)
    ok(d.dispatch("storage.lint", scope="p"))
    fake.exits["run"] = 1
    err(d.dispatch("storage.test", scope="p"), "TASK_FAILED")
    fake.exits["run"] = 0
    ok(d.dispatch("storage.run", scope="p", task="load"))  # not a task status shows
    report = ok(d.dispatch("storage.project_status", scope="p"))
    (lint_run,) = [r for r in store.results if r.operation == "storage.lint"]
    (test_run,) = [r for r in store.results if r.operation == "storage.test"]
    lint, test = report["last"]["lint"], report["last"]["test"]
    assert (lint["run_id"], lint["operation"], lint["exit_code"], lint["passed"]) == (
        lint_run.run_id, "storage.lint", 0, True,
    )  # fmt: skip
    assert (test["run_id"], test["operation"], test["exit_code"], test["passed"]) == (
        test_run.run_id, "storage.test", 1, False,
    )  # fmt: skip
    assert lint["finished_at"] and set(report["last"]) == {"lint", "test"}


def test_status_without_a_venv_or_git_says_so_and_shows_the_rest(d, project, fake, monkeypatch):
    result = d.dispatch("storage.project_status", scope="p")
    report = ok(result)
    assert report["python"]["venv"] is None and report["outdated"] is None
    assert report["packages"] is None  # no uv.lock yet
    codes = {w.code for w in result.warnings}
    assert {"VENV_MISSING", "NOT_LOCKED"} <= codes
    monkeypatch.setattr(projects, "find_git", lambda: None)
    result = d.dispatch("storage.project_status", scope="p")
    assert ok(result)["git"] is None
    (missing,) = [w for w in result.warnings if w.code == "NOT_INSTALLED"]
    assert "git" in missing.message


def test_status_runs_nothing_a_project_s_git_config_names(d, project, fake):
    synced(project)
    git_says(project, "config", "--local", "core.pager", "calc.exe")
    result = d.dispatch("storage.project_status", scope="p")
    assert ok(result)["git"] is None
    assert "GIT_CONFIG_RUNS_COMMAND" in {w.code for w in result.warnings}
