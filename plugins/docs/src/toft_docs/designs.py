"""A design's baseline and its review checklist (the design, "Design space"). Both are kept beside
the text, never in it: to tick a line makes no version, two pages that tick at once lose nothing,
and what is unticked in the text's "Open questions" is one, and only that (`questions.py`).

**The baseline** is a mark on one version. Marking another moves it, and it can be taken off. No
version of a document is ever dropped, so it is always there to compare with.

**The checklist** is a copy of the template's, made with the design, so another toft with other
templates changes no design's. A line keeps its number, and no other of the design ever gets it.
Lines can be added for the one design, and only those can be taken away again: one of the template
that does not matter is ticked, or left.

A design made without either (before toft had them, of another kind of document, or of a file) has
the first template's checklist, with nothing ticked, and gets its copy with its first change."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from toft.core.ages import stamp
from toft.core.descriptions import one_line
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import kebab
from toft.core.undo_store import changed_since
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange, DocsRead
from toft_docs.catalog import DesignChange, DesignRow, DocsCatalog, LineRow
from toft_docs.design_lines import LINE_MAX, LINES_MAX, OWN_TOPIC, TOPIC_MAX
from toft_docs.design_templates import DESIGN, SYSTEM, Template
from toft_docs.documents import Document, trashed_error
from toft_docs.handlers import reading, text_of
from toft_docs.level_templates import version_in
from toft_docs.params import DocParams, ReadDocParams, invalid
from toft_docs.questions import questions_in
from toft_docs.starts import BUILT_AS, personal_of, unfinished_start
from toft_docs.templates import design_template, lines_of

LINE = {"line": int, "topic": str, "text": str, "ticked_at": str, "own": bool}
type Report = dict[str, Any]


NONE_KEPT = DesignRow(document_id="", template=SYSTEM.name, lines=len(lines_of(SYSTEM)))


@dataclass(frozen=True)
class Design:
    """What a design has beside its text, whether it is kept yet or not."""

    kept: DesignRow
    lines: list[LineRow]

    @property
    def template(self) -> Template:
        return design_template(self.kept.template)

    @property
    def by_topic(self) -> list[LineRow]:
        """Its checklist, the lines of one topic together, in the order the topics began."""
        first: dict[str, int] = {}
        for one in self.lines:
            first.setdefault(one.topic, one.line)
        return sorted(self.lines, key=lambda one: (first[one.topic], one.line))


def design_of(catalog: DocsCatalog, id_: str) -> Design:
    kept = catalog.designs([id_]).get(id_)
    if kept is None:
        return Design(NONE_KEPT, lines_of(SYSTEM))
    return Design(kept, catalog.design_lines(id_))


def refuse_other(found: Document, only: str = "has a baseline and a review checklist") -> None:
    """NOT_A_DESIGN for a document of another kind, DOCUMENT_UNFINISHED for one with no text."""
    if found.kind.name != DESIGN:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_A_DESIGN",
            f"that document is of kind `{found.kind.name}`, and only a design {only}",
            f"Make it one first: toft docs set-kind {found.ref} design. Or list the designs: "
            "toft docs design-list",
        )
    found.whole  # noqa: B018 - one made halfway has no version


# -- reading ----------------------------------------------------------------------------------


class Show(DocsRead):
    """Show a design's template, its baseline, its review checklist and its open questions."""

    name = "docs.design_show"
    params_cls = ReadDocParams
    tables = {
        "checklist": LINE,
        "sections": {"title": str, "about": str},
        "questions": {"line": int, "text": str},
        "personal": {"id": str, "type": str, "title": str, "name": str},
    }

    def on_handle(self, request: Request[ReadDocParams]) -> Outcome:
        documents = self.documents
        found = documents.named(request.params.doc)
        refuse_other(found)
        with reading(documents, found) as catalog:
            design = design_of(catalog, found.id)
            now, stopped = catalog.current(found.id), catalog.open_start(found.id)
            made_of = version_in(catalog, design.template, design.kept.template_version)
        kept, marked = design.kept, design.kept.baseline is not None
        report = {
            "id": found.ref,
            "title": found.title,
            "template": design.template.name,
            "stage": found.about["stage"],
            "latest": found.whole.latest,
            "edit": found.whole.edit if now is None else now.row.edit,
            "draft": found.whole.draft_at is not None,
            "baseline": kept.baseline,
            "baseline_name": kept.baseline_name,
            "baseline_saved_at": kept.baseline_saved_at,
            "baseline_at": kept.baseline_at if marked else None,
            "since": kept.since if marked else None,
            "ticked": kept.ticked,
            "lines": kept.lines,
            "checklist": [
                {name: getattr(one, name) for name in LINE} for one in design.by_topic
            ],
            "sections": [{"title": one.title, "about": one.about} for one in made_of.sections],
            "questions": [
                {"line": one.line, "text": one.text}
                for one in (questions_in(now.text) if now is not None else ())
            ],
            "project_name": kebab(found.title) or None,
            "project_kind": BUILT_AS.get(design.template.name),
            "unfinished_start": unfinished_start(documents, stopped),
            "personal": [] if found.personal else personal_of(documents, found.id),
            "read_only": found.personal
            or documents.tenant.read_only
            or documents.tenant.archived,
        }  # fmt: skip
        return Outcome(report=report)


