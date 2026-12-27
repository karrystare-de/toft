"""The checklist lines of a Markdown text (`- [ ] Check the slot`): which are not ticked yet
(`unticked`), those that were picked, to go into another text (`picked`, `put_in`), and out of it
again (`take_out`). Where the points of a text are, `toft.core.markdown` says.

**A line** is a point of a list, `-`, `*`, `+` or numbered, that starts with a box and says
something. What stands in code, in a quote or in HTML is none. What belongs to a line goes where it
goes: its other paragraphs, and the plain points under it. A checklist line under it is one of its
own: it goes along when it is picked too, and alone when only it is.

**A line is itself by where it stands**: two "Follow up" are two lines. They are the same one, said
twice (`Unticked.times`), only when all that is below them is the same, and all they stand under.

**Another text has a line** when it has one that says the same, with all that belongs to it, ticked
or not, under the same points or alone. More may have been written under it there since. Each line
of the other text stands for one, so of two "Follow up" the one that is not there is still missing
(`missing`).

**Lines are taken out where they were put in**, and only those that are still as they were: never
one that says the same and was typed or ticked by hand.

The time all this takes grows with the length of the texts alone.

An entry of the day's log (`- 14:32 Called Anna`) is no checklist line, but goes into a text and out
of it by the same means: `put_entry`, `take_entry_out`.

**A tick** changes one character of a text (`tick`), and `untick` takes it off again, while the line
is as it was ticked. `tick_all` ticks a line wherever a text says it, and `untick_all` those again.

**What is put behind a line's words**, a link to its task, goes there by `put_behind`, and out again
by `take_from_behind`: also when somebody typed on in the line or moved it, and only while it is
known which line that is (`_line_now`).
`points_under` tells what stands in a section, point by point."""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from hashlib import blake2b
from itertools import islice
from typing import NamedTuple

from toft.core.diff import text_diff
from toft.core.markdown import Heading, Outline, Point, as_name, outline_of
from toft.core.mentions import mentions_in
from toft_docs.other_links import in_words, is_one_more

PLAN, LOG = "plan", "log"
TRIES = 100  # lines of the other text that say the same, of which each is looked at
_MARK = "- [ ] "
TICK, _NO_TICK = "x", " "  # what a box holds
_INSIDE = 2  # the column of what is in a point that starts with `- `
_LINE = re.compile(r"([^\r\n]*)(\r\n|\r|\n|\Z)")
_BOX = re.compile(r"\[([ xX])\](?:[ \t]+|\Z)")
_HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@$", re.M)


@dataclass(frozen=True)
class Unticked:
    """A line that is not ticked: its number in the text, from 1 up, what it says, and the number
    of the one it stands under, when that is one of them too. It is in the text `times`. `key`
    tells it from every other, also once lines before it have come or gone; and `seen`, which one
    of `lines_under` has, also once another one is ticked, beside it or under it."""

    line: int
    text: str
    under: int | None
    times: int = 1
    key: str = field(default="", compare=False)
    seen: str = field(default="", compare=False)


@dataclass(frozen=True)
class Put:
    """A text with lines put into it: `added`, which starts at `at`. Empty: there were none."""

    text: str
    at: int
    added: str


@dataclass(frozen=True)
class Taken:
    """A text without the lines that were put into it: how many are `gone`, and how many `stay`,
    as they are not what they were; or, when it is not sure, as nobody can tell which of several
    that say the same they are."""

    text: str
    gone: int
    stay: int
    is_sure: bool = True


@dataclass(frozen=True)
class Said:
    """A point of a list as a page shows it: the number of its line, where in the text what it says
    starts and ends, and how many points of its section it is in. `ticked` is None for one that has
    no box, and `key` is empty then: it tells the line from every other, whatever is ticked by now
    (`_Text.key`). It says `more` than its first line."""

    line: int
    start: int
    end: int
    deep: int
    ticked: bool | None
    key: str
    more: bool


@dataclass(frozen=True)
class Ticked:
    """A text with the box of its line `line` ticked, the one at `at`; or as it was, when that was
    ticked `already`."""

    text: str
    at: int
    line: int
    already: bool


@dataclass(eq=False)
class _Line:
    """A checklist line. What it says starts at `says` in its line of the text. `above` is the one
    it is under, `deep` how many it is under in all, `path` what the points say that it is under,
    and `near` those since `above`. `whole` is what it is itself. `own` are the lines that always go
    along with it, and `below` the checklist lines that may."""

    point: Point
    says: int
    ticked: bool
    words: str
    above: _Line | None
    path: bytes
    near: bytes
    deep: int
    whole: bytes = b""
    own: Counter[str] = field(default_factory=Counter)
    below: list[_Line] = field(default_factory=list)

    @property
    def start(self) -> int:
        return self.point.line

    @property
    def end(self) -> int:
        return self.point.end

    @property
    def alone(self) -> bool:
        return self.point.under is None

    @cached_property
    def said_below(self) -> Counter[str]:
        return Counter(one.words for one in self.below)

    @cached_property
    def left_below(self) -> Counter[str]:
        return Counter(one.words for one in self.below if not one.ticked)


