"""A project's life from main, through storage: a debug run VS Code attaches to
(`storage.debug`), where the project stands (`project_status`), a rebuilt venv
(`project_reset`), its distributions (`build`), main's escape hatch (`command`) and opening
it in VS Code (`open`). A recorder stands in for uv (`projects.spawn`); a real debugpy
listening on 127.0.0.1 alone is `tests/e2e/test_project_debug.py`'s. Approving secrets is
`test_project_secrets.py`'s; `project_update` is `test_project_update.py`'s.

Each test gets its own TOFT_HOME, a copy of one made once for the worker (`made`)."""

from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import sysconfig
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.cli.main import main
from toft.core.programs import find_on_path
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import lifecycle, projects, rebuilding, template
from toft.storage.catalog import StorageCatalog

from .conftest import Store, err, ok, on_windows
from .test_project_runs import Recorder, add_runtime_row, task_words
from .test_project_uv import OUTDATED, FakeUv, venv_python
from .test_project_uv import sync as uv_sync

TASKS = {"load": "python -m p --all", "probe": "python probe.py", "check": "ruff check ."}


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


def project_ports(home: Path) -> dict[str, int]:
    """Each project's debug port, as the catalog keeps it."""
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        found = {row.name: cat.debug_port(row.id) for row in cat.scopes(kind="project")}
    return {name: port for name, port in found.items() if port is not None}


def free_project_port(home: Path, name: str = "p") -> int:
    """Project `name`'s debug port, made a free one now: no test may rely on a fixed port."""
    chosen = free_port()
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        row = cat.scope(name)
        assert row is not None
        cat.execute("UPDATE project_ports SET port = ? WHERE scope_id = ?", (chosen, row.id))
    return chosen


@pytest.fixture
def port(home) -> int:
    return free_project_port(home)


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


def test_debug_waits_on_the_project_s_own_port_or_the_one_asked_for(d, home, uv, spawned, port):
    ok(d.dispatch("storage.create", scope="q", kind="project"))
    free_project_port(home, "q")
    ports = project_ports(home)
    assert ports["p"] != ports["q"]
    for name in ("p", "q"):
        report = ok(d.dispatch("storage.debug", scope=name, task="test"))
        assert report["listen"] == f"127.0.0.1:{ports[name]}"
    other = free_port()
    report = ok(d.dispatch("storage.debug", scope="p", task="test", port=other))
    assert report["listen"] == f"127.0.0.1:{other}"


def test_two_projects_debug_at_once(d, home, uv, spawned, port):
    """p's port taken (its run waits there): q's debug run still starts, on its own port."""
    ok(d.dispatch("storage.create", scope="q", kind="project"))
    free_project_port(home, "q")
    with socket.socket() as held:
        held.bind(("127.0.0.1", port))
        held.listen()
        err(d.dispatch("storage.debug", scope="p", task="test"), "DEBUG_PORT_BUSY")
        report = ok(d.dispatch("storage.debug", scope="q", task="test"))
    assert report["listen"] == f"127.0.0.1:{project_ports(home)['q']}"


def test_a_debug_port_out_of_range_is_invalid(d, spawned):
    for wrong in (0, 70000):
        e = err(d.dispatch("storage.debug", scope="p", task="test", port=wrong), "INVALID_PARAMS")
        assert "1024" in e.hint
    assert not spawned.calls


def test_debugpy_failing_to_listen_is_debug_port_busy(d, spawned, port):
    """Two debug runs started together both pass the probe; the second's debugpy then can't
    listen. That is DEBUG_PORT_BUSY too, never a hint that debugpy is missing."""
    spawned.exit_code = 1
    spawned.output = (
        "RuntimeError: Can't listen for client connections: [WinError 10048] Only one usage "
        "of each socket address (protocol/network address/port) is normally permitted",
    )
    result = d.dispatch("storage.debug", scope="p", task="test")
    e = err(result, "DEBUG_PORT_BUSY")
    assert str(port) in e.message and "No module named debugpy" not in e.hint
    assert result.report["exit_code"] == 1


@pytest.mark.parametrize(
    ("output", "says_debugpy"),
    [
        (("/p/.venv/bin/python: No module named debugpy",), True),
        (("AssertionError: 2 != 3", "1 failed"), False),
        ((), False),
    ],
)
def test_the_debugpy_hint_comes_only_when_debugpy_is_missing(
    d, spawned, port, output, says_debugpy
):
    spawned.exit_code = 1
    spawned.output = output
    e = err(d.dispatch("storage.debug", scope="p", task="test"), "TASK_FAILED")
    assert ("add --dev debugpy" in e.hint) is says_debugpy
    assert "toft storage debug p test" in e.hint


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
    assert "3" in e.message and "toft storage debug p test" in e.hint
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


# -- the template's attach configuration and button ---------------------------------------------


