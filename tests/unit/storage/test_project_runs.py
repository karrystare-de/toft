"""Running things in a project from main: its tasks (`storage.run`, `lint`, `format`,
`test`) and git (`storage.git`), each with a clean set of variables. uv is never run: a
recorder stands in for it, except where a real process proves the boundary
(a stdlib venv stands in for the one uv makes). Git is real where it needs no network."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import venv
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

import toft
from toft.artifacts import MODULE as ARTIFACTS
from toft.cli import main
from toft.core.params import describe
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.session import Session
from toft.storage import MODULE as STORAGE
from toft.storage import projects
from toft.storage.catalog import ScopeRow, StorageCatalog, now
from toft.testing import FakeRun, ctrl_c

from ..conftest import started_by
from .conftest import Store, err, ok, on_windows

OWN_BIN = Path(sys.prefix) / ("Scripts" if os.name == "nt" else "bin")


SYNC_STEPS = ("sync", "pip")  # the commands of toft's own sync


@dataclass
class Recorder:
    """What uv and git were asked to run; toft's sync (its `uv sync` and `uv pip install`
    steps) exits with `sync_exit_code`, every other call with `exit_code`."""

    calls: list[FakeRun] = field(default_factory=list)
    exit_code: int = 0
    sync_exit_code: int = 0
    output: tuple[str, ...] = ()  # the lines every other call shows

    def __call__(self, run: FakeRun) -> int:
        self.calls.append(run)
        if run.argv[1] in SYNC_STEPS:
            return self.sync_exit_code
        run.says("".join(f"{line}\n" for line in self.output))
        return self.exit_code

    @property
    def last(self) -> FakeRun:
        return self.calls[-1]


@pytest.fixture
def spawned(programs) -> Recorder:
    recorder = Recorder()
    programs.runs = recorder
    return recorder


@pytest.fixture
def project(d, files, uv) -> Path:
    """Project `p` (package `p`), with a task of its own: its folder."""
    tasks = {"load": "python -m p --all"}
    ok(d.dispatch("storage.create", scope="p", kind="project", project={"tasks": tasks}))
    return files / "p"


def task_words(call: FakeRun, root: Path, uv: Path) -> list[str]:
    """The words after `uv run --no-sync --project ROOT --`, checking those: toft's own
    `uv sync` made the venv just before."""
    assert call.argv[:6] == [str(uv), "run", "--no-sync", "--project", str(root), "--"]
    assert call.cwd == root
    return call.argv[6:]


def edit_pyproject(root: Path, before: str, after: str) -> None:
    path = root / "pyproject.toml"
    text = path.read_text("utf-8")
    assert before in text
    path.write_text(text.replace(before, after), encoding="utf-8", newline="\n")


# -- running tasks -----------------------------------------------------------------------------


def test_run_runs_a_task_in_the_project_folder_and_venv(d, project, uv, spawned):
    report = ok(d.dispatch("storage.run", scope="p", task="load", args=("--day", "1")))
    assert task_words(spawned.last, project, uv) == ["python", "-m", "p", "--all", "--day", "1"]
    assert report == {"scope": "p", "task": "load", "command": "python -m p --all", "exit_code": 0}


def test_a_task_that_writes_the_projects_files_goes_on_to_its_end(d, project, spawned):
    """One that was cancelled as ruff writes a file would leave that cut off. The sync before it
    can be cancelled, and so can a task of the owner's own."""
    for operation, params, goes_on in (
        ("storage.format", {}, True), ("storage.format", {"check_": True}, False),
        ("storage.lint", {}, False), ("storage.lint", {"args": ("--fix",)}, True),
        ("storage.test", {}, False), ("storage.run", {"task": "load"}, False),
    ):  # fmt: skip
        spawned.calls.clear()
        ok(d.dispatch(operation, scope="p", **params))
        *syncs, task = spawned.calls
        assert (task.keeps is not None) == goes_on, operation
        assert syncs and not any(call.keeps for call in syncs)


def test_lint_format_and_test_run_their_tasks_and_pass_words_on(d, project, uv, spawned):
    ok(d.dispatch("storage.lint", scope="p", args=("--fix",)))
    assert task_words(spawned.last, project, uv) == ["ruff", "check", ".", "--fix"]
    assert ok(d.dispatch("storage.format", scope="p"))["check"] is False
    assert task_words(spawned.last, project, uv) == ["ruff", "format", "."]
    report = ok(d.dispatch("storage.format", scope="p", check_=True))
    assert task_words(spawned.last, project, uv) == ["ruff", "format", ".", "--check"]
    assert (report["task"], report["check"]) == ("format", True)
    ok(d.dispatch("storage.test", scope="p", args=("-k", "name")))
    assert task_words(spawned.last, project, uv) == ["pytest", "-k", "name"]
    edit_pyproject(project, 'test = "pytest"', 'test = "pytest -x"')  # the owner's own
    ok(d.dispatch("storage.test", scope="p", args=("-k", "name")))
    assert task_words(spawned.last, project, uv) == ["pytest", "-x", "-k", "name"]


def test_a_quoted_word_in_a_task_stays_one_word(d, project, uv, spawned):
    edit_pyproject(project, 'load = "python -m p --all"', "load = 'python -c \"print(1)\"'")
    ok(d.dispatch("storage.run", scope="p", task="load"))
    assert task_words(spawned.last, project, uv) == ["python", "-c", "print(1)"]


def test_a_failed_task_is_task_failed(d, project, spawned):
    spawned.exit_code = 3
    e = err(d.dispatch("storage.test", scope="p"), "TASK_FAILED")
    assert "test" in e.message and "3" in e.message and "toft storage run p test" in e.hint


def test_no_task_is_task_required_and_the_hint_names_them(d, project, spawned):
    e = err(d.dispatch("storage.run", scope="p"), "TASK_REQUIRED")
    assert "format, lint, load, test" in e.hint
    assert not spawned.calls