class _Around(NamedTuple):
    """What is around that which is in a point: the checklist line that the point is, the nearest
    one, and what the points say, all of them and those since that one."""

    line: _Line | None = None
    above: _Line | None = None
    path: bytes = b""
    near: bytes = b""


class _Text:
    """A text, read: its lines, how each ends and where it starts, its checklist lines, in order,
    and its headings."""

    def __init__(self, text: str) -> None:
        found = [m for m in _LINE.finditer(text) if m[0]]
        self.text = text
        self.lines = [m[1] for m in found]
        self.ends = [m[2] for m in found]
        self.starts = [m.start() for m in found]
        self.eol = (self.ends and self.ends[0]) or "\n"
        self.ended = not found or bool(self.ends[-1])
        outline = outline_of(text)
        self.headings, self.points = outline.headings, outline.points
        self.boxed: dict[int, _Line] = {}  # by the line each starts in
        self.listed = [False] * len(found)
        self._read(outline)

    def blank(self, at: int) -> bool:
        return not self.lines[at].strip(" \t")

    @cached_property
    def bare(self) -> _Text:
        """The text with nothing ticked, which has the same lines in the same places."""
        text = _boxed(self.text, self.boxed.values(), _NO_TICK)
        return self if text == self.text else _Text(text)

    def key(self, line: _Line) -> str:
        """What tells a line from the others: what it is while nothing is ticked. (`whole` is
        another one once the line under it is ticked, or one that is under the same.)"""
        return self.bare.boxed[line.start].whole.hex()

    # -- reading -------------------------------------------------------------------------------

    def _read(self, outline: Outline) -> None:
        """Find the checklist lines, and what each is."""
        points, around = outline.points, list[_Around]()  # of what is in each point
        for n, point in enumerate(points):
            at = _Around() if point.under is None else around[point.under]
            if point.under is None:
                self.listed[point.line : point.end] = [True] * (point.end - point.line)
            says, box = point.text - self.starts[point.line], None
            if not outline.code.has(point.text):
                box = _BOX.match(self.lines[point.line], says)
            innermost = n + 1 == len(points) or points[n + 1].line > point.line
            rest = self.lines[point.line][box.end() if box else says :] if innermost else ""
            words, line = as_name(rest), None
            if box is not None:
                deep = 0 if at.above is None else at.above.deep + 1
                line = _Line(
                    point, box.end(), box[1] != " ", words, at.above, at.path, at.near, deep
                )  # fmt: skip
                self.boxed[point.line] = line
                if at.above is not None:
                    at.above.below.append(line)
            near = b"" if line else _digest(at.near, words)
            around.append(_Around(line, line or at.above, _digest(at.path, words), near))
        lines = [one.line for one in around]
        wholes, titles = _wholes(self.lines, points, lines), _titles(self.headings, points)
        placed: list[bytes] = []
        for n, point in enumerate(points):
            over = titles[n] if point.under is None else placed[point.under]
            placed.append(_digest(over, wholes[n]))
            if (line := lines[n]) is not None:
                line.whole = placed[n]

    # -- what is done with it --------------------------------------------------------------------

    def chunk(self, line: _Line, chosen: Collection[_Line]) -> str:
        """A line that stands alone from now on, with what goes along."""
        shift = line.point.inside - _INSIDE
        lines, at = [_MARK + self.lines[line.start][line.says :]], line.start + 1
        while at < line.end:
            under = self.boxed.get(at)
            if under is not None and under not in chosen:
                at = under.end
                continue
            lines.append(_outdent(self.lines[at], shift))
            at += 1
        return "\n".join(lines).rstrip("\n \t")

    def sections(self, title: str) -> Iterator[tuple[Heading, int]]:
        """Each heading that says `title`, and the line that what stands under it ends before."""
        for n, heading in enumerate(self.headings):
            if heading.name == title:
                after = (h.line for h in self.headings[n + 1 :] if h.level <= heading.level)
                yield heading, next(after, len(self.lines))

    def within(self, section: str) -> list[bool]:
        """For each line, whether it stands under a heading that says `section`, in any case."""
        within = [False] * len(self.lines)
        for heading, end in self.sections(as_name(section)):
            within[heading.line : end] = [True] * (end - heading.line)
        return within

    def last_of(self, heading: Heading, end: int) -> int:
        """The last line that says something under `heading`, before line `end`; or its own."""
        while end > heading.end and self.blank(end - 1):
            end -= 1
        return end - 1

    def plan(self) -> list[int]:
        """The lines that something may be put after, the best first: the last one of the plan, and
        its heading; the text's title, when it has no plan; the top (-1), and the end."""
        for plan, end in self.sections(PLAN):
            return [self.last_of(plan, end), plan.end - 1, -1, len(self.lines) - 1]
        for title in self.headings[:1]:  # the text's own, when nothing is before it
            if title.level == 1 and all(map(self.blank, range(title.line))):
                return [title.end - 1, -1, len(self.lines) - 1]
        return [-1, len(self.lines) - 1]

    def put(self, lines: Sequence[str], after: int) -> Put:
        """The text with `lines` after line `after`, a blank one between when it is in no list."""
        there = after + 1 < len(self.lines)
        listed = after >= 0 and self.listed[after]
        added = "" if there or self.ended else self.eol
        added += self.eol if after >= 0 and not listed else ""
        added += self.eol.join(lines)
        if there or self.ended:
            added += self.eol
        if there and not listed and not self.blank(after + 1):
            added += self.eol
        at = self.starts[after + 1] if there else len(self.text)
        return Put(self.text[:at] + added + self.text[at:], at, added)

    def without(self, gone: Collection[int]) -> str:
        """The text without the lines `gone`. Where one blank line would be left on each side of
        them, one stays."""
        kept: list[str] = []
        blank, cut = True, False  # the last line that was kept; whether some went after it
        for n, start in enumerate(self.starts):
            if n in gone:
                cut = True
                continue
            if cut and blank and self.blank(n):
                cut = False
                continue
            blank, cut = self.blank(n), False
            kept.append(self.text[start : start + len(self.lines[n]) + len(self.ends[n])])
        if cut and blank and kept:
            kept.pop()
        return "".join(kept)