def test_vs_code_attaches_to_the_port_debug_waits_on(home, project):
    launch = json.loads((project / ".vscode/launch.json").read_text("utf-8"))
    (attach,) = [c for c in launch["configurations"] if c["request"] == "attach"]
    assert attach["name"] == "Attach to a debug run toft started"
    assert attach["type"] == "debugpy"
    assert attach["connect"] == {"host": "127.0.0.1", "port": project_ports(home)["p"]}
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


def test_status_runs_nothing_a_submodules_own_config_names(d, project, fake, tmp_path):
    """It says that a submodule stands at another commit, and never looks for what changed in it."""
    synced(project)
    who = ("-c", "user.name=x", "-c", "user.email=x@example.invalid", "-c", "core.autocrlf=false")
    own, marker = project / "vendor/kit", tmp_path / "ran"
    own.mkdir(parents=True)
    (own / "a.txt").write_text("a\n", encoding="utf-8")
    (own / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
    git_says(own, "init", "-q")
    git_says(own, "add", "--all")
    git_says(own, *who, "commit", "-q", "-m", "x")
    git_says(project, "add", "vendor/kit")
    git_says(project, *who, "commit", "-q", "-m", "x")
    git_says(own, *who, "commit", "-q", "--allow-empty", "-m", "y")
    for key in ("filter.x.clean", "core.fsmonitor"):
        git_says(own, "config", "--local", key, f"touch '{marker.as_posix()}' #")
    (own / "a.txt").write_text("b\n", encoding="utf-8")
    changes = ok(d.dispatch("storage.project_status", scope="p"))["git"]["changes"]
    assert " M vendor/kit" in changes and not marker.exists()


class Ticket25(StorageCatalog):
    """The storage catalog as main had it before ticket 39: its first three migrations."""

    MIGRATIONS = StorageCatalog.MIGRATIONS[:3]


def test_a_catalog_from_before_ticket_39_gains_its_project_tables(home, project, spawned):
    """Approvals, last results and debug ports: an older catalog gains each table on its
    next use, its rows kept, and a project it holds gets a debug port then."""
    path = home / "tenants/acme/catalogs/storage.sqlite"
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        rows = cat.scopes()
    for file in path.parent.glob("storage.sqlite*"):
        file.unlink()
    with Ticket25(path) as old:
        for row in rows:
            old.add(row)
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(ARTIFACTS)
        assert ok(d.dispatch("storage.project_status", scope="p"))["last"] == {
            "lint": None,
            "test": None,
        }
        ok(d.dispatch("storage.test", scope="p"))
        assert ok(d.dispatch("storage.approve_secrets", scope="p", confirm=True))["approved"] == {}
        listen = ok(d.dispatch("storage.debug", scope="p", task="test"))["listen"]
        assert int(listen.rpartition(":")[2]) in projects.DEBUG_PORTS
    con = sqlite3.connect(path)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == len(StorageCatalog.MIGRATIONS)
        assert [r[0] for r in con.execute("SELECT task FROM project_results")] == ["test"]
        assert [r[0] for r in con.execute("SELECT name FROM scopes ORDER BY name")] == ["f", "p"]
    finally:
        con.close()


# -- storage.project_reset and storage.build ----------------------------------------------------


def put(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_reset_clears_the_caches_and_rebuilds_the_venv(d, project, fake):
    synced(project)
    caches = [".venv", ".pytest_cache", ".ruff_cache", "src/p/__pycache__", "tests/__pycache__"]
    for cache in caches[1:]:
        put(project / cache / "kept.bin")
    keep = [put(project / "src/p/mod.py"), put(project / "notes/__pycache__.txt")]
    report = ok(d.dispatch("storage.project_reset", scope="p"))
    assert report == {"scope": "p", "dry_run": False, "removed": sorted(caches), "exit_code": 0}
    assert not any((project / cache).exists() for cache in caches)
    assert all(path.is_file() for path in keep) and (project / ".git").is_dir()
    assert fake.argvs == uv_sync(project)  # the venv again, from uv.lock


def test_reset_removes_a_link_named_as_a_cache_and_never_what_it_leads_to(
    d, project, fake, link, link_kind, tmp_path
):
    outside = tmp_path / "outside"
    target = put(outside / "precious.txt")
    link(project / "src/p/__pycache__", outside, link_kind)
    report = ok(d.dispatch("storage.project_reset", scope="p"))
    assert "src/p/__pycache__" in report["removed"]
    assert not os.path.lexists(project / "src/p/__pycache__") and target.is_file()


def test_reset_dry_run_lists_the_caches_and_removes_nothing(d, project, fake):
    synced(project)
    put(project / "src/p/__pycache__/m.pyc")
    before = sorted(p.relative_to(project).as_posix() for p in project.rglob("*"))
    report = ok(d.dispatch("storage.project_reset", scope="p", dry_run=True))
    assert report == {"scope": "p", "dry_run": True, "removed": [".venv", "src/p/__pycache__"]}
    assert sorted(p.relative_to(project).as_posix() for p in project.rglob("*")) == before
    assert not fake.calls


def held_open(holder, name, *args):
    error = PermissionError(13, "The process cannot access the file", name)
    error.winerror = 32  # what Windows says of a file another program holds open
    raise error


def denied(holder, name, *args):
    raise PermissionError(13, "Access is denied", str(holder.os_path_to_read()) + "/" + name)


@pytest.mark.parametrize(
    ("remove", "why", "fix"),
    [
        (held_open, "a file in it is still open", "close it"),
        (denied, "toft may not delete a file in it", "permissions"),
    ],
)
def test_a_cache_toft_cannot_remove_stops_the_reset_saying_why(
    d, project, fake, monkeypatch, remove, why, fix
):
    from toft.storage import tree

    synced(project)
    put(project / ".ruff_cache/x")
    monkeypatch.setattr(tree, "remove_tree", remove)
    e = err(d.dispatch("storage.project_reset", scope="p"), "RESET_BLOCKED")
    assert ".ruff_cache" in e.message and why in e.message and fix in e.hint
    assert str(project) not in e.message and "toft storage project_reset p" in e.hint
    assert not fake.calls and (project / ".venv/pyvenv.cfg").is_file()


def test_a_reset_that_cannot_make_a_venv_leaves_the_old_one_as_it_was(d, project, fake):
    """Without a network, say: the old one works, and there is no other."""
    synced(project)
    put(project / ".venv/kept.txt", "old")
    put(project / ".ruff_cache/x")
    fake.does["sync"] = lambda call: put(project / ".venv/half.txt")
    fake.exits["sync"] = 2
    result = d.dispatch("storage.project_reset", scope="p")
    e = err(result, "SYNC_FAILED")
    assert "The venv is the one it had before the reset." in e.hint
    assert result.report["removed"] == [".ruff_cache"] and result.report["exit_code"] == 2
    assert (project / ".venv/kept.txt").is_file() and not (project / ".venv/half.txt").exists()
    fake.does.clear()
    fake.exits.clear()
    assert ".venv" in ok(d.dispatch("storage.project_reset", scope="p"))["removed"]
    assert not (project / ".venv/kept.txt").exists()


def test_a_reset_that_is_ended_part_way_brings_the_old_venv_back(d, project, fake, capsys):
    synced(project)
    put(project / ".venv/kept.txt", "old")

    def ends(call) -> None:
        put(project / ".venv/half.txt")
        raise KeyboardInterrupt

    fake.does["sync"] = ends
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("storage.project_reset", scope="p")
    assert (project / ".venv/kept.txt").is_file() and not (project / ".venv/half.txt").exists()
    assert "the venv of p is the one it had before" in capsys.readouterr().err


def test_a_reset_that_died_is_made_good_by_the_next_call(d, project, fake, monkeypatch):
    synced(project)
    put(project / ".venv/kept.txt", "old")

    class Died(BaseException):
        pass

    def dies(call) -> None:
        put(project / ".venv/half.txt")
        raise Died

    fake.does["sync"] = dies
    with monkeypatch.context() as patched:
        patched.setattr(rebuilding, "_put_back", lambda *args: None)  # it is dead: nothing does
        with pytest.raises(Died):
            d.dispatch("storage.project_reset", scope="p")
    assert not (project / ".venv/kept.txt").exists()
    fake.does.clear()
    ok(d.dispatch("storage.lint", scope="p"))
    assert (project / ".venv/kept.txt").is_file() and not (project / ".venv/half.txt").exists()


@on_windows
@pytest.mark.parametrize("makes_it", [True, False])
def test_a_reset_that_is_killed_in_any_wait_leaves_the_old_venv_or_the_new(
    d, project, fake, home, scanner, no_time, tmp_path, monkeypatch, makes_it
):
    """A scanner holds each file and folder that it moves or deletes, once."""
    synced(project)
    put(project / ".venv/kept.txt", "old")
    fake.does["sync"] = lambda call: put(project / ".venv/made.txt", "new")
    fake.exits["sync"] = 0 if makes_it else 2
    left: list[Path] = []

    def leave() -> None:
        left.append(tmp_path / f"killed-{len(left)}")
        unread = shutil.ignore_patterns("*.sqlite-shm", "*.lock", "lock")
        shutil.copytree(home, left[-1], ignore=unread)

    no_time.then = leave
    assert d.dispatch("storage.project_reset", scope="p").ok is makes_it
    no_time.then = lambda: None
    fake.does.clear()
    fake.exits.clear()
    found = []
    for at in left:
        monkeypatch.setenv("TOFT_HOME", str(at))
        with Dispatcher(TenantContext.at(at, "acme"), {}, NullRunStore()) as after:
            after.register(STORAGE)
            after.register(ARTIFACTS)
            ok(after.dispatch("storage.lint", scope="p"))
        venv = at / project.relative_to(home) / ".venv"
        found.append([name for name in ("kept.txt", "made.txt") if (venv / name).is_file()])
    assert found[0] == ["kept.txt"] and found[-1] == ["made.txt" if makes_it else "kept.txt"]
    assert all(len(one) == 1 for one in found), found


def test_a_call_on_a_project_that_is_being_reset_waits_for_nothing_and_says_so(d, project, fake):
    synced(project)
    said = []
    fake.does["sync"] = lambda call: said.append(d.dispatch("storage.lint", scope="p"))
    ok(d.dispatch("storage.project_reset", scope="p"))
    e = err(said[0], "RESET_RUNNING")
    assert "being made again" in e.message and "run this again" in e.hint


def test_a_venv_in_use_stops_the_reset_with_the_venv_whole(d, project, fake, monkeypatch):
    synced(project)

    def held(one, to) -> None:
        error = PermissionError(13, "Access is denied", str(one))
        error.winerror = 5  # what Windows says when a file in the folder is open
        raise error

    monkeypatch.setattr(rebuilding, "_rename", held)
    e = err(d.dispatch("storage.project_reset", scope="p"), "RESET_BLOCKED")
    assert ".venv of p could not be moved" in e.message and str(project) not in e.message
    assert "toft storage project_reset p" in e.hint and not fake.calls
    assert (project / ".venv/pyvenv.cfg").is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere an open file stops nothing")
def test_windows_refuses_a_reset_while_a_file_in_the_venv_is_open(d, project, fake):
    synced(project)
    with (project / ".venv/pyvenv.cfg").open("rb"):
        e = err(d.dispatch("storage.project_reset", scope="p"), "RESET_BLOCKED")
        assert "a file in it is still open" in e.message and "close it" in e.hint
    assert (project / ".venv/pyvenv.cfg").is_file() and not fake.calls


def test_an_old_venv_that_cannot_be_deleted_is_said_and_goes_with_the_next_reset(
    d, project, fake, home, monkeypatch
):
    synced(project)
    left = lambda: list((home / "tenants/acme/temp/projects").glob("*/reset/old"))  # noqa: E731
    with monkeypatch.context() as patched:
        patched.setattr(rebuilding.tree, "remove_tree", held_open)
        result = d.dispatch("storage.project_reset", scope="p")
    ok(result)
    (warned,) = [w for w in result.warnings if w.code == "OLD_VENV_LEFT"]
    assert "still open" in warned.message and left()
    ok(d.dispatch("storage.project_reset", scope="p"))
    assert not left()


def test_a_failed_sync_after_a_reset_is_reported_with_its_exit_code(d, project, fake):
    put(project / ".ruff_cache/x")
    fake.exits["sync"] = 2
    result = d.dispatch("storage.project_reset", scope="p")
    err(result, "SYNC_FAILED")
    assert result.report == {
        "scope": "p",
        "dry_run": False,
        "removed": [".ruff_cache"],
        "exit_code": 2,
    }


def built(*names: str):
    def build(call) -> None:
        out = Path(call.argv[call.argv.index("--out-dir") + 1])
        out.mkdir(exist_ok=True)
        for name in names:
            (out / name).write_bytes(b"dist")

    return build


@pytest.fixture
def syncs(project, fake) -> None:
    """toft's own sync makes the venv, as uv's does: build runs on its Python."""
    fake.does["sync"] = lambda call: venv_python(project)


def test_build_puts_the_distributions_in_dist_offline_without_the_index_variables(
    d, project, fake, syncs, monkeypatch
):
    monkeypatch.setenv("UV_INDEX_URL", "https://tok:1ndex-S3cret@mirror.example/simple")
    put(project / "dist/old-0.0.1.tar.gz")
    fake.does["build"] = built("p-0.1.0.tar.gz", "p-0.1.0-py3-none-any.whl")
    report = ok(d.dispatch("storage.build", scope="p"))
    assert report == {
        "scope": "p",
        "built": ["dist/p-0.1.0-py3-none-any.whl", "dist/p-0.1.0.tar.gz"],
        "exit_code": 0,
    }
    venv = str(project / ".venv" / template.venv_python())
    words = ["build", str(project), "--python", venv, "--out-dir", str(project / "dist"),
             "--offline", "--no-build-isolation"]  # fmt: skip
    first, backends, offline = uv_sync(project)
    assert fake.argvs == [first, backends, words, offline]  # with its backends, not after
    (call,) = [c for c in fake.calls if c.argv[1] == "build"]
    assert "UV_INDEX_URL" not in call.env  # the project's own code runs in a build
    # half a wheel in dist/ would look like one, so a build is not cancelled; what comes before is
    keeps = {c.argv[1]: c.keeps for c in fake.calls}
    assert keeps["build"] and keeps["sync"] is None


def test_building_again_lists_what_it_wrote_over(d, project, fake, syncs):
    fake.does["build"] = built("p-0.1.0.tar.gz")
    ok(d.dispatch("storage.build", scope="p"))
    assert ok(d.dispatch("storage.build", scope="p"))["built"] == ["dist/p-0.1.0.tar.gz"]


def test_build_needs_the_build_setting(d, project, fake):
    pyproject = project / "pyproject.toml"
    text = pyproject.read_text("utf-8")
    start = text.index("[build-system]")
    end = text.index("\n[", start + 1)
    pyproject.write_text(text[:start] + text[end + 1 :], encoding="utf-8", newline="\n")
    e = err(d.dispatch("storage.build", scope="p"), "BUILD_SETTING_MISSING")
    assert "toft storage project_update p" in e.hint
    assert not fake.calls


def test_a_failed_build_is_reported_with_its_exit_code(d, project, fake, syncs):
    fake.exits["build"] = 1
    fake.says["build"] = ["error: hatchling could not find the package"]
    result = d.dispatch("storage.build", scope="p")
    e = err(result, "UV_FAILED")
    assert "hatchling could not find" in e.message
    assert result.report == {"scope": "p", "exit_code": 1}


# -- storage.command -----------------------------------------------------------------------------


def program(folder: Path, name: str) -> Path:
    """An empty program `name` in `folder`, which the recorder never runs."""
    exe = folder / (f"{name}.exe" if os.name == "nt" else name)
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"")
    exe.chmod(0o755)
    return exe


@pytest.fixture
def on_path(monkeypatch, tmp_path) -> Path:
    """A folder of the owner's own programs, first on main's PATH."""
    folder = tmp_path / "owner-bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ.get('PATH', '')}")
    return folder


