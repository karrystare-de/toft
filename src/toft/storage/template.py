"""The connected project template: the files `storage.create --kind project` writes, as text
by relative path. Nothing here touches the disk; `projects.scaffold` writes them.

Every file ends its lines with `\\n` alone, on Windows too, and the Python it holds passes
the template's own `ruff check` and `ruff format --check`. No file holds a secret, and no
file git keeps holds a path of the machine: VS Code's buttons call `toft` by name, from the
owner's own PATH, and name the tenant or `TOFT_HOME` only where toft would not take them by
default, in `.vscode/tasks.json`, which is then git-ignored (`local_files`)."""

from __future__ import annotations

import json
import keyword
import re
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from toft.storage.configs import ProjectConfig, ProjectKind
from toft.storage.own_settings import BUILD_BACKEND, OwnSettings
from toft.storage.scopes import toml_str

# what every project's venv gets: a lower bound and a cap on the next major (0.x: the next
# minor, as ruff changes its rules there)
DEV_GROUP = (
    "debugpy>=1.8,<2",
    "ipykernel>=7,<8",
    "pytest>=9,<10",
    "pytest-cov>=7,<8",
    "ruff>=0.17,<0.18",
)
DEFAULT_TASKS = {"lint": "ruff check .", "format": "ruff format .", "test": "pytest"}
RUFF_RULES = ("E", "F", "I", "B", "UP", "SIM")
EXTENSIONS = (
    "ms-python.python",
    "ms-python.vscode-pylance",
    "charliermarsh.ruff",
    "ms-toolsai.jupyter",
)
CONTEXT_FOLDER = ".toft/docs"  # what `storage.context` writes (`toft.storage.context`)
CONTEXT_README = f"{CONTEXT_FOLDER}/README.md"
CONTEXT_IGNORED = ".toft/"  # the line of `.gitignore` that keeps it out of git
CONTEXT_MARK = "<!-- toft wrote this file."
KEEP_DIRS = ("inputs", "outputs", "notebooks")  # kept in git by a .gitkeep
BENCH_FILE = "benchmarks/bench_import.py"  # a benchmark project's first benchmark
# VS Code's buttons, each `toft storage <op> SCOPE`: the operations there are; `add` asks for
# the package and `debug` for the task (`ASKS`)
BUTTONS = ("lint", "format", "test", "sync", "lock", "add", "debug")
ASKS = {
    "add": {
        "id": "package",
        "type": "promptString",
        "description": "The package to add from the index, e.g. polars or polars>=1",
    },
    "debug": {
        "id": "task",
        "type": "promptString",
        "description": "The project task to debug (under [tool.toft.tasks]), e.g. test",
        "default": "test",
    },
}
# Where a debug run (`storage.debug`) waits for VS Code to attach: this machine alone, on
# debugpy's usual port, which launch.json's "attach" names
DEBUG_HOST = "127.0.0.1"
ATTACH = "Attach to a debug run toft started"
TASKS_FILE = ".vscode/tasks.json"
LAUNCH_FILE = ".vscode/launch.json"
# the port of an `Attach` a project's launch.json names, one of `projects.DEBUG_PORTS`
_DEBUG_PORT = re.compile(r'("port"\s*:\s*)2\d{4}\b')
# a package may shadow none of these: the dev tools, and the folder of the tests
TAKEN_NAMES = frozenset(
    {"debugpy", "ipykernel", "pytest", "pytest_cov", "ruff", "hatchling", "coverage", "tests"}
)
MAX_PACKAGE = 60  # so each generated line that names the package fits in 100 characters
GITIGNORE = """\
# the context package toft writes for coding agents, refreshed on request
.toft/
# settings and secrets: git never has them, but an example with no value in it
.env
.env.*
!.env.example
!.env.sample
!.env.template
# data exchanged with toft: the folders stay, their files don't
inputs/*
!inputs/.gitkeep
outputs/*
!outputs/.gitkeep
# the project's venv, caches and builds, all made again on demand
.venv/
__pycache__/
.pytest_cache/
.ruff_cache/
.ipynb_checkpoints/
.coverage
htmlcov/
dist/
build/
*.egg-info/
"""
# those lines, for a project that lacks them; the examples go with the one before them
KEPT_EXAMPLES = ("!.env.example", "!.env.sample", "!.env.template")
ENV_LINES = (".env", ".env.*", *KEPT_EXAMPLES)
# the name of a file of settings and secrets: git, `storage.source` and promote leave it out
ENV_FILE = re.compile(r"\.env(?:\.(?!example\Z|sample\Z|template\Z).*)?", re.IGNORECASE)
EDITORCONFIG = """\
root = true

[*]
charset = utf-8
end_of_line = lf
insert_final_newline = true
trim_trailing_whitespace = true
indent_style = space
indent_size = 4

[*.{json,yml,yaml}]
indent_size = 2
"""


