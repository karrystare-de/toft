"""A document's title in the plain words of a text: where it stands (`Title.places`), the link that
says it there (`put_link`), and the same change, or taking it back, in a text that somebody typed
meanwhile (`link_too`, `unlink`).

**What is one.** The title's words, whole and on one line, in any case, with any marks and any
blanks between them. Not where Markdown or this app has them for another thing: in code, a link, an
address, HTML, a heading (which other links lead to), the block of fields a text may begin with, or
a part of a longer name (`raw_orders`, `orders.csv`). A title without a letter, as a daily log's
date, is said all the time and never meant; and one with a `|` could not be told from the words
behind it.

**Letter for letter.** The link shows the words as they stood, so nothing that is read there is
another, and an undo has them back.

**A place is changed only when it is known to be that one** (`same_place`), and what may be linked
is asked again of the text it is in (`Title.places`). Then one last look is taken: every link that
the text had is there still, as it was, with the one more, or without it. Else nothing is changed.

**How a place is known in a text that was typed on.** By its line: it is there as it was, and stands
once in both texts; or all above it is as it was too, or all below it, and it stood there once, or
one thing alone was changed, and not where the line is. When that line alone was
changed, its words are known in the same way by what is before and behind them in it. What could be
two places is none."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from toft.core.markdown import Outline, outline_of
from toft.core.mentions import SHOWS, Mention, escaped, mentions_in
from toft.core.personal import PREFIX
from toft.core.search import folded
from toft.core.search.words import places
from toft_docs.checklist import Taken
from toft_docs.params import DOCUMENT

type Place = tuple[int, int]

LEADS = ("", f"{DOCUMENT}:")  # what may have to stand before a title, for the link to lead there
_BLANKS = r"[^\S\r\n]+"
_BEFORE = re.compile(r"[/\\@#$%&=~!\[]|(?<=[^\W_])[_.:-]")  # with this before it, it is a part
# or this behind it: a `(` or `[` would make a Markdown link of a link there
_AFTER = re.compile(r"[/\\@=~\]\[(]|[_.:-](?=[^\W_])|(?<=\\)[^\w\s]")
# what a line has that is a thing of its own, but for a `[[link]]`: Markdown's links, tags and
# addresses. Each part ends where the next may start, so a line takes a time that grows with its
# length alone
_IN = r"\[(?:[^\[\]\\\r\n]|\\.)*+\]"
_THINGS = re.compile(
    rf"!?{_IN}(?:\((?:[^()\r\n]|\([^()\r\n]*\))*+\)|{_IN})|<[^<>\r\n]*>"
    r"|(?<![^\s<>()])[^\s<>()]*(?:://|@)[^\s<>]*|www\.[^\s<>]*"
)
# and the same over more than one line of a paragraph: a link without brackets of its own, or a tag
_GOES_ON = r"\r?\n(?![ \t]*\r?\n)"
_IN_LINK = rf"\[(?:[^\[\]\\\r\n]|\\.|{_GOES_ON})*+\]"
_OVER_LINES = re.compile(
    rf"{_IN_LINK}(?:\((?:[^()\r\n]|\([^()\r\n]*\)|{_GOES_ON})*+\)|{_IN_LINK})"
    rf"|<[A-Za-z/](?:[^<>\r\n]|{_GOES_ON})*+>"
)
_NO_WORDS = re.compile(r"[ \t>]*(?:#{1,6}[ \t]|\[[^\]\r\n]+\]:)")  # a heading, or where a link goes
FIELDS = re.compile(r"\ufeff?---[ \t]*\r?\n.*?^(?:---|\.\.\.)[ \t]*$", re.S | re.M)
_LINE = re.compile(r"[^\r\n]*")
_ENDS = re.compile(r"\r\n|\r|\n")
_LINK = re.compile(r"\[\[[^\[\]]*\]\]")  # one that is simple enough
_BAR = re.compile(r"\\.|\|", re.S)  # or what a backslash takes its meaning from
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

    def places(self, text: str) -> Iterator[Place]:
        """Where the text says it and a link may say it instead, in order."""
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
        fields = FIELDS.match(text)
        self._after_fields = fields.end() if fields else 0
        self._lines = [0, *(one.end() for one in _ENDS.finditer(text))]
        self._line = -1  # the last that was asked for, whether it has no words, and what it has
        self._has_none = False
        self._things: list[Place] = []
        links = [_whole(one) for one in mentions_in(text)]
        self._others = (links, list(_over_lines(text)), list(_comments(text)))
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
        if any(_touch(spans, start, end) for spans in (self._things, *self._others)):
            return True
        self._outline = self._outline or outline_of(self._text)
        code, headings = self._outline.code, self._outline.headings
        at = bisect_right(headings, line, key=lambda one: one.line) - 1
        in_heading = at >= 0 and line < headings[at].end
        if in_heading or _touch(self._outline.html, start, end):
            return True
        # what may be code for another reader is none to change (`Mention.sure`)
        return code.has(start) or code.is_doubtful(start, end)


def _whole(link: Mention) -> Place:
    """Where a link is, with its brackets."""
    return link.start - len(SHOWS if link.shows else "[["), link.end + len("]]")


def _over_lines(text: str) -> Iterator[Place]:
    return (one.span() for one in _OVER_LINES.finditer(text))


def _comments(text: str) -> Iterator[Place]:
    start = text.find("<!--")
    while start >= 0 and (end := text.find("-->", start + 4)) >= 0:
        yield start, end + 3
        start = text.find("<!--", end)


def _touch(spans: list[Place], start: int, end: int) -> bool:
    """Whether one of these, which are in order, has a part of what is from `start` to `end`."""
    at = bisect_right(spans, start, key=lambda one: one[0])
    return (at > 0 and start < spans[at - 1][1]) or (at < len(spans) and spans[at][0] < end)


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
    """The text with the link in the place of the words from `start` to `end`; None when it doesn't
    say the title there, where a link may."""
    if (start, end) not in Title(title).places(text):
        return None
    link = link_of(lead, title, text[start:end], in_row=is_in_row(text, start, end))
    done = None if link is None else _put(text, start, end, link)
    return None if link is None or done is None else Linked(done, link)


def is_link(added: str) -> bool:
    """Whether what was put into a text is such a link, in the place of words, and no line, entry,
    or tick; nor what is put behind a line, which starts with a blank."""
    return added.startswith("[[") and added.endswith("]]")


def link_too(text: str, after: str, at: int, length: int) -> str:
    """Another text with the link too: one that was typed from the text as it was before `after`,
    which has it at `at`. Only at the place that is known to be the same (`same_place`), and where
    it may still be: else it stays as it is."""
    link = after[at : at + length]
    words = words_of(link)
    start = same_place(f"{after[:at]}{words}{after[at + length :]}", text, at, at + len(words))
    end = (start or 0) + len(words)
    if start is None or (start, end) not in Title(words).places(text):
        return text
    if link != for_a_row(link) and is_in_row(text, start, end):
        return text  # its line is a row of a table by now, and the bar would end a cell
    return _put(text, start, end, link) or text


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
    if start is not None:
        done = f"{text[:start]}{words}{text[start + len(link) :]}"
        if _is_one_more(done, text, start, len(link) - len(words)):
            return Taken(done, 1, 0)
    return Taken(text, 0, 1, is_sure=link not in text)


def is_in_row(text: str, start: int, end: int) -> bool:
    """Whether the line around these words may be a row of a table, whose cells end at a `|`: it has
    one that is of no other link."""
    before = text[max(text.rfind("\n", 0, start), text.rfind("\r", 0, start)) + 1 : start]
    after = _LINE.match(text, end)
    return any("|" in _LINK.sub("", part) for part in (before, after[0] if after else ""))


def for_a_row(link: str) -> str:
    """The link as a row of a table has it: with a backslash before each `|`."""
    return _BAR.sub(lambda found: found[0] if len(found[0]) > 1 else r"\|", link)


def is_in_its_place(text: str, start: int, end: int, link: str) -> bool:
    """Whether the text, with `link` in the place of the one from `start` to `end`, has that there
    and every other link as it was."""
    now = f"{text[:start]}{link}{text[end:]}"
    without = [one for one in mentions_in(text) if _begins(one) != start]
    grew = len(link) - (end - start)
    return _others(now, start) == _moved(without, start, grew)


def _put(text: str, start: int, end: int, link: str) -> str | None:
    """The text with `link` in the place of these words, unless another link of it is lost or
    changed by that."""
    done = f"{text[:start]}{link}{text[end:]}"
    return done if _is_one_more(text, done, start, len(link) - (end - start)) else None


def _is_one_more(text: str, linked: str, start: int, grew: int) -> bool:
    """Whether `linked` has every link of `text`, each where and as it was, and one more, at
    `start`: the text is longer by `grew` from there on."""
    return _others(linked, start) == _moved(mentions_in(text), start, grew)


def _others(text: str, start: int) -> list[Mention] | None:
    """The links of a text besides the one at `start`; None when none is there."""
    links = list(mentions_in(text))
    others = [one for one in links if not (_begins(one) == start and one.sure)]
    return others if len(others) == len(links) - 1 else None


def _begins(one: Mention) -> int:
    return one.start - (3 if one.shows else 2)


def _moved(links: Iterable[Mention], start: int, grew: int) -> list[Mention]:
    return [
        replace(one, start=one.start + grew, end=one.end + grew) if one.start > start else one
        for one in links
    ]


# -- the same place in another text ----------------------------------------------------------------


def same_place(was: str, now: str, start: int, end: int) -> int | None:
    """Where in `now` that is which `was` has from `start` to `end`, on one line; None when that
    isn't known."""
    lines, others = _Lines(was), _Lines(now)
    n = bisect_right(lines.starts, start) - 1
    line, inside = lines.texts[n], start - lines.starts[n]
    if lines.texts.count(line) == 1 == others.texts.count(line):
        return others.starts[others.texts.index(line)] + inside
    same = _beside_the_change(lines.texts, others.texts, n, n + 1, lines.texts.count(line))
    if same is not None:
        return others.starts[same] + inside
    # what that line is by now, when all the others are there as they were
    last = len(others.texts) - (len(lines.texts) - n)
    if last < n or lines.texts[:n] != others.texts[:n]:
        return None
    if lines.texts[n + 1 :] != others.texts[last + 1 :]:
        return None
    first = others.starts[n]
    typed = now[first : others.starts[last] + len(others.texts[last])]
    many = line.count(was[start:end])
    same = _beside_the_change(line, typed, inside, inside + end - start, many)
    return None if same is None else first + same