def test_command_runs_one_program_in_the_project_with_the_clean_variables(
    d, project, spawned, on_path, monkeypatch
):
    monkeypatch.setenv("TOFT_SESSION_TOKEN", "not-for-the-project")
    exe = program(on_path, "mytool")
    report = ok(d.dispatch("storage.command", scope="p", args=("mytool", "--all", "x y")))
    (call,) = spawned.calls
    assert [os.path.normcase(call.argv[0]), *call.argv[1:]] == [
        os.path.normcase(exe),
        "--all",
        "x y",
    ]
    assert call.cwd == project
    assert not [name for name in call.env if name.upper().startswith("TOFT_")]
    assert call.env["UV_NO_CONFIG"] == "1"  # the clean set, as a task's
    assert report == {"scope": "p", "program": "mytool", "exit_code": 0}


def test_command_runs_a_program_in_the_project_by_its_path(d, project, spawned):
    exe = program(project / "tools", "fix")
    ok(d.dispatch("storage.command", scope="p", args=(f"tools/{exe.name}", "--now")))
    assert spawned.last.argv == [str(exe), "--now"]


def test_a_command_and_its_exit_code_are_recorded_but_not_its_words(recorded, spawned, on_path):
    d, store = recorded
    program(on_path, "mytool")
    spawned.exit_code = 4
    result = d.dispatch("storage.command", scope="p", args=("mytool", "--token", "s3cret"))
    e = err(result, "COMMAND_FAILED")
    assert "4" in e.message and "mytool" in e.message
    assert result.report == {"scope": "p", "program": "mytool", "exit_code": 4}
    (run,) = store.results
    assert dict(run.report) == {"program": "mytool", "exit_code": 4}
    assert store.started_runs[0].params["args"] == "<3 not recorded>"
    assert "s3cret" not in repr(store.started_runs) + repr(store.results)


