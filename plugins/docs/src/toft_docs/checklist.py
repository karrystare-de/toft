"""The checklist lines of a Markdown text (`- [ ] Check the slot`): which are not ticked yet
(`unticked`), those that were picked, to go into another text (`picked`, `put_in`), and out of it
again (`take_out`).

**A line** is a point of a list, `-`, `*`, `+` or numbered, that starts with a box and says
something. What stands in code, in a quote or in a comment is none. What belongs to a line goes
where it goes: its other paragraphs, and the plain points under it. A checklist line under it is one
of its own: it goes along when it is picked too, and alone when only it is.

**Two are the same** when they say the same words, in any case, under the same ones; a line that
stands alone in a text is the same as any with its words. So a line is given once, and never when
the other text has it, ticked or not.

Each text is read once, line by line, so the time grows with its length alone."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from toft.core.markdown import Code, code_in

PLAN = "plan"
_MARK = "- [ ] "
_INSIDE = 2  # the column of what is in a point that starts with `- `
_LINE = re.compile(r"([^\r\n]*)(\r\n|\r|\n|\Z)")
_POINT = re.compile(r"([-+*]|[0-9]{1,9}[.)])([ \t]+)(?=[^ \t])")
_BOX = re.compile(r"\[([ xX])\](?:[ \t]+|\Z)")
_RULE = re.compile(r"(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})\Z")
_HEADING = re.compile(r"(#{1,6})(?:[ \t](.*))?\Z")
_UNDERLINE = re.compile(r"(=+|-+)[ \t]*\Z")
# what ends the paragraph before it, with no blank line between
_STARTS = re.compile(r"(?:[-+*]|[0-9]{1,9}[.)])(?:[ \t]|\Z)|#{1,6}(?:[ \t]|\Z)|>|```|~~~|<!--")
_NO_PARAGRAPH = (">", "```", "~~~", "<!--")


@dataclass(frozen=True)
class Unticked:
    """A line that is not ticked: its number in the text, from 1 up, what it says, and the number
    of the one it stands under, when that is one of them too."""

    line: int
    text: str
    under: int | None


@dataclass(frozen=True)
class Put:
    """A text with lines put into it: `added`, which starts at `at`. Empty: it had them all."""

    text: str
    at: int
    added: str


@dataclass(eq=False)
class _Point:
    """A point of a list, from line `start` until line `end`, the first that is not of it. What is
    in it is from column `inside` on, and what it says from `says` in its line. `ticked` is None
    for one with no box, and `above` the checklist line it is under."""

    start: int
    inside: int
    says: int
    ticked: bool | None
    above: _Point | None
    words: tuple[str, ...] = ()
    end: int = 0


@dataclass(frozen=True)
class _Heading:
    """A heading, from line `start` to line `end`: `## Plan`, or a paragraph with a line of `=` or
    `-` under it."""

    start: int
    end: int
    level: int
    title: str


class _Text:
    """A text, read: its lines, how each ends and where it starts, which of them are in a list,
    its checklist lines, in order, and its headings."""

    def __init__(self, text: str) -> None:
        found = [m for m in _LINE.finditer(text) if m[0]]
        self.text = text
        self.lines = [m[1] for m in found]
        self.ends = [m[2] for m in found]
        self.starts = [m.start() for m in found]
        self.eol = (self.ends and self.ends[0]) or "\n"
        self.ended = not found or bool(self.ends[-1])
        self.in_list = [False] * len(found)
        self.points: list[_Point] = []
        self.headings: list[_Heading] = []
        self._within: list[_Point] = []  # the points a line is in, the outer one first
        self._insides: list[int] = []  # the column each of those has
        self._last = -1  # the last line that isn't blank
        self._began = 0  # the line that the paragraph began with
        self._read()

    def blank(self, at: int) -> bool:
        return not self.lines[at].strip(" \t")

    # -- reading -------------------------------------------------------------------------------

    def _read(self) -> None:
        code = code_in(self.text)
        paragraph = False  # whether the paragraph of the line before may go on
        comment: int | None = None  # the column of the box that a comment goes on in
        for at, line in enumerate(self.lines):
            bare = line.lstrip(" \t")
            if not bare:
                paragraph = False
                continue
            first = len(line) - len(bare)
            column = _columns(line[:first])
            if comment is not None and column >= comment:
                comment = None if "-->" in bare else comment
            elif code.has(self.starts[at] + first) and not _is_span(bare):
                paragraph, comment = False, None
                self._close(column)
            elif paragraph and not self._breaks(bare, column):
                paragraph = not self._underlines(at, bare)
            else:
                self._close(column)
                paragraph = self._begin(at, first, column, code)
                goes_on = bare.startswith("<!--") and "-->" not in bare
                comment = (self._insides[-1] if self._insides else 0) if goes_on else None
            self._last = at
            self.in_list[at] = bool(self._within)
        self._close(-1)
        self.boxed = {p.start: p for p in self.points}

    def _close(self, column: int) -> None:
        """End the points that a line in `column` is not in."""
        while self._insides and column < self._insides[-1]:
            self._insides.pop()
            self._within.pop().end = self._last + 1

    def _breaks(self, bare: str, column: int) -> bool:
        """Whether a line starts something else than more of the paragraph before it."""
        inner = bisect_right(self._insides, column)  # how many of the points it can be in
        if column - (self._insides[inner - 1] if inner else 0) >= 4:
            return False
        if _UNDERLINE.match(bare):  # under a point's text, but not in it: `---` is a rule there
            return inner < len(self._insides) and _RULE.match(bare) is not None
        return _STARTS.match(bare) is not None or _RULE.match(bare) is not None

    def _underlines(self, at: int, bare: str) -> bool:
        """Whether a line makes a heading of the paragraph it goes on with."""
        if not (m := _UNDERLINE.match(bare)):
            return False
        if not self._within:
            start = self._began
            title = _title(" ".join(self.lines[start:at]))
            self.headings.append(_Heading(start, at, 1 if m[1][0] == "=" else 2, title))
        return True

    def _begin(self, at: int, first: int, column: int, code: Code) -> bool:
        """Begin what a line starts at its character `first`; whether that is a paragraph."""
        bare, self._began = self.lines[at][first:], at
        if _RULE.match(bare):
            return False
        if m := _HEADING.match(bare):
            if not self._within:
                self.headings.append(_Heading(at, at, len(m[1]), _title(_unclosed(m[2] or ""))))
            return False
        if not (m := _POINT.match(bare)):
            return not bare.startswith(_NO_PARAGRAPH)
        mark = column + len(m[1])
        gap = _columns(m[2], mark) - mark
        is_code = code.has(self.starts[at] + first + m.end())
        box = None if is_code else _BOX.match(bare, m.end())
        outer = self._within[-1] if self._within else None
        above = outer if outer is None or outer.ticked is not None else outer.above
        point = _Point(
            start=at,
            inside=mark + (gap if gap <= 4 else 1),
            says=first + (box or m).end(),
            ticked=None if box is None else box[1] != " ",
            above=above,
        )
        if box is not None:
            point.words = (() if above is None else above.words) + (_words(bare[box.end() :]),)
            self.points.append(point)
        self._within.append(point)
        self._insides.append(point.inside)
        return True

    # -- what is done with it --------------------------------------------------------------------

    def chunk(self, point: _Point, chosen: Collection[_Point]) -> str:
        """The lines of a point that stands alone from now on, with what goes along."""
        shift = point.inside - _INSIDE
        lines, at = [_MARK + self.lines[point.start][point.says :]], point.start + 1
        while at < point.end:
            under = self.boxed.get(at)
            if under is not None and under not in chosen:
                at = under.end
                continue
            lines.append(_outdent(self.lines[at], shift))
            at += 1
        return "\n".join(lines).rstrip("\n \t")

    def plan(self) -> list[int]:
        """The lines that something may be put after, the best first: the last one of the plan, and
        its heading; the text's title, when it has no plan; the top (-1), and the end."""
        for n, plan in enumerate(self.headings):
            if plan.title == PLAN:
                after = (h.start for h in self.headings[n + 1 :] if h.level <= plan.level)
                last = next(after, len(self.lines)) - 1
                while last > plan.end and self.blank(last):
                    last -= 1
                return [last, plan.end, -1, len(self.lines) - 1]
        for title in self.headings[:1]:  # the text's own, when nothing is before it
            if title.level == 1 and all(map(self.blank, range(title.start))):
                return [title.end, -1, len(self.lines) - 1]
        return [-1, len(self.lines) - 1]

    def put(self, lines: Sequence[str], after: int) -> Put:
        """The text with `lines` after line `after`, a blank one between when it is in no list."""
        there = after + 1 < len(self.lines)
        listed = after >= 0 and self.in_list[after]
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