def test_an_unknown_task_suggests_the_closest_and_the_line_to_add(d, project, spawned):
    e = err(d.dispatch("storage.run", scope="p", task="tset"), "TASK_NOT_FOUND")
    assert "Did you mean `test`?" in e.hint and "[tool.toft.tasks]" in e.hint
    assert 'tset = "COMMAND"' in e.hint
    edit_pyproject(project, 'lint = "ruff check ."\n', "")
    e = err(d.dispatch("storage.lint", scope="p"), "TASK_NOT_FOUND")
    assert 'lint = "ruff check ."' in e.hint  # a default task's own line
    assert not spawned.calls


def test_a_command_taken_for_a_task_is_named(d, project, spawned):
    takes = {h.name.removeprefix("storage."): h.params_cls for h in STORAGE.handlers}
    for name in projects.ITS_COMMANDS:
        assert describe(takes[name])[0].name == "scope"
        e = err(d.dispatch("storage.run", scope="p", task=name), "TASK_NOT_FOUND")
        assert e.hint.startswith(f"`{name}` is a command of its own: toft storage {name} p. ")
    assert not spawned.calls


def test_the_tasks_are_listed_with_the_defaults_marked(d, project):
    report = ok(d.dispatch("storage.tasks", scope="p"))
    assert report["tasks"] == [
        {"name": "format", "command": "ruff format .", "default": True},
        {"name": "lint", "command": "ruff check .", "default": True},
        {"name": "load", "command": "python -m p --all", "default": False},
        {"name": "test", "command": "pytest", "default": True},
    ]


def test_a_project_asking_for_secrets_is_refused_until_they_are_approved(d, uv, spawned):
    config = {"secrets": {"API": "fx-api"}}
    ok(d.dispatch("storage.create", scope="s", kind="project", project=config))
    e = err(d.dispatch("storage.test", scope="s"), "SECRET_NOT_APPROVED")
    assert "API" in e.message and "toft storage approve_secrets s" in e.hint
    assert not spawned.calls


@pytest.mark.parametrize(
    ("before", "after", "why"),
    [
        ("[tool.toft.tasks]", '[tool.toft.env]\nTOFT_HOME = "x"\n\n[tool.toft.tasks]', "reserves"),
        ("[tool.toft.tasks]", '[tool.toft.env]\nPYTHONPATH = "x"\n\n[tool.toft.tasks]', "reserves"),
        ('test = "pytest"', "test = 1", "text values"),
        ('test = "pytest"', 'test = ""', "no command"),
        ('test = "pytest"', '"a b" = "pytest"', "does not match"),
        ("[tool.toft]", "[tool.toft", "TOML"),
        ("[tool.toft.tasks]", '[tool.toft.tasks.more]\nx = "y"\n\n[tool.toft.tasks]', "text"),
    ],
)
def test_a_hand_edited_pyproject_that_breaks_the_rules_is_bad_project(
    d, project, spawned, before, after, why
):
    edit_pyproject(project, before, after)
    e = err(d.dispatch("storage.test", scope="p"), "BAD_PROJECT")
    assert why in e.message and "[tool.toft]" in e.hint
    assert not spawned.calls


def test_without_uv_a_run_is_not_installed(d, project, spawned, programs):
    programs.found["uv"] = None
    e = err(d.dispatch("storage.test", scope="p"), "NOT_INSTALLED")
    assert "uv" in e.message and "docs.astral.sh/uv" in e.hint


# -- the venv: toft's own uv sync, on the project's Python -------------------------------------


def test_a_task_first_syncs_the_venv_on_the_projects_python(d, project, uv, spawned):
    """UV_NO_CONFIG=1 makes uv skip `.python-version`: toft passes it on itself."""
    ok(d.dispatch("storage.test", scope="p"))
    first, _, own, run = spawned.calls[-4:]  # the sync's steps, then the task
    for sync in (first, own):
        assert sync.argv[:6] == [str(uv), "sync", "--python", "3.12", "--project", str(project)]
        assert sync.cwd == project
    assert task_words(run, project, uv) == ["pytest"]
    (project / ".python-version").write_text("3.13.1\n", encoding="utf-8")
    ok(d.dispatch("storage.lint", scope="p"))
    assert spawned.calls[-4].argv[1:4] == ["sync", "--python", "3.13.1"]


@pytest.mark.parametrize("text", [None, "", "-p\n", "python3\n", "3.12\n3.13\n", "3.12 x\n"])
def test_a_python_version_toft_cannot_pass_on_is_a_bad_project(d, project, spawned, text):
    version = project / ".python-version"
    if text is None:
        version.unlink()
    else:
        version.write_text(text, encoding="utf-8")
    e = err(d.dispatch("storage.test", scope="p"), "BAD_PROJECT")
    assert ".python-version" in e.message and "3.12" in e.hint
    assert spawned.calls == []


def test_a_sync_that_fails_is_sync_failed_and_runs_no_task(d, project, spawned):
    spawned.sync_exit_code = 2
    e = err(d.dispatch("storage.test", scope="p"), "SYNC_FAILED")
    assert [c.argv[1] for c in spawned.calls] == ["sync"]
    assert "code 2" in e.message and "above" in e.hint


HERE = "(from file:///D:/work/fx)"
# uv 0.13's own words before a task, when nothing changed: by the step of toft's sync
WORDS = {
    "packages": f"""\
Resolved 40 packages in 1ms
Uninstalled 1 package in 3ms
 - fx==0.1.0 {HERE}
""",
    "backend": """\
Resolved 7 packages in 8ms
Installed 2 packages in 53ms
 + hatchling==1.33.0
 + pathspec==1.1.1
""",
    "itself": f"""\
   Building fx @ file:///D:/work/fx
      Built fx @ file:///D:/work/fx
Prepared 1 package without build isolation in 709ms
Uninstalled 2 packages in 70ms
Installed 1 package in 12ms
 + fx==0.1.0 {HERE}
 - hatchling==1.33.0
 - pathspec==1.1.1
""",
}


