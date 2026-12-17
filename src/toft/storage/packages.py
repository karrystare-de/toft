"""A project's packages and Python, through storage: `storage.uv` for any uv command that
stays on the project, and `add`, `remove`, `sync`, `lock`, `upgrade`, `outdated` and
`python_pin`. Each runs uv in the project's folder with its clean variables and
`UV_NO_CONFIG=1`, from the package index main's variables name and never from the package
store, and records uv's exit code. What would take uv beyond the project is refused before
anything starts (`uv.allowed_command`, `uv.refuse_reaching_settings`)."""

from __future__ import annotations

import dataclasses
import json
import tempfile
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import plain_packages
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft.storage import scopes, template, uv
from toft.storage.catalog import ScopeRow
from toft.storage.configs import PYTHON_VERSION
from toft.storage.projects import (
    PROJECT_FIELD,
    VENV,
    ProjectFolder,
    ProjectHandler,
    ScopeParams,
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
        object.__setattr__(self, "packages", plain_packages(self.packages, flag="package"))


@dataclass(frozen=True, kw_only=True)
class UpgradeParams(PackagesParams):
    packages: tuple[str, ...] = field(
        default=(),
        metadata={**_PACKAGES, "help": "Only these packages, e.g. polars (default: every one)."},
    )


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


class PackageHandler(ProjectHandler):
    """What the package operations share: the project, what is refused before anything
    starts (`before`), then uv on the project's own Python (`act`), each failure UV_FAILED
    with uv's reason."""

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        row = self.project(p.scope)
        root = scopes.checked_folder(self.tenant, row.name)
        first = self.before(p, row, self.folder(row, root))
        project = self.prepare(row, root)
        report = self.act(p, project, first)
        return Outcome(report={"scope": row.name, **report}, warnings=project.warnings)

    def before(self, p: Any, row: ScopeRow, folder: ProjectFolder) -> Any:
        """What the call asks, refused when it would reach beyond the project: before
        anything starts, and before the run's variables are made."""
        return None

    def act(self, p: Any, project: uv.Project, first: Any) -> dict[str, Any]:
        """Run uv on the project: the report, after the scope."""
        raise NotImplementedError

    def uv_on_project(self, project: uv.Project, command: str, *flags: str) -> int:
        """`uv COMMAND --python PYTHON --project ROOT FLAGS...`."""
        words = [*command.split(), "--python", project.python, "--project", str(project.root)]
        failed = partial(uv.uv_failed, project.scope, command)
        return uv.run_uv(self, project, [*words, *flags], failed)

    def change(self, p: PackagesParams, project: uv.Project, command: str) -> dict[str, Any]:
        """`uv add` or `uv remove` the packages without a sync, then toft's own sync."""
        self.uv_on_project(project, command, "--no-sync", *p.packages)
        code = uv.sync(self, project)
        return {"packages": list(p.packages), "exit_code": code}

    def venv_python(self, project: uv.Project) -> Path:
        """The Python of the project's own venv, which `uv pip` acts on: VENV_MISSING before
        a sync made it."""
        python = project.root / VENV / template.venv_python()
        if not python.is_file():
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "VENV_MISSING",
                f"{project.scope} has no venv yet",
                f"Make it, then retry: toft storage sync {project.scope}",
            )
        return python


def _need_packages(p: PackagesParams, scope: str, operation: str) -> None:
    if not p.packages:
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

    def before(self, p: UvParams, row: ScopeRow, folder: ProjectFolder) -> uv.UvCommand:
        return uv.allowed_command(p.args, folder, row.name)

    def act(self, p: UvParams, project: uv.Project, first: uv.UvCommand) -> dict[str, Any]:
        command = first
        given: list[str] = []
        if command.takes_python and "--python" not in command.options:
            given += ["--python", project.python]
        if command.takes_project and not {"--project", "--directory"} & command.options:
            given += ["--project", str(project.root)]
        if command.on_venv:
            given += ["--python", str(self.venv_python(project))]
        words = [*command.words, *given, *command.rest]
        failed = partial(uv.uv_failed, project.scope, command.name)
        code = uv.run_uv(self, project, words, failed)
        return {"command": command.name, "exit_code": code}