def _wholes(
    lines: Sequence[str], points: Sequence[Point], boxed: Sequence[_Line | None]
) -> list[bytes]:
    """What each point says, with all that is in it. Each checklist line gets those that are its
    `own` too."""
    made = [blake2b(digest_size=16) for _ in points]
    within: list[int] = []

    def leave(line: int) -> None:
        while within and points[within[-1]].end <= line:
            done = within.pop()
            box = boxed[done]
            mark = "-" if box is None else "x" if box.ticked else "o"
            if within:
                made[within[-1]].update(mark.encode() + made[done].digest())

    nearest: list[_Line | None] = []  # the checklist line that what is in each point belongs to
    n = 0
    for at, text in enumerate(lines):
        leave(at)
        first = n
        while n < len(points) and points[n].line == at:
            within.append(n)
            nearest.append(boxed[n] or (nearest[p] if (p := points[n].under) is not None else None))
            n += 1
        if not within or not (words := as_name(text)):
            continue
        box = boxed[within[-1]] if n > first else None
        made[within[-1]].update(b"\n" + _bytes(words if box is None else box.words))
        owner = nearest[within[-1]]
        if owner is not None and box is None:
            owner.own[words] += 1
    leave(len(lines))
    return [one.digest() for one in made]


def _titles(headings: Sequence[Heading], points: Sequence[Point]) -> list[bytes]:
    """For each point the headings that it stands under, one in the other."""
    over: list[tuple[int, bytes]] = []
    found, n = [], 0
    for point in points:
        while n < len(headings) and headings[n].line < point.line:
            while over and over[-1][0] >= headings[n].level:
                over.pop()
            over.append(
                (headings[n].level, _digest(over[-1][1] if over else b"", headings[n].name))
            )
            n += 1
        found.append(over[-1][1] if over else b"")
    return found


def _digest(around: bytes, one: str | bytes) -> bytes:
    said = one if isinstance(one, bytes) else _bytes(one)
    return blake2b(len(around).to_bytes(1) + around + said, digest_size=16).digest()


def _bytes(text: str) -> bytes:
    return text.encode("utf-8", "surrogatepass")


def _columns(blanks: str, start: int = 0) -> int:
    """The column that blanks from column `start` on end in: a tab goes to the next fourth."""
    column = start
    for c in blanks:
        column += 4 - column % 4 if c == "\t" else 1
    return column


def _outdent(line: str, columns: int) -> str:
    """A line without its first `columns` columns, as far as they are blank."""
    column = 0
    for at, c in enumerate(line):
        if column >= columns or c not in " \t":
            return " " * max(column - columns, 0) + line[at:]
        column = _columns(c, column)
    return ""


# -- which lines -------------------------------------------------------------------------------


def unticked(text: str, but: str = "") -> list[Unticked]:
    """The lines of `text` that are not ticked, in order, but for those that `but` has."""
    return _unticked(_Text(text), but)


def _unticked(read: _Text, but: str) -> list[Unticked]:
    first: dict[bytes, _Line] = {}
    times: Counter[bytes] = Counter()
    for line in read.boxed.values():
        if not line.ticked and line.words:
            first.setdefault(line.whole, line)
            times[line.whole] += 1
    found = missing(list(first.values()), _Text(but)) if but else list(first.values())
    given = set(found)
    return [
        Unticked(
            line=line.start + 1,
            text=read.lines[line.start][line.says :].strip(),
            under=line.above.start + 1 if line.above is not None and line.above in given else None,
            times=times[line.whole],
            key=line.whole.hex(),
        )
        for line in found
    ]


