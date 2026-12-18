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
from toft.storage import template
from toft.storage.catalog import StorageCatalog
from toft.storage.configs import split_command
from toft.storage.copying import ask, interactive
from toft.storage.projects import (
    APPROVE,
    PROJECT_FIELD,
    ProjectHandler,
    RunParams,
    rest_field,
)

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


HANDLERS = (ApproveSecrets, Debug)
