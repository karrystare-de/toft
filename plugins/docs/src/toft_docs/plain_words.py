"""A document's title in the plain words of a text: where it stands (`Title.places`), the link that
says it there (`link_of`), and the same change, or taking it back, in a text that somebody typed
meanwhile (`link_too`, `unlink`).

**What is one.** The title's words, whole and on one line, in any case, with any marks and any
blanks between them. Not where Markdown or this app has them for another thing: in code, a link, an
address, a tag, a heading (which other links lead to), the block of fields a text may begin with, or
a part of a longer name (`raw_orders`, `orders.csv`). A title without a letter, as a daily log's
date, is said all the time and never meant; and one with a `|` could not be told from the words
behind it.

**Letter for letter.** The link shows the words as they stood, so nothing that is read there is
another, and an undo has them back."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from toft.core.markdown import Outline, outline_of
from toft.core.mentions import escaped, mentions_in
from toft.core.personal import PREFIX
from toft.core.search import folded
from toft.core.search.words import places
from toft_docs.checklist import Taken
from toft_docs.params import DOCUMENT

LEADS = ("", f"{DOCUMENT}:")  # what may have to stand before a title, for the link to lead there
_BLANKS = r"[^\S\r\n]+"
_BEFORE = re.compile(r"[/\\@#$%&=~!\[]|(?<=[^\W_])[_.:-]")  # with this before it, it is a part
_AFTER = re.compile(r"[/\\@=~\]]|[_.:-](?=[^\W_])")
# what a line has that is a thing of its own: links, tags and addresses. Each part ends where the
# next may start, so a line takes a time that grows with its length alone
_IN = r"\[(?:[^\[\]\\\r\n]|\\.)*+\]"
_THINGS = re.compile(
    rf"!?\[{_IN}\]|!?{_IN}(?:\((?:[^()\r\n]|\([^()\r\n]*\))*+\)|{_IN})|<[^<>\r\n]*>"
    r"|(?<![^\s<>()])[^\s<>()]*(?:://|@)[^\s<>]*|www\.[^\s<>]*"
)
_NO_WORDS = re.compile(r"[ \t>]*(?:#{1,6}[ \t]|\[[^\]\r\n]+\]:)")  # a heading, or where a link goes
_FIELDS = re.compile(r"\ufeff?---[ \t]*\r?\n.*?^(?:---|\.\.\.)[ \t]*$", re.S | re.M)
_LINE = re.compile(r"[^\r\n]*")
_ENDS = re.compile(r"\r\n|\r|\n")
_SLASHED = re.compile(r"\\([\[\]\\])")


def is_looked_for(title: str) -> bool:
    return "|" not in title and any(map(str.isalpha, title))


def folded_with_places(text: str) -> tuple[str, Sequence[int]]:
    """`text` as words are looked for in it (`toft.core.search.folded`), and where in it each
    character of that comes from. Its letters may be written in parts (NFD): the places are its
    own."""
    if unicodedata.is_normalized("NFC", text):
        return folded(text), places(text)
    each = [folded(char) for char in text]
    return "".join(each), [*(at for at, char in enumerate(each) for _ in char), len(text)]


class Title:
    """A title as it is looked for in texts."""

    def __init__(self, title: str) -> None:
        words = _BLANKS.join(map(re.escape, folded(title).split()))
        self._pattern = re.compile(rf"(?<![^\W_]){words}(?![^\W_])")

    def places(self, text: str) -> Iterator[tuple[int, int]]:
        """Where the text says it, in order."""
        plain, at = folded_with_places(text)
        around: _Around | None = None
        for found in self._pattern.finditer(plain):
            start, end = at[found.start()], at[found.end()]
            if _BEFORE.match(text, start - 1, start) if start else None:
                continue
            around = around or _Around(text)
            if not (_AFTER.match(text, end) or around.is_other(start, end)):
                yield start, end


class _Around:
    """What a text has that is no plain words. It is read once, and only for one that says the
    title: its lines first, and then its code and its headings."""

    def __init__(self, text: str) -> None:
        self._text = text
        fields = _FIELDS.match(text)
        self._after_fields = fields.end() if fields else 0
        self._lines = [0, *(one.end() for one in _ENDS.finditer(text))]
        self._line = -1  # the last that was asked for, whether it has no words, and what it has
        self._has_none = False
        self._things: list[tuple[int, int]] = []
        self._outline: Outline | None = None

    def is_other(self, start: int, end: int) -> bool:
        if start < self._after_fields:
            return True
        line = bisect_right(self._lines, start) - 1
        if line != self._line:
            found = _LINE.match(self._text, self._lines[line])
            assert found is not None  # it matches nothing, too
            self._line, (first, last) = line, found.span()
            self._has_none = _NO_WORDS.match(self._text, first, last) is not None
            self._things = [one.span() for one in _THINGS.finditer(self._text, first, last)]
        if self._has_none:
            return True
        at = bisect_right(self._things, start, key=lambda one: one[0])
        in_one = at > 0 and start < self._things[at - 1][1]
        if in_one or (at < len(self._things) and self._things[at][0] < end):
            return True
        self._outline = self._outline or outline_of(self._text)
        headings = self._outline.headings
        at = bisect_right(headings, line, key=lambda one: one.line) - 1
        return self._outline.code.has(start) or (at >= 0 and line < headings[at].end)


# -- the link in the place of the words ------------------------------------------------------------


def link_of(lead: str, title: str, words: str, *, in_row: bool) -> str | None:
    """`[[title]]`, with what has to stand before the title for it to lead there, that shows
    `words`; None when none does so letter for letter. `in_row`: in a row of a table, whose cells
    end at a `|`."""
    bar = r"\|" if in_row else "|"
    for more in ("", f"{bar}{escaped(words)}"):
        link = f"[[{lead}{escaped(title)}{more}]]"
        if words_of(link) == words and [one.end + 2 for one in mentions_in(link)] == [len(link)]:
            return link
    return None


def words_of(link: str) -> str:
    """The words that stood where the link was put (`link_of`)."""
    name, *words = re.split(r"\\?\|", link[2:-2], maxsplit=1)
    if words:
        return _SLASHED.sub(r"\1", words[0])
    for lead in (PREFIX, *LEADS[1:]):
        name = name.removeprefix(lead)
    return _SLASHED.sub(r"\1", name)


@dataclass(frozen=True)
class Linked:
    text: str
    link: str


def put_link(text: str, start: int, end: int, lead: str, title: str) -> Linked | None:
    """The text with the link in the place of the words from `start` to `end`; None when it would
    be no link there."""
    line = text[max(text.rfind("\n", 0, start), text.rfind("\r", 0, start)) + 1 : start]
    after = _LINE.match(text, end)
    in_row = "|" in line or (after is not None and "|" in after[0])
    link = link_of(lead, title, text[start:end], in_row=in_row)
    if link is None:
        return None
    done = f"{text[:start]}{link}{text[end:]}"
    is_one = any(one.start == start + 2 and one.sure for one in mentions_in(done))
    return Linked(done, link) if is_one else None


def is_link(added: str) -> bool:
    """Whether what was put into a text is such a link, and no line, entry or tick."""
    return added.startswith("[[") and added.endswith("]]")


def link_too(text: str, after: str, at: int, length: int) -> str:
    """Another text with the link too: one that was typed from the text as it was before `after`,
    which has it at `at`. Only at the place that is surely the same: else it stays as it is."""
    link = after[at : at + length]
    words = words_of(link)
    start = same_place(f"{after[:at]}{words}{after[at + length :]}", text, at, at + len(words))
    if start is None:
        return text
    end = start + len(words)
    if (start and text[start - 1].isalnum()) or text[end : end + 1].isalnum():
        return text  # it was typed on to another word
    done = f"{text[:start]}{link}{text[end:]}"
    is_one = any(one.start == start + 2 and one.sure for one in mentions_in(done))
    return done if is_one else text


def unlink(
    text: str, after: str, at: int, length: int, renamed: Callable[[str], str] | None = None
) -> Taken:
    """A text of the document with the words again in the place of the link that `after` has at
    `at`. `renamed`: what toft's renames changed in the text since."""
    link = after[at : at + length]
    words = words_of(link)
    if renamed is not None:
        nth = next(n for n, one in enumerate(mentions_in(after)) if one.start == at + 2)
        after = renamed(after)
        its = next(one for n, one in enumerate(mentions_in(after)) if n == nth)
        at, link = its.start - 2, after[its.start - 2 : its.end + 2]
    start = same_place(after, text, at, at + len(link))
    if start is None:
        if after.count(link) != 1 or text.count(link) != 1:
            return Taken(text, 0, 1, is_sure=link not in text)
        start = text.index(link)
    return Taken(f"{text[:start]}{words}{text[start + len(link) :]}", 1, 0)


