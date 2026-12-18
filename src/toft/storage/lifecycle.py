"""The rest of a project's life, run from main through storage (the design's "Storage as the
Makefile"): approving the secrets it asks for (`approve_secrets`), a debug run VS Code
attaches to (`debug`), where it stands (`project_status`), a rebuilt venv
(`project_reset`), its distributions (`build`), main's escape hatch (`command`) and opening
it in VS Code (`open`). `project_update` is in `updating.py`.

Every one refuses a scope that is not a project (`NOT_A_PROJECT`), a runtime included. A
process each starts in the project gets the clean set of variables (`projects.
clean_variables`); a debug run gets the approved secrets too, as a task does."""

from __future__ import annotations

import re
import socket
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft.storage import scopes, template
from toft.storage.catalog import ScopeRow, StorageCatalog, read_catalog
from toft.storage.configs import split_command
from toft.storage.copying import ask, interactive
from toft.storage.projects import (
    APPROVE,
    KEPT_TASKS,
    PROJECT_FIELD,
    ProjectHandler,
    RunParams,
    ScopeParams,
    git_command,
    git_output,
    git_variables,
    read_toml,
    refuse_config_commands,
    rest_field,
)
from toft.storage.uv import VENV

# -- approve_secrets ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class ApproveParams(Params):
    scope: str = field(metadata=PROJECT_FIELD)
    confirm: bool = field(
        default=False,
        metadata={"help": "Approve without the question (needed off a terminal)."},
    )


def _pairs(approvals: dict[str, str], names: set[str] | list[str]) -> list[dict[str, str]]:
    return [{"name": name, "profile": approvals[name]} for name in sorted(names)]


class ApproveSecrets(ProjectHandler):
    """Approve the secrets the project's pyproject.toml asks for, by variable prefix and
    vault profile: from then on its tasks, tests and debug runs get them. A terminal shows
    them and asks; elsewhere pass --confirm."""

    name = "storage.approve_secrets"
    params_cls = ApproveParams
    history_keys = ("added", "removed")

    def on_handle(self, request: Request) -> Outcome:
        p: ApproveParams = request.params
        row = self.project(p.scope)
        self.refuse_changes()
        wanted = self.settings(row).secrets
        with StorageCatalog.for_tenant(self.tenant) as cat:
            before = cat.approvals(row.id)
        added = {name for name, profile in wanted.items() if before.get(name) != profile}
        removed = {name for name, profile in before.items() if wanted.get(name) != profile}
        if (added or removed) and not p.confirm:
            self.confirmed(row.name, wanted)
        if added or removed:
            with StorageCatalog.for_tenant(self.tenant) as cat, cat.transaction():
                cat.approve(row.id, wanted)
        report: dict[str, Any] = {
            "scope": row.name,
            "approved": dict(sorted(wanted.items())),
            "added": _pairs(dict(wanted), added),
            "removed": _pairs(before, removed),
        }
        return Outcome(report=report)

    def confirmed(self, scope: str, wanted: dict[str, str] | Any) -> None:
        """Show what the project asks for and ask the person at the terminal: CONFIRM_REQUIRED
        off a terminal, NOT_APPROVED for anything but yes."""
        again = f"{APPROVE.format(scope=scope)} --confirm"
        if not interactive():
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "CONFIRM_REQUIRED",
                "approving a project's secrets needs a confirmation",
                f"Run it in a terminal to be asked, or pass --confirm (confirm=True): {again}",
            )
        lines = [f"  {name} -> vault profile {profile}" for name, profile in sorted(wanted.items())]
        print(
            f"{scope} asks for these secrets (its pyproject.toml, which its own code can change):",
            *(lines or ["  (none: any approval it has is dropped)"]),
            sep="\n",
            file=sys.stderr,
        )
        if ask("Approve them? [y/N] ").strip().lower() not in ("y", "yes"):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "NOT_APPROVED",
                "the secrets were not approved",
                f"Nothing changed. Answer y to approve them, or: {again}",
            )


# -- debug ---------------------------------------------------------------------------------------

