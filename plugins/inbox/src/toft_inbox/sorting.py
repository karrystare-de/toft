"""`inbox.sort` and `inbox.delete`: what becomes of what waits in the Inbox, one capture or a
hundred in one run with one undo.

**What each can be filed as.** A document can be any kind of document, or a task; a task stays a
task and a file a file, whose own pages change them. Filing takes it out of the Inbox, whatever it
is filed as: a note may well be a note.

**A note that becomes a task** is a new task: its title is read as a task's line is, with the day
it says as it was meant when it was captured; its text is the task's description; its tags and the
links that the owner made, both ways, go along. The note goes to the trash, where it is a note as
before.

**Of one alone** its title, its tags and the day a task is due can be said as it is filed: what is
said is taken as it is, and the rest is read as before.

**Deleting** moves a document or a file to the trash. A task has none: it is dropped, which its page
shows and undoes, and is out of the Inbox. One that is done or dropped already stays that.

**Nothing is done before everything was looked at.** What can't be named or filed as was asked
refuses a call that is of it alone; of several, it is left as it is and told, and the others go
through. What is done to each is kept as it is done (`toft_inbox.base.Record`), so what stopped in
between can be undone as well."""

from __future__ import annotations

from abc import abstractmethod
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from toft.contracts import ExecutionResult, Issue
from toft.core.days import parse_day
from toft.core.descriptions import checked_tags
from toft.core.errors import ErrorCategory, HandlerError, with_names
from toft.core.ids import is_id
from toft.core.personal import personal_part, refuse_change
from toft.core.titles import checked_title, closest
from toft.dispatch import Outcome, Request
from toft_inbox import clock
from toft_inbox.base import DOCUMENT, FILE, RUN, TASK, InboxHandler, Record, Report, Waiting
from toft_inbox.listing import initiatives_of, tasks_of
from toft_inbox.params import AT_ONCE, DeleteParams, SortParams, invalid
from toft_inbox.undo import DELETE, go_back
from toft_inbox.words import named_in, suggested

SORTED_ALREADY = "sorted already, or gone"
BUSY = "CATALOG_BUSY"
NOT_TRIED = "not tried, as another program holds a catalog: do it again"
NOT_OFFERED = "daily log"  # a kind that the days give
MINE = "owner"  # who wrote a link that goes along: a text's own stay with the text

LINE = {
    "id": str, "name": str, "was": str, "now": str, "initiative": str, "changes": bool, "why": str,
}  # fmt: skip


@dataclass(frozen=True)
class Plan:
    """What is to be done to one capture; or why it is left as it is."""

    id: str
    one: Waiting | None
    now: str | None = None
    initiative: Mapping[str, str] | None = None
    why: str | None = None
    called: str | None = None  # its new title

    def line(self) -> Report:
        return {
            "id": self.id,
            "name": self.called or ("" if self.one is None else self.one.name),
            "was": None if self.one is None else self.one.is_now,
            "now": self.now if self.why is None else None,
            "initiative": None if self.initiative is None else self.initiative["name"],
            "changes": self.why is None,
            "why": self.why,
        }


