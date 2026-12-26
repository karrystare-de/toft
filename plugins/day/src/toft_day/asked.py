"""What a part of the day is read with: the call it is a part of, one moment for all of them, and
how much of each is wanted."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.personal import from_tenant
from toft.dispatch import HandlerContext

type Report = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class Asked:
    """`at`: when the call began, so a day that ends meanwhile is one day in every part. `wide`:
    all that a page needs of each line, and not only what a person reads in a terminal. `own`: of a
    tenant's tasks its own alone."""

    context: HandlerContext
    at: datetime
    wide: bool
    own: bool = False
    warnings: list[Issue] = field(default_factory=list)

    @property
    def day(self) -> date:
        """The owner's own day, by this computer's clock."""
        return self.at.astimezone().date()

    @property
    def own_level(self) -> str:
        """The level whose things are the call's own, as the modules' `level` has it."""
        return "tenant" if from_tenant(self.context.tenant) else "personal"

    def read(self, operation: str, **params: Any) -> Report:
        """The report of another module's read, which leaves no run. What it warns of is told; its
        failure is the part's."""
        result = self.context.read(operation, **params)
        self.warnings.extend(result.warnings)
        return dict(result.report)

    def read_beside(self, what: str, operation: str, **params: Any) -> Report | None:
        """`read` for what a part can do without: None, with a warning that says `what` is not
        known, when it fails."""
        result = self.context.read(operation, check=False, **params)
        self.warnings.extend(result.warnings)
        if result.ok:
            return dict(result.report)
        self._not_known(what, result.errors[0])
        return None

    def warn(self, what: str, error: HandlerError) -> None:
        """A warning that `what` is not known, and why."""
        self._not_known(what, Issue.from_error(error))

    def _not_known(self, what: str, why: Issue) -> None:
        message = f"{what} is not known: {why.message}"
        self.warnings.append(Issue(why.code, message, why.hint, why.category))


def local_time(at: str) -> str:
    """A moment as run history lists one: `2026-12-24 09:30:01`, by this computer's clock."""
    return datetime.fromisoformat(at).astimezone().strftime("%Y-%m-%d %H:%M:%S")