@pytest.fixture
def uv_says(programs, project) -> dict[str, Any]:
    """uv that says WORDS, or what a test puts there; `failing` is the step that fails, and `lock`
    is written by the first one."""
    says = {**WORDS, "failing": None, "lock": None}

    def uv(run: FakeRun) -> int:
        own = "--no-build-isolation" in run.argv
        step = {"sync": "itself" if own else "packages", "pip": "backend"}.get(run.argv[1], "task")
        if step == "packages" and says["lock"]:
            (project / "uv.lock").write_text(says["lock"], "utf-8")
        run.says(says.get(step, "the task's own words\n"))
        return 2 if step == says["failing"] else 0

    programs.runs = uv
    return says


def words_before(d, capsys, operation: str = "storage.test") -> str:
    """What is shown of a sync, before the task's own words."""
    capsys.readouterr()
    d.dispatch(operation, scope="p")
    return capsys.readouterr().err.partition("the task's own words")[0]


def test_a_sync_that_changes_nothing_is_not_shown(d, uv_says, capsys):
    """uv says sixteen lines of it before each run of a task. Who asks for a sync is told."""
    assert words_before(d, capsys) == ""
    assert words_before(d, capsys, "storage.sync") == "".join(WORDS.values())
    # what builds the project may stand in for a package of its own for a while
    uv_says["backend"] += " - packaging==24.0\n + packaging==26.1\n"
    uv_says["itself"] += " - packaging==26.1\n + packaging==24.0\n"
    assert words_before(d, capsys) == ""


@pytest.mark.parametrize(
    ("step", "was", "now"),
    [
        # half a venv, as a sync that was killed leaves it, or a member's new dependency
        ("packages", " - fx", " + pytest==9.1.0\n - fx"),
        ("packages", " - fx", " - six==1.17.0\n - fx"),
        ("packages", " - fx", " - six==1.17.0\n + six==1.17.0\n - fx"),  # the same one, once more
        ("packages", "Resolved", "Using CPython 3.12.10\nCreating virtual environment\nResolved"),
        ("packages", "Resolved", "warning: Failed to hardlink files\nResolved"),
        ("packages", " - fx", " ~ six==1.17.0\n - fx"),  # ... in one line
        ("packages", " - fx", "   Building six==1.17.0\n - fx"),  # it may take minutes
        ("packages", " - fx", f" - parts==0.1.0 {HERE}\n - fx"),  # a member that is gone
        ("itself", " + fx", f" + parts==0.1.0 {HERE}\n + fx"),  # ... or new
        ("itself", " + fx==0.1.0", " + fx==0.2.0"),
        ("itself", " - pathspec==1.1.1\n", ""),
    ],
)
def test_a_sync_that_changes_something_is_shown_whole(d, uv_says, capsys, step, was, now):
    uv_says[step] = uv_says[step].replace(was, now, 1)
    assert words_before(d, capsys) == "".join(uv_says[step] for step in WORDS)


def test_a_sync_that_writes_another_lock_is_shown(d, uv_says, capsys):
    uv_says["lock"] = "version = 1\n"
    assert words_before(d, capsys) == "".join(WORDS.values())
    assert words_before(d, capsys) == ""


NOTES = "".join(f"  note {n}\n" for n in range(60)) + "error: no such package\n"


@pytest.mark.parametrize("last", [NOTES, ""], ids=["with its error", "without a word"])
@pytest.mark.parametrize("failing", WORDS)
def test_a_sync_that_fails_is_shown_from_its_first_line(d, uv_says, capsys, failing, last):
    """The error says that uv's full output is above. One that somebody ended says no more."""
    uv_says["failing"] = failing
    uv_says[failing] += last
    until = [*WORDS][: [*WORDS].index(failing) + 1]
    assert words_before(d, capsys) == "".join(uv_says[step] for step in until)


INDEX = {
    "UV_INDEX_URL": "https://tok:1ndex-s3cret@mirror.example/simple",
    "UV_EXTRA_INDEX_URL": "https://extra.example/simple",
    "UV_INDEX": "corp=https://me:c0rp-s3cret@corp.example/simple",
    "UV_DEFAULT_INDEX": "https://default.example/simple",
}


def test_index_variables_reach_toft_s_own_sync_and_never_a_task(d, project, spawned, monkeypatch):
    for name, value in INDEX.items():
        monkeypatch.setenv(name, value)
    ok(d.dispatch("storage.run", scope="p", task="load"))
    first, backend, own, run = spawned.calls[-4:]
    for sync in (first, backend):  # the steps that never run the project's code
        assert {name: sync.env[name] for name in INDEX} == INDEX
    for later in (own, run):
        assert not [name for name in later.env if name.upper().startswith("UV_INDEX")]
    assert "UV_DEFAULT_INDEX" not in run.env and "s3cret" not in json.dumps(run.env)
    assert "s3cret" not in json.dumps(ok(d.dispatch("storage.run", scope="p", task="load")))


def test_the_syncs_output_never_shows_an_index_url(d, project, programs, monkeypatch, capsys):
    """A real process stands in for `uv sync`: it prints the index variables, then fails.
    Each URL is hidden whole (a token may sit in its path), and a login wherever it shows."""
    for name, value in INDEX.items():
        monkeypatch.setenv(name, value)
    show = (
        "import os\n"
        "for name in sorted(os.environ):\n"
        "    if 'INDEX' in name: print(name, os.environ[name])\n"
        "print('tok', '1ndex-s3cret')\n"
        "raise SystemExit(3)\n"
    )

    def uv_sync(run: FakeRun) -> list[str]:
        assert run.argv[1] == "sync"
        return [sys.executable, "-c", show]

    programs.runs = uv_sync
    capsys.readouterr()
    e = err(d.dispatch("storage.test", scope="p"), "SYNC_FAILED")
    shown = capsys.readouterr().err
    # each value is replaced by core's Scrubber; the names stay
    assert "UV_INDEX_URL <" in shown and "UV_INDEX corp=<" in shown
    hidden = ("1ndex-s3cret", "c0rp-s3cret", "tok:", "me:", "example/simple", ".example")
    for secret in hidden:
        assert secret not in shown and secret not in e.message + (e.hint or "")