# a task's first word that is Python itself: debugpy runs the rest (`-m mod`, `file.py`, `-c`)
PYTHON_WORD = re.compile(r"^python(3(\.\d+)?)?(\.exe)?$", re.IGNORECASE)


@dataclass(frozen=True, kw_only=True)
class DebugParams(RunParams):
    args: tuple[str, ...] = field(
        default=(), metadata=rest_field("Words passed on to the task, e.g. -- -k name.")
    )


def debug_words(command: Sequence[str], listen: str) -> list[str]:
    """A task's command run under debugpy, which waits on `listen` for a client: Python's own
    words go to debugpy as they are (`python -m p` debugs `-m p`); any other program is run
    as the module of its name (`pytest -x` debugs `-m pytest -x`)."""
    first, *rest = command
    head = ["python", "-m", "debugpy", "--listen", listen, "--wait-for-client"]
    if PYTHON_WORD.match(PurePath(first).name):
        return [*head, *rest]
    return [*head, "-m", first, *rest]


def refuse_busy_port(port: int) -> None:
    """DEBUG_PORT_BUSY when something on this machine holds 127.0.0.1:`port` already (another
    debug run, say): debugpy could not wait there."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((template.DEBUG_HOST, port))
        except OSError:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "DEBUG_PORT_BUSY",
                f"{template.DEBUG_HOST}:{port}, where a debug run waits, is taken",
                "End the other debug run (in VS Code: stop it, or let it finish), or the "
                f'program holding the port, then retry. VS Code\'s "{template.ATTACH}" '
                f"connects to port {port}.",
            ) from None


class Debug(ProjectHandler):
    """Run a project task under debugpy, waiting on 127.0.0.1 for VS Code to attach (its
    "Attach to a debug run toft started"), with the project's approved secrets."""

    name = "storage.debug"
    params_cls = DebugParams
    history_keys = ("task", "listen", "exit_code")

    def on_handle(self, request: Request) -> Outcome:
        p: DebugParams = request.params
        row = self.project(p.scope)
        port = template.DEBUG_PORT
        listen = f"{template.DEBUG_HOST}:{port}"
        refuse_busy_port(port)
        command, project, env, secrets = self.ready_task(row, p.task)
        argv = [project.uv, "run", "--no-sync", "--project", str(project.root), "--"]
        words = [*argv, *debug_words(split_command(command), listen), *p.args]
        print(
            f"toft: {p.task} of {row.name} waits on {listen} for VS Code to attach: run "
            f'"{template.ATTACH}" in its Run and Debug view.',
            file=sys.stderr,
            flush=True,
        )
        code = self.spawn_in(project.root, words, env, secrets=secrets)
        report = {"scope": row.name, "task": p.task, "command": command, "listen": listen,
                  "exit_code": code}  # fmt: skip
        if code == 0:
            return Outcome(report=report, warnings=project.warnings)
        failed = Issue(
            "TASK_FAILED",
            f"task {p.task} of {row.name} exited with code {code} under the debugger",
            f"Its output is above; fix it, then debug it again: toft storage debug {row.name} "
            f'{p.task}. "No module named debugpy"? Add it to the dev group: toft storage uv '
            f"{row.name} -- add --dev debugpy",
            ErrorCategory.EXTERNAL,
        )
        return Outcome(
            status=Status.FAILED, report=report, errors=(failed,), warnings=project.warnings
        )


# -- project_status ------------------------------------------------------------------------------

LOCK_FILE = "uv.lock"
VENV_CONFIG = f"{VENV}/pyvenv.cfg"  # the venv's Python: `version_info` (uv), `version` (venv)


def issue_of(e: HandlerError) -> Issue:
    return Issue(e.code, e.message, e.hint, e.category)


def venv_version(text: str) -> str | None:
    """The Python version a venv's `pyvenv.cfg` names."""
    found = dict(
        (key.strip().lower(), value.strip())
        for key, sep, value in (line.partition("=") for line in text.splitlines())
        if sep
    )
    return found.get("version_info") or found.get("version")