def _is_span(bare: str) -> bool:
    """Whether a line that starts with code starts with a code span in a paragraph."""
    return bare[0] == "`" and not bare.startswith("```")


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


def _words(text: str) -> str:
    return " ".join(text.casefold().split())


def _unclosed(title: str) -> str:
    """What a heading says, without the marks that may close it (`## Plan ##`)."""
    bare = title.rstrip(" \t").rstrip("#")
    return bare if not bare or bare[-1] in " \t" else title


def _title(text: str) -> str:
    return _words(text).rstrip(": ")


def unticked(text: str, but: str = "") -> list[Unticked]:
    """The lines of `text` that are not ticked, in order, but for those that `but` has."""
    read = _Text(text)
    seen = {p.words for p in _Text(but).points}
    given: set[_Point] = set()
    found = []
    for p in read.points:
        if p.ticked or not p.words[-1] or p.words in seen or p.words[-1:] in seen:
            continue
        seen.add(p.words)
        given.add(p)
        under = p.above.start + 1 if p.above in given and p.above is not None else None
        found.append(Unticked(p.start + 1, read.lines[p.start][p.says :].strip(), under))
    return found


def picked(text: str, lines: Iterable[int]) -> list[str]:
    """The lines of `text` with these numbers, each with what goes along with it, as they are put
    into another text: one that stands under none of them stands alone."""
    read, numbers = _Text(text), set(lines)
    chosen = {p for p in read.points if p.start + 1 in numbers}
    return [read.chunk(p, chosen) for p in read.points if p in chosen and p.above not in chosen]