@dataclass(frozen=True)
class Template:
    """What a new project's files are made from: its scope's name and config, for the
    platform the project is made on; and the tenant and `toft_home` VS Code's buttons must
    name, when toft would not take them by default (None otherwise). `places`: the folders of the
    packages that it has already, none when toft can't tell; None when it gets the template's.
    `settings`: what it says of its tools in files of its own: the template never switches it off.
    `taken_over`: it was a project before toft came. `tests_elsewhere`: it has a test outside
    `tests/`, which `testpaths` would hide."""

    scope: str
    config: ProjectConfig
    debug_port: int  # where `storage.debug` waits, and VS Code's "Attach" connects
    tenant: str | None = None
    toft_home: Path | None = None
    platform: str = sys.platform
    today: date = field(default_factory=date.today)
    places: tuple[str, ...] | None = None
    settings: OwnSettings = OwnSettings()
    taken_over: bool = False
    tests_elsewhere: bool = False

    @property
    def package(self) -> str:
        """The package that what the template writes imports: the first of its own."""
        return package_name(self.scope) if not self.places else self.packages[0]

    @property
    def packages(self) -> tuple[str, ...]:
        return tuple(place.rsplit("/", 1)[-1] for place in self.code)

    @property
    def code(self) -> tuple[str, ...]:
        """The folders of its packages."""
        return (f"src/{package_name(self.scope)}",) if self.places is None else self.places

    @property
    def names_this_machine(self) -> bool:
        """Whether the buttons name this machine's tenant or home: git then never keeps them."""
        return self.tenant is not None or self.toft_home is not None


def venv_python(platform: str = sys.platform) -> str:
    """Where a venv keeps its Python, from the venv's folder: `Scripts` on Windows."""
    return "Scripts/python.exe" if platform == "win32" else "bin/python"


def package_name(scope: str) -> str:
    """The package a project's code lives in, from its scope's last segment: `fx.rates` is
    `fx_rates`. A name Python can't import, a standard module's (`json`) or a dev tool's
    (`pytest`) gets `p_` in front."""
    package = re.sub(r"[^a-z0-9]+", "_", scope.rsplit("/", 1)[-1].lower()).strip("_")
    package = package[:MAX_PACKAGE].rstrip("_")
    if (
        not package
        or package[0].isdigit()
        or keyword.iskeyword(package)
        or package in sys.stdlib_module_names
        or package in TAKEN_NAMES
    ):
        package = "p_" + package
    return package


def project_tasks(config: ProjectConfig) -> dict[str, str]:
    """The project tasks: lint, format and test, the kind's, then the owner's, which win."""
    tasks = dict(DEFAULT_TASKS)
    if config.kind is ProjectKind.BENCHMARK:
        tasks["bench"] = f"python {BENCH_FILE}"
    return {**tasks, **config.tasks}


def context_head(scope: str) -> str:
    """The first line of each file of a context package: toft writes over a file that has it, and
    leaves any other alone."""
    return (
        f"{CONTEXT_MARK} An edit here is lost: change it in toft, then refresh the copies with "
        f"`toft storage context {scope}`. -->"
    )


def _context_readme(scope: str) -> str:
    return f"""\
{context_head(scope)}

# The context package of {scope}

Nothing is here yet. Link this project to its designs, documents, decisions and tasks, and have
toft write read-only copies of them here:

    toft artifacts link {scope} implements DESIGN
    toft storage context {scope}
"""