class Several[P: (SortParams, DeleteParams)](InboxHandler):
    """Base of what is done to several captures in one change."""

    safety_tier = "S1"
    history_keys = ("changed", "left", "dry_run")
    tables = {"captures": LINE}

    @abstractmethod
    def plans(self, p: P, found: Sequence[Waiting]) -> list[Plan]:
        """What to do to each that waits."""

    @abstractmethod
    def do(self, record: Record, plan: Plan) -> None:
        """Do it, and record what was done."""

    def on_handle(self, request: Request[P]) -> Outcome:
        p = request.params
        named = self.named(p.captures)
        there = [one for one in named.values() if one is not None]
        plans = {plan.id: plan for plan in self.plans(p, there)}
        plans |= {
            id_: Plan(id_, None, why=SORTED_ALREADY) for id_, one in named.items() if one is None
        }
        in_order = [plans[id_] for id_ in named]
        self.unsaid(*(one.name for one in there))
        to_do = [plan for plan in in_order if plan.why is None]
        if not to_do and len(in_order) == 1:
            raise self.refused(in_order[0])
        record = Record(self.context, request)
        if to_do and not p.dry_run:
            record.begin([plan.id for plan in to_do])
            try:
                for at, plan in enumerate(to_do, 1):
                    exc = self.done(record, plan, alone=len(in_order) == 1)
                    if exc is None:
                        continue
                    plans[plan.id] = replace(plan, why=exc.message)
                    if exc.code == BUSY:  # it is in use: each of the others would wait as long
                        plans |= {one.id: replace(one, why=NOT_TRIED) for one in to_do[at:]}
                        break
            finally:  # also when it is stopped: what was done can be undone
                record.end()
        in_order = [plans[id_] for id_ in named]
        to_do = [plan for plan in in_order if plan.why is None]
        left = [plan for plan in in_order if plan.why is not None]
        report = {
            "changed": len(to_do),
            "left": len(left),
            "dry_run": p.dry_run,
            "captures": [plan.line() for plan in in_order],
        } | record.undo  # fmt: skip
        touched = () if p.dry_run else tuple(plan.id for plan in to_do)
        return Outcome(report=report, warnings=told(left), artifacts=touched)

    def done(self, record: Record, plan: Plan, *, alone: bool) -> HandlerError | None:
        """Do it. When it is refused, what was done of it by then is taken back, and the error says
        why; raised when it is the only one. What can't be taken back either stays in the record,
        so this call's Undo has it."""
        before, record.of = len(record.steps), plan.id
        try:
            self.do(record, plan)
        except HandlerError as exc:
            try:
                go_back(self.context, record.steps, before, record.keep)
                record.keep()
            except HandlerError:
                exc.message = f"{exc.message}; a part of it is done, which Undo takes back"
                return exc
            if alone:
                raise
            return exc
        return None

    def named(self, given: Sequence[str]) -> dict[str, Waiting | None]:
        """Each capture that was named, by its id; None for an id that does not wait any more.
        PERSONAL_READ_ONLY for one of personal's, before anything is looked up."""
        if not 0 < len(given) <= AT_ONCE:
            raise invalid(
                f"1 to {AT_ONCE} captures at once", "Name each by its id: toft inbox list"
            )
        self.unsaid(*(one for one in given if not is_id(one)))
        refuse_change(any(personal_part(one) is not None for one in given), self.name)
        waiting = self.waiting(given) if all(map(is_id, given)) else self.waiting()
        ids = {one.id: one for one in waiting}
        named: dict[str, Waiting | None] = {}
        for ref in given:
            if is_id(ref):
                named[ref] = ids.get(ref)
                continue
            titled = [one for one in waiting if one.name.casefold() == ref.strip().casefold()]
            if len(titled) != 1:
                near = closest(ref, [one.name for one in waiting])
                self.unsaid(near)
                raise not_named(len(titled), near)
            named[titled[0].id] = titled[0]
        return named

    @staticmethod
    def refused(plan: Plan) -> HandlerError:
        if plan.one is None:
            return HandlerError(
                ErrorCategory.NOT_FOUND,
                "CAPTURE_NOT_FOUND",
                f"it does not wait in the Inbox: {plan.why}",
                f"See what waits: toft inbox list. See it: toft artifacts get {plan.id}",
            )
        return HandlerError(
            ErrorCategory.CONFLICT,
            "CAPTURE_LEFT",
            f"it stays in the Inbox: {plan.why}",
            "Pick another kind (--as), or none: then it is filed as what it is.",
        )


def not_named(many: int, near: str) -> HandlerError:
    if many:
        return HandlerError(
            ErrorCategory.CONFLICT,
            "CAPTURE_AMBIGUOUS",
            f"{many} captures in the Inbox have that title",
            "Name it by its id: toft inbox list",
        )
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CAPTURE_NOT_FOUND",
        "nothing in the Inbox has that title",
        f"{near} See what waits: toft inbox list".strip(),
    )


def told(left: Sequence[Plan]) -> tuple[Issue, ...]:
    """That some were left as they are, and why; not which, as a title is the owner's."""
    if not left:
        return ()
    whys = Counter(plan.why for plan in left)
    why = "; ".join(f"{n} {why}" for why, n in whys.items()) if len(whys) > 1 else left[0].why
    many = "1 was left as it is" if len(left) == 1 else f"{len(left)} were left as they are"
    hint = "See what waits: toft inbox list"
    return (Issue("CAPTURES_LEFT", f"{many}: {why}", hint, ErrorCategory.CONFLICT),)


@dataclass(frozen=True)
class Words:
    """What is said of the one that is sorted; None for what is as it is, or as its title says."""

    title: str | None = None
    due: str | None = None  # a day as 2026-12-25, or "" for none
    tags: list[str] | None = None


# the operation that gives another title to what is no document; and a task another day
ITS_OWN = {
    TASK: 'Its own page and operation change it: toft work update {id} --title "..." --due fri',
    FILE: 'Its own page and operation change it: toft docs library_rename {id} "..."',
}
TITLE = 'toft inbox sort ID --as task --title "Call Bo"'


