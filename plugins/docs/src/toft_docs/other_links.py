"""The links of a text besides the one that toft puts into it or takes out.

`is_one_more` is the last look before either: one link more or less, and every other as it was. An
open bracket or a ` can make another thing of a link than it was, or of what is put in.

`in_words` is what a line says when its links are the words they were made of, so that it's known as
the same line after one was made in it."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace

from toft.core.mentions import Mention, mentions_in
from toft.core.personal import PREFIX
from toft_docs.params import DOCUMENT

LEADS = ("", f"{DOCUMENT}:")  # what may have to stand before a title, for the link to lead there
_SLASHED = re.compile(r"\\([\[\]\\])")


def is_one_more(text: str, linked: str, start: int, grew: int) -> bool:
    """Whether `linked` has every link of `text`, each where and as it was, and one more, at
    `start`: the text is longer by `grew` from there on."""
    return others(linked, start) == moved(mentions_in(text), start, grew)


def others(text: str, start: int) -> list[Mention] | None:
    """The links of a text besides the one at `start`; None when none is there."""
    links = list(mentions_in(text))
    left = [one for one in links if not (begins(one) == start and one.sure)]
    return left if len(left) == len(links) - 1 else None


def begins(one: Mention) -> int:
    return one.start - (3 if one.shows else 2)


def moved(links: Iterable[Mention], start: int, grew: int) -> list[Mention]:
    return [
        replace(one, start=one.start + grew, end=one.end + grew) if one.start > start else one
        for one in links
    ]


def words_of(link: str) -> str:
    """The words that stood where the link was put (`link_of`)."""
    name, *words = re.split(r"\\?\|", link[2:-2], maxsplit=1)
    if words:
        return _SLASHED.sub(r"\1", words[0])
    for lead in (PREFIX, *LEADS[1:]):
        name = name.removeprefix(lead)
    return _SLASHED.sub(r"\1", name)


def in_words(line: str) -> str:
    """The line with each link in it as the words that stood there."""
    parts, at = [], 0
    for one in mentions_in(line):
        parts += [line[at : one.start - 2], words_of(line[one.start - 2 : one.end + 2])]
        at = one.end + 2
    return "".join([*parts, line[at:]])