def same_place(was: str, now: str, start: int, end: int) -> int | None:
    """Where in `now` that is which `was` has from `start` to `end`: before or behind all that
    differs, or in a line that both have once. None when it was changed, or nobody can tell."""
    said = was[start:end]
    before, behind = _same(was, now), _same(was[::-1], now[::-1])
    ways = set()
    if end <= before:
        ways.add(start)
    if start >= len(was) - behind:
        ways.add(start + len(now) - len(was))
    if not ways:
        first = max(was.rfind("\n", 0, start), was.rfind("\r", 0, start)) + 1
        found = _LINE.match(was, first)
        assert found is not None  # it matches nothing, too
        starts = [
            one.start() for one in re.finditer(rf"^{re.escape(found[0])}(?=[\r\n]|\Z)", now, re.M)
        ]
        lines = _ENDS.split(was)
        if len(starts) == 1 and lines.count(found[0]) == 1:
            ways.add(starts[0] + start - first)
    if len(ways) != 1:
        return None
    (at,) = ways
    return at if now[at : at + len(said)] == said else None


def _same(a: str, b: str) -> int:
    """How many characters both begin with."""
    low, high = 0, min(len(a), len(b))
    while low < high:
        middle = (low + high + 1) // 2
        if a[low:middle] == b[low:middle]:
            low = middle
        else:
            high = middle - 1
    return low