def put_in(text: str, chunks: Iterable[str]) -> Put:
    """`text` with `chunks` (`picked`) at the end of its plan, or at its top when it has none; but
    for those it has already."""
    read = _Text(text)
    there = {p.words for p in read.points}
    new = [c for c in chunks if _alone(c) not in there]
    if not new:
        return Put(text, 0, "")
    lines = "\n".join(new).split("\n")
    for after in read.plan():
        put = read.put(lines, after)
        # not in code that nothing closes, nor before lines so far in that they would go under them
        if not take_out(put.text, put.at, put.added)[2]:
            return put
    return read.put(lines, -1)


def _alone(chunk: str) -> tuple[str, ...]:
    """The words of a chunk's own line, as those of one that stands alone."""
    return (_words(chunk.split("\n", 1)[0][len(_MARK) :]),)


def take_out(text: str, at: int, added: str) -> tuple[str, int, int]:
    """`text` without the lines that were put into it (`Put.at`, `Put.added`): it, how many went,
    and how many stay, as they were changed since."""
    read, chunks = _Text(text), chunks_of(added)
    firsts = {c.split("\n", 1)[0] for c in chunks}
    whole: dict[str, list[_Point]] = {}
    for p in reversed(read.points):
        if read.lines[p.start] in firsts:
            whole.setdefault("\n".join(read.lines[p.start : p.end]), []).append(p)
    found = [whole[c].pop() for c in chunks if whole.get(c)]
    left = len(chunks) - len(found)
    end = at + len(added)
    if not left and text[at:end] == added and (added[-1:] in ("\r", "\n") or end == len(text)):
        return text[:at] + text[end:], len(found), 0
    return read.without({n for p in found for n in range(p.start, p.end)}), len(found), left


def chunks_of(added: str) -> list[str]:
    """The lines that were put into a text, as `picked` gave them."""
    chunks: list[list[str]] = []
    for m in _LINE.finditer(added):
        if m[1].startswith(_MARK):
            chunks.append([])
        if chunks and m[0]:
            chunks[-1].append(m[1])
    return ["\n".join(lines).rstrip("\n \t") for lines in chunks]
