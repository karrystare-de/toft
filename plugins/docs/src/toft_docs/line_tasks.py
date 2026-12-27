"""`docs.make_task`: a line of a document's checklist becomes a task, when its owner asks for that
line and never by itself: no text that is written, read or saved makes one.

**The task** has what the line says as its title, read as `toft work add` reads one: a day, a
priority and tags at its end are the task's. What stands under the line is its description. It is
part of the document, and belongs to the initiatives that the document belongs to.

**The line** says which task is its by a link behind its words, `[[task:TITLE|task]]`: the text's
own, so it goes where the line goes, into another document and out of toft too. Today's plan reads
it as it reads any link to a task: a tick there marks the task done. Nothing else follows: the box
of the line is the owner's to tick, and so is the task's status.

**Which lines may become one**: those of a checklist that are to do and say something
(`boxed_lines`), in no quote, callout, HTML or code. One that only shows something, a preset's card
or a picture (`![[...]]`), says nothing that a task could be called by, and a link behind it would
take the card's place. The editor offers the same ones (`todoAt` in `console/src/editor/ticks.ts`):
`console/tests/todo.json` holds the two together.

**One line, one task.** A line that links to a task has it already. A link is by the title and names
the task made first (`artifacts.mentioned`), so a title that another task has is refused: the line
would lead to that one. So is one that another task had, while a text still links to it by that: the
link there would lead to the new one. Whoever made a task of that title in the moment between is
found once the new one is there, and the new one goes again.

**The task first, then the link.** `work.create_for` makes the task for this run, and the link is
put into the text as it is by then; when it can't be, the task is taken back. When that can't be
done either, or the process is killed between the two, there is a task that no text links to. The
next call for the line finds it (`work.made_for`), as long as nothing was done to it: it is the
line's, the link goes in, and Undo is by the run that made it.

**Which line it is** is known as `toft_docs.checklist` says, also when somebody typed on in it. A
text that somebody types meanwhile gets the link too (`toft_docs.meanwhile`); one with no such line
stays as it was typed, and its writer is told what to type. `docs.undo` takes both back, for an
hour, while nothing was done to the task: the link out of that line, and no other link."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.descriptions import looks_secret
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import escaped, mentions_in
from toft.core.personal import PREFIX, personal_part
from toft.core.titles import TITLE_MAX
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange
from toft_docs.carrying import KEPT_FOR
from toft_docs.catalog import CarriedRow, Current, DocsCatalog, DocumentRow
from toft_docs.checklist import Boxed, Put, Taken, boxed_lines, put_behind
from toft_docs.day_lines import Links
from toft_docs.documents import Document, Documents
from toft_docs.meanwhile import taken_out
from toft_docs.params import DocParams
from toft_docs.starts import still_active
from toft_docs.writing import checked_text, holding, revise

_LINE_END = re.compile(r"\r\n|\r|\n")  # the text's lines, as the editor counts them
TASK = "task"
WORDS = "task"  # what the link behind a line is shown as
ANOTHER = "say in the line what is another this time"
NEW = "NEW"  # the id that `artifacts.mentioned` gives for one that is only thought of


@dataclass(frozen=True, kw_only=True)
class MakeTaskParams(DocParams):
    line: int | None = field(
        default=None,
        metadata={
            "help": "The line, by its number in the text. Without it, the lines that are not "
            "ticked are listed, and nothing is made.",
            "positional": True,
        },
    )
    says: str | None = field(
        default=None,
        metadata={
            "help": "All of the line, as you see it: refused when that line is another by now.",
            "unrecorded": True,
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say which task it would make, and link to."}
    )


@dataclass(frozen=True)
class Left:
    """A task that is there already, as a call for the line stopped before it was linked: the run
    that it was made for is its `change`."""

    task: str
    change: str


@dataclass(frozen=True)
class New:
    """The task that a line asks for, and what goes behind the line. `left`: it is there."""

    title: str
    description: str
    due: str | None
    priority: str | None
    tags: Sequence[str]
    link: str
    left: Left | None = None

    @property
    def given(self) -> dict[str, str]:
        """As `work.create_for` takes it."""
        said = {"title": self.title, "description": self.description, "due": self.due or "",
                "priority": self.priority or "", "tags": ",".join(self.tags)}  # fmt: skip
        return {key: value for key, value in said.items() if value}


class MakeTask(DocsChange):
    """Make a task of a line in a document's checklist, and link the two.

    The line stays as it is typed, with a link to its task behind it. A day, a priority and tags at
    its end are the task's, as with toft work add; what stands under it is the task's description.
    Without LINE it lists the lines. Undo it with toft docs undo, for an hour."""

    name = "docs.make_task"
    params_cls = MakeTaskParams
    tables = {"lines": {"line": int, "says": str, "task": str}}
    history_keys = ("id", "line", "task", "due", "priority", "version", "undo", "dry_run")

    def change(self, request: Request[MakeTaskParams]) -> Outcome:
        p, documents = request.params, self.documents
        found = documents.to_change(p.doc, self.name)
        found.whole  # noqa: B018 - one made halfway has no text
        documents.unsaid(found.title)
        with documents.to_write() as catalog:
            now = holding(catalog, found.id)
        lines = boxed_lines(now.text)
        report: dict[str, Any] = {
            "id": found.id, "title": found.title, "line": p.line, "task": None,
            "dry_run": p.dry_run,
        }  # fmt: skip
        if p.line is None:
            return Outcome(report=report | self.listed(now, lines))
        line = asked(now.text, lines, p, found.id)
        new = self.planned(found, now, line)
        task = {
            "task_title": new.title, "due": new.due, "priority": new.priority,
            "tags": list(new.tags), "link": new.link,
        }  # fmt: skip
        run_id = request.run_id if new.left is None else new.left.change
        its = still_active(documents, self.initiatives(found))
        given: dict[str, Any] = {"thing": found.id, "tasks": [new.given], "initiatives": its}
        if new.left is None:
            self.context.dispatch("work.create_for", **given, change=run_id, dry_run=True)
        if p.dry_run:
            return Outcome(report=report | task)
        made = self.context.dispatch("work.create_for", **given, change=run_id, dry_run=False)
        ((id_,),) = (one.values() for one in made.report["tasks"])
        try:
            self.refuse_named_other(found.id, new, id_)
            row = self.linked(found.id, now, line, new.link, run_id)
        except BaseException as exc:
            if not self.is_taken_back(run_id) and isinstance(exc, HandlerError):
                exc.hint = (
                    f"{exc.hint} Its task is there by now and has no link yet: ask for the line "
                    "again, and it gets that one."
                )
            raise
        report |= {"task": id_, **task, "version": row.latest, "edit": row.edit}
        if request.caller is None:
            report["undo"] = run_id
        warnings = documents.tell(found.id)
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))

    def is_taken_back(self, run_id: str) -> bool:
        """Whether a task that got no link is gone again, or has one by now: a call for the same
        line that came meanwhile took it for one that was left (`Left`), and linked it."""
        try:
            with self.documents.to_write() as catalog:
                if catalog.carried_run(run_id) is not None:
                    return True
        except HandlerError:
            return False  # nobody can tell now
        return self.context.dispatch("work.undo_for", change=run_id, check=False).ok

    def listed(self, now: Current, lines: Sequence[Boxed]) -> dict[str, Any]:
        """The lines that are not ticked, each with the title of the task that it has."""
        left = [one for one in lines if not (one.ticked or only_shows(one))]
        links = Links.of(self, now, left)
        said = [
            {"line": one.line, "says": one.says, "task": next(iter(tasks_of(links, one)), None)}
            for one in left
        ]
        self.documents.unsaid(*(name for one in said if (name := one["task"])))
        note = f"make one a task: toft docs make-task {now.row.id} LINE"
        return {"lines": said, "note": note if left else "its checklist has no line to do"}

    def planned(self, found: Document, now: Current, line: Boxed) -> New:
        """The task that `line` asks for; refused where it can have none."""
        if looks_secret(line.says) or looks_secret(line.more):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "SECRET_IN_TEXT",
                f"line {line.line} looks like it holds a secret, and a task keeps what it is given",
                "Take it out of the document, and keep it in the vault.",
            )
        links = Links.of(self, now, [line])
        if has := tasks_of(links, line):
            its = next(one["id"] for one in links.of_line(line) if one["type"] == TASK)
            self.documents.unsaid(*has)
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "LINE_HAS_TASK",
                f"line {line.line} links to a task already, so that is its task",
                f"See it: toft work show {its}. For another one, take the link out of the line.",
            )
        said = self.context.read("work.read_line", line=links.words(line)).report
        whole = "".join(c for c in " ".join(said["title"].split()) if c.isprintable())
        if whole.startswith((PREFIX, "@")):  # which mean something else where a task is named
            whole = f"Task: {whole}"
        title = whole if len(whole) <= TITLE_MAX else whole[: TITLE_MAX - 1].rstrip() + "…"
        self.documents.unsaid(title)
        link = link_to(title)
        left = self.refuse_taken(found.id, now, link, title)
        put = put_behind(now.text, now.text, line.start, f" {link}")
        if put is None or not any(
            one.start == put.at + 3 and one.sure and f"[[{one.target}]]" == link
            for one in mentions_in(put.text)
        ):
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "LINE_TAKES_NO_LINK",
                f"a link behind line {line.line} would be no link: it may stand in code there",
                "Close what is open in the line, a ` or a comment, and ask again.",
            )
        checked_text(put.text, self.settings.max_text_bytes)
        more = [line.says] if title != whole else []
        new = New(
            title=title, description="\n\n".join([*more, *([line.more] if line.more else [])]),
            due=said["due"], priority=said["priority"], tags=said["tags"], link=link, left=left,
        )  # fmt: skip
        if left is None:
            return new
        its = self.context.read("work.show", task=left.task).report  # as it was made then
        return replace(new, due=its["due"], priority=its["priority"], tags=its["tags"])

    def refuse_taken(self, id_: str, now: Current, link: str, title: str) -> Left | None:
        """TASK_TITLE_TAKEN when the link would name another task than the new one, or when a link
        that some text has would name the new one from now on. The task that is there when it is
        this line's: one that was `left`."""
        target = link[2:-2]
        its = self.named({id_: [target]}, title)[id_][target]
        if its is not None and its["id"] != NEW:
            if left := self.left(id_, now, its["id"]):
                return left
            raise title_taken(its["id"], link)
        was = self.named({id_: [target]})[id_][target]
        if was is not None:
            self.refuse_led_away(was, title)
        return None

    def named(
        self, texts: Mapping[str, Sequence[str]], title: str | None = None
    ) -> dict[str, dict[str, Any]]:
        """What each link of these texts names: with a `title`, once a new task has it."""
        if_new = {} if title is None else {"as_new": {TASK: title}}
        said = self.context.read("artifacts.mentioned", texts=texts, **if_new).report["texts"]
        return {one["id"]: one["means"] for one in said}

    def refuse_led_away(self, was: Mapping[str, Any], title: str) -> None:
        """TASK_TITLE_TAKEN when a text links to the task `was` by a title that it had, or has
        though it is put away: that link would lead to a new one of this title."""
        said = self.context.read("artifacts.mentioning", ids=[was["id"]]).report["mentioning"]
        texts: dict[str, list[str]] = {}
        with self.documents.to_write() as catalog:
            for one in said[was["id"]]:
                now = catalog.current(one["id"])
                if now is not None and now.row.trashed_at is None:
                    texts[one["id"]] = [link.link for link in mentions_in(now.text)]
        if not texts:
            return
        before, after = self.named(texts), self.named(texts, title)
        for id_, links in texts.items():
            for link in links:
                its, new = before[id_][link], after[id_][link]
                if its and new and (its["id"], new["id"]) == (was["id"], NEW):
                    self.documents.unsaid(was["name"])
                    now_called = link_to(was["name"])
                    instead = "Take it out there"
                    if now_called != link_to(title):
                        instead = f"Type {now_called} there in its place"
                    raise HandlerError(
                        ErrorCategory.CONFLICT,
                        "TASK_TITLE_TAKEN",
                        f"document {id_} links to another task ({was['id']}) by that title, and "
                        "would lead to the new one from then on",
                        f"{instead}, for [[{link}]]: toft docs edit {id_}. Or {ANOTHER}.",
                    )

    def left(self, id_: str, now: Current, task: str) -> Left | None:
        """The task of a title that is taken, when a call for a line of this document made it and
        stopped before it was linked: nothing was done to it, and no text links to it."""
        change = self.context.read("work.made_for", task=task).report["change"]
        if change is None:
            return None
        with self.documents.to_write() as catalog:
            if catalog.carried_run(change) is not None:
                return None  # it was linked, and that was taken out by hand
        its = self.context.dispatch("artifacts.linked", ids=[task], direction="out", type="part_of")
        if id_ not in [one["id"] for one in its.report["links"]]:
            return None
        links = self.named({id_: [one.link for one in mentions_in(now.text)]})[id_]
        if any(one is not None and one["id"] == task for one in links.values()):
            return None
        return Left(task, change)

    def refuse_named_other(self, id_: str, new: New, task: str) -> None:
        """TASK_TITLE_TAKEN when someone made another task of that title since it was planned, which
        the link would name: two lines that say the same, by two calls at once."""
        target = new.link[2:-2]
        its = self.named({id_: [target]})[id_][target]
        if its is None or its["id"] != task:
            raise title_taken(None if its is None else its["id"], new.link)

    def initiatives(self, found: Document) -> tuple[str, ...]:
        """The level's own that the document belongs to: its tasks belong there too."""
        (thing,) = self.context.dispatch("work.initiatives_of", things=[found.id]).report["things"]
        return tuple(o["id"] for o in thing["initiatives"] if personal_part(o["id"]) is None)

    def linked(self, id_: str, was: Current, line: Boxed, link: str, run_id: str) -> DocumentRow:
        """Put the link behind the line, in the text as it is now. The document's row then. It is
        there when another call took this one's task for one that was `left`."""
        put: Put | None = None
        made: list[DocumentRow] = []

        def change(now: Current) -> str:
            nonlocal put
            if catalog.carried_run(run_id) is not None:
                put = None
                return now.text
            put = put_behind(now.text, was.text, line.start, f" {link}")
            if put is None or f"[[{TASK}:" in _LINE_END.split(now.text[: put.at])[-1].lower():
                raise line_changed(id_)
            return checked_text(put.text, self.settings.max_text_bytes)

        with self.documents.to_write() as catalog:

            def also(row: DocumentRow, _: bool) -> None:
                if put is not None:
                    keep(catalog, CarriedRow(
                        document_id=id_, edit=row.edit, run_id=run_id, undoes=None,
                        version=row.latest, at=put.at, length=len(put.added),
                        made_at=stamp(clock.now()),
                    ))  # fmt: skip
                made.append(row)

            revise(catalog, id_, change, also)
        return made[-1]