# -- PATH: a folder holding toft is left off; uv and git still reach the project ---------------


def exe(name: str) -> str:
    return name + (".exe" if os.name == "nt" else "")


def project_bin(home: Path) -> Path:
    (folder,) = (home / "tenants/acme/temp/projects").glob("*/bin")
    return folder


def test_a_folder_holding_toft_is_left_off_path_with_a_warning(
    d, home, project, spawned, programs, monkeypatch, tmp_path
):
    """With toft installed as a uv tool, `~/.local/bin` holds toft and uv: the folder is left
    off, so a run gets uv (and git) through toft's own folder in the project's temp."""
    userbin, other = tmp_path / "userbin", tmp_path / "other"
    for folder in (userbin, other):
        folder.mkdir()
    for name in ("toft", "mytool", "uv", "git"):
        (userbin / exe(name)).write_bytes(name.encode())
    programs.found |= {name: str(userbin / exe(name)) for name in ("uv", "git")}
    monkeypatch.setenv("PATH", os.pathsep.join([str(OWN_BIN), str(userbin), str(other)]))
    result = d.dispatch("storage.test", scope="p")
    ok(result)
    tools = project_bin(home)
    for call in spawned.calls[-4:]:
        assert call.argv[0] == str(userbin / exe("uv"))  # toft runs the uv it found
        assert call.env["PATH"].split(os.pathsep) == [str(tools), str(other)]
    assert sorted(p.name for p in tools.iterdir()) == sorted([exe("uv"), exe("git")])
    for name in ("uv", "git"):
        assert (tools / exe(name)).read_bytes() == name.encode()
    (warning,) = result.warnings  # toft's own venv is left off without a word
    assert warning.code == "PATH_FOLDER_DROPPED"
    assert str(userbin) in warning.message and "toft" in warning.message
    assert "uv and git" in warning.hint
    ok(d.dispatch("storage.test", scope="p"))  # a second run keeps the same links
    assert sorted(p.name for p in tools.iterdir()) == sorted([exe("uv"), exe("git")])


@on_windows
def test_a_run_has_the_old_uv_until_the_new_one_is_there(
    d, home, project, spawned, programs, monkeypatch, tmp_path, scanner, no_time
):
    """Another uv than at the last run: its link in toft's own folder is made anew, and a run beside
    this one, or the next after a kill, finds one or the other."""
    seen: list[bytes] = []
    for name in ("uv 1", "uv 2, which is newer"):
        folder = tmp_path / name
        folder.mkdir()
        for tool in (exe("toft"), exe("uv")):
            (folder / tool).write_bytes(name.encode())
        programs.found["uv"] = str(folder / exe("uv"))
        monkeypatch.setenv("PATH", str(folder))
        ok(d.dispatch("storage.test", scope="p"))
        assert (project_bin(home) / exe("uv")).read_bytes() == name.encode()
        no_time.then = lambda: seen.append((project_bin(home) / exe("uv")).read_bytes())
        scanner.clear()  # it looks at each again
    assert set(seen) == {b"uv 1"}


def test_a_run_with_no_folder_left_off_warns_nothing(d, project, uv, spawned, monkeypatch):
    git = Path(projects.find_git())
    monkeypatch.setenv("PATH", os.pathsep.join([str(uv.parent), str(git.parent)]))
    result = d.dispatch("storage.test", scope="p")
    ok(result)
    assert result.warnings == ()
    assert spawned.last.env["PATH"] == os.pathsep.join([str(uv.parent), str(git.parent)])


# -- the clean set of variables ----------------------------------------------------------------


def hostile(monkeypatch, tmp_path) -> dict[str, str]:
    """Main's variables at their worst: toft's own variables, toft's venv first on PATH, a
    folder holding a `toft` command, and a cloud secret. Returns what was set."""
    other = tmp_path / "other-bin"
    tools = tmp_path / "tools-bin"
    for folder in (other, tools):
        folder.mkdir()
    (tools / ("toft.exe" if os.name == "nt" else "toft")).write_bytes(b"")
    path = os.pathsep.join([str(OWN_BIN), str(tools), str(other), os.environ.get("PATH", "")])
    values = {
        "TOFT_SESSION_TOKEN": "t0ken-s3cret",
        "toft_lower": "s3cret-lower",
        "VIRTUAL_ENV": sys.prefix,
        "PYTHONPATH": str(Path(toft.__file__).parents[1]),
        "PYTHONHOME": sys.prefix,
        "AWS_SECRET_ACCESS_KEY": "aws-s3cret",
        "GIT_DIR": str(tmp_path),
        "UV_PROJECT_ENVIRONMENT": str(Path(sys.prefix)),
        "PATH": path,
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return {**values, "other": str(other), "tools": str(tools)}


def same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def same_or_in(path: str, folder: Path) -> bool:
    full, top = (os.path.normcase(os.path.abspath(p)) for p in (path, folder))
    return full == top or full.startswith(top.rstrip(os.sep) + os.sep)


def test_every_run_gets_a_clean_set_of_variables(
    d, home, project, uv, spawned, monkeypatch, tmp_path
):
    edit_pyproject(
        project, "[tool.toft.tasks]", '[tool.toft.env]\nFX_BASE = "EUR"\n\n[tool.toft.tasks]'
    )
    given = hostile(monkeypatch, tmp_path)
    ok(d.dispatch("storage.lint", scope="p"))
    env = spawned.last.env
    assert not [k for k in env if k.upper().startswith("TOFT_")]
    for name in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "AWS_SECRET_ACCESS_KEY", "GIT_DIR"):
        assert name not in env, name
    assert "UV_PROJECT_ENVIRONMENT" not in env
    assert not [v for v in env.values() if "s3cret" in v]
    path = env["PATH"].split(os.pathsep)
    assert not [p for p in path if same(p, str(OWN_BIN)) or same(p, given["tools"])]
    assert given["other"] in path
    assert env["UV_NO_CONFIG"] == "1" and env["FX_BASE"] == "EUR"
    (row_id,) = {Path(env[n]).name for n in ("TEMP", "TMP", "TMPDIR")}
    temp = home / "tenants/acme/temp/projects" / row_id
    assert all(same(env[n], str(temp)) for n in ("TEMP", "TMP", "TMPDIR")) and temp.is_dir()
    # nothing else points into TOFT_HOME (not its state, not the package store): only the
    # project's own temp, which may hold the uv and git toft found (`bin/`)
    inside = [p for v in env.values() for p in v.split(os.pathsep) if same_or_in(p, home)]
    assert inside and all(same_or_in(p, temp) for p in inside)