def test_command_refuses_a_drive_relative_name(d, project, spawned, tmp_path, monkeypatch):
    """`C:evil2` is evil2 in the current folder of drive C: (main's own, when toft started
    there): never a program on the run's PATH nor one in the project."""
    here = tmp_path / "main-cwd"
    program(here, "evil2")
    monkeypatch.chdir(here)
    drive = Path.cwd().drive or "C:"
    for first in (f"{drive}evil2", f"{drive}evil2.exe", "c:evil2"):
        e = err(d.dispatch("storage.command", scope="p", args=(first, "x")), "COMMAND_REFUSED")
        assert "drive" in e.message and "PATH" in e.hint
    assert not spawned.calls


@pytest.mark.parametrize("entry", ["relative", "dot", "variable"])
def test_command_skips_a_path_entry_that_is_not_a_folder_of_its_own(
    d, project, spawned, tmp_path, monkeypatch, entry
):
    """A relative entry (`bin`, `.`) is relative to main's current folder, and `%TOOLS%` is a
    variable nothing filled in: a name is never found through either."""
    here = tmp_path / "main-cwd"
    folder = {
        "relative": here / "rel-bin",
        "dot": here,
        "variable": tmp_path / "%TOOLS%",
    }[entry]
    program(folder, "sneaky")
    monkeypatch.chdir(here if folder != tmp_path / "%TOOLS%" else tmp_path)
    shown = {"relative": "rel-bin", "dot": ".", "variable": str(folder)}[entry]
    monkeypatch.setenv("PATH", f"{shown}{os.pathsep}{os.environ.get('PATH', '')}")
    if entry == "variable":
        monkeypatch.chdir(here.parent)
    e = err(d.dispatch("storage.command", scope="p", args=("sneaky", "x")), "COMMAND_NOT_FOUND")
    assert "sneaky" in e.message and not spawned.calls


