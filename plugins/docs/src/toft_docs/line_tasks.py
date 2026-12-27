"""`docs.make_task`: a line of a document's checklist becomes a task, when its owner asks for that
line and never by itself: no text that is written, read or saved makes one.

**The task** has what the line says as its title, read as `toft work add` reads one: a day, a
priority and tags at its end are the task's. What stands under the line is its description. It is
part of the document, and belongs to the initiatives that the document belongs to.

**The line** says which task is its by a link behind its words, `[[task:TITLE|task]]`: the text's
own, so it goes where the line goes, into another document and out of toft too. Today's plan reads
it as it reads any link to a task: a tick there marks the task done. Nothing else follows: the box
of the line is the owner's to tick, and so is the task's status.

**One line, one task.** A line that links to a task has it already. A link is by the title and names
the task made first (`artifacts.mentioned`), so a title that another task has is refused: the line
would lead to that one.

**Both or neither.** The task is made first, by `work.create_for` for this run, then the link is put
into the text as it is by then; when it can't be, the task is taken back. A text that somebody types
meanwhile gets the link too (`toft_docs.meanwhile`). `docs.undo` takes both back, for an hour, while
nothing was done to the task; what was typed since stays."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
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
class New:
    """The task that a line asks for, and what goes behind the line."""

    title: str
    description: str
    due: str | None
    priority: str | None
    tags: Sequence[str]
    link: str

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
    history_keys = ("id", "line", "task", "due", "priority", "version", "dry_run")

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
        its = still_active(documents, self.initiatives(found))
        given: dict[str, Any] = {"thing": found.id, "tasks": [new.given], "initiatives": its}
        make = self.context.dispatch
        make("work.create_for", **given, change=request.run_id, dry_run=True)
        if p.dry_run:
            return Outcome(report=report | task)
        (made,) = make("work.create_for", **given, change=request.run_id, dry_run=False).report[
            "tasks"
        ]
        try:
            row = self.linked(found.id, now, line, new.link, request.run_id)
        except BaseException:
            make("work.undo_for", change=request.run_id, check=False)  # the text has no link
            raise
        report |= {"task": made["id"], **task, "version": row.latest, "edit": row.edit}
        if request.caller is None:
            report["undo"] = request.run_id
        warnings = documents.tell(found.id)
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))

    def listed(self, now: Current, lines: Sequence[Boxed]) -> dict[str, Any]:
        """The lines that are not ticked, each with the title of the task that it has."""
        left = [one for one in lines if not one.ticked]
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
        link = f"[[{TASK}:{escaped(title)}|{WORDS}]]"
        self.refuse_taken(found.id, link, title)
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
        return New(
            title=title, description="\n\n".join([*more, *([line.more] if line.more else [])]),
            due=said["due"], priority=said["priority"], tags=said["tags"], link=link,
        )  # fmt: skip

    def refuse_taken(self, id_: str, link: str, title: str) -> None:
        """TASK_TITLE_TAKEN when the link would name another task than the new one."""
        target = link[2:-2]
        (said,) = self.context.read(
            "artifacts.mentioned", texts={id_: [target]}, as_new={TASK: title}
        ).report["texts"]
        its = said["means"][target]
        if its is None or its["id"] != NEW:
            other = "" if its is None else f" ({its['id']})"
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "TASK_TITLE_TAKEN",
                f"another task has that title{other}, and a link by it would lead to that one",
                f"To link the line to it, type this behind the line: {link}. For a new one, say "
                "in the line what is another this time.",
            )

    def initiatives(self, found: Document) -> tuple[str, ...]:
        """The level's own that the document belongs to: its tasks belong there too."""
        (thing,) = self.context.dispatch("work.initiatives_of", things=[found.id]).report["things"]
        return tuple(o["id"] for o in thing["initiatives"] if personal_part(o["id"]) is None)

    def linked(self, id_: str, was: Current, line: Boxed, link: str, run_id: str) -> DocumentRow:
        """Put the link behind the line, in the text as it is now. The document's row then."""
        put: Put | None = None
        made: list[DocumentRow] = []

        def change(now: Current) -> str:
            nonlocal put
            put = put_behind(now.text, was.text, line.start, f" {link}")
            if put is None:
                raise line_changed(id_)
            return checked_text(put.text, self.settings.max_text_bytes)

        with self.documents.to_write() as catalog:

            def also(row: DocumentRow, _: bool) -> None:
                assert put is not None  # or it was refused
                keep(catalog, CarriedRow(
                    document_id=id_, edit=row.edit, run_id=run_id, undoes=None,
                    version=row.latest, at=put.at, length=len(put.added),
                    made_at=stamp(clock.now()),
                ))  # fmt: skip
                made.append(row)

            revise(catalog, id_, change, also)
        return made[-1]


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
            f"One starts with - [ ]. See those it has: toft docs make-task {id_}",
        )
    if line.ticked:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "LINE_TICKED",
            f"line {p.line} is ticked: it is done, so it needs no task",
            f"Take the tick off first (toft docs edit {id_}), or make one by itself: toft work add",
        )
    return line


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

    def also(now: DocumentRow, _: bool) -> None:
        nonlocal edit
        edit = now.edit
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
        report["note"] = "the link in the text was changed since, so it stays: it leads nowhere now"
    return report, undone.warnings


HANDLERS = (MakeTask,)
