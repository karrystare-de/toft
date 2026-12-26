"""Making a document: its artifact first, then its text, so a document in the docs catalog always
has its title. One that stops between the two is an artifact with no text: it is listed, with a
warning, and making the title again (or `docs.doctor --repair`) finishes it."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import HandlerError
from toft.core.titles import TITLE_MAX, of_title
from toft_docs import clock
from toft_docs.catalog import LineRow, names_in
from toft_docs.design_templates import DESIGN, Template
from toft_docs.documents import Documents, exists_error
from toft_docs.kinds import STAGE, Kind
from toft_docs.params import DOCUMENT
from toft_docs.templates import lines_of
from toft_docs.titled import EVERY
from toft_docs.titles import give, put_away

_NUMBERED = re.compile(r" \(\d{1,3}\)\Z")
ANOTHER = "Pick another title, or write in that one: toft docs save DOC --file FILE"


@dataclass(frozen=True, kw_only=True)
class NewDocument:
    """What a new document is made of; the title, kind and text checked already. `template` is the
    one it was made of, which a design keeps, with its review checklist: the template's, unless
    `checklist` has another. `unsorted`: it waits in the inbox, by the same row that lists it, so
    none is there without that. `numbered`: a title that another one has gets a number; `begun` then
    gives the text it begins with under that one. `template_version`: the version of the level's own
    template. The kind is the level's, whose own fields it starts with."""

    title: str
    kind: Kind
    text: str
    tags: list[str] | None = None
    description: str | None = None
    template: Template | None = None
    template_version: int | None = None
    begun: Callable[[str], str] | None = None
    checklist: list[LineRow] | None = None
    unsorted: bool = False
    numbered: bool = False

    @property
    def stage(self) -> str | None:
        field = self.kind.field(STAGE)
        return None if field is None else field.default


def make(documents: Documents, new: NewDocument) -> str:
    """Make the document; its id. DOCUMENT_EXISTS when another active one has the title, unless it
    may be `numbered`."""
    while True:
        try:
            return _make(documents, new)
        except HandlerError as exc:
            if exc.code != "DOCUMENT_EXISTS" or not new.numbered:
                raise
        title = free(documents, new.title)
        new = replace(new, title=title, text=new.begun(title) if new.begun else new.text)


def free(documents: Documents, title: str) -> str:
    """`title` with the first number that no active document has it with: `Call Anna (2)`."""
    stem, number = _NUMBERED.sub("", title), 1
    documents.unsaid(stem, stem[:100])
    has = {
        str(one["name"]).casefold()
        for one in documents.context.dispatch(
            "artifacts.find", type=DOCUMENT, name=stem[:100], limit=EVERY
        ).report["artifacts"]
    }
    while True:
        number += 1
        after = f" ({number})"
        numbered = stem[: TITLE_MAX - len(after)] + after
        if numbered.casefold() not in has:
            documents.unsaid(numbered)
            return numbered


def _make(documents: Documents, new: NewDocument) -> str:
    documents.with_title(new.title)  # a refusal would name the one that has it
    try:
        id_ = register(documents, new)
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS":
            raise of_title(exc) from None
        return in_place_of(documents, new)
    if not add_text(documents, id_, new):
        # someone finished it for us, with its own text
        raise exists_error(id_, ANOTHER)
    return id_


def look(documents: Documents, new: NewDocument) -> None:
    """Refuse what `make` would refuse, making nothing."""
    documents.with_title(new.title)  # a refusal would name the one that has it
    try:
        _register(documents, new, dry_run=True)
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS":
            raise of_title(exc) from None
        active = [r["id"] for r in documents.with_title(new.title) if r["status"] == "active"]
        row = documents.row(active[0]) if active else None
        if row is not None and row.trashed_at is None:  # one made or deleted halfway makes way
            raise exists_error(active[0], ANOTHER) from None


def register(documents: Documents, new: NewDocument) -> str:
    give(documents, new.title)
    return str(_register(documents, new)["id"])


def _register(documents: Documents, new: NewDocument, *, dry_run: bool = False) -> dict[str, Any]:
    return documents.context.dispatch(
        "artifacts.register",
        type=DOCUMENT,
        name=new.title,
        kind=new.kind.name,
        stage=new.stage,
        tags=new.tags,
        description=new.description,
        unsorted=new.unsorted,
        dry_run=dry_run,
    ).report


def in_place_of(documents: Documents, new: NewDocument) -> str:
    """The title is taken. By a document made only halfway: finish it as this one. By one whose
    delete stopped halfway: finish that, then make this one. By any other: DOCUMENT_EXISTS."""
    active = [r["id"] for r in documents.with_title(new.title) if r["status"] == "active"]
    if not active:  # it went meanwhile
        id_ = register(documents, new)
        add_text(documents, id_, new)
        return id_
    (holder,) = active
    row = documents.row(holder)
    if row is not None and row.trashed_at is not None:
        put_away(documents, holder, new.title, trashed=True)
        id_ = register(documents, new)
        add_text(documents, id_, new)
        return id_
    if row is not None:
        raise exists_error(holder, ANOTHER)
    dispatch, read = documents.context.dispatch, documents.context.read
    # before the text: a call that is killed after that would leave a text that waits nowhere
    marks = new.unsorted and not read("artifacts.get", id=holder).report["unsorted"]
    if marks:
        dispatch("artifacts.relink", unsort=[holder])
    if not add_text(documents, holder, new):  # its own call was quicker: it is that one's
        if marks:
            dispatch("artifacts.relink", sort=[holder])
        raise exists_error(holder, ANOTHER)
    dispatch("artifacts.update", id=holder, kind=new.kind.name)
    if new.stage is not None:
        dispatch("artifacts.set_stage", id=holder, stage=new.stage)
    if new.tags is not None:
        dispatch("artifacts.tag", id=holder, tags=new.tags)
    if new.description is not None:
        dispatch("artifacts.describe", id=holder, text=new.description)
    return holder


def add_text(documents: Documents, id_: str, new: NewDocument) -> bool:
    """Keep the text as the document's first version, with what it starts as of the kind's own
    fields, and of a design the template it was made of and its checklist; False when it has a text
    already."""
    names, template = names_in(new.text), new.template
    with documents.to_write() as catalog, catalog.transaction():
        if catalog.document(id_) is not None:
            return False
        catalog.add(id_, new.text, stamp(clock.now()), names)
        catalog.set_own_fields(id_, new.kind.name, new.kind.own)
        if template is not None and template.kind == DESIGN:
            lines = lines_of(template) if new.checklist is None else new.checklist
            catalog.begin_design(id_, template.name, lines, new.template_version)
    return True
