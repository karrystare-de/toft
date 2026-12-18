"""The rest of a project's life, run from main through storage (the design's "Storage as the
Makefile"): approving the secrets it asks for (`approve_secrets`), a debug run VS Code
attaches to (`debug`), where it stands (`project_status`), a rebuilt venv
(`project_reset`), its distributions (`build`), main's escape hatch (`command`) and opening
it in VS Code (`open`). `project_update` is in `updating.py`.

Every one refuses a scope that is not a project (`NOT_A_PROJECT`), a runtime included. A
process each starts in the project gets the clean set of variables (`projects.
clean_variables`); a debug run gets the approved secrets too, as a task does."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft.storage.catalog import StorageCatalog
from toft.storage.copying import ask, interactive
from toft.storage.projects import APPROVE, PROJECT_FIELD, ProjectHandler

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


HANDLERS = (ApproveSecrets,)
