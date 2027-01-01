"""The connected project template: `storage.create --kind project` writes a project that is
ready to work on in VS Code, then makes its first git commit. Git is real here (it needs no
network); uv is never run, only found."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path

import pytest

from toft.core.tenant import TenantContext, toft_home
from toft.storage import projects
from toft.storage.catalog import StorageCatalog
from toft.testing import clock_at

from .conftest import err, ok, remove_git

CONFIG = {
    "purpose": "Monthly FX load",
    "dependencies": ["httpx>=0.27"],
    "tasks": {"load": "python -m fx_rates --all", "test": "pytest -x"},
    "env": {"FX_BASE": "EUR"},
    "secrets": {"API": "fx-api"},
}
DEV = ("debugpy", "ipykernel", "pytest", "pytest-cov", "ruff")
# a lower bound and a cap on the next major: `ruff>=0.17,<0.18`, `pytest>=9,<10`
BOUNDED = re.compile(r"^(?P<name>[a-z-]+)>=(?P<low>[0-9.]+),<(?P<cap>[0-9.]+)$")


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )
    return done.stdout


def files_in(root: Path) -> list[str]:
    """Every file under `root`, `.git` left out, as `/`-separated relative paths."""
    found = []
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        if path.is_file() and not rel.startswith(".git/"):
            found.append(rel)
    return sorted(found)


def make(d, scope="jobs/fx.rates", **config) -> dict:
    return ok(d.dispatch("storage.create", scope=scope, kind="project", project=config))


def rows(home) -> list[str]:
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        return [r.name for r in cat.scopes()]


# -- pyproject.toml ----------------------------------------------------------------------------


def test_pyproject_installs_the_package_and_wires_the_tools(d, files, uv):
    make(d, **CONFIG)
    meta = tomllib.loads((files / "jobs/fx.rates/pyproject.toml").read_text("utf-8"))
    project = meta["project"]
    assert (project["name"], project["version"]) == ("fx-rates", "0.1.0")
    assert project["description"] == "Monthly FX load"
    assert project["requires-python"] == ">=3.12"
    assert project["dependencies"] == ["httpx>=0.27"]
    # a build setting: uv sync installs src/fx_rates in editable mode
    assert meta["build-system"]["build-backend"] == "hatchling.build"
    assert BOUNDED.match(meta["build-system"]["requires"][0])["name"] == "hatchling"
    assert meta["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["src/fx_rates"]
    dev = [BOUNDED.match(r) for r in meta["dependency-groups"]["dev"]]
    assert all(dev), meta["dependency-groups"]["dev"]
    assert sorted(m["name"] for m in dev) == list(DEV)
    for m in dev:  # the cap is the next major (0.x: the next minor)
        low, cap = m["low"].split("."), m["cap"].split(".")
        assert cap == ([low[0], str(int(low[1]) + 1)] if low[0] == "0" else [str(int(low[0]) + 1)])
    assert meta["tool"]["ruff"]["line-length"] == 100
    assert meta["tool"]["ruff"]["lint"]["select"] == ["E", "F", "I", "B", "UP", "SIM"]
    pytest_ = meta["tool"]["pytest"]["ini_options"]
    assert pytest_["testpaths"] == ["tests"] and "--cov=fx_rates" in pytest_["addopts"]
    toft = meta["tool"]["toft"]
    assert toft["kind"] == "library"
    assert toft["tasks"] == {
        "lint": "ruff check .",
        "format": "ruff format .",
        "test": "pytest -x",  # the owner's task wins on a clash
        "load": "python -m fx_rates --all",
    }
    assert toft["env"] == {"FX_BASE": "EUR"} and toft["secrets"] == {"API": "fx-api"}
    # its own workspace, and nothing more: the index, as every project, never the package store
    assert meta["tool"]["uv"] == {"workspace": {"members": []}}


def test_the_default_tasks_need_no_config(d, files, uv):
    make(d, scope="plain")
    meta = tomllib.loads((files / "plain/pyproject.toml").read_text("utf-8"))
    assert meta["tool"]["toft"]["tasks"] == {
        "lint": "ruff check .",
        "format": "ruff format .",
        "test": "pytest",
    }
    assert "env" not in meta["tool"]["toft"] and "secrets" not in meta["tool"]["toft"]


@pytest.mark.parametrize(
    ("scope", "package"),
    [("a/b", "b"), ("x/2026.q3", "p_2026_q3"), ("json", "p_json"), ("pytest", "p_pytest")],
)
def test_the_package_is_named_from_the_last_segment(d, files, uv, scope, package):
    """A name Python can import, that shadows no standard module and no dev tool."""
    make(d, scope=scope)
    assert (files / scope / "src" / package / "__init__.py").is_file()
    meta = tomllib.loads((files / scope / "pyproject.toml").read_text("utf-8"))
    assert meta["project"]["name"] == package.replace("_", "-")


def test_text_values_are_escaped_into_toml(d, files, uv):
    tricky = 'a "quoted" \\ value\nwith a line\x7f'
    make(d, scope="p", purpose=tricky, env={"NOTE": tricky}, tasks={"t": 'echo "x"'})
    meta = tomllib.loads((files / "p/pyproject.toml").read_text("utf-8"))
    assert meta["tool"]["toft"]["env"]["NOTE"] == tricky
    assert meta["tool"]["toft"]["tasks"]["t"] == 'echo "x"'
    assert meta["project"]["description"] == 'a "quoted" \\ value with a line\x7f'


# -- the folders and files ---------------------------------------------------------------------


def test_the_project_has_its_folders_and_agent_files(d, files, uv):
    report = make(d, **CONFIG)
    root = files / "jobs/fx.rates"
    for rel in (
        "src/fx_rates/__init__.py", "tests/conftest.py", "tests/test_fx_rates.py",
        "notebooks/.gitkeep", "inputs/.gitkeep", "outputs/.gitkeep", "README.md",
        "CHANGELOG.md", ".editorconfig", ".python-version", ".gitignore", "AGENTS.md",
        "CLAUDE.md",
    ):  # fmt: skip
        assert (root / rel).is_file(), rel
    assert sorted(report["files"]) == files_in(root)
    assert (root / ".python-version").read_text("utf-8") == "3.12\n"
    assert (root / "CLAUDE.md").read_text("utf-8") == "@AGENTS.md\n"
    agents = (root / "AGENTS.md").read_text("utf-8")
    assert ".toft/docs/" in agents and "toft storage test jobs/fx.rates" in agents
    test = (root / "tests/test_fx_rates.py").read_text("utf-8")
    assert "import fx_rates" in test and "def test_" in test
    ignored = (root / ".gitignore").read_text("utf-8").splitlines()
    for line in (".toft/", "inputs/*", "!inputs/.gitkeep", "outputs/*", "!outputs/.gitkeep"):
        assert line in ignored
    for line in (".venv/", "__pycache__/", ".pytest_cache/", ".ruff_cache/", ".coverage"):
        assert line in ignored
    assert "end_of_line = lf" in (root / ".editorconfig").read_text("utf-8")
    assert "Monthly FX load" in (root / "README.md").read_text("utf-8")


def test_every_file_has_unix_line_ends_and_is_utf8(d, files, uv):
    make(d, **CONFIG)
    root = files / "jobs/fx.rates"
    for rel in files_in(root):
        data = (root / rel).read_bytes()
        assert b"\r" not in data, rel
        data.decode("utf-8")


# -- .vscode -----------------------------------------------------------------------------------


def vscode(root: Path, name: str) -> dict:
    return json.loads((root / ".vscode" / name).read_text("utf-8"))


def test_vscode_settings_point_at_the_project_venv(d, files, uv):
    make(d, **CONFIG)
    settings = vscode(files / "jobs/fx.rates", "settings.json")
    venv_python = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
    assert settings["python.defaultInterpreterPath"] == "${workspaceFolder}/" + venv_python
    assert settings["python.testing.pytestEnabled"] is True
    assert settings["python.testing.unittestEnabled"] is False
    assert settings["python.testing.pytestArgs"] == ["tests"]
    python = settings["[python]"]
    assert python["editor.defaultFormatter"] == "charliermarsh.ruff"
    assert python["editor.formatOnSave"] is True
    assert settings["notebook.formatOnSave.enabled"] is True
    assert settings["jupyter.notebookFileRoot"] == "${workspaceFolder}"
    hidden = {k for k, v in settings["files.exclude"].items() if v}
    assert {"**/__pycache__", "**/.pytest_cache", "**/.ruff_cache"} <= hidden
    # uv is on the owner's own PATH, where toft found it: no machine path in the project
    assert not [k for k in settings if k.startswith("terminal.integrated.env")]


@pytest.mark.parametrize(
    ("platform", "python"),
    [
        ("win32", ".venv/Scripts/python.exe"),
        ("linux", ".venv/bin/python"),
        ("darwin", ".venv/bin/python"),
    ],
)
def test_vscode_settings_follow_the_platform(platform, python):
    from toft.storage.configs import ProjectConfig
    from toft.storage.template import Template, project_files

    made = project_files(
        Template(
            scope="p", config=ProjectConfig(), debug_port=20001, tenant="acme", platform=platform
        )
    )
    settings = json.loads(made[".vscode/settings.json"])
    assert settings["python.defaultInterpreterPath"] == "${workspaceFolder}/" + python


@pytest.fixture
def at_default(default_home, create, uv):
    """A Dispatcher on the only tenant, acme, in toft's default home."""
    from toft.artifacts import MODULE as ARTIFACTS
    from toft.dispatch import Dispatcher, NullRunStore
    from toft.storage import MODULE as STORAGE

    home = default_home
    create("acme")
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(ARTIFACTS)
        yield d, home / "tenants/acme/files"


