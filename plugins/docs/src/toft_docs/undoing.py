"""`docs.undo`: take back one of the owner's last changes that a page offers to undo: the lines
carried over into a daily log (`toft_docs.carrying`), an entry of one (`toft_docs.entries`) or a
tick in one (`toft_docs.day_lines`), a title in plain words that was made a link
(`toft_docs.unlinked`), a change of a design's baseline or review checklist (`toft_docs.designs`), a
template that was saved or put back to the built-in one (`toft_docs.own_templates`), a question that
was ticked or a word that something is still right (`toft_docs.reviewing`), a line that became a
task (`toft_docs.line_tasks`), the kind of many documents (`toft_docs.kinds_many`), or a project
started from a design (`toft_docs.starts`). Each can be taken back once, for an hour, and only while
what it changed is still as it left it. A document's text needs none: every version of it is kept.
`docs.undoable` says which there are, for the page of a run and for Ctrl+Z in the console."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request
from toft_docs import clock, library_trash
from toft_docs.base import DocsChange, DocsRead
from toft_docs.carrying import Carry, take_back
from toft_docs.catalog import CarriedRow, DocsCatalog
from toft_docs.checklist import is_behind, is_entry, is_tick
from toft_docs.day_lines import DailyTick
from toft_docs.designs import take_back_change
from toft_docs.entries import DailyLine
from toft_docs.handlers import Rename, refuse_taken
from toft_docs.kinds_many import SetKindMany, take_back_kinds
from toft_docs.library import LibraryRead
from toft_docs.line_tasks import MakeTask, take_back_task
from toft_docs.meanwhile import added_by
from toft_docs.own_templates import take_back_template
from toft_docs.plain_words import is_link
from toft_docs.reviewing import StillRight, TickQuestion, take_back_tick, take_back_word
from toft_docs.starts import can_be_undone, undo
from toft_docs.titles import taken
from toft_docs.trash import RESTORE_AS, Restore, in_trash
from toft_docs.unlinked import LinkMention

# what takes back a change that is kept as what was and what became (`KeptChange`): else a template
TAKES_BACK = {StillRight.name: take_back_word, SetKindMany.name: take_back_kinds}


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that made the change: its whole id (`undo` in its report, or toft "
            "runs list).",
            "positional": True,
            "complete": "run",
            "offers": "docs_change",
        }
    )


class Undo(DocsChange):
    """Undo one of your last changes to a design, a log or a template, or to many documents.

    The kind of many documents, set in one change; a design's tick, line or baseline; a log's line
    or tick, or those carried over; a template that was saved, or put back to the built-in one; an
    open question that was ticked, or that something is still right; a line that became a task: the
    task goes, and the link to it; a document's title that was made a link, whose words are plain
    again; or a project started from a design, which goes to the trash: its tasks go, and the design
    has its stage back.

    Once, for an hour, and only while what it changed is still as it left it. A start that stopped
    halfway can be taken back at any time."""

    name = "docs.undo"
    params_cls = UndoParams
    history_keys = (
        "undone", "run_id", "id", "line", "removed", "stay", "version", "project", "template",
    )  # fmt: skip

    def change(self, request: Request[UndoParams]) -> Outcome:
        documents, run_id = self.documents, request.params.run_id.strip().upper()
        after = stamp(clock.now() - clock.UNDO_FOR)
        with documents.to_write() as catalog:
            start = catalog.start(run_id)
        if start is not None and (start.state != "made" or can_be_undone(start, after)):
            report = undo(documents, start, request.run_id)
            return Outcome(report=report, artifacts=(start.document_id,))
        with documents.to_write() as catalog:
            kept = catalog.kept_change(run_id, after)
            tick = next((one for one in catalog.ticks_to_undo(after) if one.run_id == run_id), None)
        if kept is not None:
            back = TAKES_BACK.get(kept.operation, take_back_template)
            report = {"run_id": run_id} | back(documents, kept)
            its = tuple(kept.was) if kept.operation == SetKindMany.name else (kept.artifact_id,)
            return Outcome(report=report, artifacts=its)
        if tick is not None:
            report = {"run_id": run_id} | take_back_tick(documents, tick, request.run_id)
            warnings = documents.tell(tick.document_id)
            return Outcome(report=report, warnings=warnings, artifacts=(tick.document_id,))
        with documents.to_write() as catalog:
            changed = catalog.design_change(run_id, after)
            if changed is not None:
                take_back_change(catalog, changed)
                report = {
                    "undone": changed.operation,
                    "run_id": run_id,
                    "id": changed.document_id,
                    "line": changed.line,
                }
                return Outcome(report=report, artifacts=(changed.document_id,))
            row = catalog.carried_by(run_id)
            if row is None or row.made_at <= after:
                raise no_change()
            undone = operation_of(catalog, row)
            if undone != MakeTask.name:
                removed, stay, version, edit = take_back(catalog, row, request.run_id)
        if undone == MakeTask.name:
            report, warnings = take_back_task(documents, row, request.run_id)
            warnings += documents.tell(row.document_id)
            return Outcome(report=report, warnings=warnings, artifacts=(row.document_id,))
        report = {
            "undone": undone,
            "run_id": run_id,
            "id": row.document_id,
            "removed": removed,
            "stay": stay,
            "version": version.version,
            "edit": edit,
        }
        if stay:
            many = "1 of the lines stays" if stay == 1 else f"{stay} of the lines stay"
            report["note"] = f"{many}: changed since, or beside one that says the same"
        warnings = documents.tell(row.document_id)
        return Outcome(report=report, warnings=warnings, artifacts=(row.document_id,))


@dataclass(frozen=True, kw_only=True)
class RefusedParams(Params):
    restore: list[str] = field(
        default_factory=list, metadata={"help": "Documents to bring back, each by its id."}
    )
    restore_files: list[str] = field(
        default_factory=list, metadata={"help": "Library files to bring back, each by its id."}
    )
    kinds: dict[str, str] = field(
        default_factory=dict,
        metadata={"help": "The kind that each document was given, which is to be taken back."},
    )
    titles: dict[str, dict[str, str]] = field(
        default_factory=dict,
        metadata={"help": "The title that each was given (`now`), and the one it had (`was`)."},
    )


class UndoRefused(LibraryRead):
    """Which documents and library files can't be put back as they were, and why (modules only).

    For a module that takes back several changes in one act of the owner's, and nothing when one
    can't be: `toft_inbox.undo`. What is in the trash is asked as its restore asks it."""

    name = "docs.undo_refused"
    params_cls = RefusedParams
    hidden = True

    def on_handle(self, request: Request[RefusedParams]) -> Outcome:
        p, refused = request.params, []
        asked: list[tuple[str, Callable[[str], None]]] = [
            *((id_, self.document) for id_ in p.restore),
            *((id_, self.file) for id_ in p.restore_files),
            *((id_, partial(self.kind, p.kinds[id_])) for id_ in p.kinds),
            *((id_, partial(self.title, p.titles[id_])) for id_ in p.titles),
        ]
        for id_, refuse in asked:
            try:
                refuse(id_)
            except HandlerError as exc:
                refused.append({"id": id_, "code": exc.code, "why": exc.message})
        return Outcome(report={"refused": refused})

    def document(self, id_: str) -> None:
        found = self.documents.to_change(id_, Restore.name, trashed=True)
        in_trash(found)
        listed = found.about["archived_because"] == "gone"
        if listed and self.documents.holder(found.title, but=id_) is not None:
            raise taken(self.documents, found.title, RESTORE_AS.format(id=id_), but=id_)

    def file(self, id_: str) -> None:
        found = self.library.to_change(id_, library_trash.LibraryRestore.name, trashed=True)
        library_trash.in_trash(found)
        titles = library_trash.LibraryTitles(self.library, self.documents)
        library_trash.refuse_title(titles, found, found.title)

    def title(self, given: dict[str, str], id_: str) -> None:
        found = self.documents.to_change(id_, Rename.name)
        if found.title != given["now"]:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "TITLE_CHANGED",
                "one that was filed has another title by now",
                f"See it: toft docs show {id_}",
            )
        refuse_taken(self.documents, found, given["was"])

    def kind(self, given: str, id_: str) -> None:
        if self.documents.to_change(id_, "docs.set_kind").kind.name != given:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "KIND_CHANGED",
                "one that was filed is of another kind by now",
                f"See it: toft docs show {id_}",
            )


