"""Finding the words of a list in a text, however they are written there.

A word is found in any case and inside a longer one; with an accent or without (`Nestlé`,
`NESTLE_DW`), whether the accent is one character with its letter or its own; with a character
in it that does not show. The spaces, `-`, `_` and `.` of a word stand for whatever separates its
parts in the text: a line break, a comment's `--`, `_`, or nothing (`Acme Retail` is
`acme_retail`, `AcmeRetail`)."""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence

from toft.tenants.rewritten import Place, Rewritten

_OTHER = re.compile(r"[^\x00-\x7f]+")
_BETWEEN = re.compile(r"[\s\-_.]+")
_GAP = r"[\W_]{0,20}"
# a word of fewer letters and digits is looked for only as it is written: the parts of `A-1`
# would be found in every other text
_PARTS_MIN = 3
_NO_LETTER_BEFORE, _NO_LETTER_AFTER = r"(?<![^\W\d_])", r"(?![^\W\d_])"


@functools.lru_cache(maxsize=4096)
def _fold_one(char: str) -> str:
    """A character without its accent, its case and its width; '' for one that only marks
    another, or does not show."""
    plain = unicodedata.normalize("NFKD", unicodedata.normalize("NFKD", char).casefold())
    return "".join(c for c in plain if unicodedata.category(c) not in ("Mn", "Me", "Cf"))


def folded(text: str) -> Rewritten:
    """`text` as words are looked for in it."""

    def places() -> Iterator[tuple[int, int, str]]:
        for m in _OTHER.finditer(text):
            made = [_fold_one(char) for char in m[0]]
            if all(len(new) == 1 for new in made):
                yield m.start(), m.end(), "".join(made)
                continue
            for at, new in enumerate(made, m.start()):
                yield at, at + 1, new

    seen = Rewritten.of(text, places())
    return seen.but(seen.text.lower())


def pattern_of(words: Iterable[str], *, alone: bool = False) -> re.Pattern[str] | None:
    """What finds each of `words` in a folded text, a longer one before a shorter one it begins
    with; `alone`: only where no letter is beside it. None without a word."""
    bodies: dict[str, list[str]] = {}  # by their first character, so that most fail at once
    for word in sorted({folded(word).text for word in words}, key=len, reverse=True):
        if not word.strip():
            continue
        parts = [part for part in _BETWEEN.split(word) if part]
        if sum(c.isalnum() for c in word) < _PARTS_MIN or not parts:
            parts = [word]
        body = _GAP.join(map(re.escape, parts))
        bodies.setdefault(parts[0][0], []).append(body)
    if not bodies:
        return None
    each = "|".join(f"(?={re.escape(first)})(?:{'|'.join(b)})" for first, b in bodies.items())
    return re.compile(f"{_NO_LETTER_BEFORE}(?:{each}){_NO_LETTER_AFTER}" if alone else each)


def places_of(pattern: re.Pattern[str] | None, seen: Rewritten, text: str) -> Iterator[Place]:
    """Where in `text` the words of `pattern` are: `seen` is `text` folded."""
    if pattern is None:
        return
    for m in pattern.finditer(seen.text):
        start, end = seen.back(*m.span())
        while end < len(text) and unicodedata.combining(text[end]):
            end += 1  # the last letter's accent
        yield start, end


def is_short(name: str) -> bool:
    """Whether `name` is so short that it is inside many other words. Two characters are a whole
    name where a character is a word (東電)."""
    said = folded(name).text
    return said.isascii() and sum(c.isalnum() for c in said) < _PARTS_MIN


def short_of(names: Sequence[str]) -> tuple[str, ...]:
    """The short ones, each once."""
    return tuple({folded(name).text: name for name in reversed(names) if is_short(name)}.values())