def test_vscode_buttons_call_toft_by_name_for_the_operations_there_are(at_default):
    """Main's toft, from the owner's own PATH: the project is told no path to it. They name the only
    tenant that there is too, as the next one would make toft ask, and git keeps no such name."""
    d, files = at_default
    make(d, **CONFIG)
    root = files / "jobs/fx.rates"
    tasks = vscode(root, "tasks.json")
    ops = {}
    for task in tasks["tasks"]:
        assert task["type"] == "process"  # no shell between VS Code and toft
        assert task["command"] == "toft"
        assert "options" not in task  # no TOFT_HOME
        *level, area, op, scope = task["args"][:5]
        assert (level, area, scope) == (["--tenant", "acme"], "storage", "jobs/fx.rates")
        ops[op] = task["label"]
    ops_ = ("lint", "format", "test", "sync", "lock", "add", "debug")
    assert ops == {op: f"toft: {op}" for op in ops_}
    # add asks for its package, debug for its task
    assert [i["id"] for i in tasks["inputs"]] == ["package", "task"]
    assert ".vscode/tasks.json" in (root / ".gitignore").read_text("utf-8").splitlines()
    assert ".vscode/tasks.json" not in git(root, "ls-files").split()


def test_a_home_toft_does_not_take_by_default_stays_out_of_git(d, files, uv):
    """Here TOFT_HOME is set: the buttons need it, and they are this machine's own, git-ignored and
    never committed."""
    make(d, **CONFIG)
    root = files / "jobs/fx.rates"
    for task in vscode(root, "tasks.json")["tasks"]:
        assert task["command"] == "toft"
        assert task["args"][:3] == ["--tenant", "acme", "storage"]
        assert task["options"]["env"] == {"TOFT_HOME": str(toft_home())}
    assert ".vscode/tasks.json" in (root / ".gitignore").read_text("utf-8").splitlines()
    assert ".vscode/tasks.json" not in git(root, "ls-files").split()
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""