# -- changing ---------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class BaselineParams(DocParams):
    to_version: int | None = field(
        default=None,
        metadata={
            "help": "The version agreed on (default: the last one).",
            "positional": True,
            "revision_of": "doc",
        },
    )
    clear: bool = field(default=False, metadata={"help": "Take the mark off: no baseline."})

    def __post_init__(self) -> None:
        if self.clear and self.to_version is not None:
            raise invalid("`clear` goes with no `to_version`", "Pass one of them.")


def _line(help: str) -> Any:
    return field(metadata={"help": f"{help}, as toft docs design-show gives it.",
                           "positional": True})  # fmt: skip


@dataclass(frozen=True, kw_only=True)
class TickParams(DocParams):
    line: int = _line("The number of the line")
    off: bool = field(default=False, metadata={"help": "Take the tick away again."})


@dataclass(frozen=True, kw_only=True)
class AddLineParams(DocParams):
    text: str = field(
        metadata={
            "help": "What to go through before the design is agreed on: one line.",
            "positional": True,
            "unrecorded": True,
        }
    )
    topic: str | None = field(
        default=None,
        metadata={
            "help": f"What it stands under: Security, say, or a new one (default {OWN_TOPIC}).",
            "unrecorded": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class RemoveLineParams(DocParams):
    line: int = _line("The number of a line that was added to this design")


class DesignChanging(DocsChange):
    """Base of what changes a design beside its text: what it replaces is kept for Undo, and the
    text, its versions and when it was changed stay as they are."""

    def changed(
        self,
        request: Request[Any],
        found: Document,
        line: int | None,
        change: Callable[[DocsCatalog, Design], int | None],
    ) -> tuple[Design, bool]:
        """Do `change` in one transaction, with what it changes of the design kept for Undo when
        the owner made the call: the line `line` or the one `change` says, or the baseline (None).
        The design then, and whether that is another one now."""
        now = clock.now()
        with self.documents.to_write() as catalog:
            with catalog.transaction():
                row = catalog.document(found.id)
                if row is None:  # deleted for good just now
                    raise self.documents.not_found("", personal=False)
                if row.trashed_at is not None:
                    raise trashed_error(found.id)
                erased = catalog.forget_design_changes(stamp(now - clock.UNDO_FOR))
                catalog.begin_design(found.id, SYSTEM.name, lines_of(SYSTEM))  # unless it has one
                was = catalog.held_of(found.id, line)
                line = change(catalog, design_of(catalog, found.id)) or line
                became = catalog.held_of(found.id, line)
                if became != was and request.caller is None:
                    catalog.keep_design_change(
                        DesignChange(
                            run_id=request.run_id, document_id=found.id,
                            operation=request.operation, line=line, was=was, became=became,
                            made_at=stamp(now),
                        )
                    )  # fmt: skip
            if erased:
                catalog.empty_log()
            return design_of(catalog, found.id), became != was

    def to_change(self, doc: str) -> Document:
        found = self.documents.to_change(doc, self.name)
        refuse_other(found)
        return found


def ending(request: Request[Any], changed: bool) -> Report:
    """How a change's report ends: whether it changed anything, and the run `docs.undo` takes, or
    that there is nothing to undo."""
    if not changed:
        return {"changed": False, "note": "it was so already; nothing changed"}
    return {"changed": True, **({"undo": request.run_id} if request.caller is None else {})}


class Baseline(DesignChanging):
    """Mark a version of a design as its baseline, the one agreed on; marking another moves it."""

    name = "docs.design_baseline"
    params_cls = BaselineParams
    history_keys = ("id", "baseline", "was", "changed")

    def change(self, request: Request[BaselineParams]) -> Outcome:
        p, found = request.params, self.to_change(request.params.doc)
        was, draft = None, False

        def mark(catalog: DocsCatalog, design: Design) -> None:
            nonlocal was, draft
            was = design.kept.baseline
            if p.clear:
                catalog.set_baseline(found.id, None, None)
                return
            now = catalog.document(found.id)
            assert now is not None  # it was there just now, in this transaction
            version = now.latest if p.to_version is None else p.to_version
            draft = version == now.latest and now.draft_at is not None
            if version != was:
                text_of(catalog, replace(found, row=now), version)  # it is there
                catalog.set_baseline(found.id, version, stamp(clock.now()))

        design, changed = self.changed(request, found, None, mark)
        report: Report = {
            "id": found.id,
            "title": found.title,
            "baseline": design.kept.baseline,
            "was": was,
        }
        report |= ending(request, changed)
        if changed and draft:
            report["note"] = (
                "its draft is no part of that version: keep it as one (docs save) and mark again, "
                "if it was agreed on too"
            )
        return Outcome(report=report, artifacts=(found.id,))


def line_of(catalog: DocsCatalog, design: Design, line: int, id_: str) -> LineRow:
    found = next((one for one in design.lines if one.line == line), None)
    if found is None:
        had = 0 < line <= catalog.last_number(id_)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "LINE_NOT_FOUND",
            "that line was taken away from the design's checklist"
            if had
            else "that design's checklist has no line of that number",
            f"See its lines: toft docs design-show {id_}",
        )
    return found


class Tick(DesignChanging):
    """Tick a line of a design's review checklist, or take the tick away again."""

    name = "docs.design_tick"
    params_cls = TickParams
    history_keys = ("id", "line", "on", "ticked", "lines", "changed")

    def change(self, request: Request[TickParams]) -> Outcome:
        p, found = request.params, self.to_change(request.params.doc)

        def tick(catalog: DocsCatalog, design: Design) -> None:
            one = line_of(catalog, design, p.line, found.id)
            if (one.ticked_at is None) != p.off:
                at = None if p.off else stamp(clock.now())
                catalog.put_line(found.id, replace(one, ticked_at=at))

        design, changed = self.changed(request, found, p.line, tick)
        report = {**counted(found, p.line, design), "on": not p.off, **ending(request, changed)}
        return Outcome(report=report, artifacts=(found.id,))


def counted(found: Document, line: int | None, design: Design) -> Report:
    return {
        "id": found.id,
        "title": found.title,
        "line": line,
        "ticked": design.kept.ticked,
        "lines": design.kept.lines,
    }


class AddLine(DesignChanging):
    """Add a line to the review checklist of one design; no other design gets it."""

    name = "docs.design_add_line"
    params_cls = AddLineParams
    history_keys = ("id", "line", "ticked", "lines", "changed")

    def change(self, request: Request[AddLineParams]) -> Outcome:
        p, line = request.params, None
        text = one_line(p.text, "text", LINE_MAX)
        topic = OWN_TOPIC if p.topic is None else one_line(p.topic, "topic", TOPIC_MAX)
        found = self.to_change(p.doc)

        def add(catalog: DocsCatalog, design: Design) -> int:
            nonlocal line
            if len(design.lines) >= LINES_MAX:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "CHECKLIST_FULL",
                    f"that design's checklist has {LINES_MAX} lines, the most there can be",
                    "Take one away that was added: toft docs design-remove-line DOC LINE",
                )
            under = {one.topic.casefold(): one.topic for one in design.lines}
            line = catalog.last_number(found.id) + 1
            put = under.get(topic.casefold(), topic)
            catalog.put_line(found.id, LineRow(line=line, topic=put, text=text, own=True))
            return line

        design, changed = self.changed(request, found, 0, add)
        report = {**counted(found, line, design), **ending(request, changed)}
        return Outcome(report=report, artifacts=(found.id,))