def missing(lines: Collection[_Line], text: _Text) -> list[_Line]:
    """Those of `lines` that `text` doesn't have. Those that others are under are looked for
    first, and the closest of each first (`_CLOSE`), so that one takes no place of another's."""
    free: dict[str, dict[int, _Line]] = {}
    for n, line in enumerate(text.boxed.values()):
        free.setdefault(line.words, {})[n] = line
    there: dict[_Line, _Line] = {}
    levels: dict[int, list[_Line]] = {}
    for line in lines:
        levels.setdefault(line.deep, []).append(line)
    for deep in sorted(levels):
        left = levels[deep]
        for under_the_same, is_close in _CLOSE:
            left = [
                line
                for line in left
                if not _found(line, free.get(line.words, {}), there, under_the_same, is_close)
            ]
    return [line for line in lines if line not in there]


def _found(
    line: _Line,
    same: dict[int, _Line],
    there: dict[_Line, _Line],
    under_the_same: bool,
    is_close: Callable[[_Line, _Line], bool],
) -> bool:
    """Whether one of the `same` is this line: it is kept in `there`, and is no other's then."""
    above = None if line.above is None else there.get(line.above)
    for n, other in islice(same.items(), TRIES):
        is_under = other.above is above
        if (is_under or not under_the_same) and is_close(line, other):
            near = above is not None and is_under and other.near == line.near
            if other.alone or near or other.path == line.path:
                there[line] = other
                del same[n]
                return True
    return False


def _is_it(line: _Line, other: _Line) -> bool:
    return other.own == line.own and other.said_below == line.left_below


def _has_all_below(line: _Line, other: _Line) -> bool:
    return _has_its_own(line, other) and _holds(other.said_below, line.left_below)


def _adds_only_lines(line: _Line, other: _Line) -> bool:
    return other.own == line.own and _has_all_below(line, other)


def _has_its_own(line: _Line, other: _Line) -> bool:
    return _holds(other.own, line.own)


# how close a line of another text is to one that says the same: whether it must be under the one
# that is there for the one this is under, and what of it must be the same
_CLOSE = (
    (True, _is_it),
    (True, _adds_only_lines),
    (True, _has_all_below),
    (True, _has_its_own),
    (False, _has_its_own),
)


def _holds(all_: Counter[str], some: Counter[str]) -> bool:
    return all(all_[one] >= many for one, many in some.items())


@dataclass(frozen=True)
class Under:
    """The checklist lines under a heading: those that are not `ticked`, each with what else it
    says, and how many are."""

    open: list[tuple[Unticked, str]]
    ticked: int


def lines_under(text: str, section: str, but: str = "") -> Under:
    """The lines under each heading that says `section`, in any case. What else one says is its
    other paragraphs and the plain points under it. Those that are not ticked and that the text
    `but` has are left out."""
    read = _Text(text)
    within = read.within(section)
    if not any(within):
        return Under([], 0)
    found = []
    for one in _unticked(read, but):
        if within[one.line - 1]:
            _, _, more = read.chunk(read.boxed[one.line - 1], ()).partition("\n")
            says = "\n".join(_outdent(line, _INSIDE) for line in more.split("\n")).strip("\n")
            found.append((one, says))
    keys = [read.key(read.boxed[one.line - 1]) for one, _ in found]
    alike = Counter(keys)  # two that differ in nothing but what is ticked under them have their own
    seen = [
        (replace(one, seen=key if alike[key] == 1 else one.key), says)
        for (one, says), key in zip(found, keys, strict=True)
    ]
    return Under(seen, sum(line.ticked and within[at] for at, line in read.boxed.items()))


@dataclass(frozen=True)
class Section:
    """What stands under the headings that say one title: its points, in order, and whether it says
    something beside them."""

    points: list[Said]
    says_more: bool


def points_under(text: str, title: str) -> Section | None:
    """What the sections `title` of a text hold; None when it has none."""
    read = _Text(text)
    places = {n for heading, end in read.sections(title) for n in range(heading.end, end)}
    if not places and not any(read.sections(title)):
        return None
    points = [one for one in _said(read) if one.line - 1 in places]
    within = {n for p in read.points if p.line in places for n in range(p.line, p.end)}
    titles = {n for heading in read.headings for n in range(heading.line, heading.end)}
    return Section(points, any(not read.blank(n) for n in places - within - titles))


def boxed_points(text: str, but: str = "") -> list[Said]:
    """Every checklist line of a text, but for those of its sections `but`."""
    read = _Text(text)
    out = {n for heading, end in read.sections(but) for n in range(heading.line, end)}
    return [one for one in _said(read) if one.ticked is not None and one.line - 1 not in out]


def _said(read: _Text) -> Iterator[Said]:
    deep: list[int] = []
    for n, point in enumerate(read.points):
        deep.append(0 if point.under is None else deep[point.under] + 1)
        inner = read.points[n + 1] if n + 1 < len(read.points) else None
        if inner is not None and inner.line == point.line:
            continue  # `- - a`: the innermost is what the line says
        line = read.boxed.get(point.line)
        start = point.text if line is None else read.starts[point.line] + line.says
        said = read.lines[point.line][start - read.starts[point.line] :].rstrip()
        below = {m for p in _in(read.points, n) for m in range(p.line, p.end)}
        rest = range(point.line + 1, point.end)
        yield Said(
            line=point.line + 1, start=start, end=start + len(said), deep=deep[n],
            ticked=None if line is None else line.ticked,
            key="" if line is None else read.key(line),
            more=any(m not in below and not read.blank(m) for m in rest),
        )  # fmt: skip


