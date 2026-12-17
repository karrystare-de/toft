"""A project's packages and Python, through storage: `storage.uv` for any uv command that
stays on the project, and `add`, `remove`, `sync`, `lock`, `upgrade`, `outdated` and
`python_pin`. Each runs uv in the project's folder with its clean variables and
`UV_NO_CONFIG=1`, from the package index main's environment names and never from the
package store, and records uv's exit code. What would take uv beyond the project is refused
before anything starts (`uv.check_command`, `ProjectHandler.prepare`)."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import check_packages
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft.storage import scopes, template, uv
from toft.storage.catalog import ScopeRow
from toft.storage.configs import PYTHON_VERSION
from toft.storage.projects import (
    PROJECT_FIELD,
    VENV,
    InProject,
    ProjectHandler,
    project_temp,
    rest_field,
)

_PACKAGES = {
    "help": "Packages from the index, each with an optional version, e.g. polars 'httpx>=0.27'.",
    "positional": True,
}


@dataclass(frozen=True, kw_only=True)
class UvParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    args: tuple[str, ...] = field(
        default=(),
        metadata=rest_field("A uv command and its words, e.g. tree, or -- lock --upgrade."),
    )


@dataclass(frozen=True, kw_only=True)
class PackagesParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    packages: tuple[str, ...] = field(metadata=_PACKAGES)

    def __post_init__(self) -> None:
        # before the run is recorded: a URL with a token in it never reaches run history
        object.__setattr__(self, "packages", check_packages(self.packages, flag="package"))


@dataclass(frozen=True, kw_only=True)
class UpgradeParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    packages: tuple[str, ...] = field(
        default=(),
        metadata={**_PACKAGES, "help": "Only these packages, e.g. polars (default: every one)."},
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "packages", check_packages(self.packages, flag="package"))


@dataclass(frozen=True, kw_only=True)
class ScopeParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)


@dataclass(frozen=True, kw_only=True)
class PinParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    # `version` is the CLI's own --version
    python: str = field(
        metadata={"help": "The Python to pin, e.g. 3.13 (or 3.13.1).", "positional": True}
    )

    def __post_init__(self) -> None:
        if not PYTHON_VERSION.fullmatch(self.python):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`python` is not a Python version",
                "Give a version like 3.12 or 3.12.4: toft storage python_pin SCOPE 3.13.",
            )


def uv_failed(scope: str, command: str, code: int, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "UV_FAILED",
        f"uv {command} failed in {scope} (exit code {code}): {why}",
        "uv's full output is above (and in the run's log: toft runs log @last-run): fix what "
        "it says (a package's name or version, the project's pyproject.toml, the network), "
        "then run it again.",
    )


class PackageHandler(ProjectHandler):
    """What the package operations share: uv on the project, the project named, on its own
    Python, each failure UV_FAILED with uv's reason."""

    def uv_on_project(
        self, row: ScopeRow, at: InProject, command: str, *flags: str, python: str
    ) -> int:
        """`uv COMMAND --python PYTHON --project ROOT FLAGS...`."""
        words = [*command.split(), "--python", python, "--project", str(at.root), *flags]
        return self.run_uv(at, words, partial(uv_failed, row.name, command))

    def venv_python(self, row: ScopeRow, root: Path) -> Path:
        """The Python of the project's own venv, which `uv pip` acts on: VENV_MISSING before
        a sync made it."""
        python = root / VENV / template.venv_python()
        if not python.is_file():
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "VENV_MISSING",
                f"{row.name} has no venv yet",
                f"Make it, then retry: toft storage sync {row.name}",
            )
        return python


def _need_packages(packages: Sequence[str], scope: str, operation: str) -> None:
    if not packages:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "no package given",
            f"Name one or more: toft storage {operation} {scope} polars",
        )


