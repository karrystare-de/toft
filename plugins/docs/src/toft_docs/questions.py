"""A document's open questions: each unticked checklist line under a heading "Open questions" of its
text. The draft's when it has one, as that is the text its page shows."""

from __future__ import annotations

import hashlib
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


KEPT = 20_000  # texts whose questions are remembered
_read: dict[bytes, Under] = {}


def asked_before(text: str) -> Under:
    """The same, read once for each text, as a list of a level's documents asks for all of them every
    few seconds. Known by a digest, so that no text is kept."""
    known_by = hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest()
    found = _read.get(known_by)
    if found is None:
        found = asked_in(text)
        if len(_read) >= KEPT:
            _read.clear()
        _read[known_by] = found
    return found


def questions_in(text: str) -> list[Question]:
    """The open questions of a text, in order; one that stands there twice is one."""
    return [Question(one.line, one.text, more) for one, more in asked_in(text).open]


def open_of(catalog: DocsCatalog, id_: str) -> list[Question]:
    """The open questions of the document as its page shows it: of the draft, when it has one."""
    now = catalog.current(id_)
    return [] if now is None else questions_in(now.text)