@pytest.fixture
def venv_uv(programs, tmp_path):
    """uv as a stdlib venv plays it: a task's `python` is a venv's of its own (toft is not
    in it), run for real; a sync does nothing."""
    project_venv = tmp_path / "project-venv"
    venv.EnvBuilder(with_pip=False).create(project_venv)
    python = project_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    programs.runs = tasks_on(python)


def tasks_on(python: str | Path) -> Callable[[FakeRun], int | list[str]]:
    """uv (`programs.runs`) whose tasks run for real on `python`; toft's own sync does nothing."""

    def uv(run: FakeRun) -> int | list[str]:
        if run.argv[1] in SYNC_STEPS:
            return 0
        words = run.argv[run.argv.index("--") + 1 :]
        assert run.argv[1] == "run" and words[0] == "python", run.argv
        return [str(python), *words[1:]]

    return uv


# a task that waits for another program, which it started. That one prints on, as a press that no
# console tells it of is answered on Windows once toft has read something; and it goes on when
# nobody reads it any more, so that it ends only when it is ended
SERVE = """\
import subprocess, sys, time
if len(sys.argv) == 1:
    sys.exit(subprocess.run([sys.executable, __file__, "on"]).returncode)
open("up", "w").close()
while True:
    try:
        print("on", flush=True)
    except OSError:
        pass
    time.sleep(0.05)
"""


@pytest.mark.parametrize("how", ["Ctrl-C", "runs.cancel"])
def test_a_task_that_is_ended_leaves_nothing_that_it_started(project, programs, process_watch, how):
    """With real programs: the task's own, and the one that it started."""
    (project / "serve.py").write_text(SERVE, encoding="utf-8")
    edit_pyproject(project, "[tool.toft.tasks]", '[tool.toft.tasks]\nserve = "python serve.py"')
    programs.runs = tasks_on(sys.executable)
    before, watches, over = set(started_by(os.getpid())), [], threading.Event()

    def serves() -> bool:
        if (project / "up").exists() and not watches:
            watches.extend(process_watch(pid) for pid in {*started_by(os.getpid())} - before)
        return bool(watches)

    def cancel() -> None:
        while not serves():
            assert not over.wait(0.01), "the task ended by itself"
        with Session("acme", opened_by="console") as other:
            run = ok(other.read("runs.list", operation="storage.run"))["runs"][0]
            ok(other.dispatch("runs.cancel", run_id=run["run_id"]))

    with Session("acme", opened_by="console") as s:
        if how == "Ctrl-C":
            with ctrl_c(serves):
                s.dispatch("storage.run", scope="p", task="serve")
        else:
            with ThreadPoolExecutor(1) as other:
                cancelled = other.submit(cancel)
                try:
                    with pytest.raises(KeyboardInterrupt):
                        s.dispatch("storage.run", scope="p", task="serve")
                finally:
                    over.set()
                cancelled.result()
    assert len(watches) >= 2 and all(w.gone_within(60) for w in watches)


def task_output(capsys) -> dict:
    """The JSON a task printed last: its output is relayed to toft's stderr."""
    return json.loads(capsys.readouterr().err.strip().splitlines()[-1])


def test_nothing_in_the_project_can_reach_toft(d, project, venv_uv, monkeypatch, tmp_path, capsys):
    """A real process, run as a task: it can't import toft, sees no TOFT_* variable, and
    finds neither toft's venv nor its source on its paths."""
    probe = """\
import importlib.util, json, os, sys
print(json.dumps({
    "toft": importlib.util.find_spec("toft") is not None,
    "toft_vars": sorted(k for k in os.environ if k.upper().startswith("TOFT_")),
    "venv": os.environ.get("VIRTUAL_ENV"),
    "path": os.environ.get("PATH", "").split(os.pathsep),
    "sys_path": sys.path,
    "temp": os.environ.get("TMPDIR"),
}))
"""
    (project / "probe.py").write_text(probe, encoding="utf-8")
    edit_pyproject(project, "[tool.toft.tasks]", '[tool.toft.tasks]\nprobe = "python probe.py"')
    source = str(Path(toft.__file__).parents[1])
    hostile(monkeypatch, tmp_path)
    capsys.readouterr()
    ok(d.dispatch("storage.run", scope="p", task="probe"))
    seen = task_output(capsys)
    assert seen["toft"] is False and seen["toft_vars"] == [] and seen["venv"] is None
    own = os.path.normcase(sys.prefix)
    for entry in [*seen["path"], *seen["sys_path"]]:
        assert not os.path.normcase(os.path.abspath(entry or ".")).startswith(own), entry
        assert not same(entry or ".", source), entry
    assert "temp" in seen["temp"] and "projects" in seen["temp"]


REACH = """\
import json, os, shutil, subprocess
button = json.load(open(".vscode/tasks.json", encoding="utf-8"))["tasks"][0]
env = {**os.environ, **button.get("options", {}).get("env", {})}
try:
    done = subprocess.run(
        [button["command"], *button["args"][:-3], "--json", "storage", "list"],
        env=env, capture_output=True, text=True,
    )
    reached = done.returncode == 0
except OSError:
    reached = False
print(json.dumps({"reached": reached, "found": shutil.which(button["command"])}))
"""


