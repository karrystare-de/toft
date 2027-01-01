"""What the inbox operations start from: what waits in the level's Inbox, and the record of what a
call does, which its undo goes by.

The Inbox holds nothing itself. What waits in it is a document, a task or a library file whose
artifact is `unsorted`; so everything here is a call of the module that owns it."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import ExecutionResult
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

    def target(self, about: str) -> str:
        """What a link is made to, by its id: a run by its whole one, which only run history has."""
        if not about.startswith(RUN):
            return str(self.context.read("artifacts.get", id=about).report["id"])
        run = self.context.read("runs.show", run_id=about.removeprefix(RUN)).report
        return RUN + str(run["run_id"])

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
    """What a call does, step by step. Each is written down before it is done, as one that it is
    `doing`, and what comes of it with the next. So a call that is killed in between leaves no step
    that nobody knows of: its undo finds out whether the last was done (`toft_inbox.stopped`)."""

    context: HandlerContext
    request: Request[Any]
    steps: list[Step] = field(default_factory=list)
    marks: dict[str, list[str]] = field(default_factory=dict)  # before it all, and after it
    first: str | None = None
    of: str | None = None  # the capture that the next steps are of
    once: str | None = None  # the word that its caller calls it by, kept with its first step

    def begin(self, ids: Collection[str]) -> None:
        """Note the mark of each of the artifacts, before anything is done to it."""
        self.marks = {id_: [mark, mark] for id_, mark in marks_of(self.context, ids).items()}

    def do(
        self, artifact: str | None, operation: str, asked: Mapping[str, Any], value: Any = None,
        **step: Any,
    ) -> ExecutionResult:  # fmt: skip
        """Do one step by `operation` of the module that owns the thing. One that is refused is
        refused as a whole, and one that changed nothing is none."""
        step |= {"of": self.of or artifact, "by": operation, "doing": True}
        if self.once and not self.steps:
            step["once"] = self.once
        self.steps.append(step)
        self.keep()
        try:
            done = self.context.dispatch(operation, value=value, **asked)
        except HandlerError:
            self.steps.pop()
            self.keep()
            raise
        if not ended(step, done.run_id, done.report):
            self.steps.pop()
        self.first = self.first or step["of"]
        return done

    def file(
        self, artifact: str, *, add: Sequence[Step] = (), drop: Sequence[Step] = (),
        sort: Sequence[str] = (), tags: Step | None = None,
    ) -> ExecutionResult:  # fmt: skip
        """Links, tags and what leaves the Inbox, in one change of artifacts'. `drop`: links as
        `artifacts.linked` lists them."""
        asked = {
            "add": [*add], "drop": [link["link_id"] for link in drop], "sort": [*sort],
            "tags": tags or {},
        }  # fmt: skip
        return self.do(
            artifact, "artifacts.relink", asked, did="filed", wanted=asked["add"],
            dropped=[as_dropped(link) for link in drop], sorted=asked["sort"], tags=asked["tags"],
        )  # fmt: skip

    def end(self) -> None:
        """Note the mark that each has now, and how what was made is, to tell a later change."""
        made = [step for step in self.steps if step["did"] == "made"]
        now = marks_of(self.context, [*self.marks, *(step["id"] for step in made)])
        for id_, both in self.marks.items():
            both[1] = now.get(id_, both[1])
        for step in made:
            step["left"] = as_it_is(self.context, step["type"], step["id"])
        self.keep()

    def keep(self) -> None:
        """Write down what was done so far, and what is being done."""
        run_id = self.request.run_id
        with InboxCatalog.for_tenant(self.context.tenant) as catalog:  # type: ignore[arg-type]
            if self.steps:
                catalog.keep(run_id, self.request.operation, self.first, self.steps, self.marks)
            else:
                catalog.forget(run_id)

    @property
    def undo(self) -> dict[str, str]:
        """What the report says of undoing it."""
        kept = bool(self.steps) and self.request.caller is None
        return {"undo": self.request.run_id} if kept else {}


def ended(step: Step, run_id: str, said: Mapping[str, Any]) -> bool:
    """Add to a step that is done what its undo goes by, as the call `run_id` that did it `said` it;
    False when nothing was changed by it."""
    step.pop("doing", None)
    if step["did"] == "filed":
        del step["wanted"]
        added = [link["id"] for link in said["added"]]
        step |= {"added": added, "dropped": said["dropped"], "sorted": said["sorted"]}
        return any(step[name] for name in ("added", "dropped", "sorted", "tags"))
    if step["did"] in ("task", "dropped", "log"):
        step["run"] = run_id
    if step["did"] in ("task", "made", "log"):
        step |= {name: said[name] for name in ("id", "day", "at") if name in said}
        step["of"] = step["of"] or step["id"]
    return step["did"] != "made" or bool(said.get("added", True))  # a file may be there already


def as_dropped(link: Mapping[str, Any]) -> Step:
    """A link that `artifacts.linked` lists, as `artifacts.relink` says one that it took away."""
    ends = (link["of"], link["id"]) if link["direction"] == "->" else (link["id"], link["of"])
    kept = {name: link[name] for name in ("type", "created_at", "written_by")}
    source, target = ends
    revision = link["revision"] or ""
    return kept | {"id": link["link_id"], "source_id": source, "target": target,
                   "revision": revision}  # fmt: skip


def marks(context: HandlerContext, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {}
    found = context.read("artifacts.marks", ids=ids).report["artifacts"]
    return {str(one["id"]): dict(one) for one in found}


def marks_of(context: HandlerContext, ids: Iterable[str]) -> dict[str, str]:
    """The mark of each one's last change (`toft.core.undo_store.marked`)."""
    return {id_: str(held["changed"]) for id_, held in marks(context, ids).items()}


def as_it_is(context: HandlerContext, type_: str, id_: str) -> dict[str, Any]:
    """What tells whether anyone did anything to it since: what artifacts has of it, and of a
    document which edit of its text it is."""
    now = marks(context, [id_]).get(id_, {})
    if type_ == DOCUMENT:
        now["edit"] = context.read("docs.show", doc=id_).report["edit"]
    return now


def conflict(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.CONFLICT, code, message, hint)
