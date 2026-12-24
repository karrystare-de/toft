"""What a new document comes from: an idea that becomes a design, say. It is linked to that one by
`derived_from`, which toft writes, and what that one says first is put under its Context.

Only what stays whole there is put in: a text with a fence that nothing closes would take the
sections after it in, and one that is very long is no opening. The link leads to all of it."""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass

from toft.contracts import Issue
from toft.core.markdown import outline_of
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
    head, heading, rest = template.partition(f"## {CONTEXT}\n")
    if not opening or not heading:
        return template
    text = f"{head}{heading}\n{opening}\n{rest}"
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


def link_to_start(documents: Documents, id_: str, start: Document) -> tuple[Issue, ...]:
    """Link a new document to the one it comes from. It is made already: a failure is a warning,
    with the command that links it."""
    done = documents.context.dispatch(
        "artifacts.link", check=False, source=id_, type=DERIVED_FROM, target=start.ref
    )
    return tuple(
        dataclasses.replace(
            e,
            message=f"the document is made, but not linked to the one it comes from: {e.message}",
            hint=f"Link it: toft artifacts link {id_} {DERIVED_FROM} {start.ref}",
        )
        for e in done.errors
    )
