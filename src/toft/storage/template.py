"""The connected project template: the files `storage.create --kind project` writes, as text
by relative path. Nothing here touches the disk; `projects.scaffold` writes them.

Every file ends its lines with `\\n` alone, on Windows too, and the Python it holds passes
the template's own `ruff check` and `ruff format --check`. No file holds a secret: the
buttons in `.vscode/tasks.json` name main's own `toft`, the tenant and `TOFT_HOME`, and
nothing a run needs beyond that."""

from __future__ import annotations

import json
import keyword
import re
import sys
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from toft.storage.configs import ProjectConfig, ProjectKind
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
BUILD_BACKEND = "hatchling>=1.27,<2"
DEFAULT_TASKS = {"lint": "ruff check .", "format": "ruff format .", "test": "pytest"}
RUFF_RULES = ("E", "F", "I", "B", "UP", "SIM")
DEBUG_PORT = 5678  # where a debug run toft starts waits for VS Code (debugpy's own default)
EXTENSIONS = (
    "ms-python.python",
    "ms-python.vscode-pylance",
    "charliermarsh.ruff",
    "ms-toolsai.jupyter",
)
KEEP_DIRS = ("inputs", "outputs", "notebooks")  # kept in git by a .gitkeep
BENCH_FILE = "benchmarks/bench_import.py"  # a benchmark project's first benchmark
# The buttons: each runs `toft storage <op> SCOPE`, then these words.
BUTTONS = (
    ("lint", ()),
    ("format", ()),
    ("test", ()),
    ("sync", ()),
    ("lock", ()),
    ("add", ("${input:package}",)),
    ("debug", ("${input:task}",)),
)
BUTTON_LABELS = {"add": "add a package", "debug": "debug a task"}
# a package may shadow none of these: the dev tools, and the folder of the tests
TAKEN_NAMES = frozenset(
    {"debugpy", "ipykernel", "pytest", "pytest_cov", "ruff", "hatchling", "coverage", "tests"}
)
MAX_PACKAGE = 60  # so each generated line that names the package fits in 100 characters
GITIGNORE = """\
# the context package toft writes for coding agents, refreshed on request
.toft/
# data exchanged with toft: the folders stay, their files don't
inputs/*
!inputs/.gitkeep
outputs/*
!outputs/.gitkeep
# the environment, caches and builds, all made again on demand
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
    """What a new project's files are made from: its scope's name and config, and where the
    buttons find toft (the tenant, `TOFT_HOME`, main's own `toft` command) and the `uv` toft
    uses, for the platform the project is made on."""

    scope: str
    config: ProjectConfig
    tenant: str
    home: Path
    toft: Path
    uv: Path
    platform: str = sys.platform
    today: date = field(default_factory=date.today)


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


def project_files(t: Template) -> dict[str, str]:
    """The files of a new project, relative path -> text."""
    package = package_name(t.scope)
    files = {
        "pyproject.toml": _pyproject(t, package),
        ".python-version": t.config.python + "\n",
        ".gitignore": GITIGNORE,
        ".editorconfig": EDITORCONFIG,
        "README.md": _readme(t, package),
        "CHANGELOG.md": _changelog(t, package),
        "AGENTS.md": _agents(t, package),
        "CLAUDE.md": "@AGENTS.md\n",
        f"src/{package}/__init__.py": f'"""The {package} package."""\n',
        "tests/conftest.py": '"""What the tests share: fixtures used by several test files."""\n',
        f"tests/test_{package}.py": _first_test(package),
        ".vscode/settings.json": _json(_settings(t)),
        ".vscode/launch.json": _json(_launch()),
        ".vscode/tasks.json": _json(_tasks(t)),
        ".vscode/extensions.json": _json({"recommendations": list(EXTENSIONS)}),
        **{f"{folder}/.gitkeep": "" for folder in KEEP_DIRS},
    }
    files.update(_kind_files(t.config, package))
    return files


# -- pyproject.toml ----------------------------------------------------------------------------


def _pyproject(t: Template, package: str) -> str:
    config = t.config
    dist = package.replace("_", "-")
    lines = [
        "[project]",
        f"name = {toml_str(dist)}",
        'version = "0.1.0"',
        f"description = {toml_str(_one_line(config.purpose))}",
        'readme = "README.md"',
        f"requires-python = {toml_str('>=' + config.python)}",
        "dependencies = [" + ", ".join(toml_str(d) for d in config.dependencies) + "]",
    ]
    if config.kind is ProjectKind.SCRIPT:
        lines += ["", "[project.scripts]", f'{dist} = "{package}.__main__:main"']
    lines += ["", "[dependency-groups]", "dev = ["]
    lines += [f"    {toml_str(requirement)}," for requirement in DEV_GROUP]
    lines += [
        "]",
        "",
        "[build-system]",
        f"requires = [{toml_str(BUILD_BACKEND)}]",
        'build-backend = "hatchling.build"',
        "",
        "[tool.hatch.build.targets.wheel]",
        f'packages = ["src/{package}"]',
        "",
        "[tool.ruff]",
        "line-length = 100",
        "",
        "[tool.ruff.lint]",
        "select = [" + ", ".join(toml_str(r) for r in RUFF_RULES) + "]",
        "",
        "[tool.pytest.ini_options]",
        'testpaths = ["tests"]',
        f'addopts = "--cov={package} --cov-report=term-missing"',
        "",
        "[tool.toft]",
        f"kind = {toml_str(config.kind.value)}",
    ]
    tables = (("tasks", project_tasks(config)), ("env", config.env), ("secrets", config.secrets))
    for table, values in tables:
        if values:
            lines += ["", f"[tool.toft.{table}]"]
            lines += [f"{key} = {toml_str(value)}" for key, value in values.items()]
    text = "\n".join(lines) + "\n"
    tomllib.loads(text)  # every value was escaped: this never fails
    return text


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


def _windows(t: Template) -> bool:
    return t.platform == "win32"


def _settings(t: Template) -> dict[str, Any]:
    python = ".venv/Scripts/python.exe" if _windows(t) else ".venv/bin/python"
    terminal = {"win32": "windows", "darwin": "osx"}.get(t.platform, "linux")
    separator = ";" if _windows(t) else ":"
    return {
        "python.defaultInterpreterPath": "${workspaceFolder}/" + python,
        "python.terminal.activateEnvironment": True,
        "python.testing.pytestEnabled": True,
        "python.testing.unittestEnabled": False,
        "python.testing.pytestArgs": ["tests"],
        "[python]": {
            "editor.defaultFormatter": "charliermarsh.ruff",
            "editor.formatOnSave": True,
            "editor.codeActionsOnSave": {"source.organizeImports.ruff": "explicit"},
        },
        "notebook.defaultFormatter": "charliermarsh.ruff",
        "notebook.formatOnSave.enabled": True,
        "ruff.importStrategy": "fromEnvironment",  # the venv's ruff: the one `lint` runs
        "jupyter.notebookFileRoot": "${workspaceFolder}",
        "files.exclude": {
            "**/__pycache__": True,
            "**/.pytest_cache": True,
            "**/.ruff_cache": True,
            "**/.ipynb_checkpoints": True,
            ".coverage": True,
        },
        f"terminal.integrated.env.{terminal}": {
            "PATH": str(t.uv.parent) + separator + "${env:PATH}"
        },
    }


def _launch() -> dict[str, Any]:
    return {
        "version": "0.2.0",
        "configurations": [
            {
                "name": "Attach to a debug run toft started",
                "type": "debugpy",
                "request": "attach",
                "connect": {"host": "127.0.0.1", "port": DEBUG_PORT},
                "justMyCode": True,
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
    """VS Code's buttons: each runs main's own `toft` (never the project's venv) in the
    project's tenant, so toft records the run and gives it the project's clean variables."""
    tasks = []
    for op, extra in BUTTONS:
        task: dict[str, Any] = {
            "label": f"toft: {BUTTON_LABELS.get(op, op)}",
            "type": "process",
            "command": str(t.toft),
            "args": ["--tenant", t.tenant, "storage", op, t.scope, *extra],
            "options": {"env": {"TOFT_HOME": str(t.home)}},
            "problemMatcher": [],
        }
        if op == "test":
            task["group"] = {"kind": "test", "isDefault": True}
        tasks.append(task)
    inputs = [
        {"id": "package", "type": "promptString", "description": "The package, e.g. polars"},
        {"id": "task", "type": "promptString", "description": "The task", "default": "test"},
    ]
    return {"version": "2.0.0", "tasks": tasks, "inputs": inputs}


# -- the agent files and the docs --------------------------------------------------------------


def _readme(t: Template, package: str) -> str:
    scope = t.scope
    return f"""\
# {scope}

{_one_line(t.config.purpose) or "What this project is for."}

A toft project of kind {t.config.kind.value}. Work on it in VS Code; toft runs its tasks from
main, each with a clean set of variables, and records the run:

```sh
toft storage lint {scope}
toft storage format {scope} --check
toft storage test {scope} -k name
toft storage run {scope} TASK
```

| Folder | What it holds |
|---|---|
| `src/{package}/` | The package, installed in editable mode in `.venv`. |
| `tests/` | The tests, run by pytest. |
| `notebooks/` | Notebooks, run on the project's venv. |
| `inputs/`, `outputs/` | Data exchanged with toft; their files stay out of git. |

The tasks are in `pyproject.toml`, under `[tool.toft.tasks]`.
"""


def _changelog(t: Template, package: str) -> str:
    dist = package.replace("_", "-")
    if t.config.kind is not ProjectKind.LIBRARY:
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

- The `{package}` package, its first test and the project template.
"""


def _agents(t: Template, package: str) -> str:
    scope = t.scope
    return f"""\
# AGENTS.md: rules for coding agents in {scope}

## Read first

- `.toft/docs/`: the context package toft writes for this project (its linked designs,
  documents, decisions and open tasks, with their acceptance criteria). It is a read-only
  copy, refreshed with `toft storage context {scope}`: an edit there is lost.
- `README.md`: what the project is for and how it is laid out.

## Rules

- Code lives in `src/{package}/`, tests in `tests/`. Write the failing test first.
- Ruff is the law: line length 100, rules `E F I B UP SIM`.
- Run the checks through toft, from main: `toft storage lint {scope}`,
  `toft storage format {scope} --check` and `toft storage test {scope}`.
- Nothing in this project imports or calls toft: toft is not installed in `.venv`.
- Data comes in through `inputs/` and results go to `outputs/`; both stay out of git.
- Never write a secret into a file of this project (no `.env`): a run toft starts gets the
  secrets it needs as variables.
"""