def locked_packages(lock: dict[str, Any]) -> list[dict[str, str]]:
    """The packages a `uv.lock` holds, name and version, by name: the project's own (a
    local, editable or virtual source) left out."""
    found = []
    for package in lock.get("package", []):
        if not isinstance(package, dict) or not {"name", "version"} <= package.keys():
            continue
        source = package.get("source")
        if isinstance(source, dict) and {"editable", "virtual"} & source.keys():
            continue
        found.append({"name": str(package["name"]), "version": str(package["version"])})
    return sorted(found, key=lambda p: p["name"].lower())


class ProjectStatus(ProjectHandler):
    """Show where the project stands: its Python, its locked packages and the outdated ones,
    its git branch and changes, and how the last lint and test toft ran ended. It reads the
    project's own files each time, so a package added from VS Code's terminal shows."""

    name = "storage.project_status"
    params_cls = ScopeParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project(p.scope)
        root = scopes.checked_folder(self.tenant, row.name)
        problems: list[Issue] = []
        report = {
            "scope": row.name,
            "python": self.python_state(row, problems),
            "packages": self.packages(row, problems),
            "outdated": self.outdated(row, problems),
            "git": self.git_state(row, root, problems),
            "last": self.last_results(row),
        }
        return Outcome(report=report, warnings=tuple(problems))

    def python_state(self, row: ScopeRow, problems: list[Issue]) -> dict[str, str | None]:
        """The Python its `.python-version` pins, and the one its venv has (None before a
        sync made it)."""
        pinned = venv = None
        try:
            pinned = self.python(row)
        except HandlerError as e:
            problems.append(issue_of(e))
        try:
            config = scopes.scoped(self.tenant, row, VENV_CONFIG, writable=False)
            venv = venv_version(config.read_text())
        except FileNotFoundError:
            pass  # no venv yet: outdated says so, with how to make it
        except HandlerError as e:  # a link out of the project, say
            problems.append(issue_of(e))
        return {"pinned": pinned, "venv": venv}

    def packages(self, row: ScopeRow, problems: list[Issue]) -> list[dict[str, str]] | None:
        lock = scopes.scoped(self.tenant, row, LOCK_FILE, writable=False)
        try:
            found = read_toml(lock, f"Lock it again: toft storage lock {row.name}")
        except HandlerError as e:
            problems.append(issue_of(e))
            return None
        if found is None:
            problems.append(
                Issue(
                    "NOT_LOCKED",
                    f"{row.name} has no {LOCK_FILE} yet",
                    f"Lock its packages: toft storage lock {row.name}",
                    ErrorCategory.NOT_FOUND,
                )
            )
            return None
        return locked_packages(found)

    def outdated(self, row: ScopeRow, problems: list[Issue]) -> list[dict[str, Any]] | None:
        """`storage.outdated`'s packages, or None, with its reason, when it failed."""
        result = self.context.dispatch("storage.outdated", scope=row.name, check=False)
        if result.status is Status.SUCCESS:
            return list(result.report["packages"])
        problems.extend(result.errors)
        return None

    def git_state(self, row: ScopeRow, root: Any, problems: list[Issue]) -> dict[str, Any] | None:
        """Its branch and its changes (`git status --porcelain`), with nothing the project's
        own git config names run."""
        try:
            git = git_command()
            env = git_variables(self.tenant, row, root)
            refuse_config_commands(git, root, env, row.name)
        except HandlerError as e:
            problems.append(issue_of(e))
            return None
        branch = git_output(git, root, env, "branch", "--show-current")
        listed = git_output(git, root, env, "status", "--porcelain", "--untracked-files=all")
        if branch is None or listed is None:
            problems.append(
                Issue(
                    "GIT_FAILED",
                    f"git could not read the state of {row.name}",
                    f"See git's own message: toft storage git {row.name} -- status",
                    ErrorCategory.EXTERNAL,
                )
            )
            return None
        return {"branch": branch.strip() or None, "changes": listed.splitlines()}

    def last_results(self, row: ScopeRow) -> dict[str, dict[str, Any] | None]:
        with read_catalog(self.tenant) as cat:
            kept = {} if cat is None else cat.task_results(row.id)
        return {task: kept[task].report() if task in kept else None for task in KEPT_TASKS}


HANDLERS = (ApproveSecrets, Debug, ProjectStatus)