def test_command_never_takes_a_program_from_main_s_current_folder(
    d, project, spawned, tmp_path, monkeypatch
):
    """shutil.which looks there first on Windows; a run's PATH is all a name is found on."""
    here = tmp_path / "main-cwd"
    program(here, "sneaky")
    monkeypatch.chdir(here)
    e = err(d.dispatch("storage.command", scope="p", args=("sneaky", "x")), "COMMAND_NOT_FOUND")
    assert "sneaky" in e.message and not spawned.calls


def test_command_finds_no_toft_on_the_run_s_path(d, project, spawned, on_path):
    program(on_path, "toft")
    e = err(d.dispatch("storage.command", scope="p", args=("toft", "--help")), "COMMAND_NOT_FOUND")
    assert "toft" in e.message and "PATH" in e.hint
    e = err(d.dispatch("storage.command", scope="p", args=("nothing-here",)), "COMMAND_NOT_FOUND")
    assert not spawned.calls


@pytest.mark.parametrize(
    "where", ["toft's venv", "outside", "climbing", "missing in the project", "a folder"]
)
def test_command_refuses_a_program_it_must_not_run(d, project, spawned, tmp_path, where):
    first = {
        "toft's venv": sys.executable,  # toft's own, never the project's
        "outside": str(program(tmp_path / "elsewhere", "tool")),
        "climbing": "../f/tool.exe",
        "missing in the project": "tools/none.exe",
        "a folder": "src",
    }[where]
    result = d.dispatch("storage.command", scope="p", args=(first,))
    assert result.errors[0].code in ("COMMAND_REFUSED", "COMMAND_NOT_FOUND"), result.errors
    assert "PATH" in result.errors[0].hint and not spawned.calls