def _in(points: Sequence[Point], n: int) -> Iterator[Point]:
    """The points that are right in the point `n`."""
    for m in range(n + 1, len(points)):
        if points[m].line >= points[n].end:
            return
        if points[m].under == n:
            yield points[m]


def picked(text: str, lines: Iterable[int]) -> list[str]:
    """The lines of `text` with these numbers, each with what goes along with it, as they are put
    into another text: one that stands under none of them stands alone."""
    read = _Text(text)
    return _chunks(read, [read.boxed[n - 1] for n in sorted(set(lines)) if n - 1 in read.boxed])


def _chunks(read: _Text, lines: Collection[_Line]) -> list[str]:
    chosen = set(lines)
    return [read.chunk(line, chosen) for line in lines if line.above not in chosen]


# -- into another text ---------------------------------------------------------------------------


def not_in(text: str, lines: Iterable[int], other: str) -> list[int]:
    """The `lines` of `text`, by their numbers, that `other` doesn't have."""
    read = _Text(text)
    these = [read.boxed[n - 1] for n in sorted(set(lines)) if n - 1 in read.boxed]
    return [line.start + 1 for line in missing(these, _Text(other))]


def put_in(text: str, chunks: Sequence[str]) -> Put:
    """`text` with `chunks` (`picked`) at the end of its plan, or at its top when it has none."""
    if not chunks:
        return Put(text, 0, "")
    read, lines = _Text(text), "\n".join(chunks).split("\n")
    for after in read.plan():
        put = read.put(lines, after)
        # not in code that nothing closes, nor before lines so far in that they would go under them
        if _stand(put, chunks):
            return put
    return read.put(lines, -1)


def put_missing(text: str, added: str) -> str:
    """`text` with the lines that were `added` to another (`Put`), but for those it has."""
    read = _Text(added)
    return put_in(text, _chunks(read, missing(list(read.boxed.values()), _Text(text)))).text


def _stand(put: Put, chunks: Sequence[str]) -> bool:
    """Whether each of the lines that were put into a text is one there, and no more than it was."""
    read = _Text(put.text)
    at = bisect_left(read.starts, put.at)
    while at < len(read.lines) and read.blank(at):
        at += 1
    for chunk in chunks:
        line, end = read.boxed.get(at), at + chunk.count("\n") + 1
        if line is None or not line.alone or line.ticked or line.end != end:
            return False
        at = end
    return True


# -- out of it again -----------------------------------------------------------------------------


def take_out(
    text: str, was: str, at: int, length: int, since: Callable[[str], str] | None = None
) -> Taken:
    """`text` without the lines that were put into it, when it was `was`: what starts at `at`
    there, `length` characters long. Each goes that is still as it was put there, where it was.
    `since`: what toft changed in some lines after that, which is no change of anybody's."""
    starts = [m.start() for m in _LINE.finditer(was) if m[0]]
    first, last = bisect_left(starts, at), bisect_left(starts, at + length)
    lead = was[at : starts[first]] if first < last else ""  # the line before had no end
    before, now = _Text(since(was) if since else was), _Text(text)
    ours = [line for n in range(first, last) if (line := before.boxed.get(n)) and line.alone]
    same = _same_lines(before.lines, now.lines)
    kept = set(same.values())
    # one that lines of the text went under, as they were so far in, is more than was put there
    whole = (line for line in ours if line.end <= last)
    gone = [there for line in whole if (there := _still(line, now, same, kept)) is not None]
    stay = len(ours) - len(gone)
    if gone and not stay and (out := _cut(before, now, same, first, last, lead)) is not None:
        return Taken(out, len(gone), 0)
    lines = {n for line in gone for n in range(line.start, line.end)}
    return Taken(now.without(lines) if lines else text, len(gone), stay)


def _same_lines(old: Sequence[str], new: Sequence[str]) -> dict[int, int]:
    """Which line of `new` each of `old` is, for those that did not change."""
    a, b = ("".join(f"{line}\n" for line in lines) for lines in (old, new))
    same: dict[int, int] = {}
    at = to = 0
    for m in _HUNK.finditer(text_diff(a, b, before="", after="", context=0).text):
        gone, came = int(m[2] or 1), int(m[4] or 1)
        start = int(m[1]) - (gone > 0)
        same.update(zip(range(at, start), range(to, to + start - at), strict=True))
        at, to = start + gone, int(m[3]) - (came > 0) + came
    same.update(zip(range(at, len(old)), range(to, len(new)), strict=True))
    return same


