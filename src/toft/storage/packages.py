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

from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import plain_packages
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft.storage import putback, scopes, template, uv
from toft.storage.catalog import OutdatedThen, ScopeRow, StorageCatalog, now
from toft.storage.configs import PYTHON_VERSION
from toft.storage.projects import (
    PROJECT_FIELD,
    PYTHON_FILE,
    VENV,
    ProjectFolder,
    ProjectHandler,
    ScopeParams,
    dry_run_folder,
    project_temp,
    rest_field,
)

_PACKAGES = {
    "help": "Packages from the index, each with an optional version, e.g. polars 'httpx>=0.27'.",
    "positional": True,
}


VERSION_GOES_ON = "uv is writing the project's new version in its files."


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
    dry_run: bool = field(
        default=False, metadata={"help": "Only list what would change in uv.lock; no sync."}
    )

    def __post_init__(self) -> None:
        # before the run is recorded: a URL with a token in it never reaches run history
        object.__setattr__(self, "packages", plain_packages(self.packages, flag="package"))


@dataclass(frozen=True, kw_only=True)
class RemoveParams(PackagesParams):
    packages: tuple[str, ...] = field(
        metadata=_PACKAGES | {"help": "The packages to take out, by name, e.g. polars."}
    )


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
    (or SYNC_FAILED) with uv's reason, and its exit code in the report."""

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        row = self.project(p.scope)
        root = scopes.checked_folder(self.tenant, row.name)
        first = self.before(p, row, self.folder(row, root))
        project = self.prepare(row, root)
        try:
            with putback.as_it_was(project, self.asks(p, first)):
                report = self.act(p, project, first)
        except uv.UvFailed as e:
            failed = {"scope": row.name, **self.call_report(p, first), "exit_code": e.exit_code}
            return Outcome(
                status=Status.FAILED, report=failed, errors=(e.issue(),), warnings=project.warnings
            )
        return Outcome(report={"scope": row.name, **report}, warnings=project.warnings)

    def call_report(self, p: Any, first: Any) -> dict[str, Any]:
        """What a failed call's report says of the call, before uv's exit code."""
        return {}

    def before(self, p: Any, row: ScopeRow, folder: ProjectFolder) -> Any:
        """What the call asks, refused when it would reach beyond the project: before
        anything starts, and before the run's variables are made."""
        return None

    def asks(self, p: Any, first: Any) -> putback.Asked:
        """What the call asks uv to write in the project's files."""
        return putback.NOTHING

    def act(self, p: Any, project: uv.Project, first: Any) -> dict[str, Any]:
        """Run uv on the project: the report, after the scope. Ended part way (Cancel, Ctrl-C),
        the project's files are put back as they were (`putback.as_it_was`)."""
        raise NotImplementedError

    def uv_on_project(self, project: uv.Project, command: str, *flags: str) -> int:
        """`uv COMMAND --python PYTHON --project ROOT FLAGS...`."""
        failed = partial(uv.uv_failed, project.scope, command)
        return uv.run_uv(self, project, on_project(project, command, *flags), failed)

    def change(self, p: PackagesParams, project: uv.Project, command: str) -> dict[str, Any]:
        """`uv add` or `uv remove` the packages without a sync, then toft's own sync."""
        return self.lock_then_sync(p, project, command, "--no-sync", *p.packages)

    def lock_then_sync(
        self, p: PackagesParams, project: uv.Project, command: str, *flags: str
    ) -> dict[str, Any]:
        """`uv COMMAND` on the project, then toft's own sync; with `dry_run`, only what it
        would change in uv.lock (`putback.dry_run`)."""
        words = on_project(project, command, *flags)
        failed = partial(uv.uv_failed, project.scope, command)
        report: dict[str, Any] = {"packages": list(p.packages)}
        if p.dry_run:
            kept = dry_run_folder(self.tenant, project.row)
            asked = self.asks(p, None)
            changes = putback.dry_run(self, project, words, failed, kept, asked)
            return {**report, "dry_run": True, "changes": changes, "exit_code": 0}
        uv.run_uv(self, project, words, failed)
        return {**report, "exit_code": uv.sync(self, project)}

    def uv_json(self, project: uv.Project, words: list[str], failed: uv.Failed) -> Any:
        """uv `words`, whose answer on stdout is JSON: the answer, None when it is not."""
        with tempfile.TemporaryFile(dir=project_temp(self.tenant, project.row)) as out:
            uv.run_uv(self, project, words, failed, stdout=out)
            out.seek(0)
            answer = out.read()
        try:
            return json.loads(answer.decode("utf-8"))
        except ValueError:  # not UTF-8, not JSON
            return None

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