def link_to(title: str) -> str:
    return f"[[{TASK}:{escaped(title)}|{WORDS}]]"


def title_taken(other: str | None, link: str) -> HandlerError:
    which = "" if other is None else f" ({other})"
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TASK_TITLE_TAKEN",
        f"another task has that title{which}, and a link by it would lead to that one",
        f"To link the line to it, type this behind the line: {link}. For a new one, {ANOTHER}.",
    )


def tasks_of(links: Links, line: Boxed) -> list[str]:
    """The titles of the tasks that a line links to."""
    return [one["name"] for one in links.of_line(line) if one["type"] == TASK]


def keep(catalog: DocsCatalog, row: CarriedRow) -> None:
    catalog.forget_carried(stamp(clock.now() - KEPT_FOR))
    catalog.keep_carried(row)


def asked(text: str, lines: Sequence[Boxed], p: MakeTaskParams, id_: str) -> Boxed:
    """The line that a call names, not ticked yet."""
    all_ = _LINE_END.split(text)
    if p.says is not None and p.line is not None:
        there = all_[p.line - 1] if 0 < p.line <= len(all_) else None
        if there != p.says:
            raise line_changed(id_)
    line = next((one for one in lines if one.line == p.line), None)
    if line is None:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "LINE_NOT_FOUND",
            f"line {p.line} of the document is no line of a checklist that says something",
            "One starts with - [ ], says something, and is in no quote, callout, HTML or code. See "
            f"those it has: toft docs make-task {id_}",
        )
    if line.ticked:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "LINE_TICKED",
            f"line {p.line} is ticked: it is done, so it needs no task",
            f"Take the tick off first (toft docs edit {id_}), or make one by itself: toft work add",
        )
    if only_shows(line):
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "LINE_ONLY_SHOWS",
            f"line {p.line} only shows something, and has no words that a task could be called by",
            f"Say what is to be done in a line above it (toft docs edit {id_}), and make a task of "
            "that one.",
        )
    return line