def _still(line: _Line, now: _Text, same: dict[int, int], kept: Collection[int]) -> _Line | None:
    """The line in the text `now`, when it is as it was put there. Not when one beside it that is
    new says the same: which of them was typed or ticked by hand, nobody can tell."""
    start = same.get(line.start)
    if start is None:
        return None
    many = line.end - line.start
    if any(same.get(line.start + n) != start + n for n in range(many)):
        return None
    there = now.boxed.get(start)
    if there is None or there.ticked or not there.alone or there.end != start + many:
        return None  # it is more now than it was, or something else
    for beside in (range(start - 1, -1, -1), range(there.end, len(now.lines))):
        for n in beside:
            if n in kept:
                break
            if (other := now.boxed.get(n)) is not None and other.words == line.words:
                return None
    return there


def _cut(
    before: _Text, now: _Text, same: dict[int, int], first: int, last: int, lead: str
) -> str | None:
    """The text without all that was added, blank lines too, as far as it is there in one piece."""
    start = same.get(first)
    if start is None or any(same.get(n) != start + n - first for n in range(first, last)):
        return None
    here, end = now.starts[start], start + last - first - 1
    closed = before.ends[last - 1]
    to = now.starts[end] + len(now.lines[end]) + (len(now.ends[end]) if closed else 0)
    if (closed and not now.ends[end]) or now.text[here - len(lead) : here] != lead:
        return None
    return now.text[: here - len(lead)] + now.text[to:]


# -- a tick --------------------------------------------------------------------------------------


def tick(text: str, number: int, key: str | None = None) -> Ticked | None:
    """`text` with its checklist line `number` ticked. With a `key`, the line that has it, wherever
    it stands by now: when several have it, the one of that number. None when there is no such
    line."""
    read = _Text(text)
    line = read.boxed.get(number - 1)
    if key is not None and (line is None or read.key(line) != key):
        same = [one for one in read.boxed.values() if read.key(one) == key]
        line = same[0] if len(same) == 1 else None
    if line is None:
        return None
    return Ticked(_with(read, line, TICK), _box(line), line.start + 1, line.ticked)


def tick_too(text: str, ticked: str, at: int) -> str:
    """Another text with the line ticked that was ticked in `ticked`, at `at`, when it has it."""
    before = ticked[:at] + _NO_TICK + ticked[at + 1 :]
    now = _Text(text)
    line, _ = _same_line(_Text(before), now, at)
    return text if line is None or line.ticked else _with(now, line, TICK)


def untick(text: str, was: str, at: int, since: Callable[[str], str] | None = None) -> Taken:
    """`text` without the tick that was put at `at` when it was `was`, as `take_out` has it."""
    starts = [m.start() for m in _LINE.finditer(was) if m[0]]
    before, now = _Text(since(was) if since else was), _Text(text)
    line, is_sure = _same_line(before, now, before.starts[bisect_right(starts, at) - 1])
    if line is None or not line.ticked or not is_sure:
        return Taken(text, 0, 1, is_sure=is_sure)
    return Taken(_with(now, line, _NO_TICK), 1, 0)


def tick_all(text: str, key: str) -> tuple[str, str] | None:
    """`text` with the line of this `key` (`Unticked.key`) ticked: every one of it that is not, as
    the same line said twice is one. And which those were, for `untick_all`: what they say, their
    places among all that say it, and how many those are. None when there is none to tick."""
    found = _said_by(text)
    says = next((says for line, says in found if line.whole.hex() == key), None)
    same = [line for line, its in found if its == says]
    places = [n for n, line in enumerate(same) if not line.ticked and line.whole.hex() == key]
    if not places:
        return None
    which = f"{says} {','.join(map(str, places))} {len(same)}"
    return _boxed(text, [same[n] for n in places], TICK), which


def tick_all_too(text: str, which: str) -> str:
    """Another `text` with those lines ticked that `tick_all` ticked: every one that says it, when
    there are more or fewer of them there."""
    same, ticked = _those(text, which)
    return _boxed(text, same if ticked is None else ticked, TICK)


def untick_all(text: str, which: str) -> str | None:
    """`text` with those lines not ticked any more that `tick_all` ticked, and no other that says
    the same. None when that can't be said: there are more or fewer of them by now, or one of
    those is not ticked."""
    _, ticked = _those(text, which)
    if ticked is None or not all(line.ticked for line in ticked):
        return None
    return _boxed(text, ticked, _NO_TICK)


def _those(text: str, which: str) -> tuple[list[_Line], list[_Line] | None]:
    """The lines of a text that say what `tick_all` ticked, and those of them that it ticked: None
    when that can't be said, as there are more or fewer."""
    says, places, many = which.split(" ")
    same = [line for line, its in _said_by(text) if its == says]
    return same, [same[int(n)] for n in places.split(",")] if len(same) == int(many) else None


def _said_by(text: str) -> list[tuple[_Line, str]]:
    """Each checklist line of a text, in order, with its key."""
    read = _Text(text)
    return [(line, read.key(line)) for line in read.boxed.values()]


def _boxed(text: str, lines: Iterable[_Line], holds: str) -> str:
    letters = list(text)
    for line in lines:
        letters[_box(line)] = holds
    return "".join(letters)