class Sort(Several[SortParams]):
    """File what waits in the Inbox: as another kind, as a task, in an initiative, or as it is.

    toft inbox sort "Call Anna" --as task. Several at once are one change with one undo. A note that
    is filed as a task becomes one, and goes to the trash itself."""

    name = "inbox.sort"
    params_cls = SortParams

    def plans(self, p: SortParams, found: Sequence[Waiting]) -> list[Plan]:
        as_ = None if p.as_ is None else self.kind(p.as_)
        initiatives = initiatives_of(self) if p.suggested or p.initiative else []
        within = None if p.initiative is None else self.initiative(p.initiative, initiatives)
        self.about = None if p.about is None else self.target(p.about)
        self.words = Words()
        plans = []
        for one in found:
            filed, part_of, why = as_ or one.is_now, within, None
            if p.suggested:
                says = suggested(
                    one.type, one.kind, one.name, clock.day_of(one.about["created_at"])
                )
                filed = one.is_now if says is None else says.kind
                part_of = within or named_in(one.name, initiatives)
                if says is None and within is None and self.about is None:
                    why = "nothing is suggested for it"
            if why is None and one.type != DOCUMENT and filed != one.is_now:
                why = f"a {one.is_now} can't be filed as {filed}"
            if why is None and self.about == one.id:
                why = "it can't be about itself"
            if why is None:
                self.words = self.said(p, one, filed)
            if why is None and one.type == DOCUMENT and filed == "task":
                why = self.no_task(one)
            plans.append(Plan(one.id, one, filed, part_of, why, self.words.title))
        return plans

    def said(self, p: SortParams, one: Waiting, filed: str) -> Words:
        """What is said of the only one there is, refused for what it can't have."""
        self.unsaid(p.title)
        its = ITS_OWN.get(one.type, "").format(id=one.id)
        title = due = None
        if p.title is not None:
            if its:
                raise invalid(f"a {one.is_now} keeps its `title` as it is filed", its)
            title = checked_title(p.title, "title", TITLE)
        if p.due is not None:
            if filed != "task" or its:
                hint = its or f"File it as one: toft inbox sort {one.id} --as task --due fri"
                raise invalid("`due` is for what becomes a task", hint)
            none = p.due.strip().casefold() == "none"
            due = "" if none else parse_day(p.due, "due", clock.today()).isoformat()
        if title == one.name:
            title = None if filed != "task" else title
        elif title is not None and filed != "task":
            self.refuse_title(one, title)
        given = None if p.tags is None else [tag for tag in p.tags if tag.strip()]
        return Words(title, due, checked_tags(given) if given else given)

    def refuse_title(self, one: Waiting, title: str) -> None:
        """What renaming the document would refuse, before anything is done."""
        asked = {one.id: {"now": one.name, "was": title}}
        for no in self.context.read("docs.undo_refused", titles=asked).report["refused"]:
            raise HandlerError(ErrorCategory.CONFLICT, no["code"], no["why"], "Pick another title.")

    def kind(self, text: str) -> str:
        """What `--as` names, as docs has it, refused before anything is filed."""
        name = " ".join(text.replace("-", " ").replace("_", " ").casefold().split())
        if name in ("task", "file"):
            return name
        kinds = [str(one["name"]) for one in self.context.read("docs.kinds").report["kinds"]]
        kinds = [one for one in kinds if one != NOT_OFFERED]
        if name in kinds:
            return name
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "KIND_UNKNOWN",
            "a capture can't be filed as that",
            with_names("", name, ["task", *kinds], kind="Kinds"),
        )

    def initiative(self, ref: str, there: Sequence[Mapping[str, str]]) -> Mapping[str, str]:
        refuse_change(personal_part(ref) is not None, self.name)
        self.unsaid(ref)
        shown = self.context.read("work.initiative_show", initiative=ref).report
        return next(
            (one for one in there if one["id"] == shown["id"]),
            {"id": str(shown["id"]), "name": str(shown["name"])},
        )

    def target(self, about: str) -> str:
        if not about.startswith(RUN):
            return str(self.context.read("artifacts.get", id=about).report["id"])
        run = self.context.read("runs.show", run_id=about.removeprefix(RUN)).report
        return RUN + str(run["run_id"])

    def do(self, record: Record, plan: Plan) -> None:
        assert plan.one is not None and plan.now is not None
        one, id_ = plan.one, plan.id
        if one.type == DOCUMENT and plan.now == "task":
            id_ = self.as_task(record, one)
        elif plan.now != one.is_now:
            self.context.dispatch("docs.set_kind", doc=id_, kind=plan.now)
            record.did(id_, did="kind", id=id_, was=one.is_now, now=plan.now)
        if id_ == one.id and (title := self.words.title) is not None:
            self.context.dispatch("docs.rename", doc=id_, to=title)
            record.did(id_, did="title", id=id_, was=one.name, now=title)
        add = [
            {"source": id_, "type": type_, "target": target}
            for type_, target in (
                ("part_of", plan.initiative and plan.initiative["id"]),
                ("related_to", self.about),
            )
            if target
        ]
        waits, tags = [id_] if id_ == one.id else [], {}
        if waits and self.words.tags is not None:
            was = [tag for tag in str(one.about["tags"]).split(", ") if tag]
            tags = {id_: {"was": was, "now": self.words.tags}}
        if add or waits:
            done = self.context.dispatch("artifacts.relink", add=add, sort=waits, tags=tags).report
            record.did(
                id_, did="filed", added=[link["id"] for link in done["added"]],
                sorted=done["sorted"], tags=tags,
            )  # fmt: skip

    def task_of(self, one: Waiting) -> Report:
        """The task that a note is, as `work.add` is asked for it."""
        note = self.context.read("docs.show", doc=one.id).report
        return {
            "line": note["title"],
            "description": note["text"].strip() or None,
            "tags": note["tags"] or None,
            "read_on": clock.day_of(one.about["created_at"]).isoformat(),
        }

    def no_task(self, one: Waiting) -> str | None:
        """Why the note can't be a task, as `work.add` would say it."""
        try:
            asked = self.task_of(one)
            asked["line"] = self.words.title or asked["line"]
            why = self.context.read("work.add_refused", **asked).report["why"]
        except HandlerError as exc:  # a note that can't be read
            why = exc.message
        return None if why is None else str(why)

    def new_task(self, one: Waiting) -> ExecutionResult:
        """Make it, with what is said of it in place of what its title says."""
        asked, words = self.task_of(one), self.words
        if words == Words():
            return self.context.dispatch("work.add", **asked)
        line = {name: asked[name] for name in ("line", "read_on")}
        read = self.context.read("work.read_line", **line).report
        tags = [*(asked["tags"] or ()), *read["tags"]] if words.tags is None else words.tags
        return self.context.dispatch(
            "work.create",
            title=words.title or read["title"],
            due=(read["due"] if words.due is None else words.due) or None,
            priority=read["priority"] or "normal",
            description=asked["description"],
            tags=tags or None,
        )

    def as_task(self, record: Record, one: Waiting) -> str:
        """Make the task that a note is, and put the note away; the task's id."""
        links = self.context.read("artifacts.linked", ids=[one.id]).report["links"]
        done = self.new_task(one)
        task = str(done.report["id"])
        record.did(one.id, did="task", id=task, run=done.run_id)
        # one that takes the place of another document does so as a document
        mine = [one for one in links if one["written_by"] == MINE and one["type"] != "supersedes"]
        if mine:
            moved = self.context.dispatch(
                "artifacts.relink",
                add=[
                    {"source": task, "type": link["type"], "target": link["id"]}
                    if link["direction"] == "->"
                    else {"source": link["id"], "type": link["type"], "target": task}
                    for link in mine
                ],
                drop=[link["link_id"] for link in mine],
            ).report
            added = [link["id"] for link in moved["added"]]
            record.did(one.id, did="filed", added=added, dropped=moved["dropped"])
        self.context.dispatch("docs.delete", doc=one.id)
        record.did(one.id, did="trashed", type=DOCUMENT, id=one.id)
        return task