def on_project(project: uv.Project, command: str, *flags: str) -> list[str]:
    """uv's words for `COMMAND` on the project and its Python, then `flags`."""
    return [command, "--python", project.python, "--project", str(project.root), *flags]


def _need_packages(p: PackagesParams, scope: str, operation: str) -> None:
    if not p.packages:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "no package given",
            f"Name one or more: toft storage {operation} {scope} polars",
        )


class Uv(PackageHandler):
    """Run a uv command on the project, and on nothing beyond it.

    Such as tree, export, lock --upgrade-package NAME or pip list. toft gives it the project and
    its Python (uv pip the project's venv); what could reach beyond the project (uv tool, uv self,
    uv cache, uv python install, another folder, another index) is refused."""

    name = "storage.uv"
    params_cls = UvParams
    history_keys = ("command", "exit_code")

    def before(self, p: UvParams, row: ScopeRow, folder: ProjectFolder) -> uv.UvCommand:
        return uv.allowed_command(p.args, folder, row.name)

    def call_report(self, p: UvParams, first: uv.UvCommand) -> dict[str, Any]:
        return {"command": first.name}

    def asks(self, p: UvParams, first: uv.UvCommand) -> putback.Asked:
        named = tuple(word for word in first.rest if not word.startswith("-"))
        if first.name == "python pin":
            return putback.Asked(python=named[0] if named else None)
        return putback.Asked(named if first.name in ("add", "remove") else ())

    def act(self, p: UvParams, project: uv.Project, first: uv.UvCommand) -> dict[str, Any]:
        command = first
        given: list[str] = []
        if command.takes_python and "--python" not in command.options:
            given += ["--python", project.python]
        if command.takes_project and not {"--project", "--directory"} & command.options:
            given += ["--project", str(project.root)]
        if command.on_venv:
            given += ["--python", str(self.venv_python(project))]
        if command.name in uv.SYNCING and "--no-sync" not in command.options:
            given.append("--no-sync")  # toft syncs: the project's code never sees the index
        words = [*command.words, *given, *command.rest]
        failed = partial(uv.uv_failed, project.scope, command.name)
        keeps = VERSION_GOES_ON if command.name == "version" else None
        code = uv.run_uv(self, project, words, failed, keeps=keeps)
        if command.name in ("add", "remove") and not {"--no-sync", "--frozen"} & command.options:
            uv.sync(self, project)
        return {"command": command.name, "exit_code": code}


class Add(PackageHandler):
    """Add packages from the index to the project (uv add), then sync its venv."""

    name = "storage.add"
    params_cls = PackagesParams
    history_keys = ("exit_code",)

    def before(self, p: PackagesParams, row: ScopeRow, folder: ProjectFolder) -> None:
        _need_packages(p, row.name, "add")

    def asks(self, p: PackagesParams, first: None) -> putback.Asked:
        return putback.Asked(p.packages)

    def act(self, p: PackagesParams, project: uv.Project, first: None) -> dict[str, Any]:
        return self.change(p, project, "add")


class Remove(PackageHandler):
    """Remove packages from the project (uv remove), then sync its venv."""

    name = "storage.remove"
    params_cls = RemoveParams
    history_keys = ("exit_code",)

    def before(self, p: RemoveParams, row: ScopeRow, folder: ProjectFolder) -> None:
        _need_packages(p, row.name, "remove")

    def asks(self, p: PackagesParams, first: None) -> putback.Asked:
        return putback.Asked(p.packages)

    def act(self, p: PackagesParams, project: uv.Project, first: None) -> dict[str, Any]:
        return self.change(p, project, "remove")