def ignored_files(t: Template) -> set[str]:
    """The files of a new project that its first commit leaves out: `local_files`, and what says
    how to fill the context package."""
    return local_files(t) | {CONTEXT_README}


def local_files(t: Template) -> set[str]:
    """The files of a new project git never keeps: what names this machine."""
    return {TASKS_FILE} if t.names_this_machine else set()


def project_files(t: Template) -> dict[str, str]:
    """The files of a new project, relative path -> text. One that is a Python project already
    (`places`) gets no package, no test of one, and none of the folders for data and notebooks:
    setuptools refuses to build a project that has folders beside its package at the top."""
    package = t.package
    ignored = "".join(
        f"# this machine's own: it names the tenant or TOFT_HOME\n{rel}\n"
        for rel in sorted(local_files(t))
    )
    own = {
        f"src/{package}/__init__.py": f'"""The {package} package."""\n',
        f"tests/test_{package}.py": _first_test(package),
    }
    files = {
        "pyproject.toml": _pyproject(t, package),
        ".python-version": t.config.python + "\n",
        ".gitignore": GITIGNORE + ignored,
        # in a taken-over project it would have the editor write each file in toft's way
        **({} if t.taken_over else {".editorconfig": EDITORCONFIG}),
        "README.md": _readme(t),
        "CHANGELOG.md": _changelog(t),
        "AGENTS.md": _agents(t),
        "CLAUDE.md": "@AGENTS.md\n",
        CONTEXT_README: _context_readme(t.scope),
        **(own if t.places is None else {}),
        "tests/conftest.py": '"""What the tests share: fixtures used by several test files."""\n',
        ".vscode/settings.json": _json(_settings(t)),
        LAUNCH_FILE: _json(_launch(t)),
        TASKS_FILE: _json(_tasks(t)),
        ".vscode/extensions.json": _json({"recommendations": list(EXTENSIONS)}),
        **({f"{folder}/.gitkeep": "" for folder in KEEP_DIRS} if t.places is None else {}),
    }
    kind = _kind_files(t.config, package) if t.code else {}
    if t.places is not None:
        kind = {rel: text for rel, text in kind.items() if rel == BENCH_FILE}
    return files | kind


def ignored_by(text: str, names: Iterable[str]) -> set[str]:
    """Those of `names`, files at the top of a project, that `text`, its `.gitignore`, leaves out:
    the last rule that fits one says it, as git reads it, for a caller that asks no git."""
    rules = [line.strip() for line in text.removeprefix("\ufeff").splitlines()]
    out: set[str] = set()
    for rule in rules:
        if not rule or rule.startswith("#"):
            continue
        pattern = rule.removeprefix("!").removeprefix("**/").removeprefix("/")
        fits = {name for name in names if fnmatchcase(name, pattern)}
        out = out - fits if rule.startswith("!") else out | fits
    return out


def files_of(t: Template, source: dict[str, str]) -> dict[str, str]:
    """The files of a new project made of `source`, another project's: those, with the project's
    own debug port, and those that git keeps none of: what says how to fill the context package,
    and VS Code's buttons when they name this machine and `source` ignores them."""
    files = dict(source)
    if LAUNCH_FILE in files:
        files[LAUNCH_FILE] = _DEBUG_PORT.sub(rf"\g<1>{t.debug_port}", files[LAUNCH_FILE])
    ignored = source.get(".gitignore", "").splitlines()
    ours = project_files(t)
    for rel in sorted(local_files(t)):
        if rel not in files and rel in ignored:
            files[rel] = ours[rel]
    if CONTEXT_IGNORED in ignored:
        files[CONTEXT_README] = ours[CONTEXT_README]
    return files


# -- pyproject.toml ----------------------------------------------------------------------------


def _dist(t: Template) -> str:
    return package_name(t.scope).replace("_", "-")