class Delete(Several[DeleteParams]):
    """Delete what waits in the Inbox: a note or a file goes to the trash, a task is dropped.

    One that is done or dropped only leaves the Inbox. Each can be brought back: toft inbox undo
    RUN_ID within the hour, or from the trash."""

    name = "inbox.delete"
    params_cls = DeleteParams

    def plans(self, p: DeleteParams, found: Sequence[Waiting]) -> list[Plan]:
        self.over = {id_: task["over"] for id_, task in tasks_of(self, found).items()}
        return [
            Plan(one.id, one, (self.over.get(one.id) or "dropped") if one.type == TASK else "trash")
            if one.type in (DOCUMENT, FILE, TASK)
            else Plan(one.id, one, why=f"the Inbox can't delete a {one.type}")
            for one in found
        ]

    def do(self, record: Record, plan: Plan) -> None:
        assert plan.one is not None
        if plan.one.type != TASK:
            operation, name = DELETE[plan.one.type]
            self.context.dispatch(operation, **{name: plan.id})
            record.did(plan.id, did="trashed", type=plan.one.type, id=plan.id)
            return
        if not self.over.get(plan.id):
            done = self.context.dispatch("work.set_status", status="dropped", tasks=[plan.id])
            record.did(plan.id, did="dropped", run=done.run_id)
        moved = self.context.dispatch("artifacts.relink", sort=[plan.id]).report
        record.did(plan.id, did="filed", sorted=moved["sorted"])


HANDLERS = (Sort, Delete)