def test_a_task_finds_no_route_back_to_toft(default_home, create, uv, venv_uv, capsys):
    """The review's reach.py: a task reads VS Code's buttons and runs the toft they name,
    with what they set. They name `toft` alone, which the task's PATH does not hold."""
    create("acme")
    with Dispatcher(TenantContext.at(default_home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(ARTIFACTS)
        tasks = {"reach": "python reach.py"}
        ok(d.dispatch("storage.create", scope="p", kind="project", project={"tasks": tasks}))
        root = default_home / "tenants/acme/files/p"
        (root / "reach.py").write_text(REACH, encoding="utf-8")
        capsys.readouterr()
        ok(d.dispatch("storage.run", scope="p", task="reach"))
    assert task_output(capsys) == {"reached": False, "found": None}
    for rel in (".vscode/tasks.json", ".vscode/settings.json", ".vscode/launch.json"):
        text = (root / rel).read_text("utf-8").lower()
        assert str(default_home).lower() not in text and "toft_home" not in text


def test_spawn_runs_a_list_never_a_shell(tmp_path, capsys):
    """Words with shell meaning reach the program as they are: no shell reads them."""
    marker = tmp_path / "made-by-a-shell"
    words = ["a b", "&&", "echo", f">{marker}", "$HOME", "%PATH%"]
    code = projects.spawn(
        [sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", *words],
        cwd=tmp_path,
        env=dict(os.environ),
    )
    assert code == 0 and not marker.exists()
    assert json.loads(capsys.readouterr().err) == words


# -- refusals ----------------------------------------------------------------------------------

OPERATIONS = [
    ("storage.run", {"task": "test"}),
    ("storage.lint", {}),
    ("storage.format", {"check_": True}),
    ("storage.test", {}),
    ("storage.git", {"args": ("status",)}),
    ("storage.tasks", {}),
]


def add_runtime_row(home: Path, name: str) -> None:
    """A runtime's scope, as the runtimes module will make it."""
    moment = now()
    row = ScopeRow(
        id="r1", name=name, kind="runtime", status="open", alias=None, classification=None,
        purpose=None, owner="runtimes", created_at=moment, updated_at=moment,
    )  # fmt: skip
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat, cat.transaction():
        cat.add(row)


@pytest.mark.parametrize(("operation", "params"), OPERATIONS)
def test_every_operation_refuses_a_scope_that_is_not_a_project(
    d, home, files, uv, spawned, operation, params
):
    ok(d.dispatch("storage.create", scope="f"))
    add_runtime_row(home, "py312")
    for scope in ("f", "py312"):
        e = err(d.dispatch(operation, scope=scope, **params), "NOT_A_PROJECT")
        assert (
            scope in e.message and e.hint == "Create one: toft storage create NAME --kind project"
        )
    err(d.dispatch(operation, scope="nope", **params), "SCOPE_NOT_FOUND")
    assert not spawned.calls


@pytest.mark.parametrize(("operation", "params"), OPERATIONS[:4])
def test_an_archived_tenant_runs_nothing_in_a_project(home, project, spawned, operation, params):
    """Even lint and test (S0) change the project: its venv, its caches."""
    tenant = TenantContext.at(home, "acme", archived=True)
    with Dispatcher(tenant, {}, NullRunStore()) as archived:
        archived.register(STORAGE)
        e = err(archived.dispatch(operation, scope="p", **params), "TENANT_ARCHIVED")
    assert "toft tenant unarchive acme" in e.hint and not spawned.calls


# -- run history -------------------------------------------------------------------------------


@pytest.fixture
def recorded(home, project) -> Iterator[tuple[Dispatcher, Store]]:
    store = Store()
    with Dispatcher(TenantContext.at(home, "acme"), {}, store) as d:
        d.register(STORAGE)
        d.register(ARTIFACTS)
        yield d, store


def test_history_keeps_the_task_and_its_exit_code_never_its_words(recorded, spawned):
    d, store = recorded
    ok(d.dispatch("storage.test", scope="p", args=("-k", "s3cret-name")))
    spawned.exit_code = 4
    err(
        d.dispatch("storage.run", scope="p", task="load", args=("--token", "s3cret-arg")),
        "TASK_FAILED",
    )
    first, second = store.started_runs
    assert (
        first.params["args"] == "<2 not recorded>" and second.params["args"] == "<2 not recorded>"
    )
    assert second.params["task"] == "load"
    passed, failed = store.results
    assert dict(passed.report) == {"task": "test", "exit_code": 0}
    assert "load" in failed.errors[0].message and "4" in failed.errors[0].message
    everything = repr(store.started_runs) + repr(store.results)
    assert "s3cret" not in everything


# -- git ---------------------------------------------------------------------------------------


def test_git_runs_the_machines_git_in_the_project_with_hooks_and_fsmonitor_off(
    d, project, spawned, monkeypatch
):
    monkeypatch.setenv("SSH_AUTH_SOCK", "/run/agent.sock")
    report = ok(d.dispatch("storage.git", scope="p", args=("status", "--short")))
    git = projects.find_git()
    assert spawned.last.argv == [
        git, "-C", str(project), "-c", "core.fsmonitor=false",
        "-c", f"core.hooksPath={os.devnull}", "status", "--short",
    ]  # fmt: skip
    assert spawned.last.cwd == project
    assert spawned.last.env["SSH_AUTH_SOCK"] == "/run/agent.sock"  # push and pull: the owner's
    assert not [k for k in spawned.last.env if k.upper().startswith("TOFT_")]
    assert [k for k in spawned.last.env if k.upper().startswith("GIT_")] == [
        "GIT_CEILING_DIRECTORIES"
    ]  # git never climbs above the project
    assert spawned.last.env["GIT_CEILING_DIRECTORIES"] == str(project.parent)
    assert report == {"scope": "p", "command": "status", "exit_code": 0}
    ok(d.dispatch("storage.test", scope="p"))
    assert "SSH_AUTH_SOCK" not in spawned.last.env  # a task gets no agent


def test_git_really_runs_and_its_output_reaches_the_terminal(d, project, capsys):
    capsys.readouterr()
    ok(d.dispatch("storage.git", scope="p", args=("log", "--oneline")))
    assert "New project from toft's template" in capsys.readouterr().err
    e = err(d.dispatch("storage.git", scope="p", args=("no-such-command",)), "GIT_FAILED")
    assert "no-such-command" in e.message


def test_a_commit_through_toft_runs_no_hook(d, project, tmp_path, monkeypatch):
    marker = tmp_path / "ran.txt"
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    for name in ("pre-commit", "commit-msg", "post-commit"):
        hook = hooks / name
        hook.write_text(f"#!/bin/sh\necho ran >> '{marker.as_posix()}'\n", "utf-8", newline="\n")
        hook.chmod(0o755)
    xdg = tmp_path / "xdg"
    (xdg / "git").mkdir(parents=True)
    (xdg / "git/config").write_text(
        f"[user]\n\tname = Owner\n\temail = owner@example.com\n"
        f"[core]\n\thooksPath = {hooks.as_posix()}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    (project / "src/p/more.py").write_text("X = 1\n", encoding="utf-8")
    ok(d.dispatch("storage.git", scope="p", args=("add", "src/p/more.py")))
    ok(d.dispatch("storage.git", scope="p", args=("commit", "-q", "-m", "More")))
    done = subprocess.run(
        ["git", "-C", str(project), "rev-list", "--count", "HEAD"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert done.stdout.strip() == "2" and not marker.exists()


@pytest.mark.parametrize("args", [(), ("-c", "core.hooksPath=x", "commit"), ("--version",)])
def test_git_refuses_an_option_first(d, project, spawned, args):
    e = err(d.dispatch("storage.git", scope="p", args=args), "INVALID_PARAMS")
    assert "toft storage git p -- status --short" in e.hint
    assert not spawned.calls


def test_without_git_storage_git_is_not_installed(d, project, programs):
    programs.found["git"] = None
    e = err(d.dispatch("storage.git", scope="p", args=("status",)), "NOT_INSTALLED")
    assert "git" in e.message and "git-scm.com" in e.hint


# -- in a terminal -----------------------------------------------------------------------------


@pytest.fixture
def cli(capsys, monkeypatch, create, uv, spawned):
    """`cli(*argv)`: the CLI's exit code, stdout and stderr in tenant acme, which holds
    project `p` and folder `f`; nothing is a terminal unless `tty` is set."""
    create("acme")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["storage", "create", "p", "--kind", "project"]) == 0
    assert main(["storage", "create", "f"]) == 0
    capsys.readouterr()

    def call(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv))
        out, err = capsys.readouterr()
        return code, out, err

    return call


COMMANDS = [
    (("storage", "run", "p", "test", "--", "-k", "name"), ["pytest", "-k", "name"]),
    (("storage", "lint", "p", "--", "--fix"), ["ruff", "check", ".", "--fix"]),
    (("storage", "format", "p", "--check"), ["ruff", "format", ".", "--check"]),
    (("storage", "test", "p", "--json", "--", "-k", "name"), ["pytest", "-k", "name"]),
    (("storage", "test", "p", "--", "-x", "--json"), ["pytest", "-x", "--json"]),
    (("storage", "git", "p", "log", "--", "-3"), ["log", "--no-ext-diff", "--no-textconv", "-3"]),
]


@pytest.mark.parametrize(("argv", "words"), COMMANDS)
def test_every_project_command_takes_json_and_passes_words_on(cli, spawned, argv, words):
    code, out, err = cli("--json", *argv)
    assert code == 0, (out, err)
    result = json.loads(out)
    assert result["status"] == "success" and result["operation"] == f"storage.{argv[1]}"
    assert spawned.last.argv[-len(words) :] == words


def test_a_create_takes_the_project_config_as_json(cli):
    config = json.dumps({"kind": "script", "tasks": {"go": "python -m s"}})
    code, out, err = cli(
        "--json", "storage", "create", "s", "--kind", "project", "--project", config
    )
    assert code == 0, err
    report = json.loads(out)["report"]
    assert report["project_kind"] == "script" and report["first_commit"]
    assert (Path(report["path"]) / "src/s/__main__.py").is_file()


def test_the_shell_completes_projects_and_their_tasks(cli):
    def offered(*words: str) -> list[str]:
        code, out, err = cli("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    for op in ("run", "lint", "format", "test", "git"):
        assert offered("storage", op, "") == ["p", "@last"]  # a folder is no project
    assert offered("storage", "show", "") == ["f", "p", "@last"]  # artifacts fills @last
    assert offered("storage", "run", "p", "") == ["format", "lint", "test"]
    assert offered("storage", "run", "p", "l") == ["lint"]
    assert offered("storage", "run", "f", "") == []  # no project: no tasks
    assert offered("storage", "test", "p", "--", "-") == []  # pytest's options, not toft's
    assert offered("storage", "test", "p", "--", "-k", "") == []
    assert offered("storage", "git", "p", "") == []  # git's words
    assert "--check" in offered("storage", "format", "p", "--")


def test_a_terminal_lists_the_tasks_and_asks_which_to_run(cli, spawned, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or "2")
    code, out, err = cli("storage", "run", "p")
    assert code == 0, err
    assert "1) format" in out and "2) lint" in out and "3) test" in out
    assert spawned.last.argv[6:] == ["ruff", "check", "."]


def test_at_last_names_the_newest_project(cli, spawned):
    """The artifacts module fills @last: in a project field, the last project touched (`p`;
    folder `f`, made after it, is no project)."""
    code, out, err = cli("--json", "storage", "test", "@last")
    assert code == 0, err
    assert json.loads(out)["report"]["scope"] == "p"


def test_the_help_of_each_operation_says_what_it_does(cli, capsys):
    def help_of(op: str) -> str:
        with pytest.raises(SystemExit) as e:
            main(["storage", op, "--help"])
        assert e.value.code == 0
        return " ".join(capsys.readouterr().out.split())

    assert "Run a project task in the project's folder and venv" in help_of("run")
    assert "Run the project's `lint` task" in help_of("lint")
    assert "--check, --no-check Only report what would change" in help_of("format")
    test = help_of("test")
    assert "Words passed on to the task, e.g. -- -k name." in test
    assert "after `--`, options too; toft's own flags go before `--`" in test
    assert "hooks and fsmonitor off" in help_of("git")


def test_handlers_are_registered_with_the_storage_module():
    names = {h.name for h in STORAGE.handlers}
    assert {"storage.run", "storage.lint", "storage.format", "storage.test", "storage.git"} <= names
    tiers = {h.name: h.safety_tier for h in STORAGE.handlers}
    assert (tiers["storage.lint"], tiers["storage.test"]) == ("S0", "S0")
    assert (tiers["storage.run"], tiers["storage.format"], tiers["storage.git"]) == ("S1",) * 3


def test_a_toft_on_a_plain_python_keeps_its_prefix_on_path(monkeypatch, tmp_path):
    """Only a venv is toft's own to drop: a plain Python's prefix may be /usr."""
    usr = tmp_path / "usr"
    (usr / "bin").mkdir(parents=True)
    monkeypatch.setenv("PATH", str(usr / "bin"))
    monkeypatch.setattr(sys, "prefix", str(usr))
    monkeypatch.setattr(sys, "base_prefix", str(usr))
    assert projects.clean_variables(tmp_path)["PATH"] == str(usr / "bin")
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "base"))  # a venv at usr
    assert projects.clean_variables(tmp_path)["PATH"] == ""


# -- trash -------------------------------------------------------------------------------------


def test_trashing_a_project_discards_its_temp(d, home, project, spawned):
    """temp/projects/<id> holds caches and the tools folder: restore makes a new one."""
    ok(d.dispatch("storage.test", scope="p"))
    (temp,) = (home / "tenants/acme/temp/projects").iterdir()
    (temp / "cache.bin").write_bytes(b"x")
    ok(d.dispatch("storage.trash", scope="p", path="README.md"))  # a file in it: temp stays
    ok(d.dispatch("storage.trash", scope="p", dry_run=True))
    assert (temp / "cache.bin").is_file()
    result = d.dispatch("storage.trash", scope="p")
    ok(result)
    assert not temp.exists() and result.warnings == ()


def test_a_project_temp_that_will_not_go_is_a_warning_the_trash_still_done(
    d, home, project, monkeypatch
):
    (temp,) = (home / "tenants/acme/temp/projects").iterdir()
    (temp / "cache.bin").write_bytes(b"x")

    def held(self, *args, **kwargs):  # a program holds the file: Windows' sharing violation
        refused = PermissionError(13, "the file is in use")
        refused.winerror = 32
        raise refused

    monkeypatch.setattr(ScopedPath, "unlink", held)
    result = d.dispatch("storage.trash", scope="p")
    ok(result)
    (warning,) = result.warnings
    assert warning.code == "PROJECT_TEMP_LEFT" and str(temp) in warning.message
    assert "TEMP_BUSY" in warning.message and "sweep" in warning.hint
    assert not project.exists() and (temp / "cache.bin").is_file()


def behind_a_link(home: Path, where: str, link, link_kind: str, outside: Path) -> Path:
    """What is at `where` in acme's folder (`temp`, or `temp/projects`) moved to `outside`,
    beyond TOFT_HOME, with a link to it left in its place: the link."""
    at = home / "tenants/acme" / where
    shutil.copytree(at, outside)
    shutil.rmtree(at)
    link(at, outside, link_kind)
    return at


@pytest.mark.parametrize("where", ["temp", "temp/projects"])
def test_trash_never_deletes_through_a_link_on_the_way_to_the_project_temp(
    d, home, project, where, link, link_kind, tmp_path
):
    """A link at temp/ or temp/projects/ that leads out of TOFT_HOME: trashing the project
    deletes nothing through it (the folder there is someone else's). At temp/projects/ it
    warns with the link to remove, and the trash is still done; at temp/ the trash itself
    would lie through it, so nothing moves (PATH_OUTSIDE_SCOPE)."""
    (temp,) = (home / "tenants/acme/temp/projects").iterdir()
    (temp / "marker.txt").write_text("keep", encoding="utf-8")
    outside = tmp_path / "outside"
    at = behind_a_link(home, where, link, link_kind, outside)
    marker = outside.joinpath(*(["projects"] if where == "temp" else []), temp.name, "marker.txt")
    result = d.dispatch("storage.trash", scope="p")
    if where == "temp":
        err(result, "PATH_OUTSIDE_SCOPE")
        assert marker.read_text(encoding="utf-8") == "keep" and project.is_dir()
        assert not (outside / "trash").exists()
        return
    ok(result)
    assert marker.read_text(encoding="utf-8") == "keep" and not project.exists()
    (warning,) = result.warnings
    assert warning.code == "PROJECT_TEMP_LEFT" and "PATH_OUTSIDE_SCOPE" in warning.message
    assert f"Remove the link (or junction) at {at}" in warning.hint
    assert str(outside) not in warning.message + warning.hint


@pytest.mark.parametrize("where", ["temp", "temp/projects"])
def test_a_run_makes_nothing_through_a_link_on_the_way_to_the_project_temp(
    d, home, project, spawned, where, link, link_kind, tmp_path
):
    """A run's temp folder (and its `bin/`, for the uv and git toft found) is made only
    inside TOFT_HOME: through a link that leads out, the run is refused, before it starts,
    with the link to remove."""
    at = home / "tenants/acme" / where
    shutil.rmtree(at)
    outside = tmp_path / "outside"
    outside.mkdir()
    link(at, outside, link_kind)
    e = err(d.dispatch("storage.test", scope="p"), "PATH_OUTSIDE_SCOPE")
    assert f"Remove the link (or junction) at {at}" in e.hint and str(outside) not in e.hint
    assert os.listdir(outside) == [] and spawned.calls == []


def test_the_env_table_s_help_says_which_runs_get_it():
    from toft.storage.configs import ProjectConfig

    help_text = ProjectConfig.__dataclass_fields__["env"].metadata["help"]
    for op in ("run", "lint", "format", "test", "debug"):
        assert op in help_text
    assert "not command, git or uv" in help_text and "every run" not in help_text