def _pyproject(t: Template, package: str) -> str:
    config = t.config
    dist = _dist(t)
    lines = [
        "[project]",
        f"name = {toml_str(dist)}",
        'version = "0.1.0"',
        f"description = {toml_str(_one_line(config.purpose))}",
        'readme = "README.md"',
        f"requires-python = {toml_str('>=' + config.python)}",
        "dependencies = [" + ", ".join(toml_str(d) for d in config.dependencies) + "]",
    ]
    if config.kind is ProjectKind.SCRIPT and t.places is None:
        lines += ["", "[project.scripts]", f'{dist} = "{package}.__main__:main"']
    lines += ["", "[dependency-groups]", "dev = ["]
    lines += [f"    {toml_str(requirement)}," for requirement in DEV_GROUP]
    lines += ["]", ""]
    if t.code or t.settings.hatch:  # hatchling refuses to build a project without a package
        lines += [
            "[build-system]",
            f"requires = [{toml_str(BUILD_BACKEND)}]",
            'build-backend = "hatchling.build"',
            "",
        ]
        if not t.settings.hatch:
            lines += ["[tool.hatch.build.targets.wheel]"]
            lines += [f"packages = [{', '.join(map(toml_str, t.code))}]", ""]
    lines += [
        # the project is its own workspace's root, so uv never takes a pyproject.toml above
        # it as one, and writes its venv and uv.lock nowhere else (uv 0.13.1)
        "[tool.uv.workspace]",
        "members = []",
        "",
    ]
    if t.settings.ruff is None:
        lines += ["[tool.ruff]", "line-length = 100", "", "[tool.ruff.lint]"]
        lines += ["select = [" + ", ".join(toml_str(r) for r in RUFF_RULES) + "]", ""]
    if options := pytest_options(t):
        lines += ["[tool.pytest.ini_options]", *options, ""]
    lines += ["[tool.toft]", f"kind = {toml_str(config.kind.value)}"]
    tables = (("tasks", project_tasks(config)), ("env", config.env), ("secrets", config.secrets))
    for table, values in tables:
        if values:
            lines += ["", f"[tool.toft.{table}]"]
            lines += [f"{key} = {toml_str(value)}" for key, value in values.items()]
    text = "\n".join(lines) + "\n"
    tomllib.loads(text)  # every value was escaped: this never fails
    return text


def pytest_options(t: Template) -> list[str]:
    """The lines of `[tool.pytest.ini_options]`: none for a project that was tested before toft
    came, or says in another file how it is (pytest would then read one of the two alone)."""
    if t.taken_over or t.settings.pytest is not None:
        return []
    lines = [] if t.tests_elsewhere else ['testpaths = ["tests"]']
    if t.code and t.settings.coverage is None:  # `--cov=NAME` goes before what those files say
        covered = " ".join(f"--cov={name}" for name in t.packages)
        lines.append(f'addopts = "{covered} --cov-report=term-missing"')
    return lines


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


# -- code --------------------------------------------------------------------------------------


def _first_test(package: str) -> str:
    return (
        '"""The first test: the package imports, so `test` passes from the start."""\n'
        "\n"
        f"import {package}\n"
        "\n"
        "\n"
        "def test_the_package_imports() -> None:\n"
        f"    assert {package}.__file__\n"
    )


def _kind_files(config: ProjectConfig, package: str) -> dict[str, str]:
    """What each kind adds."""
    kind = config.kind
    if kind is ProjectKind.LIBRARY:
        return {f"src/{package}/py.typed": ""}  # its types ship with it
    if kind is ProjectKind.SCRIPT:
        return {f"src/{package}/__main__.py": _main(package)}
    if kind in (ProjectKind.PROTOTYPE, ProjectKind.EXPERIMENT):
        return {"notebooks/first.ipynb": _json(_notebook(package))}
    if kind is ProjectKind.BENCHMARK:
        return {BENCH_FILE: _benchmark(package)}
    return {}


def _main(package: str) -> str:
    return (
        f'"""Run the package: `python -m {package}`, or its command in the project\'s venv."""\n'
        "\n"
        "\n"
        "def main() -> None:\n"
        '    print("Nothing to do yet.")\n'
        "\n"
        "\n"
        'if __name__ == "__main__":\n'
        "    main()\n"
    )