class Uv(PackageHandler):
    """Run a uv command on the project, and on nothing beyond it: tree, export, lock
    --upgrade-package NAME, pip list and the like. toft gives it the project and its Python
    (uv pip the project's venv); what could reach beyond the project (uv tool, uv self, uv
    cache, uv python install, another folder, another index) is refused."""

    name = "storage.uv"
    params_cls = UvParams
    history_keys = ("command", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: UvParams = request.params
        row = self.project(p.scope)
        root = scopes.checked_folder(self.tenant, row.name)
        command = uv.check_command(p.args, root, row.name)
        given: list[str] = []
        if command.takes_python and "--python" not in command.options:
            given += ["--python", self.python(row)]
        if command.takes_project and not {"--project", "--directory"} & command.options:
            given += ["--project", str(root)]
        if command.on_venv:
            given += ["--python", str(self.venv_python(row, root))]
        at = self.prepare(row)
        words = [*command.words, *given, *command.rest]
        code = self.run_uv(at, words, partial(uv_failed, row.name, command.name))
        report = {"scope": row.name, "command": command.name, "exit_code": code}
        return Outcome(report=report, warnings=at.variables.warnings)


class Add(PackageHandler):
    """Add packages from the index to the project (uv add), then sync its venv."""

    name = "storage.add"
    params_cls = PackagesParams
    history_keys = ("exit_code",)

    def on_handle(self, request: Request) -> Outcome:
        p: PackagesParams = request.params
        return self.change(p, "add")

    def change(self, p: PackagesParams, command: str) -> Outcome:
        """`uv add` or `uv remove` the packages without a sync, then toft's own sync."""
        row = self.project(p.scope)
        _need_packages(p.packages, row.name, command)
        python = self.python(row)
        at = self.prepare(row)
        self.uv_on_project(row, at, command, "--no-sync", *p.packages, python=python)
        code = self.sync(row, at, python)
        report = {"scope": row.name, "packages": list(p.packages), "exit_code": code}
        return Outcome(report=report, warnings=at.variables.warnings)


class Remove(Add):
    """Remove packages from the project (uv remove), then sync its venv."""

    name = "storage.remove"

    def on_handle(self, request: Request) -> Outcome:
        p: PackagesParams = request.params
        return self.change(p, "remove")


class Sync(PackageHandler):
    """Make or update the project's venv from its uv.lock (uv sync, on the project's own
    Python): the same sync a task runs first."""

    name = "storage.sync"
    params_cls = ScopeParams
    history_keys = ("python", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project(p.scope)
        python = self.python(row)
        at = self.prepare(row)
        code = self.sync(row, at, python)
        report = {"scope": row.name, "python": python, "exit_code": code}
        return Outcome(report=report, warnings=at.variables.warnings)


class Lock(PackageHandler):
    """Update the project's uv.lock from its pyproject.toml (uv lock); the venv stays."""

    name = "storage.lock"
    params_cls = ScopeParams
    history_keys = ("exit_code",)

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project(p.scope)
        python = self.python(row)
        at = self.prepare(row)
        code = self.uv_on_project(row, at, "lock", python=python)
        return Outcome(
            report={"scope": row.name, "exit_code": code}, warnings=at.variables.warnings
        )


class Upgrade(PackageHandler):
    """Upgrade the packages in the project's uv.lock to their newest allowed releases, every
    one or only those named, then sync its venv."""

    name = "storage.upgrade"
    params_cls = UpgradeParams
    history_keys = ("exit_code",)

    def on_handle(self, request: Request) -> Outcome:
        p: UpgradeParams = request.params
        row = self.project(p.scope)
        python = self.python(row)
        at = self.prepare(row)
        flags = [w for name in p.packages for w in ("--upgrade-package", name)] or ["--upgrade"]
        self.uv_on_project(row, at, "lock", *flags, python=python)
        code = self.sync(row, at, python)
        report = {"scope": row.name, "packages": list(p.packages), "exit_code": code}
        return Outcome(report=report, warnings=at.variables.warnings)


class Outdated(PackageHandler):
    """List the packages in the project's venv that have newer releases on the index, with
    the installed and the newest version."""

    name = "storage.outdated"
    params_cls = ScopeParams
    safety_tier = "S0"
    history_keys = ("exit_code",)

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project(p.scope)
        at = self.prepare(row)
        python = self.venv_python(row, at.root)
        words = ["pip", "list", "--python", str(python), "--outdated", "--format", "json"]
        failed = partial(uv_failed, row.name, "pip list --outdated")
        with tempfile.TemporaryFile(dir=project_temp(self.tenant, row)) as out:
            code = self.run_uv(at, words, failed, stdout=out)
            out.seek(0)
            answer = out.read()
        report = {"scope": row.name, "packages": _outdated(answer), "exit_code": code}
        return Outcome(report=report, warnings=at.variables.warnings)


def _outdated(answer: bytes) -> list[dict[str, Any]]:
    """`uv pip list --outdated --format json` as name, installed and newest, by name."""
    try:
        listed = json.loads(answer.decode("utf-8"))
        packages = [
            {"name": p["name"], "installed": p["version"], "newest": p["latest_version"]}
            for p in listed
        ]
    except (ValueError, TypeError, KeyError):
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "UV_OUTPUT_UNREADABLE",
            "uv's list of outdated packages could not be read",
            "Check uv --version: toft reads the JSON of uv pip list --outdated (uv 0.13 or "
            "later), then retry.",
        ) from None
    return sorted(packages, key=lambda p: str(p["name"]).lower())


class PythonPin(PackageHandler):
    """Pin the project's Python (uv python pin, which checks it against requires-python),
    then sync its venv on it; .python-version holds the new version."""

    name = "storage.python_pin"
    params_cls = PinParams
    history_keys = ("python", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: PinParams = request.params
        row = self.project(p.scope)
        at = self.prepare(row)
        failed = partial(uv_failed, row.name, "python pin")
        self.run_uv(at, ["python", "pin", p.python], failed)
        python = self.python(row)  # what uv wrote
        code = self.sync(row, at, python)
        report = {"scope": row.name, "python": python, "exit_code": code}
        return Outcome(report=report, warnings=at.variables.warnings)


HANDLERS = (Uv, Add, Remove, Sync, Lock, Upgrade, Outdated, PythonPin)