def _same_line(before: _Text, now: _Text, at: int) -> tuple[_Line | None, bool]:
    """The checklist line of `now` that is the one at `at` in `before`, when nothing in it changed
    but what is ticked; and whether that is sure. Of several that say the same it is the one at the
    same place among them, between two lines that are there once and stayed: sure while there are
    as many."""
    old, new, n = before.bare.lines, now.bare.lines, bisect_right(before.starts, at) - 1
    same = _same_lines(old, new)
    was_between, is_between = _between(old, new, same, n)
    alike = [m for m in was_between if old[m] == old[n]]
    there = [m for m in is_between if new[m] == old[n]]
    is_sure = not there or len(there) == len(alike)
    line = there[alike.index(n)] if there and is_sure else same.get(n)
    return None if line is None else now.boxed.get(line), is_sure


def _between(
    old: Sequence[str], new: Sequence[str], same: dict[int, int], n: int
) -> tuple[range, range]:
    """The lines around line `n` of `old`, and those of `new` in their place: between the nearest
    two that each text has once, and that stayed."""
    were, are = Counter(old), Counter(new)
    stayed = [m for m in same if were[old[m]] == 1 == are[old[m]]]
    first = max((m for m in stayed if m < n), default=-1)
    last = min((m for m in stayed if m > n), default=len(old))
    return range(first + 1, last), range(same.get(first, -1) + 1, same.get(last, len(new)))


def _line_now(before: _Text, now: _Text, at: int) -> _Line | None:
    """The checklist line of `now` that is the one at `at` in `before`, whatever was typed since;
    None when it is gone, or nobody can tell which it is. It is known when nothing but its box
    changed; when no other line of the text did; when it says the same elsewhere, and each text
    has it once; and else as the one in its place that was typed on in (`_typed_on`).
    `plain_words.same_place` answers the same of words in any line, letter for letter: no tick may
    hide a line there, and none is found by how it begins."""
    line, is_sure = _same_line(before, now, at)
    if line is not None and is_sure:
        return line
    old, new, n = before.bare.lines, now.bare.lines, bisect_right(before.starts, at) - 1
    if len(old) == len(new) and sum(a != b for a, b in zip(old, new, strict=True)) <= 1:
        return now.boxed.get(n)
    if old.count(old[n]) == 1 == new.count(old[n]):
        return now.boxed.get(new.index(old[n]))
    there = _typed_on(before, now, n)
    return None if there is None else now.boxed.get(there)


def _typed_on(before: _Text, now: _Text, n: int) -> int | None:
    """The line in the place of line `n` whose words begin as that one's: of several the one at the
    same place among them, while there are as many as there were."""
    if n not in before.boxed:
        return None
    old, new = before.bare.lines, now.bare.lines
    was_between, is_between = _between(old, new, _same_lines(old, new), n)
    words = _in_words(before, n)
    were = [m for m in was_between if _in_words(before, m).startswith(words)]
    there = [m for m in is_between if _in_words(now, m).startswith(words)]
    return there[were.index(n)] if len(were) == len(there) else None


def _says(read: _Text, n: int) -> str:
    """What a checklist line says; nothing for any other."""
    line = read.boxed.get(n)
    return "" if line is None else read.lines[n][line.says :].rstrip()


def _in_words(read: _Text, n: int) -> str:
    """The same, when words of it may have been made a link since."""
    return in_words(_says(read, n))


def _box(line: _Line) -> int:
    return line.point.text + 1


def _with(read: _Text, line: _Line, holds: str) -> str:
    if line.ticked == (holds == TICK):
        return read.text
    at = _box(line)
    return read.text[:at] + holds + read.text[at + 1 :]


# -- behind the words of a line -------------------------------------------------------------------


@dataclass(frozen=True)
class Boxed:
    """A checklist line by itself: its number, what it says and where in the text that starts and
    ends; and what else it says, its other paragraphs and the plain points under it (`more`)."""

    line: int
    says: str
    start: int
    end: int
    ticked: bool
    more: str


def boxed_lines(text: str) -> list[Boxed]:
    """The checklist lines of a text that say something, in order."""
    read, found = _Text(text), []
    for at, line in read.boxed.items():
        says = _says(read, at)
        if not line.words:
            continue
        _, _, more = read.chunk(line, ()).partition("\n")
        start = read.starts[at] + line.says
        found.append(
            Boxed(
                line=at + 1, says=says, start=start, end=start + len(says), ticked=line.ticked,
                more="\n".join(_outdent(one, _INSIDE) for one in more.split("\n")).strip("\n"),
            )
        )  # fmt: skip
    return found


def put_behind(text: str, was: str, at: int, added: str) -> Put | None:
    """`text` with `added`, a blank and a link, behind the words of its checklist line that is the
    one at `at` in `was` (`_line_now`), as they are by now. Nothing is `added` when the line has
    that link. None when that line is not known or says nothing any more, and when it would be no
    link there, or another link of the text not what it was (`is_one_more`)."""
    now = _Text(text)
    line = _line_now(_Text(was), now, at)
    if line is None or not line.words:
        return None
    typed = now.lines[line.start]
    says = typed.rstrip()
    # one blank at its end is somebody's who types on: their next word stands before the link. More
    # of them end a line in Markdown, and still do behind it
    end = now.starts[line.start] + len(typed if len(typed) - len(says) == 1 else says)
    if added.strip() in typed:
        return Put(text, end, "")
    put = Put(text[:end] + added + text[end:], end, added)
    return put if is_one_more(text, put.text, end + len(" "), len(added)) else None