def committed_text(root: Path) -> dict[str, str]:
    """Each file of the first commit, as git holds it."""
    return {rel: git(root, "show", f"HEAD:{rel}") for rel in git(root, "ls-files").split()}


def spellings(path: str | Path) -> set[str]:
    """`path` as a file could hold it: as is, with `/`, and escaped for JSON or TOML."""
    text = str(path)
    return {s.lower() for s in (text, Path(text).as_posix(), text.replace("\\", "\\\\"))}


@pytest.mark.parametrize("where", ["default", "set"])
def test_the_first_commit_holds_no_machine_path(where, request):
    if where == "default":
        d, files = request.getfixturevalue("at_default")
    else:
        d, files = request.getfixturevalue("d"), request.getfixturevalue("files")
        request.getfixturevalue("uv")
    make(d, **CONFIG)
    needles = spellings(Path.home()) | spellings(toft_home()) | spellings(sys.prefix)
    for rel, text in committed_text(files / "jobs/fx.rates").items():
        found = [n for n in needles if n in text.lower()]
        assert not found, (rel, found)


def debug_port(name: str) -> int | None:
    """Project `name`'s debug port, as the catalog keeps it."""
    with StorageCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as cat:
        row = cat.scope(name)
        assert row is not None
        return cat.debug_port(row.id)