class Sync(PackageHandler):
    """Make or update the project's venv from its uv.lock, as a task does first.

    It is uv sync, on the project's own Python."""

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
    """Upgrade the packages in the project's uv.lock to their newest allowed releases.

    Every one, or only those named; then its venv is synced."""

    name = "storage.upgrade"
    params_cls = UpgradeParams
    history_keys = ("exit_code",)

    def act(self, p: UpgradeParams, project: uv.Project, first: None) -> dict[str, Any]:
        flags = [w for name in p.packages for w in ("--upgrade-package", name)] or ["--upgrade"]
        return self.lock_then_sync(p, project, "lock", *flags)


class Outdated(PackageHandler):
    """List the packages in the project's venv that have newer releases on the index.

    Each with the installed and the newest version."""

    name = "storage.outdated"
    params_cls = ScopeParams
    safety_tier = "S0"
    history_keys = ("exit_code",)

    def on_handle(self, request: Request) -> Outcome:
        """Its answer is kept, with when it was, for a page that only looks: not where the
        tenant takes no change."""
        outcome = super().on_handle(request)
        if outcome.status is Status.SUCCESS and not (self.tenant.read_only or self.tenant.archived):
            row = self.project_row(request.params.scope)
            found = OutdatedThen(request.run_id, now(), outcome.report["packages"])
            with StorageCatalog.for_tenant(self.tenant) as cat, cat.transaction():
                cat.keep_outdated(row.id, found)
        return outcome

    def act(self, p: ScopeParams, project: uv.Project, first: None) -> dict[str, Any]:
        python = self.venv_python(project)
        # the project itself is in its venv, editable: the index may have a stranger's of its name
        words = ["pip", "list", "--python", str(python), "--outdated", "--exclude-editable"]
        words += ["--format", "json"]
        failed = partial(uv.uv_failed, project.scope, "pip list --outdated")
        return {"packages": _outdated(self.uv_json(project, words, failed)), "exit_code": 0}


def _outdated(listed: Any) -> list[dict[str, Any]]:
    """`uv pip list --outdated --format json` as name, installed and newest, by name."""
    try:
        packages = [
            {"name": p["name"], "installed": p["version"], "newest": p["latest_version"]}
            for p in listed
        ]
    except (TypeError, KeyError):
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "UV_OUTPUT_UNREADABLE",
            "uv's list of outdated packages could not be read",
            "Look at uv --version: toft reads the JSON of uv pip list --outdated (uv 0.13 or "
            "later), then retry.",
        ) from None
    return sorted(packages, key=lambda p: str(p["name"]).lower())


class PythonPin(PackageHandler):
    """Pin the project's Python, and sync its venv on it.

    It is uv python pin, which holds the version against requires-python; .python-version keeps
    it."""

    name = "storage.python_pin"
    params_cls = PinParams
    history_keys = ("python", "exit_code")

    def asks(self, p: PinParams, first: None) -> putback.Asked:
        return putback.Asked(python=p.python)

    def act(self, p: PinParams, project: uv.Project, first: None) -> dict[str, Any]:
        self.refuse_unknown_python(project, p.python)
        before = putback.Before(project, self.asks(p, first))
        failed = partial(uv.uv_failed, project.scope, "python pin")
        uv.run_uv(self, project, ["python", "pin", p.python], failed)
        pinned = dataclasses.replace(project, python=self.python(project.row))  # uv's own
        try:
            code = uv.sync(self, pinned)
        except uv.UvFailed as e:  # the pin goes back: the project is left as it was
            before.put_back()
            hint = f"toft put {PYTHON_FILE} back to {project.python}. {e.hint}"
            raise uv.UvFailed(e.code, e.message, hint, e.exit_code) from None
        return {"python": pinned.python, "exit_code": code}

    def refuse_unknown_python(self, project: uv.Project, python: str) -> None:
        """PYTHON_NOT_FOUND when no Python answers `python`, installed or to download: uv
        would pin it, then fail to sync on it."""
        words = ["python", "list", python, "--output-format", "json"]
        failed = partial(uv.uv_failed, project.scope, "python list")
        if self.uv_json(project, words, failed):
            return
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "PYTHON_NOT_FOUND",
            f"no Python {python} is installed or can be downloaded",
            f"See which there are: toft storage uv {project.scope} -- python list. Then pin "
            f"one: toft storage python_pin {project.scope} 3.13.",
        )


HANDLERS = (Uv, Add, Remove, Sync, Lock, Upgrade, Outdated, PythonPin)
