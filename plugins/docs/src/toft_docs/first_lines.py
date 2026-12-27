"""What a document begins with, or one of its sections, for the preview of a link to it
(`docs.first_lines`): so many lines of its text as it is now, with its signs as they are typed. The
title that a text begins with is left out, as the preview says it."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field

from toft.core.markdown import Heading, outline_of
from toft.core.params import Params
from toft.core.personal import own_part
from toft.dispatch import Outcome, Request
from toft_docs.base import DocsRead
from toft_docs.handlers import reading
from toft_docs.plain_words import FIELDS

LINES = 8
LETTERS = 500
LONG = 1_000_000  # characters: no section is looked for in a text that has more
_SIGNS = re.compile(r"[*_~`\\\[\]#|^]")
_ENDS = re.compile(r"\r\n|\r|\n")
_TITLE = re.compile(r"#[ \t]+(.*?)[ \t#]*(?:\n|\Z)|(.*)\n=+[ \t]*(?:\n|\Z)")


@dataclass(frozen=True, kw_only=True)
class FirstLinesParams(Params):
    doc: str = field(metadata={"help": "Title or id."})
    heading: str | None = field(
        default=None, metadata={"help": "Of this section, by its heading, in any case."}
    )


class FirstLines(DocsRead):
    """Say what a document begins with, or a section of it."""

    name = "docs.first_lines"
    params_cls = FirstLinesParams
    hidden = True

    def on_handle(self, request: Request[FirstLinesParams]) -> Outcome:
        p, documents = request.params, self.documents
        found = documents.named(p.doc)
        found.whole  # noqa: B018 - one made halfway has no text, and says why
        with reading(documents, found) as catalog:
            now = catalog.current(found.id)
        if now is None:  # deleted for good just now
            raise documents.not_found("", personal=found.personal)
        text, more, is_there = first_lines(now.text, own_part(found.title), p.heading)
        return Outcome(
            report={"text": text, "more": more, "found": is_there, "trashed": found.trashed}
        )


def first_lines(text: str, title: str, heading: str | None = None) -> tuple[str, bool, bool | None]:
    """The first lines, whether there are more, and whether there is a section `heading`: when there
    is none, the lines are the document's (None: none was asked for)."""
    part, is_there = section_of(text, heading) if heading is not None else (None, None)
    if part is None:
        fields = FIELDS.match(text)
        start = fields.end() if fields else 0
        part = _ENDS.sub("\n", text[start : start + 20 * LETTERS]).lstrip("\n \t")
        if (first := _TITLE.match(part)) and words_of_heading(
            first[1] or first[2] or ""
        ) == words_of_heading(title):
            part = part[first.end() :]
    part = part.strip("\n").rstrip()
    lines = part.split("\n")
    first = "\n".join(lines[:LINES]).rstrip()
    if len(first) <= LETTERS:
        return first, len(lines) > LINES, is_there
    cut = first[: LETTERS + 1]
    ends = max(cut.rfind(" "), cut.rfind("\n"))
    return f"{first[: ends if ends > LETTERS // 2 else LETTERS].rstrip()}\u2026", True, is_there


def section_of(text: str, heading: str) -> tuple[str | None, bool]:
    """What stands under a heading, up to the next one that is no part of it, as far as a preview
    may need it."""
    if len(text) > LONG:
        return None, False
    headings = outline_of(text).headings
    at = section_at(headings, heading)
    if at is None:
        return None, False
    its = headings[at]
    ends = next((one.line for one in headings[at + 1 :] if one.level <= its.level), None)
    return "\n".join(_ENDS.split(text)[its.end : ends]), True


def section_at(headings: Sequence[Heading], heading: str) -> int | None:
    """Which of the headings a link that names one leads to: the first of these words, as the page
    finds it (`sectionAt` of its `sections.ts`)."""
    wanted = words_of_heading(heading)
    names = (words_of_heading(one.title) for one in headings)
    return next((at for at, name in enumerate(names) if name == wanted), None) if wanted else None


def words_of_heading(heading: str) -> str:
    """A heading by its words alone: a link needs none of the signs in it, and no capitals."""
    plain = _SIGNS.sub("", unicodedata.normalize("NFC", heading))
    return " ".join(plain.split()).lower()


HANDLERS = (FirstLines,)