def test_command_needs_a_program(d, spawned):
    e = err(d.dispatch("storage.command", scope="p"), "INVALID_PARAMS")
    assert "toft storage command p -- " in e.hint


def test_a_real_command_gets_nothing_of_toft(d, project, monkeypatch):
    """The base Python, by its name on PATH (toft's venv is left off it): toft is neither in
    its variables nor importable, and it runs in the project's folder."""
    monkeypatch.setenv("TOFT_SESSION_TOKEN", "not-for-the-project")
    base = os.path.dirname(getattr(sys, "_base_executable", sys.executable))
    if os.path.normcase(base).startswith(os.path.normcase(sys.prefix)):
        pytest.skip("this Python has no base executable outside toft's venv")
    monkeypatch.setenv("PATH", f"{base}{os.pathsep}{os.environ.get('PATH', '')}")
    probe = (
        "import importlib.util, json, os\n"
        "seen = {'toft': sorted(n for n in os.environ if n.upper().startswith('TOFT_')),\n"
        "        'imports': importlib.util.find_spec('toft') is not None, 'cwd': os.getcwd()}\n"
        "open('out.json', 'w', encoding='utf-8').write(json.dumps(seen))\n"
    )
    (project / "probe.py").write_text(probe, encoding="utf-8")
    ok(d.dispatch("storage.command", scope="p", args=("python", "probe.py")))
    seen = json.loads((project / "out.json").read_text("utf-8"))
    assert seen == {"toft": [], "imports": False, "cwd": str(project)}


# -- storage.open --------------------------------------------------------------------------------


