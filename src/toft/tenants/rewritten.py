"""A text with some places rewritten, for whoever looks for something in it that may be written
in more than one way (URL-encoded, with an accent, cut by a line break) and then has to say
where it stands in the text as it was given."""

from __future__ import annotations

import html
import re
from bisect import bisect_right
from collections.abc import Iterable, Iterator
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


# How a text writes a character in a code, or cuts a word, that whoever reads it does not see.
_CODES = re.compile(
    # of a URL, up to three times over: `%C3%A9`, `%2520`
    r"(?P<url>(?:%(?:25){0,2}[0-9A-Fa-f]{2})+)"
    # of a string, in one inside another too: `\\xe9`, `\\\\u00e9`, `\\U000000e9`, `\\u{e9}`, `\\n`
    r"|(?P<bytes>(?:\\{1,4}x[0-9A-Fa-f]{2})+)"
    r"|(?P<octal>(?:\\{1,4}[0-3][0-7]{2})+)"
    r"|(?P<units>(?:\\{1,4}u[0-9A-Fa-f]{4})+)"
    r"|\\{1,4}(?:U(?P<long>[0-9A-Fa-f]{8})|u\{(?P<short>[0-9A-Fa-f]{1,6})\}|(?P<space>[nrt]))"
    # of HTML: `&eacute;`, `&#233;`, `&amp;nbsp;`; and what only shapes the text there
    r"|&(?:amp;){0,2}(?P<entity>\#\d{1,7}|\#[xX][0-9A-Fa-f]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});"
    r"|(?P<line><br[ \t]{0,8}/?>)"
    r"|(?P<shape></?(?:a|b|code|em|font|i|mark|small|span|strong|sub|sup|u|wbr)"
    r"(?:[ \t][^<>\n]{0,200})?>)"
    # of Markdown, inside a word, and what does not show at all
    r"|(?P<bold>(?<=[^\W\d_])\*{1,3}(?=[^\W\d_]))|(?P<unseen>[\u00ad\u200b-\u200d\u2060\ufeff]+)"
    # a word that goes on in the next line: `Con-`, or a string's `\\` at its end
    r"|(?P<cut>(?<=[^\W\d_])-\r?\n[ \t]{0,40}(?:(?:--|\#|//|\*|>)[ \t]{0,8})?(?=[^\W\d_])|\\\r?\n)",
)
# where one may begin: looking for these is ten times faster than trying them all everywhere
_MARK = re.compile(r"[%\\&<*\u00ad\u200b-\u200d\u2060\ufeff]|-(?=\r?\n)")
_SPACES = {"n": "\n", "r": "\r", "t": "\t"}
_BYTE = re.compile(r"[0-9A-Fa-f]{2}(?=%|\\|\Z)")


def unescaped(text: str) -> Rewritten:
    """`text` as whoever reads it sees it: its codes undone, a word that a line's end cuts whole.
    It is for looking only: `C:\\new` has a line break in it then, so whoever looks for something
    looks in the text itself too."""

    def places() -> Iterator[tuple[int, int, str]]:
        done = 0
        for mark in _MARK.finditer(text):
            if mark.start() < done or (m := _CODES.match(text, mark.start())) is None:
                continue
            done = m.end()
            if (read := _read(m)) is not None:
                yield m.start(), done, read

    return Rewritten.of(text, places())


def _read(m: re.Match[str]) -> str | None:
    how, code = m.lastgroup, m[m.lastgroup or 0]
    try:
        match how:
            case "url":
                return bytes.fromhex("".join(_BYTE.findall(code))).decode("utf-8")
            case "bytes" | "octal":
                if how == "bytes":
                    read = bytes.fromhex("".join(_BYTE.findall(code)))
                else:
                    read = bytes(int(one, 8) for one in re.findall(r"[0-7]{3}", code))
                try:
                    return read.decode("utf-8")
                except UnicodeDecodeError:
                    return read.decode("latin-1")
            case "units":
                return bytes.fromhex(re.sub(r"\\+u", "", code)).decode("utf-16-be")
            case "long" | "short":
                return chr(int(code, 16))
            case "space":
                return _SPACES[code]
            case "entity":
                said = html.unescape(f"&{code};")
                return None if said == f"&{code};" else said
            case "line":
                return "\n"
    except (UnicodeDecodeError, ValueError, OverflowError):
        return None
    return ""
