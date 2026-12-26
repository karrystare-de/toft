"""A document's open questions: each unticked checklist line under a heading "Open questions" of its
text. The draft's when it has one, as that is the text its page shows."""

from __future__ import annotations

from dataclasses import dataclass

from toft_docs.catalog import DocsCatalog
from toft_docs.checklist import Under, lines_under
from toft_docs.design_templates import QUESTIONS


@dataclass(frozen=True)
class Question:
    """An open question: the number of its line, from 1 up, what it says, and what else stands
    there about it."""

    line: int
    text: str
    more: str


def asked_in(text: str, but: str = "") -> Under:
    """The questions of a text, open and answered; an open one that `but` has too is left out."""
    return lines_under(text, QUESTIONS, but)


def questions_in(text: str) -> list[Question]:
    """The open questions of a text, in order; one that stands there twice is one."""
    return [Question(one.line, one.text, more) for one, more in asked_in(text).open]


def open_of(catalog: DocsCatalog, id_: str) -> list[Question]:
    """The open questions of the document as its page shows it: of the draft, when it has one."""
    now = catalog.current(id_)
    return [] if now is None else questions_in(now.text)