@dataclass
class Code:
    """VS Code's `code` command (`jupyter.launch`): each launch's argv, folder and variables;
    `fails` is what launching raises instead."""

    launches: list[dict[str, object]] = field(default_factory=list)
    exit_code: int = 0
    fails: BaseException | None = None

    def __call__(self, argv: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> int:
        self.launches.append({"argv": argv, "cwd": cwd, "env": env})
        if self.fails is not None:
            raise self.fails
        return self.exit_code


CODE = "C:/VS Code/bin/code.cmd"
SCRIPTS = Path(sysconfig.get_path("scripts"))  # main's venv's: where `uv run toft` finds toft


@pytest.fixture
def code(monkeypatch) -> Code:
    from toft.core import jupyter

    launched = Code()
    monkeypatch.setattr(jupyter, "find_code", lambda: CODE)
    monkeypatch.setattr(jupyter, "launch", launched)
    return launched


@pytest.fixture
def under_uv_run(monkeypatch, tmp_path) -> Path:
    """Main as `uv run toft` starts it: its venv as VIRTUAL_ENV and first on PATH, and uv's
    own variables; the system's folder after it. Returns that folder."""
    system = tmp_path / "system"
    system.mkdir()
    monkeypatch.setenv("VIRTUAL_ENV", sys.prefix)
    monkeypatch.setenv("UV", "C:/uv/uv.exe")
    monkeypatch.setenv("UV_RUN_RECURSION_DEPTH", "1")
    monkeypatch.setenv("PATH", os.pathsep.join([str(SCRIPTS), str(system)]))
    return system


def test_open_opens_the_project_folder_in_vs_code(d, project, code, monkeypatch):
    monkeypatch.setenv("TOFT_SESSION_TOKEN", "not-for-vs-code")
    report = ok(d.dispatch("storage.open", scope="p"))
    (launch,) = code.launches
    # one constant argument and the folder as cwd: `code` is a batch file on Windows, where a
    # path in its arguments could be read as commands
    assert launch["argv"] == [CODE, "."] and launch["cwd"] == project
    assert not [name for name in launch["env"] if name.upper().startswith("TOFT_")]
    assert report == {"scope": "p", "path": str(project)}


def test_open_hands_vs_code_no_part_of_main_s_venv(d, project, code, under_uv_run):
    """VS Code's terminals and Python find the project's venv, not main's: no VIRTUAL_ENV,
    no uv variable, main's venv off PATH. Its buttons still find `toft` by name, in a folder
    holding that launcher alone (no python, no pip)."""
    ok(d.dispatch("storage.open", scope="p"))
    (launch,) = code.launches
    env = launch["env"]
    assert not [n for n in env if n.upper() in ("VIRTUAL_ENV", "UV") or n.upper()[:3] == "UV_"]
    folders = env[projects.path_key(env)].split(os.pathsep)
    assert os.path.normcase(SCRIPTS) not in map(os.path.normcase, folders)
    launcher = find_on_path("toft", env[projects.path_key(env)])
    assert launcher is not None
    held = os.listdir(os.path.dirname(launcher))
    assert [Path(n).stem.lower() for n in held] == ["toft"], held
    assert str(under_uv_run) in folders


def test_open_keeps_a_toft_the_owner_put_on_path(
    d, project, code, under_uv_run, tmp_path, monkeypatch
):
    """A `toft` of the owner's own (a uv tool install) is what the buttons find: no launcher
    folder is made."""
    tools = tmp_path / "tools"
    program(tools, "toft")
    monkeypatch.setenv("PATH", os.environ["PATH"] + os.pathsep + str(tools))
    ok(d.dispatch("storage.open", scope="p"))
    env = code.launches[0]["env"]
    found = find_on_path("toft", env[projects.path_key(env)])
    assert found is not None and os.path.dirname(found) == str(tools)


def test_open_warns_when_its_buttons_would_find_no_toft(
    d, project, code, under_uv_run, monkeypatch
):
    monkeypatch.setattr(lifecycle, "main_toft", lambda: None)  # main runs from `python -m`
    result = d.dispatch("storage.open", scope="p")
    (warning,) = result.warnings
    assert (
        warning.code == "TOFT_NOT_ON_PATH" and "uv sync --all-packages --extra all" in warning.hint
    )
    assert code.launches  # VS Code still opens: only its buttons need toft


def test_without_code_open_is_not_installed_and_the_rest_still_works(d, project, monkeypatch):
    from toft.core import jupyter

    monkeypatch.setattr(jupyter, "find_code", lambda: None)
    e = err(d.dispatch("storage.open", scope="p"), "NOT_INSTALLED")
    assert "code" in e.message and "PATH" in e.hint and "toft storage path p" in e.hint
    ok(d.dispatch("storage.project_status", scope="p"))


def test_open_says_when_code_fails(d, project, code):
    code.exit_code = 1
    e = err(d.dispatch("storage.open", scope="p"), "OPEN_FAILED")
    assert "exit code 1" in e.message and "toft storage path p" in e.hint


def test_open_says_when_code_does_not_end(d, project, code):
    """A `code` that never returns is no success: VS Code may not have the folder."""
    code.fails = subprocess.TimeoutExpired(CODE, 120)
    e = err(d.dispatch("storage.open", scope="p"), "OPEN_FAILED")
    assert "did not end" in e.message and "120" in e.message
    assert "code ." in e.hint


def test_open_says_when_code_cannot_start(d, project, code):
    """A `code` that can't start is its own failure, not an exit code."""
    code.fails = PermissionError(13, "Access is denied")
    e = err(d.dispatch("storage.open", scope="p"), "OPEN_FAILED")
    assert "could not start" in e.message and "Access is denied" in e.message
    assert "exit code" not in e.message and "code --version" in e.hint


# -- every lifecycle operation -------------------------------------------------------------------

LIFECYCLE = [
    ("storage.approve_secrets", {"confirm": True}),
    ("storage.debug", {"task": "test"}),
    ("storage.project_status", {}),
    ("storage.project_reset", {}),
    ("storage.build", {}),
    ("storage.command", {"args": ("git", "status")}),
    ("storage.open", {}),
]


@pytest.mark.parametrize(("operation", "params"), LIFECYCLE)
def test_every_lifecycle_operation_refuses_a_scope_that_is_not_a_project(
    d, home, spawned, code, port, operation, params
):
    add_runtime_row(home, "py312")
    for scope in ("f", "py312"):
        e = err(d.dispatch(operation, scope=scope, **params), "NOT_A_PROJECT")
        assert scope in e.message and "toft storage create NAME --kind project" in e.hint
    err(d.dispatch(operation, scope="nope", **params), "SCOPE_NOT_FOUND")
    assert not spawned.calls and not code.launches


def test_the_lifecycle_tiers_are_the_designs():
    tiers = {h.name: h.safety_tier for h in STORAGE.handlers}
    assert {op: tiers[op] for op, _ in LIFECYCLE} == {
        "storage.approve_secrets": "S1",
        "storage.debug": "S1",
        "storage.project_status": "S0",
        "storage.project_reset": "S1",
        "storage.build": "S1",
        "storage.command": "S2",
        "storage.open": "S0",
    }


def test_each_lifecycle_operation_has_help(d):
    shown = {info.name: info for info in d.operations()}
    for operation, _ in LIFECYCLE:
        assert shown[operation].help, operation


# -- in a terminal -------------------------------------------------------------------------------


@pytest.fixture
def cli(capsys, monkeypatch, made, create, uv, spawned, code):
    """`cli(*argv)`: the CLI's exit code, stdout and stderr in tenant acme, which holds
    project `p` and folder `f` (a copy); nothing is a terminal."""
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)

    def make() -> None:
        create("acme")
        assert main(["storage", "create", "p", "--kind", "project"]) == 0
        assert main(["storage", "create", "f"]) == 0

    home = made.copy("acme-p-f", make)
    free_project_port(home)
    venv_python(home / "tenants/acme/files/p")  # as a sync made it: build runs on it
    capsys.readouterr()

    def call(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv))
        out, err = capsys.readouterr()
        return code, out, err

    return call


