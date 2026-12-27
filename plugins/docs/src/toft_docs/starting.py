"""What a new document comes from: an idea that becomes a design, say. It is linked to that one by
`derived_from`, which toft writes, and what that one says first is put under its Context.

Only what stays whole there is put in: a text with a fence that nothing closes would take the
sections after it in, and one that is very long is no opening. The link leads to all of it.

And the initiative it is made for, which it belongs to from the start: none is left that says so in
its text and does not belong there. So both links are made before it has its text (`Links`)."""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.markdown import outline_of, section_in
from toft.core.personal import personal_part, refuse_change
from toft_docs.design_templates import CONTEXT
from toft_docs.documents import Document, Documents, trashed_error

OPENING_MAX = 10_000  # characters
DERIVED_FROM = "derived_from"
_LINES = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")  # as an outline counts them


@dataclass(frozen=True)
class Start:
    document: Document
    text: str


def start_named(documents: Documents, doc: str) -> Start:
    """The document a new one comes from, one of personal's too, with the text it has now."""
    found = documents.named(doc)
    if found.whole.trashed_at is not None:
        raise trashed_error(found.ref)
    catalog = documents.catalog(personal=found.personal)
    assert catalog is not None  # its row was read from it
    with catalog:
        now = catalog.current(found.id)
    if now is None:  # deleted for good just now
        raise documents.not_found("", personal=found.personal)
    return Start(found, now.text)


def started(template: str, start: str) -> str:
    """The template's text with what `start` says first under its Context; as it is when it has no
    such section, or can't have that in it."""
    opening = opening_of(start)
    heading = section_in(template, CONTEXT)
    if not opening or heading is None:
        return template
    lines = _LINES.findall(template)
    head, rest = "".join(lines[: heading.end]), "".join(lines[heading.end :])
    text = f"{head.rstrip('\r\n')}\n\n{opening}\n{rest}"
    whole, had = ([(h.level, h.title) for h in outline_of(t).headings] for t in (text, template))
    return text if whole == had else template


def opening_of(text: str) -> str:
    """What a text says first: what stands before its first heading, or else under that one, up to
    the next. Empty when that is nothing, or too long to be an opening."""
    lines = _LINES.findall(text)
    headings = outline_of(text).headings
    starts = [0, *(h.end for h in headings[:1])]
    ends = [h.line for h in headings[:2]] + [len(lines)] * 2
    said = ("".join(lines[start:end]).strip() for start, end in zip(starts, ends, strict=False))
    opening = next(filter(None, said), "")
    return opening if len(opening) <= OPENING_MAX else ""


@dataclass(frozen=True)
class Initiative:
    id: str
    name: str


@dataclass
class Links:
    """What a new document is linked to: the one it comes from (`start`) and the initiative it is
    made for (`within`). `warnings`: why it is not linked to the first, with the command that links
    it. `refused`: why it is not in the initiative."""

    documents: Documents
    start: Document | None
    within: Initiative | None
    warnings: tuple[Issue, ...] = ()
    refused: Issue | None = None
    made: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # what takes each back

    def make(self, id_: str) -> None:
        dispatch, self.warnings, self.refused = self.documents.context.dispatch, (), None
        if self.start is not None:
            to = self.start.ref
            done = dispatch("artifacts.link", check=False, source=id_, type=DERIVED_FROM, target=to)
            if done.ok and "note" not in done.report:  # else it had that link already
                self.made.append(("artifacts.unlink", {"link_id": done.report["link_id"]}))
            self.warnings = tuple(
                dataclasses.replace(
                    e,
                    message="the document is made, but not linked to the one it comes from: "
                    f"{e.message}",
                    hint=f"Link it: toft artifacts link {id_} {DERIVED_FROM} {to}",
                )
                for e in done.errors
            )
        if self.within is not None:
            its = {"initiative": self.within.id, "things": [id_]}
            done = dispatch("work.initiative_link", check=False, **its)
            if done.ok and done.report["changed"]:
                self.made.append(("work.initiative_unlink", its))
            self.refused = None if done.ok else done.errors[0]

    def take_back(self) -> None:
        """Take away those that `make` made: the document is another call's."""
        while self.made:
            operation, params = self.made.pop()
            self.documents.context.dispatch(operation, check=False, **params)


def initiative_named(documents: Documents, given: str) -> Initiative:
    """The initiative of the level that a new document is made for. INITIATIVE_ARCHIVED for one
    that takes nothing, before anything is made."""
    documents.unsaid(given)
    shown = documents.context.read("work.initiative_show", initiative=given).report
    refuse_change(personal_part(str(shown["id"])) is not None, "work.initiative_link")
    documents.unsaid(str(shown["name"]))
    if shown["archived"]:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "INITIATIVE_ARCHIVED",
            "that initiative is archived, so nothing can be put in it",
            f"Make it active first: toft artifacts set-status {shown['id']} active. Or leave "
            "--initiative out.",
        )
    return Initiative(str(shown["id"]), str(shown["name"]))


def refuse_outside(documents: Documents, id_: str, links: Links) -> None:
    """A new document that could not be put in its initiative goes to the trash. What stops the one
    may stop the other too: the refusal says where the document is."""
    why, initiative = links.refused, links.within
    if why is None or initiative is None:
        return
    if documents.context.dispatch("docs.delete", check=False, doc=id_).ok:
        raise HandlerError(
            why.category,
            why.code,
            "the document could not be put in the initiative, so it is in the trash: "
            f"{why.message}",
            f"{why.hint or ''} Bring it back as it is: toft docs restore {id_}. Or make it again "
            "without the initiative.".lstrip(),
        )
    row = documents.row(id_)
    if row is not None and row.trashed_at is not None:
        said = "and stopped on its way to the trash"
        how = f"Put it there whole: toft docs doctor --repair. Then: toft docs restore {id_}."
    else:
        said = "and is not in the initiative"
        how = (
            f"Put it there: toft work initiative-link {initiative.id} {id_}. Or delete it: "
            f"toft docs delete {id_}."
        )
    raise HandlerError(
        why.category,
        why.code,
        f"the document is made, {said}: {why.message}",
        f"{why.hint or ''} {how}".lstrip(),
    )