def test_vscode_launch_attaches_to_a_debug_run_and_debugs_the_current_test_file(d, files, uv):
    """Attaching to a debug run toft started (`storage.debug`, which waits on 127.0.0.1 at
    the project's own port), then debugging the current test file."""
    make(d, **CONFIG)
    attach, test_file = vscode(files / "jobs/fx.rates", "launch.json")["configurations"]
    assert (attach["type"], attach["request"]) == ("debugpy", "attach")
    assert attach["connect"] == {"host": "127.0.0.1", "port": debug_port("jobs/fx.rates")}
    assert "env" not in attach
    assert (test_file["type"], test_file["request"], test_file["module"]) == (
        "debugpy",
        "launch",
        "pytest",
    )
    assert "${file}" in test_file["args"] and "--no-cov" in test_file["args"]
    assert "env" not in test_file  # never a value toft holds


def test_each_project_gets_a_debug_port_of_its_own(d, files, uv):
    """Chosen once, kept in the catalog and written into the project's launch.json: project
    B's Attach never joins project A's waiting run."""
    ports = {}
    for name in ("a", "b", "c"):
        make(d, scope=name)
        ports[name] = debug_port(name)
        (attach, _) = vscode(files / name, "launch.json")["configurations"]
        assert attach["connect"]["port"] == ports[name]
    assert len(set(ports.values())) == 3
    assert all(p in projects.DEBUG_PORTS for p in ports.values())


def test_a_project_create_undoes_keeps_no_debug_port(d, files, uv, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(projects, "first_commit", fail)
    assert not d.dispatch("storage.create", scope="gone", kind="project").ok
    with StorageCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as cat:
        assert cat.debug_ports() == set()


def test_vscode_recommends_the_extensions(d, files, uv):
    make(d, **CONFIG)
    assert vscode(files / "jobs/fx.rates", "extensions.json")["recommendations"] == [
        "ms-python.python",
        "ms-python.vscode-pylance",
        "charliermarsh.ruff",
        "ms-toolsai.jupyter",
    ]


# -- kinds -------------------------------------------------------------------------------------


def test_a_library_is_ready_to_build_and_version(d, files, uv):
    with clock_at(datetime(2031, 5, 6, 0, 5)):  # the computer's own time: in UTC maybe the 5th
        make(d, scope="lib", kind="library")
    root = files / "lib"
    assert (root / "src/lib/py.typed").is_file()
    changelog = (root / "CHANGELOG.md").read_text("utf-8")
    assert "## [Unreleased]" in changelog and "## [0.1.0] - 2031-05-06\n" in changelog
    meta = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    assert meta["project"]["version"] == "0.1.0" and meta["project"]["readme"] == "README.md"


def test_a_script_has_a_command_for_its_main(d, files, uv):
    make(d, scope="tools/fx", kind="script")
    root = files / "tools/fx"
    meta = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    assert meta["project"]["scripts"] == {"fx": "fx.__main__:main"}
    assert "def main() -> None:" in (root / "src/fx/__main__.py").read_text("utf-8")
    assert "## [0.1.0]" not in (root / "CHANGELOG.md").read_text("utf-8")


@pytest.mark.parametrize("kind", ["prototype", "experiment"])
def test_a_prototype_or_an_experiment_has_a_first_notebook(d, files, uv, kind):
    make(d, scope="try", kind=kind)
    (notebook,) = (files / "try/notebooks").glob("*.ipynb")
    data = json.loads(notebook.read_text("utf-8"))
    assert data["nbformat"] == 4
    code = [c for c in data["cells"] if c["cell_type"] == "code"]
    assert code and all(c["outputs"] == [] and c["execution_count"] is None for c in code)
    assert "import p_try" in "".join(code[0]["source"])  # `try` is a keyword: p_try


def test_a_benchmark_has_one_benchmark_and_a_bench_task(d, files, uv):
    make(d, scope="speed", kind="benchmark")
    root = files / "speed"
    (bench,) = (root / "benchmarks").glob("*.py")
    meta = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    assert meta["tool"]["toft"]["tasks"]["bench"] == f"python benchmarks/{bench.name}"


def test_a_component_gets_none_of_the_extras(d, files, uv):
    make(d, scope="part", kind="component")
    root = files / "part"
    assert not (root / "benchmarks").exists() and not (root / "src/part/py.typed").exists()
    assert not list((root / "notebooks").glob("*.ipynb"))
    assert "scripts" not in tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]