class Add(PackageHandler):
    """Add packages from the index to the project (uv add), then sync its venv."""

    name = "storage.add"
    params_cls = PackagesParams
    history_keys = ("exit_code",)

    def before(self, p: PackagesParams, row: ScopeRow, folder: ProjectFolder) -> None:
        _need_packages(p, row.name, "add")

    def act(self, p: PackagesParams, project: uv.Project, first: None) -> dict[str, Any]:
        return self.change(p, project, "add")


class Remove(PackageHandler):
    """Remove packages from the project (uv remove), then sync its venv."""

    name = "storage.remove"
    params_cls = PackagesParams
    history_keys = ("exit_code",)

    def before(self, p: PackagesParams, row: ScopeRow, folder: ProjectFolder) -> None:
        _need_packages(p, row.name, "remove")

    def act(self, p: PackagesParams, project: uv.Project, first: None) -> dict[str, Any]:
        return self.change(p, project, "remove")


class Sync(PackageHandler):
    """Make or update the project's venv from its uv.lock (uv sync, on the project's own
    Python): the same sync a task runs first."""

    name = "storage.sync"
    params_cls = ScopeParams
    history_keys = ("python", "exit_code")

    def act(self, p: ScopeParams, project: uv.Project, first: None) -> dict[str, Any]:
        return {"python": project.python, "exit_code": uv.sync(self, project)}


class Lock(PackageHandler):
    """Update the project's uv.lock from its pyproject.toml (uv lock); the venv stays."""

    name = "storage.lock"
    params_cls = ScopeParams
    history_keys = ("exit_code",)

    def act(self, p: ScopeParams, project: uv.Project, first: None) -> dict[str, Any]:
        return {"exit_code": self.uv_on_project(project, "lock")}


class Upgrade(PackageHandler):
    """Upgrade the packages in the project's uv.lock to their newest allowed releases, every
    one or only those named, then sync its venv."""

    name = "storage.upgrade"
    params_cls = UpgradeParams
    history_keys = ("exit_code",)

    def act(self, p: UpgradeParams, project: uv.Project, first: None) -> dict[str, Any]:
        flags = [w for name in p.packages for w in ("--upgrade-package", name)] or ["--upgrade"]
        self.uv_on_project(project, "lock", *flags)
        code = uv.sync(self, project)
        return {"packages": list(p.packages), "exit_code": code}


class Outdated(PackageHandler):
    """List the packages in the project's venv that have newer releases on the index, with
    the installed and the newest version."""

    name = "storage.outdated"
    params_cls = ScopeParams
    safety_tier = "S0"
    history_keys = ("exit_code",)

    def act(self, p: ScopeParams, project: uv.Project, first: None) -> dict[str, Any]:
        python = self.venv_python(project)
        words = ["pip", "list", "--python", str(python), "--outdated", "--format", "json"]
        failed = partial(uv.uv_failed, project.scope, "pip list --outdated")
        with tempfile.TemporaryFile(dir=project_temp(self.tenant, project.row)) as out:
            code = uv.run_uv(self, project, words, failed, stdout=out)
            out.seek(0)
            answer = out.read()
        return {"packages": _outdated(answer), "exit_code": code}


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
            "Look at uv --version: toft reads the JSON of uv pip list --outdated (uv 0.13 or "
            "later), then retry.",
        ) from None
    return sorted(packages, key=lambda p: str(p["name"]).lower())


class PythonPin(PackageHandler):
    """Pin the project's Python (uv python pin, which holds it against requires-python),
    then sync its venv on it; .python-version holds the new version."""

    name = "storage.python_pin"
    params_cls = PinParams
    history_keys = ("python", "exit_code")

    def act(self, p: PinParams, project: uv.Project, first: None) -> dict[str, Any]:
        failed = partial(uv.uv_failed, project.scope, "python pin")
        uv.run_uv(self, project, ["python", "pin", p.python], failed)
        pinned = dataclasses.replace(project, python=self.python(project.row))  # uv's own
        return {"python": pinned.python, "exit_code": uv.sync(self, pinned)}


HANDLERS = (Uv, Add, Remove, Sync, Lock, Upgrade, Outdated, PythonPin)
