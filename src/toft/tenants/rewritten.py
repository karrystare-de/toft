"""A text with some places rewritten, for whoever looks for something in it that may be written
in more than one way (URL-encoded, with an accent, cut by a line break) and then has to say
where it stands in the text as it was given."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace

type Place = tuple[int, int]


@dataclass(frozen=True)
class Rewritten:
    """`text`, and where each of its parts came from (`back`). Only the places of another
    length are kept: a text of 10 MB with none costs nothing more."""

    text: str
    _here: list[int] = field(default_factory=list, repr=False)  # where a place begins in `text`
    _until: list[int] = field(default_factory=list, repr=False)  # and ends
    _given: list[Place] = field(default_factory=list, repr=False)  # and is in what was given

    @classmethod
    def of(cls, given: str, places: Iterable[tuple[int, int, str]]) -> Rewritten:
        """`given` with each of `places` (start, end, the new text), in order and apart from
        each other, rewritten."""
        out: list[str] = []
        here: list[int] = []
        until: list[int] = []
        kept: list[Place] = []
        at = length = 0
        for start, end, new in places:
            out += (given[at:start], new)
            length += start - at
            if len(new) != end - start:
                here.append(length)
                until.append(length + len(new))
                kept.append((start, end))
            length += len(new)
            at = end
        out.append(given[at:])
        return cls("".join(out), here, until, kept)

    def but(self, text: str) -> Rewritten:
        """The same with another `text` of as many characters, each in the place of its own."""
        return replace(self, text=text) if len(text) == len(self.text) else self

    def back(self, start: int, end: int) -> Place:
        """Where `text[start:end]` came from. A place that was rewritten comes back whole."""
        return self._back(start, first=True), max(
            self._back(start, first=True), self._back(end, first=False)
        )

    def _back(self, at: int, *, first: bool) -> int:
        # an end counts to the place before it: what begins there is no part of it
        n = bisect_right(self._here, at if first else at - 1) - 1
        if n < 0:
            return at
        start, end = self._given[n]
        if at < self._until[n] or (not first and at == self._until[n]):
            return start if first else end
        return end + at - self._until[n]


def rewritten(
    text: str, pattern: re.Pattern[str], new: Callable[[re.Match[str]], str | None]
) -> Rewritten:
    """`text` with what `new` makes of each match of `pattern` in its place; None leaves it."""
    places = ((m.start(), m.end(), new(m)) for m in pattern.finditer(text))
    return Rewritten.of(text, ((s, e, made) for s, e, made in places if made is not None))


# what a URL and a JSON or Python text write in codes: `%C3%A9`, `\\u00e9`, `\\n`
_CODES = re.compile(r"(?:%[0-9A-Fa-f]{2})+|(?:\\u[0-9A-Fa-f]{4})+|\\[nrt]")
_SPACES = {"\\n": "\n", "\\r": "\r", "\\t": "\t"}


def unescaped(text: str) -> Rewritten:
    """`text` with its codes undone. It is for looking only: `C:\\new` has a line break in it
    then, so whoever looks for something looks in the text itself too."""

    def read(m: re.Match[str]) -> str | None:
        codes = m[0]
        try:
            if codes[0] == "%":
                return bytes.fromhex(codes.replace("%", "")).decode("utf-8")
            if codes[1] == "u":
                return bytes.fromhex(codes.replace("\\u", "")).decode("utf-16-be")
        except UnicodeDecodeError:
            return None
        return _SPACES[codes]

    return rewritten(text, _CODES, read)
