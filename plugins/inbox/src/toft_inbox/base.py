"""What the inbox operations start from: what waits in the level's Inbox, and the record of what a
call does, which its undo goes by.

The Inbox holds nothing itself. What waits in it is a document, a task or a library file whose
artifact is `unsorted`; so everything here is a call of the module that owns it."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import from_tenant
from toft.dispatch import Handler, HandlerContext, Request
from toft_inbox.catalog import InboxCatalog, Step

DOCUMENT, TASK, FILE = "document", "task", "library_file"
RUN = "run:"
EVERY = 2**31  # as a limit of artifacts: all there are
type Report = dict[str, Any]


@dataclass(frozen=True)
class Waiting:
    """One capture that waits: its artifact, as `artifacts.find` lists it."""

    about: Mapping[str, Any]

    @property
    def id(self) -> str:
        return str(self.about["id"])

    @property
    def type(self) -> str:
        return str(self.about["type"])

    @property
    def kind(self) -> str | None:
        return self.about["kind"]

    @property
    def name(self) -> str:
        return str(self.about["name"])

    @property
    def is_now(self) -> str:
        """What it is, in one word: its kind of document, or its type."""
        return {TASK: "task", FILE: "file"}.get(self.type, self.kind or "note")


class InboxHandler(Handler):
    module = "inbox"

    def waiting(self, ids: Sequence[str] | None = None, limit: int = EVERY) -> list[Waiting]:
        """What waits in the level's own Inbox, the last captured first."""
        level = "tenant" if from_tenant(self.tenant) else "personal"
        found = self.context.read(
            "artifacts.find", unsorted=True, level=level, sort="-created_at", wide=True,
            limit=limit, **({} if ids is None else {"ids": list(ids)}),
        )  # fmt: skip
        return [Waiting(one) for one in found.report["artifacts"]]

    @property
    def tenant(self) -> Any:
        assert self.context.tenant is not None  # inbox operations need a tenant
        return self.context.tenant

    def unsaid(self, *words: str | None) -> None:
        """Keep the owner's words out of this call's run history and log."""
        for one in words:
            if one:
                self.context.mark_secret(one)


class InboxRead(InboxHandler):
    """Base of what only reads: it makes no catalog, and is never recorded."""

    safety_tier = "S0"
    reads_only = True
    recorded = False


@dataclass
class Record:
    """What a call did so far, kept after each step: a call that is killed in between leaves what it
    did in one piece, and that can be undone."""

    context: HandlerContext
    request: Request[Any]
    steps: list[Step] = field(default_factory=list)
    times: dict[str, list[str]] = field(default_factory=dict)
    first: str | None = None

    def begin(self, ids: Collection[str]) -> None:
        """Note when each of the artifacts was last changed, before anything is done to it."""
        self.times = {id_: [at, at] for id_, at in changed_at(self.context, ids).items()}

    def did(self, artifact: str | None, **step: Any) -> None:
        self.first = self.first or artifact
        self.steps.append(step)
        self._keep()

    def back_to(self, many: int) -> None:
        """Forget what was done after the first `many` steps: it is taken back."""
        del self.steps[many:]
        self._keep()

    def end(self) -> None:
        """Note when each was last changed now, and how what was made is, to tell a later change."""
        made = [step for step in self.steps if step["did"] == "made"]
        now = changed_at(self.context, [*self.times, *(step["id"] for step in made)])
        for id_, times in self.times.items():
            times[1] = now.get(id_, times[1])
        for step in made:
            step["left"] = as_it_is(self.context, step["type"], step["id"])
        self._keep()

    def _keep(self) -> None:
        with InboxCatalog.for_tenant(self.context.tenant) as catalog:  # type: ignore[arg-type]
            catalog.keep(
                self.request.run_id, self.request.operation, self.first, self.steps, self.times
            )

    @property
    def undo(self) -> dict[str, str]:
        """What the report says of undoing it."""
        kept = bool(self.steps) and self.request.caller is None
        return {"undo": self.request.run_id} if kept else {}


def marks(context: HandlerContext, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {}
    found = context.read("artifacts.marks", ids=ids).report["artifacts"]
    return {str(one["id"]): dict(one) for one in found}


def changed_at(context: HandlerContext, ids: Iterable[str]) -> dict[str, str]:
    return {id_: str(mark["changed"]) for id_, mark in marks(context, ids).items()}


def as_it_is(context: HandlerContext, type_: str, id_: str) -> dict[str, Any]:
    """What tells whether anyone did anything to it since: what artifacts has of it, and of a
    document which edit of its text it is."""
    now = marks(context, [id_]).get(id_, {})
    if type_ == DOCUMENT:
        now["edit"] = context.read("docs.show", doc=id_).report["edit"]
    return now


def said(done: ExecutionResult) -> tuple[Issue, ...]:
    """The warnings of a call that a part of this one made."""
    return done.warnings


def conflict(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.CONFLICT, code, message, hint)