class _Lines:
    def __init__(self, text: str) -> None:
        self.texts = _ENDS.split(text)
        self.starts = [0, *(one.end() for one in _ENDS.finditer(text))]


def _beside_the_change[T: (str, list[str])](
    was: T, now: T, start: int, end: int, many: int
) -> int | None:
    """Where in `now` that is which `was` has from `start` to `end`, and `many` times in all: a line
    of these lines, or words of this line. It is before or behind all that differs, or None; and
    where there are more of it, one thing alone was changed (`_is_one`), and it is not where that
    could be."""
    before, behind = _same(was, now), _same(was[::-1], now[::-1])
    gone, came = was[before : len(was) - behind], now[before : len(now) - behind]
    if many > 1 and gone and came and not _is_one(gone, came):
        return None
    moved, short = len(now) - len(was), min(len(was), len(now))
    ways = set()
    for is_same, to in ((end <= before, start), (start >= len(was) - behind, start + moved)):
        here = min(start, to)  # in the shorter one, where the change could be anywhere between
        could_be = moved != 0 and here < before and here + end - start > short - behind
        if is_same and not could_be:
            ways.add(to)
    return ways.pop() if len(ways) == 1 else None


def _is_one(gone: str | list[str], came: str | list[str]) -> bool:
    """Whether one line was changed, or one word; or words were made a link, or the other way."""
    if isinstance(gone, list) or isinstance(came, list):
        return len(gone) == 1
    for link, words in ((gone, came), (came, gone)):
        if is_link(link) and words_of(link) == words:
            return True
    return len(gone.split()) <= 1


def _same[T: (str, list[str])](a: T, b: T) -> int:
    """How many characters, or lines, both begin with."""
    low, high = 0, min(len(a), len(b))
    while low < high:
        middle = (low + high + 1) // 2
        if a[low:middle] == b[low:middle]:
            low = middle
        else:
            high = middle - 1
    return low
