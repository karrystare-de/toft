"""The fill-ins of a template: `{{date}}`, `{{title}}` and `{{initiative}}`, each replaced once, as
a document is made. In any case, and with blanks inside: `{{ Date }}`.

**Everything between two pairs of braces is one**, in code too, so a slip of the keys is refused as
the template is saved and never lands in a document. A backslash before it makes it text, as in
Markdown: `\\{{user}}` is written as `{{user}}`.

**What is put in is not looked at again:** a title that says `{{date}}` stays as it is typed."""

from __future__ import annotations

import re
from datetime import date

from toft.core.days import day_text
from toft.core.errors import ErrorCategory, HandlerError, with_names

FILL_INS = {
    "date": "The day it is made",
    "title": "The title it is given",
    "initiative": "The initiative it is made for",
}
NO_INITIATIVE = "no initiative"
_FILL_IN = re.compile(r"(\\?)\{\{[ \t]*([^{}\r\n]*?)[ \t]*\}\}")
_WORD_MAX = 40  # characters of an unknown one that are looked at for one like it


def refuse_unknown(text: str) -> None:
    """FILL_IN_UNKNOWN for a fill-in that there is not, with its line and those there are. What was
    written is the owner's, so the message has none of it."""
    for found in _FILL_IN.finditer(text):
        if not found[1] and found[2].casefold() not in FILL_INS:
            line = text.count("\n", 0, found.start()) + 1
            names = with_names("", found[2][:_WORD_MAX].casefold(), FILL_INS, kind="Fill-ins")
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "FILL_IN_UNKNOWN",
                f"line {line} has a fill-in that there is not",
                f"{names} To have it as text, put a backslash before it: \\{{{{...}}}}",
            )


def used_in(text: str) -> list[str]:
    """The fill-ins that a template has, each once."""
    has = {found[2].casefold() for found in _FILL_IN.finditer(text) if not found[1]}
    return [name for name in FILL_INS if name in has]


def between(text: str) -> list[str]:
    """What stands before, between and after the fill-ins of a text: one part when it has none."""
    parts, at = [], 0
    for found in _FILL_IN.finditer(text):
        if not found[1] and found[2].casefold() in FILL_INS:
            parts.append(text[at : found.start()])
            at = found.end()
    return [*parts, text[at:]]


def filled(text: str, *, day: date, title: str, initiative: str | None = None) -> str:
    """The template's text as a document made on `day` begins with it."""
    said = {"date": day_text(day), "title": title, "initiative": initiative or NO_INITIATIVE}

    def put(found: re.Match[str]) -> str:
        if found[1]:
            return found[0][1:]
        return said.get(found[2].casefold(), found[0])

    return _FILL_IN.sub(put, text)