class RemoveLine(DesignChanging):
    """Take a line away that was added to a design's checklist; its template's lines stay."""

    name = "docs.design_remove_line"
    params_cls = RemoveLineParams
    history_keys = ("id", "line", "ticked", "lines", "changed")

    def change(self, request: Request[RemoveLineParams]) -> Outcome:
        p, found = request.params, self.to_change(request.params.doc)

        def remove(catalog: DocsCatalog, design: Design) -> None:
            if not line_of(catalog, design, p.line, found.id).own:
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "LINE_OF_TEMPLATE",
                    "that line is of the design's template, and stays",
                    "Only a line that was added can go. One that does not matter here: tick it "
                    f"(toft docs design-tick {found.id} {p.line}), and say why in the text.",
                )
            catalog.drop_line(found.id, p.line)

        design, changed = self.changed(request, found, p.line, remove)
        report = {**counted(found, p.line, design), **ending(request, changed)}
        return Outcome(report=report, artifacts=(found.id,))


def take_back_change(catalog: DocsCatalog, changed: DesignChange) -> None:
    """Put back what a change replaced; CHANGED_SINCE when it is not as that change left it."""
    id_ = changed.document_id
    with catalog.transaction():
        row = catalog.document(id_)
        if row is not None and row.trashed_at is not None:
            raise trashed_error(id_)
        is_so = row is not None and catalog.held_of(id_, changed.line) == changed.became
        if not is_so or catalog.made_again_of_design(changed):
            what = "the baseline was" if changed.line is None else "that line was"
            how = f"Change it as you want it now; how it is: toft docs design-show {id_}"
            raise changed_since(f"{what} changed since", how)
        catalog.put_back(id_, changed.line, changed.was)
        catalog.drop_design_change(changed.run_id)


HANDLERS = (Show, Baseline, Tick, AddLine, RemoveLine)