class Undoable(DocsRead):
    """The changes that `docs.undo` can still take back, the newest first (screens only).

    Each names what it changed: a document, or the project that was started from a design."""

    name = "docs.undoable"
    params_cls = Params
    hidden = True

    def on_handle(self, request: Request[Params]) -> Outcome:
        catalog = self.documents.catalog()
        if catalog is None:
            return Outcome(report={"changes": []})
        after = stamp(clock.now() - clock.UNDO_FOR)
        with catalog:
            kept, starts = catalog.kept_changes(after), catalog.starts()
            changes = [
                {**one, "operation": one["operation"] or operation_by(catalog, str(one["run_id"]))}
                for one in kept
            ]
            changes += [
                {"run_id": one.run_id, "operation": one.operation, "artifact": one.artifact_id,
                 "made_at": one.made_at}
                for one in catalog.changes_since(after)
            ]  # fmt: skip
            changes += [
                {"run_id": one.run_id, "operation": TickQuestion.name,
                 "artifact": one.document_id, "made_at": one.made_at}
                for one in catalog.ticks_to_undo(after)
            ]  # fmt: skip
        changes += [
            {"run_id": row.run_id, "operation": "docs.start_project",
             "artifact": row.plan.project_id, "made_at": row.held_at}
            for row in starts if can_be_undone(row, after)
        ]  # fmt: skip
        changes.sort(key=lambda one: str(one["run_id"]), reverse=True)  # ids are in time's order
        return Outcome(report={"changes": changes})


def operation_of(catalog: DocsCatalog, row: CarriedRow) -> str:
    """Which operation put into a text what `row` keeps the place of."""
    added = added_by(catalog, row)
    if is_tick(added):
        return DailyTick.name
    if is_behind(added):
        return MakeTask.name
    if is_link(added):
        return LinkMention.name
    return DailyLine.name if is_entry(added) else Carry.name


def operation_by(catalog: DocsCatalog, run_id: str) -> str:
    row = catalog.carried_run(run_id)
    return Carry.name if row is None else operation_of(catalog, row)


def no_change() -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "CHANGE_NOT_FOUND",
        "no change to take back by that run here",
        "What docs daily-line, daily-tick, daily-carry, start-project, template-save, "
        "template-reset, still-right, tick-question, make-task, set-kind-many and the design "
        "operations did, and "
        "a title that was linked on a page, can be undone once, for an hour. An earlier text of a "
        "document comes back with toft docs save DOC --from-version N.",
    )