@pytest.mark.parametrize(
    "kind", ["library", "component", "prototype", "experiment", "benchmark", "script"]
)
def test_the_generated_code_passes_ruff(d, files, uv, kind):
    """What `lint` and `format --check` run, with the ruff the template pins (toft's own)."""
    make(d, scope="p", kind=kind)
    ruff = Path(sys.prefix) / ("Scripts/ruff.exe" if os.name == "nt" else "bin/ruff")
    root = files / "p"
    for argv in ([str(ruff), "check", "."], [str(ruff), "format", "--check", "."]):
        done = subprocess.run(argv, cwd=root, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr


# -- git ---------------------------------------------------------------------------------------


def test_creation_ends_with_one_first_commit_holding_every_file(d, files, uv):
    report = make(d, **CONFIG)
    root = files / "jobs/fx.rates"
    assert git(root, "rev-list", "--count", "HEAD").strip() == "1"
    assert report["first_commit"] == git(root, "rev-parse", "HEAD").strip()
    assert git(root, "status", "--porcelain", "--untracked-files=all") == ""
    # git-ignored: what names this tenant and TOFT_HOME, and the folder of copies toft writes
    local = [".vscode/tasks.json", ".toft/docs/README.md"]
    assert sorted(git(root, "ls-files").split()) == [f for f in files_in(root) if f not in local]
    assert not (root / ".git/hooks").exists() or not list((root / ".git/hooks").iterdir())


def test_nothing_of_gits_goes_on_after_the_first_commit(d, files, uv, tmp_path, monkeypatch):
    """git starts its maintenance after a commit, and does not wait for it: a new project has
    nothing for it to do, and may be taken away at once."""
    events = tmp_path / "events.jsonl"
    config = tmp_path / "xdg/git/config"
    config.parent.mkdir(parents=True)
    config.write_text(f'[trace2]\n\teventTarget = "{events.as_posix()}"\n', encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    make(d, **CONFIG)
    said = events.read_text(encoding="utf-8")
    assert '"commit"' in said and "maintenance" not in said.replace("maintenance.auto", "")


def test_git_runs_with_hooks_and_fsmonitor_off(d, files, uv, tmp_path, monkeypatch):
    """A global config that sets a hooks path, an fsmonitor and an init template with hooks:
    none of them runs, and the new repo holds no hook."""
    marker = tmp_path / "ran.txt"
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    script = f"#!/bin/sh\necho ran >> '{marker.as_posix()}'\nexit 1\n"
    for name in ("pre-commit", "commit-msg", "post-commit"):
        (hooks / name).write_text(script, encoding="utf-8", newline="\n")
        (hooks / name).chmod(0o755)
    template = tmp_path / "template"
    (template / "hooks").mkdir(parents=True)
    (template / "hooks/pre-commit").write_text(script, encoding="utf-8", newline="\n")
    xdg = tmp_path / "xdg"
    (xdg / "git").mkdir(parents=True)
    (xdg / "git/config").write_text(
        f"[core]\n\thooksPath = {hooks.as_posix()}\n"
        f"\tfsmonitor = {(hooks / 'pre-commit').as_posix()}\n"
        f"[init]\n\ttemplateDir = {template.as_posix()}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    make(d, **CONFIG)
    root = files / "jobs/fx.rates"
    assert not marker.exists()
    assert not (root / ".git/hooks/pre-commit").exists()


def test_without_git_it_is_not_installed_and_nothing_is_made(d, home, files, uv, programs):
    programs.found["git"] = None
    e = err(d.dispatch("storage.create", scope="p", kind="project"), "NOT_INSTALLED")
    assert "git" in e.message and "git" in e.hint.lower()
    assert not (files / "p").exists() and rows(home) == []


def test_without_uv_it_is_not_installed_and_nothing_is_made(d, home, files, programs):
    programs.found["uv"] = None
    e = err(d.dispatch("storage.create", scope="p", kind="project"), "NOT_INSTALLED")
    assert "uv" in e.message and "uv" in e.hint
    assert not (files / "p").exists() and rows(home) == []


def test_a_failed_first_commit_leaves_no_row_folder_or_git(d, home, files, uv, programs):
    def failing(argv, **how):
        failed = subprocess.CompletedProcess(argv, 1)
        return failed if "commit" in argv else programs.real.ask(argv, **how)

    programs.asks = failing
    err(d.dispatch("storage.create", scope="a/p", kind="project", project=CONFIG), "GIT_FAILED")
    assert not (files / "a").exists() and rows(home) == []
    # an adopted folder keeps its own files; only what toft wrote goes, its .git too
    (files / "q").mkdir(parents=True)
    (files / "q/data.csv").write_text("a\n", encoding="utf-8")
    err(d.dispatch("storage.create", scope="q", kind="project"), "GIT_FAILED")
    assert sorted(p.name for p in (files / "q").iterdir()) == ["data.csv"]
    assert rows(home) == []


def test_a_failed_write_leaves_nothing(d, home, files, uv, monkeypatch):
    from toft.storage import template

    real = template.project_files

    def with_a_bad_one(t):
        made = real(t)
        made["src/../../escape.txt"] = "x"  # storage refuses it: the scaffold must undo
        return made

    monkeypatch.setattr(template, "project_files", with_a_bad_one)
    err(d.dispatch("storage.create", scope="p", kind="project"), "PATH_OUTSIDE_SCOPE")
    assert not (files / "p").exists() and not (files / "escape.txt").exists()
    assert rows(home) == []


def test_an_adopted_folder_keeps_its_files_and_commits_only_toft_ones(d, files, uv):
    root = files / "old"
    root.mkdir(parents=True)
    (root / "README.md").write_text("mine\n", encoding="utf-8")
    (root / "notes.txt").write_text("x\n", encoding="utf-8")
    report = make(d, scope="old")
    assert (root / "README.md").read_text("utf-8") == "mine\n"
    assert report["kept"] == ["README.md"] and "README.md" not in report["files"]
    tracked = git(root, "ls-files").split()
    assert "notes.txt" not in tracked and "README.md" not in tracked
    assert "pyproject.toml" in tracked


def test_a_folder_with_a_repo_keeps_it_and_gets_no_commit(d, files, uv):
    root = files / "repo"
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    report = make(d, scope="repo")
    assert report["first_commit"] is None and "git" in report["note"]
    assert subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"]).returncode != 0


# -- nothing secret, nothing of toft's state ---------------------------------------------------


def test_no_secret_and_no_state_is_written_into_the_project(d, files, uv, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://me:pr0xy-s3cret@proxy:3128")
    monkeypatch.setenv("UV_INDEX_URL", "https://tok:1ndex-s3cret@mirror/simple")
    monkeypatch.setenv("TOFT_SESSION_TOKEN", "t0ken-s3cret")
    make(d, **CONFIG)
    root = files / "jobs/fx.rates"
    assert not (root / ".env").exists()
    for rel in files_in(root):
        text = (root / rel).read_text("utf-8")
        assert "s3cret" not in text, rel
        assert ".sqlite" not in text, rel


def test_a_project_config_is_only_for_a_project(d, files, uv):
    e = err(d.dispatch("storage.create", scope="f", project={"kind": "script"}), "INVALID_PARAMS")
    assert "--kind project" in e.hint
    err(
        d.dispatch("storage.create", scope="p", kind="project", project={"env": {"TOFT_X": "1"}}),
        "INVALID_CONFIG",
    )
    assert not (files / "p").exists() and not (files / "f").exists()


def test_purpose_and_classification_come_from_the_config_too(d, uv):
    report = make(d, scope="p", purpose="FX", classification="internal")
    assert (report["purpose"], report["classification"]) == ("FX", "internal")
    shown = ok(d.dispatch("storage.show", scope="p"))
    assert (shown["purpose"], shown["kind"]) == ("FX", "project")


def test_a_folder_holding_every_template_file_gets_no_git(d, home, files, uv):
    make(d, scope="x")
    remove_git(files / "x")
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat, cat.transaction():
        cat.removed("x")  # the folder stays, as if made by hand
    report = make(d, scope="x")
    assert report["files"] == [] and report["first_commit"] is None
    assert "every file" in report["note"] and not (files / "x/.git").exists()