def take_from_behind(
    text: str, was: str, at: int, length: int, since: Callable[[str], str] | None = None
) -> Taken:
    """`text` without what was put behind a line when it was `was`, at `at`: out of that line
    (`_line_now`), or the only one that has it and begins as that one did. A link by the same name
    that its owner typed stays, and so does this one when it isn't known which it is, when it is in
    code by now, or when another link would come of the rest (`is_one_more`): `stay` says whether
    there is one."""
    added, before = was[at : at + length], _Text(was[:at] + was[at + length :])
    n = bisect_right(before.starts, at) - 1
    if since is not None:  # the line is changed by it as the link is, and not a line more or less
        added, before = since(added), _Text(since(before.text))
    now, without = _Text(text), _Text("".join(text.split(added)))  # the same lines in both
    places = [m.start() for m in re.finditer(re.escape(added), text)]
    rows = [bisect_right(now.starts, one) - 1 for one in places]
    line = _line_now(before, without, before.starts[n])
    its = None if line is None else line.start
    if (
        its is None
        and len(rows) == 1
        and _in_words(without, rows[0]).startswith(_in_words(before, n))
    ):
        its = rows[0] if rows[0] in without.boxed else None
    if is_out := rows.count(its) == 1:
        here = places[rows.index(its)]
        out = text[:here] + text[here + len(added) :]
        if is_out := is_one_more(out, text, here + len(" "), len(added)):
            text = out
    target = added[len(" [[") :].rpartition("|")[0]
    stays = any(f"{one.target}|".startswith(f"{target}|") for one in mentions_in(text))
    return Taken(text, int(is_out), int(stays))


def is_behind(added: str) -> bool:
    return added.startswith(" [[")


# -- an entry of the day's log -------------------------------------------------------------------


def are_lines(added: str) -> bool:
    """Whether what was put into a text is checklist lines (`put_in`), and no entry of the log
    (`put_entry`) or tick."""
    return added.lstrip("\r\n").startswith(_MARK)


def is_tick(added: str) -> bool:
    return added == TICK


def is_entry(added: str) -> bool:
    return not (are_lines(added) or is_tick(added) or is_behind(added))


def put_entry(text: str, entry: str) -> Put:
    """`text` with an entry, a point of a list (`- 14:32 Called Anna`), at the end of its log. A
    text whose log was renamed or taken out gets a new one at its end."""
    read, lines = _Text(text), entry.split("\n")
    puts = [read.put(lines, read.last_of(log, end)) for log, end in read.sections(LOG)][:1]
    last = len(read.lines) - 1
    while last >= 0 and read.blank(last):
        last -= 1
    apart = [""] if last >= 0 and read.listed[last] else []
    puts.append(read.put([*apart, "## Log", "", *lines], last))
    for put in puts:
        if _entry_in(_Text(put.text), put.at, len(lines)) is not None:
            return put
    return read.put(["## Log", "", *lines], -1)  # code that nothing closes would swallow it


def _entry_in(read: _Text, at: int, many: int) -> int | None:
    """The line where the entry of `many` lines starts that was put into a text at `at`; None when
    it is no point of its own there."""
    first = bisect_left(read.starts, at)
    for point in read.points:
        if point.under is None and point.line >= first:
            return point.line if point.end == point.line + many else None
    return None


def take_entry_out(
    text: str, was: str, at: int, length: int, since: Callable[[str], str] | None = None
) -> Taken:
    """`text` without the entry that was put into it when it was `was`, as `take_out` has it. The
    log that was begun for it goes too, unless something else is in it by now."""
    starts = [m.start() for m in _LINE.finditer(was) if m[0]]
    first, last = bisect_left(starts, at), bisect_left(starts, at + length)
    lead = was[at : starts[first]] if first < last else ""
    before, now = _Text(since(was) if since else was), _Text(text)
    kept = Taken(text, 0, 1)
    its = [p for p in before.points if p.under is None and first <= p.line < last]
    if not its:
        return kept
    start, end = its[0].line, its[0].end
    same = _same_lines(before.lines, now.lines)
    here = same.get(start)
    if here is None or any(same.get(n) != here + n - start for n in range(start, end)):
        return kept
    if not any(p.under is None and p.line == here and p.end == here + end - start
               for p in now.points):  # fmt: skip
        return kept  # more was written under it
    if start - first <= 1 or _alone(now, here + end - start):
        out = _cut(before, now, same, first, last, lead)
        if out is not None:
            return Taken(out, 1, 0)
    return Taken(now.without(range(here, here + end - start)), 1, 0)


def _alone(read: _Text, after: int) -> bool:
    """Whether nothing follows in a section after line `after`: its end, or the next heading."""
    while after < len(read.lines) and read.blank(after):
        after += 1
    return after == len(read.lines) or any(one.line == after for one in read.headings)