def only_shows(line: Boxed) -> bool:
    """Whether a line is nothing but what it shows: `![[preset:nightly]]`."""
    says = line.says
    for one in reversed(list(mentions_in(says))):
        if one.shows:
            says = says[: one.start - len("![[")] + says[one.end + len("]]") :]
    return not says.strip()


def line_changed(id_: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "LINE_CHANGED",
        "that line was changed since it was shown, or is gone, so no task was made",
        f"See the lines as they are now: toft docs make-task {id_}",
    )


# -- taking it back --------------------------------------------------------------------------------


def take_back_task(
    documents: Documents, row: CarriedRow, run_id: str
) -> tuple[dict[str, Any], tuple[Issue, ...]]:
    """Take the task of a line back, then the link out of the text. CHANGED_SINCE, with nothing
    changed, once anything was done to the task. One that stopped in between is ended by the
    next: there is no task to take back then."""
    with documents.to_write() as catalog:
        holding(catalog, row.document_id)  # one in the trash takes no change
    ask = documents.context.dispatch
    its = ask("artifacts.linked", ids=[row.document_id], direction="out", type="mentions")
    own = [one["link_id"] for one in its.report["links"]]  # the one to the task, too
    undone = ask("work.undo_for", change=row.run_id, but=own)
    out = Taken("", 0, 0)
    edit = 0

    def change(now: Current) -> str:
        nonlocal out
        out = taken_out(catalog, row, now.text)
        return out.text

    def also(now: DocumentRow, is_new: bool) -> None:
        nonlocal edit
        edit = now.edit
        if not is_new:  # the edit is another change's, which has a row of its own
            return catalog.forget_link(row.run_id)
        keep(catalog, CarriedRow(
            document_id=row.document_id, edit=edit, run_id=run_id, undoes=row.run_id,
            version=row.version, at=row.at, length=row.length, made_at=stamp(clock.now()),
        ))  # fmt: skip

    with documents.to_write() as catalog:
        version = revise(catalog, row.document_id, change, also)
    assert version is not None  # `change` always gives a text
    report = {
        "undone": MakeTask.name, "run_id": row.run_id, "id": row.document_id,
        "removed": out.gone, "stay": out.stay, "version": version.version, "edit": edit,
    }  # fmt: skip
    if out.stay:
        report["note"] = (
            "a link to the task stays in the text, and leads nowhere now: only the one that was "
            "put behind the line is taken out, while it is known which that is"
        )
    return report, undone.warnings


HANDLERS = (MakeTask,)