def _benchmark(package: str) -> str:
    return (
        '"""A first benchmark: how long importing the package takes in a fresh interpreter.\n'
        "\n"
        "Run it with the project's `bench` task.\n"
        '"""\n'
        "\n"
        "import subprocess\n"
        "import sys\n"
        "import time\n"
        "\n"
        f"PACKAGE = {json.dumps(package)}\n"
        "RUNS = 5\n"
        "\n"
        "\n"
        "def main() -> None:\n"
        "    times = []\n"
        "    for _ in range(RUNS):\n"
        "        start = time.perf_counter()\n"
        '        subprocess.run([sys.executable, "-c", f"import {PACKAGE}"], check=True)\n'
        "        times.append(time.perf_counter() - start)\n"
        '    print(f"import {PACKAGE}: best of {RUNS} is {min(times) * 1000:.1f} ms")\n'
        "\n"
        "\n"
        'if __name__ == "__main__":\n'
        "    main()\n"
    )


def _notebook(package: str) -> dict[str, Any]:
    """A first notebook, with no outputs, on the project's venv."""
    return {
        "cells": [
            {
                "cell_type": "markdown",
                "id": "intro",
                "metadata": {},
                "source": [
                    f"# A first look with `{package}`\n",
                    "\n",
                    "Read data from `inputs/` and write results to `outputs/`.",
                ],
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "id": "first",
                "metadata": {},
                "outputs": [],
                "source": [f"import {package}\n", "\n", f"{package}.__name__"],
            },
        ],
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


# -- .vscode -----------------------------------------------------------------------------------


def _json(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _settings(t: Template) -> dict[str, Any]:
    """The project's own settings. uv, which its terminal uses, is on the owner's own PATH,
    where toft found it: no path of the machine is written here. A project that was one before toft
    came is tested and formatted as it was: these settings would go before its owner's own."""
    in_tests = {} if t.tests_elsewhere else {"python.testing.pytestArgs": ["tests"]}
    ours: dict[str, Any] = {
        "python.testing.pytestEnabled": True,
        "python.testing.unittestEnabled": False,
        **in_tests,
        "[python]": {
            "editor.defaultFormatter": "charliermarsh.ruff",
            "editor.formatOnSave": True,
            "editor.codeActionsOnSave": {"source.organizeImports.ruff": "explicit"},
        },
        "notebook.defaultFormatter": "charliermarsh.ruff",
        "notebook.formatOnSave.enabled": True,
    }
    return {
        "python.defaultInterpreterPath": "${workspaceFolder}/.venv/" + venv_python(t.platform),
        "python.terminal.activateEnvironment": True,
        **({} if t.taken_over else ours),
        "ruff.importStrategy": "fromEnvironment",  # the venv's ruff: the one `lint` runs
        "jupyter.notebookFileRoot": "${workspaceFolder}",
        "files.exclude": {
            "**/__pycache__": True,
            "**/.pytest_cache": True,
            "**/.ruff_cache": True,
            "**/.ipynb_checkpoints": True,
            ".coverage": True,
        },
    }


def _launch(t: Template) -> dict[str, Any]:
    """Attaching to a debug run toft starts (`storage.debug`, with the project's approved
    secrets), and debugging the current test file (with none)."""
    return {
        "version": "0.2.0",
        "configurations": [
            {
                "name": ATTACH,
                "type": "debugpy",
                "request": "attach",
                "connect": {"host": DEBUG_HOST, "port": t.debug_port},
                "justMyCode": False,
            },
            {
                "name": "Debug the current test file",
                "type": "debugpy",
                "request": "launch",
                "module": "pytest",
                # coverage's tracer would hide the breakpoints from the debugger
                "args": ["--no-cov", "${file}"],
                "cwd": "${workspaceFolder}",
                "console": "integratedTerminal",
                "justMyCode": False,
            },
        ],
    }


def _tasks(t: Template) -> dict[str, Any]:
    """VS Code's buttons: each runs main's `toft`, by name from the owner's own PATH (never
    the project's venv), so toft records the run and gives it the project's clean variables.
    They name the tenant and `TOFT_HOME` only where toft would not take them by default."""
    tenant = ["--tenant", t.tenant] if t.tenant is not None else []
    tasks = []
    for op in BUTTONS:
        task: dict[str, Any] = {
            "label": f"toft: {op}",
            "type": "process",
            "command": "toft",
            "args": [*tenant, "storage", op, t.scope],
            "problemMatcher": [],
        }
        if op in ASKS:
            task["args"].append(f"${{input:{ASKS[op]['id']}}}")
        if t.toft_home is not None:
            task["options"] = {"env": {"TOFT_HOME": str(t.toft_home)}}
        if op == "test":
            task["group"] = {"kind": "test", "isDefault": True}
        tasks.append(task)
    return {"version": "2.0.0", "tasks": tasks, "inputs": list(ASKS.values())}


# -- the agent files and the docs --------------------------------------------------------------


def _readme(t: Template) -> str:
    scope = t.scope
    code = "".join(
        f"| `{place}/` | The package, installed in editable mode in `.venv`. |\n"
        for place in t.code
    )
    data = ("" if t.places is not None else """\
| `notebooks/` | Notebooks, run on the project's venv. |
| `inputs/`, `outputs/` | Data exchanged with toft; their files stay out of git. |
""")  # fmt: skip
    return f"""\
# {scope}

{_one_line(t.config.purpose) or "What this project is for."}

A toft project of kind {t.config.kind.value}. Work on it in VS Code; toft itself runs its tasks
from main, each with a clean set of variables, and records the run:

```sh
toft storage lint {scope}
toft storage format {scope} --check
toft storage test {scope} -- -k name
toft storage run {scope} TASK
toft storage add {scope} polars
toft storage sync {scope}
```

| Folder | What it holds |
|---|---|
{code}| `tests/` | The tests, run by pytest. |
{data}
The tasks are in `pyproject.toml`, under `[tool.toft.tasks]`.
"""


def _changelog(t: Template) -> str:
    dist = _dist(t)
    if t.config.kind is not ProjectKind.LIBRARY or t.places is not None:
        return f"""\
# Changelog

Notable changes to {dist}, newest first.

## [Unreleased]

### Added

- The project, from toft's template.
"""
    return f"""\
# Changelog

Notable changes to {dist}, newest first, as [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
writes them. Versions follow [Semantic Versioning](https://semver.org/): with each release,
set `version` in `pyproject.toml` and give the release its own section here.

## [Unreleased]

## [0.1.0] - {t.today.isoformat()}

### Added

- The `{t.package}` package, its first test and the project template.
"""


def _agents(t: Template) -> str:
    scope = t.scope
    code = " and ".join(f"`{place}/`" for place in t.code)
    where = f"Code lives in {code}, tests in `tests/`." if code else "Tests live in `tests/`."
    data = "- Data comes in through `inputs/` and results go to `outputs/`; both stay out of git.\n"
    data = data if t.places is None else ""
    ruff = "Ruff is the law: line length 100, rules `E F I B UP SIM`."
    if t.taken_over or t.settings.ruff is not None:
        ruff = "Ruff checks and formats the code, with the project's own settings where it has any."
    return f"""\
# AGENTS.md: rules for coding agents in {scope}

## Read first

- `.toft/docs/`: the context package toft writes for this project (its linked designs,
  documents, decisions and open tasks, with their acceptance criteria). It is a read-only
  copy that toft refreshes on request: an edit there is lost.
- `README.md`: what the project is for and how it is laid out.

## Rules

- {where} Write the failing test first.
- {ruff}
- Run lint, format and tests through toft, from main: `toft storage lint {scope}`,
  `toft storage format {scope} --check` and `toft storage test {scope}`.
- Add, remove and upgrade packages through toft too (`toft storage add {scope} polars`,
  `toft storage remove`, `toft storage upgrade`): uv takes them from the package index, and
  `pyproject.toml` and `uv.lock` record them.
- Nothing in this project imports or calls toft: toft is not installed in `.venv`.
{data}- Never write a secret into a file of this project: a run toft starts gets the secrets it
  needs as variables. Git ignores `.env` files here: never force one in.
"""