COMMANDS = [
    ("storage", "approve-secrets", "p", "--confirm"),
    ("storage", "debug", "p", "test", "--", "-k", "name"),
    ("storage", "project-status", "p"),
    ("storage", "project-reset", "p"),
    ("storage", "build", "p"),
    ("storage", "command", "p", "--", "git", "status"),
    ("storage", "open", "p"),
    ("storage", "project-update", "p", "--dry-run"),
]


@pytest.mark.parametrize("argv", COMMANDS, ids=[argv[1] for argv in COMMANDS])
def test_every_lifecycle_command_prints_its_result_as_json(cli, argv):
    code, out, err = cli("--json", *argv)
    assert code == 0, (out, err)
    result = json.loads(out)
    assert result["operation"] == "storage." + argv[1].replace("-", "_")
    assert result["status"] == "success" and result["report"]["scope"] == "p"


def test_the_shell_completes_projects_and_the_task_to_debug(cli):
    def offered(*words: str) -> list[str]:
        code, out, err = cli("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    for argv in COMMANDS:
        assert offered("storage", argv[1], "") == ["p", "@last"], argv[1]  # no folder
    assert offered("storage", "debug", "p", "") == ["format", "lint", "test"]
    assert offered("storage", "debug", "p", "t") == ["test"]


def test_at_last_names_the_newest_project(cli):
    for op in ("project-status", "project-update"):
        code, out, err = cli("--json", "storage", op, "@last")
        assert code == 0, err
        assert json.loads(out)["report"]["scope"] == "p"


def test_the_help_of_each_lifecycle_operation_says_what_it_does(cli, capsys):
    def help_of(op: str) -> str:
        with pytest.raises(SystemExit) as e:
            main(["storage", op, "--help"])
        assert e.value.code == 0
        return " ".join(capsys.readouterr().out.split())

    assert "Approve the secrets the project's pyproject.toml asks for" in help_of("approve-secrets")
    assert "--confirm" in help_of("approve-secrets")
    assert "waiting on 127.0.0.1 for VS Code to attach" in help_of("debug")
    assert "Show where the project stands" in help_of("project-status")
    assert "Clear the project's caches" in help_of("project-reset")
    assert "Build the project's packages into its dist/, offline" in help_of("build")
    command = help_of("command")
    assert "what no other project command does" in command and "a path in the project" in command
    assert "Open the project in VS Code" in help_of("open")
    update = help_of("project-update")
    assert "changes no line the project has, but for the names in the buttons" in update
    assert "--dry-run" in update
