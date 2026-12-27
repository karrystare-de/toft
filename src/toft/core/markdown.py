"""Which parts of a Markdown text are code (`code_in`): its code blocks, fenced or far in, and its
code spans. What stands there is shown as it is typed, so no `[[link]]` is one there
(`toft.core.mentions`). And where the points of its lists and its headings are, with the code
(`outline_of`).

**It reads a text as the console's editor does** (@lezer/markdown, with GitHub's tables): the same
blocks, line by line, and the same quirks. A fence may stand on a list point's own line, in a
quote, or in both, and it ends with what holds it. `console/tests/mentions.test.ts` and
`console/tests/outline.test.ts` have the two read the same random texts.

**Where the two may differ** a paragraph is `doubtful`: a tag, a web address or a link's destination
that holds a backtick itself, which decides where a code span starts. This reads none of those.

A block's inner lines are read once, with no look back, so the time grows with the text's length
alone."""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

_LINE = re.compile(r"([^\r\n]*)(?:\r\n|\r|\n|\Z)")
# with none of these no part of a text is code: a tab or four blanks may start a block far in
_MAY_HOLD_CODE = re.compile(r"`|~~~|\t| {4}")
_BLANKS = re.compile(r"[ \t]*")
_MARK = r"[!-/:-@\[-`{-~]"  # what a backslash takes its meaning from
_TICKS = re.compile(rf"\\{_MARK}|`+")
_RUN = re.compile("`+")

_FENCE = re.compile(r"`{3,}(?=[^`]*\Z)|~{3,}")
_HEADING = re.compile(r"#{1,6}(?=[ \t]|\Z)")
_POINT = re.compile(r"[-+*](?=[ \t]|\Z)")
_NUMBER = re.compile(r"[0-9]{1,9}[.)](?=[ \t]|\Z)")
_UNDERLINE = re.compile(r"(?:-+|=+)[ \t]*\Z")
_NO_RULE = {mark: re.compile(rf"[^ \t{re.escape(mark)}]") for mark in "*-_"}

# HTML that is a block of its own: how it starts, and the line it ends with (or at, a blank one).
# `\s` is JavaScript's here, and a letter is one of a to z
_S = r"[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]"
_NOT_S = "[^" + _S[1:]
_BLANK_LINE = re.compile(r"[ \t]*\Z")
_BLOCK_TAGS = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|"
    "dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|"
    "head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|"
    "p|param|section|source|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul"
)
_ATTRIBUTE = rf"{_S}+[a-z:_][\w.-]*(?:{_S}*={_S}*(?:{_NOT_S[:-1]}\"'=<>`]+|'[^']*'|\"[^\"]*\"))?"
_IGNORE = re.ASCII | re.IGNORECASE
_HTML = (
    (rf"<(?:script|pre|style|textarea)(?:{_S}|>|\Z)", r"</(?:script|pre|style|textarea)>"),
    (r"<!--", r"-->"),
    (r"<\?", r"\?>"),
    (r"(?-i:<![A-Z])", r">"),
    (r"<!\[CDATA\[", r"\]\]>"),
    (rf"</?(?:{_BLOCK_TAGS})(?:{_S}|/?>|\Z)", None),
    (rf"(?:</[a-z][\w-]*{_S}*>|<[a-z][\w-]*(?:{_ATTRIBUTE})*{_S}*>){_S}*\Z", None),
)
_HTML_BLOCKS = [
    (re.compile(start, _IGNORE), None if end is None else re.compile(end, _IGNORE))
    for start, end in _HTML
]

type _Html = tuple[re.Pattern[str], re.Pattern[str] | None]

# the line of dashes under a table's first
_DASHES = re.compile(
    rf"(?:{_S}*>)*(?:{_S}*\|)?(?:{_S}*:?-+:?{_S}*\|)+(?:{_S}*:?-+:?{_S}*)?\Z", re.ASCII
)
_PIPE = re.compile(r"(?:[^|\\]|\\.)*\|", re.S)

# [label]: destination "title", which is shown nowhere
_LABEL_MAX = 1000
_LABEL = re.compile(r"\[(?=[^\]]*[^\] \t\n])((?:[^\[\]\\]|\\.)*)(\]|\[)?", re.S)
_CLOSES = {"'": re.compile(r"(?:[^'\\]|\\.)*'", re.S), '"': re.compile(r'(?:[^"\\]|\\.)*"', re.S),
           "(": re.compile(r"(?:[^)\\]|\\.)*\)", re.S)}  # fmt: skip

# what may take the backtick after it, so that no code span starts there: a tag that is not a plain
# one, a link's destination or title, and a reference's label
_MAY_TAKE_TICK = re.compile(
    r"<(?![^!?<>`\"'\s][^<>`\"']*>)(?=\S)|\]\((?![^()`]*\))|\]\[(?:[^\[\]`\\]|\\.)*`", re.S
)

_CLOSING = re.compile(r"(?:(?<=[ \t])|\A)#+\Z")  # the marks a heading may end with

type Span = tuple[int, int]


@dataclass(frozen=True)
class Code:
    """Where the code of a text is, in order, and where the paragraphs are whose code spans another
    reader may see elsewhere."""

    spans: list[Span] = field(default_factory=list)
    doubtful: list[Span] = field(default_factory=list)

    def has(self, at: int) -> bool:
        """Whether the character at `at` is code."""
        return _holds(self.spans, at)

    def is_doubtful(self, start: int, end: int) -> bool:
        """Whether what is from `start` to `end`, which starts in no code, may be some for another
        reader, or has a part of a code span in it that starts or ends elsewhere."""
        if _holds(self.doubtful, start):
            return True
        last = bisect_right(self.spans, (end - 1, end)) - 1  # the last that starts before the end
        return last >= 0 and self.spans[last][0] < end < self.spans[last][1]


def _holds(spans: list[Span], at: int) -> bool:
    last = bisect_right(spans, at, key=lambda span: span[0]) - 1
    return last >= 0 and at < spans[last][1]


def code_in(text: str) -> Code:
    """The code of a Markdown text."""
    if not _MAY_HOLD_CODE.search(text):
        return Code()
    return _Blocks(text).read()


@dataclass(frozen=True)
class Point:
    """A point of a list that stands in no quote: from its line `line` to `end`, the first that is
    not of it, counted from 0; blank ones at its end are not. `text` is where in the text what it
    says starts, and `inside` the column that starts in: what is in the point is as far in.
    `under`: the point it is in, by its place among the `points`."""

    line: int
    text: int
    inside: int
    under: int | None
    end: int = 0


@dataclass(frozen=True)
class Heading:
    """A heading that stands in no list and no quote, from its line `line` to `end`, the first that
    is not of it: `## Plan`, or a paragraph with a line of `=` or `-` under it. `title` is what it
    says, without its marks."""

    line: int
    end: int
    level: int
    title: str

    @property
    def name(self) -> str:
        """Its title as a name, however it is typed: in any case, with or without a colon."""
        return as_name(self.title).rstrip(": ")


def as_name(text: str) -> str:
    return " ".join(text.casefold().split())


@dataclass(frozen=True)
class Outline:
    """The points and the headings of a text, in order, its code (`code_in`), and where its blocks
    of HTML are, a comment too: no Markdown is read in them. A line ends with `\\n`, `\\r\\n` or
    `\\r`."""

    points: list[Point]
    headings: list[Heading]
    code: Code
    html: list[Span] = field(default_factory=list)


def outline_of(text: str) -> Outline:
    """Where the list points and the headings of a Markdown text are. What only looks like one, in
    code or in HTML, is none."""
    read = _Outlined(text)
    code = read.read()
    return Outline(read.points, read.headings, code, read.blocks)


def section_in(text: str, name: str) -> Heading | None:
    """The heading of the first section of that name, as toft finds one that it reads or writes in:
    of any level, in any case, and with or without a colon after it."""
    asked = as_name(name)
    return next((one for one in outline_of(text).headings if one.name == asked), None)


@dataclass(slots=True)
class _Box:
    """A block that holds others: a quote (`>`), a list (by its mark), or a point of one, which is
    `wide` columns in. `empty`: a point with nothing on its own line. `lists`: the kinds of
    list it is in, itself one."""

    kind: str
    mark: str = ""
    wide: int = 0
    empty: bool = False
    lists: str = ""


QUOTE, POINTS, NUMBERS, POINT = ">", "-", "1", "point"


class _Blocks:
    """One reading of a text. The line it is at: `line`, which starts at `at` in the text, its
    first character that no box has taken (`pos`, in column `indent`), and where the boxes it is
    in end (`base`, in column `base_indent`): `depth` of them go on in it."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.lines = _LINE.finditer(text)
        self.ahead: re.Match[str] | None = next(self.lines, None)
        self.boxes: list[_Box] = []
        self.code = Code()
        self.line, self.at, self.is_blank, self.is_over = "", 0, False, False
        self.pos = self.indent = self.base = self.base_indent = self.depth = 0
        self.columns: Sequence[int] = (0,)
        self.no_rule: dict[str, int] = {}
        self.next_line()

    def read(self) -> Code:
        while True:
            self.close()
            if self.pos < len(self.line):
                self.block()
            elif not self.next_line():
                return self.code

    def close(self) -> None:
        """End the boxes that don't go on in the line."""
        del self.boxes[self.depth :]

    # -- a line, and the boxes it goes on in ---------------------------------------------------

    def next_line(self) -> bool:
        """Go to the next line; False when there is none: the line is an empty one then."""
        if self.is_over or self.ahead is None:
            self.is_over = True
            self.line, self.at = "", len(self.text)
        else:
            self.line, self.at = self.ahead[1], self.ahead.start()
            self.ahead = next(self.lines, None)
        was_blank, self.is_blank = self.is_blank, not self.line.strip(" \t")
        if self.is_blank and was_blank and self.depth == len(self.boxes):
            self.pos = self.base = len(self.line)  # all that went on after the last one does again
            return not self.is_over
        self.columns = _columns(self.line)
        self.no_rule = {}
        self.pos = self.indent = self.base = self.base_indent = self.depth = 0
        self.skip_blanks(0)
        while self.depth < len(self.boxes) and self.goes_on(self.boxes[self.depth]):
            self.depth += 1
            if self.base > self.pos:
                self.skip_blanks(self.base)
        return not self.is_over

    def goes_on(self, box: _Box) -> bool:
        """Whether the line is still in `box`: what it takes of the line is taken then."""
        here = self.line[self.pos : self.pos + 1]
        if box.kind == QUOTE:
            if here != ">":
                return False
            blank = self.line[self.pos + 1 : self.pos + 2] in _TAKEN
            self.move_base(self.pos + (2 if blank else 1))
            return True
        if box.kind == POINT:
            if not here:
                if box.empty:
                    return False
            elif self.indent < self.base_indent + box.wide:
                return False
            else:
                box.empty = False
            self.move_base_to_column(self.base_indent + box.wide)
            return True
        if not here:
            return True
        inner = self.boxes[self.depth + 1] if self.depth + 1 < len(self.boxes) else None
        if inner is not None and self.indent >= inner.wide + self.base_indent:
            return True
        return self.indent < self.base_indent + 4 and self.starts_point(box.kind) == box.mark

    def starts_point(self, kind: str, *, breaking: bool = False) -> str | None:
        """The mark of the list (of points or of numbers) that a point starts here for; None when
        none does. `breaking`: a paragraph, which only some end."""
        found = (_NUMBER if kind == NUMBERS else _POINT).match(self.line, self.pos)
        if found is None or (kind == POINTS and not breaking and self.is_rule()):
            return None
        if breaking and not (self.boxes and kind in self.boxes[-1].lists):
            if self.blanks_from(found.end()) == len(self.line):
                return None
            if kind == NUMBERS and found[0][:-1] != "1":
                return None
        return found[0][-1]

    def skip_blanks(self, start: int) -> None:
        self.pos = self.blanks_from(start)
        self.indent = self.columns[self.pos]

    def blanks_from(self, start: int) -> int:
        found = _BLANKS.match(self.line, start)
        return found.end() if found is not None else len(self.line)

    def move_base(self, to: int) -> None:
        self.base, self.base_indent = to, self.columns[to]

    def move_base_to_column(self, column: int) -> None:
        self.base, self.base_indent = bisect_left(self.columns, column, hi=len(self.line)), column

    # -- the block that starts here ------------------------------------------------------------

    def block(self) -> None:
        """Read the block that starts here, and the boxes around it that do."""
        while True:
            if self.indent >= self.base_indent + 4:
                return self.far_in()  # in a box just opened, with nothing but blanks too
            if self.pos == len(self.line):
                self.next_line()
                return None
            here = self.line[self.pos]
            if (fence := self.fence()) is not None:
                return self.fenced(fence)
            if here == ">":
                self.open(_Box(QUOTE))
                self.move_base(self.pos + (2 if self.line.startswith(" ", self.pos + 1) else 1))
            elif self.is_rule():
                self.next_line()
                return None
            elif (kind := self.point()) is not None:
                self.open_point(kind)
            elif here == "#" and (marks := _HEADING.match(self.line, self.pos)) is not None:
                part = (self.at + marks.end(), self.at + len(self.line))
                return self.heading(len(marks[0]), [part])
            elif here == "<" and (html := self.html()) is not None:
                return self.pass_html(html[1])
            else:
                return self.paragraph()
            if self.base > self.pos:
                self.skip_blanks(self.base)

    def open(self, box: _Box) -> None:
        around = self.boxes[-1].lists if self.boxes else ""
        more = box.kind in (POINTS, NUMBERS) and box.kind not in around
        box.lists = around + box.kind if more else around
        self.boxes.append(box)
        self.depth += 1

    def point(self) -> str | None:
        """The kind of list a point starts here for."""
        for kind in (POINTS, NUMBERS):
            if self.starts_point(kind) is not None:
                return kind
        return None

    def open_point(self, kind: str) -> None:
        found = (_NUMBER if kind == NUMBERS else _POINT).match(self.line, self.pos)
        assert found is not None  # `point` said so
        if not self.boxes or self.boxes[-1].kind != kind:
            self.open(_Box(kind, mark=found[0][-1]))
        after = self.columns[found.end()]
        end = self.blanks_from(found.end())
        inner = self.columns[end]
        if inner >= after + 5 or end == len(self.line):
            inner = after + 1
        box = _Box(POINT, wide=inner - self.base_indent)
        self.move_base_to_column(inner)
        box.empty = self.base == len(self.line)
        self.open(box)

    def is_rule(self) -> bool:
        """Whether the line is a rule across the page: three of a mark, and only blanks between."""
        mark = self.line[self.pos : self.pos + 1]
        if mark not in _NO_RULE or not mark:
            return False
        if self.no_rule.get(mark, -1) < self.pos:  # looked for once a line, however many points
            other = _NO_RULE[mark].search(self.line, self.pos)
            self.no_rule[mark] = len(self.line) if other is None else other.start()
        return self.no_rule[mark] == len(self.line) and self.line.count(mark, self.pos) >= 3

    def fence(self) -> str | None:
        found = _FENCE.match(self.line, self.pos) if self.line[self.pos] in "`~" else None
        return None if found is None else found[0]

    def far_in(self) -> None:
        """A block of code four columns in: to the first line that is not, but for blank ones."""
        column = self.base_indent + 4
        start, end = self.at + self.pos, self.at + len(self.line)
        while self.next_line() and self.depth >= len(self.boxes):
            if self.pos < len(self.line):
                if self.indent < column:
                    break
                end = self.at + len(self.line)
        self.code.spans.append((start, end))

    def fenced(self, fence: str) -> None:
        """A block of code to the fence that ends it, or to the end of what holds it."""
        start, end = self.at + self.pos, self.at + len(self.line)
        while self.next_line() and self.depth >= len(self.boxes):
            end = self.at + len(self.line)
            if (
                self.indent - self.base_indent < 4
                and self.line.startswith(fence, self.pos)
                and not self.line[self.pos :].rstrip(" \t").strip(fence[0])
            ):
                self.next_line()
                break
        self.code.spans.append((start, end))

    def html(self, *, breaking: bool = False) -> _Html | None:
        """How the HTML that starts here does, and how it ends."""
        for one in _HTML_BLOCKS[: -1 if breaking else None]:
            if one[0].match(self.line, self.pos):
                return one
        return None

    def pass_html(self, end: re.Pattern[str] | None) -> None:
        """HTML: no code, whatever is in it."""
        while not (_BLANK_LINE.match(self.line) if end is None else end.search(self.line)):
            if not self.next_line():
                return
            if self.depth < len(self.boxes):
                return
        if end is not None:
            self.next_line()

    # -- a paragraph, a table, and what else is a text of several lines ------------------------

    def paragraph(self) -> None:
        begun = self.line[self.pos :]
        parts = [(self.at + self.pos, self.at + len(self.line))]
        reference = _Reference(begun) if begun[0] == "[" else None
        table = _PIPE.match(begun) is not None
        rows = 0  # of the table it is, its dashes one of them
        while self.next_line() and self.pos < len(self.line):
            if self.indent < self.base_indent + 4 and self.ends_paragraph(table=table):
                break
            here = self.line[self.pos :]
            if reference is not None and reference.is_done(here):
                return  # it was one, and this line starts something else
            if table and len(parts) == 1:
                rows = 1 if _dashes_under(begun, here) else 0
            if (
                not rows
                and self.depth >= len(self.boxes)
                and self.indent < self.base_indent + 4
                and _UNDERLINE.match(self.line, self.pos)
            ):
                return self.heading(1 if self.line[self.pos] == "=" else 2, parts)
            parts.append((self.at + self.base, self.at + len(self.line)))
        if reference is not None and reference.is_whole:
            return None
        if not rows:
            return self.leaf(parts)
        for start, end in (parts[0], *parts[2:]):
            if "`" in self.text[start:end]:
                for cell in _cells(self.text[start:end]):
                    self.leaf([(start + cell[0], start + cell[1])])
        return None

    def heading(self, level: int, parts: list[Span]) -> None:
        """A heading of this `level` (`_Outlined` keeps it): this line, or all the `parts` before
        it, which it underlines."""
        self.leaf(parts)
        self.next_line()

    def ends_paragraph(self, *, table: bool) -> bool:
        """Whether the line starts something else than more of the paragraph before it."""
        here = self.line[self.pos]
        if here == "#" and _HEADING.match(self.line, self.pos):
            return True
        if here == ">" or self.fence() is not None:
            return True
        if self.starts_point(POINTS, breaking=True) or self.starts_point(NUMBERS, breaking=True):
            return True
        if here in "*-_" and self.is_rule():
            underline = here == "-" and _UNDERLINE.match(self.line, self.pos)
            if not (underline and self.depth == len(self.boxes)):
                return True
        if here == "<" and self.html(breaking=True) is not None:
            return True
        if table or self.ahead is None or "|" not in self.line:
            return False
        if _PIPE.match(self.line, self.base) is None:
            return False
        under = self.ahead[1]
        return _DASHES.match(under) is not None and (
            len(_cells(self.line, self.base)) == len(_cells(under, self.base))
        )

    def leaf(self, parts: list[Span]) -> None:
        """Find the code spans of one paragraph, in the parts of its lines that no box took."""
        runs: dict[int, list[int]] = {}  # where each run of so many backticks starts
        some = 0
        for start, end in parts:
            for run in _RUN.finditer(self.text, start, end):
                runs.setdefault(len(run[0]), []).append(run.start())
                some += 1
        if some < 2:
            return
        spans: list[Span] = []
        doubtful = False
        past = parts[0][0]  # the end of the last one
        for start, end in parts:
            at = max(start, past)
            while (token := _TICKS.search(self.text, at, end)) is not None:
                at = token.end()
                if token[0][0] == "\\":
                    if token[0][1] == "`":  # those after it open nothing either
                        rest = _RUN.match(self.text, at, end)
                        at = at if rest is None else rest.end()
                    continue
                same = runs[len(token[0])]
                closing = bisect_right(same, token.start())
                if closing < len(same):
                    doubtful = doubtful or _may_take(self.text, past, token.start())
                    past = same[closing] + len(token[0])
                    spans.append((token.start(), past))
                    if past > end:
                        break
                    at = past
        self.code.spans.extend(spans)
        if doubtful:
            self.code.doubtful.append((parts[0][0], parts[-1][1]))


class _Outlined(_Blocks):
    """A reading that also notes the points, the headings and the HTML."""

    def __init__(self, text: str) -> None:
        self.points: list[Point] = []
        self.headings: list[Heading] = []
        self.blocks: list[Span] = []  # of HTML
        self.number, self.last = -1, -1  # of the line it is at, and the last one that isn't blank
        self.within: list[tuple[int | None, bool]] = []  # of each box: its point, and if it quotes
        super().__init__(text)

    def read(self) -> Code:
        code = super().read()
        self.depth = 0
        self.close()
        return code

    def next_line(self) -> bool:
        if not self.is_blank:
            self.last = self.number
        self.number += 1
        return super().next_line()

    def open(self, box: _Box) -> None:
        super().open(box)
        point, quoted = self.within[-1] if self.within else (None, False)
        self.within.append((point, quoted or box.kind == QUOTE))

    def open_point(self, kind: str) -> None:
        super().open_point(kind)
        under, quoted = self.within[-1]
        if not quoted:
            self.within[-1] = (len(self.points), False)
            says = self.at + self.blanks_from(self.base)
            self.points.append(Point(self.number, says, self.base_indent, under))

    def close(self) -> None:
        for n in range(len(self.boxes) - 1, self.depth - 1, -1):
            point, quoted = self.within.pop()
            if self.boxes[n].kind == POINT and point is not None and not quoted:
                self.points[point] = replace(self.points[point], end=self.last + 1)
        super().close()

    def pass_html(self, end: re.Pattern[str] | None) -> None:
        start = self.at + self.pos
        super().pass_html(end)
        self.blocks.append((start, self.at))

    def heading(self, level: int, parts: list[Span]) -> None:
        if not self.boxes:
            first = self.number if parts[0][0] >= self.at else self.number - len(parts)
            title = "\n".join(self.text[start:end].strip(" \t") for start, end in parts)
            if first == self.number:
                title = _CLOSING.sub("", title).rstrip(" \t")
            self.headings.append(Heading(first, self.number + 1, level, title))
        super().heading(level, parts)


def _columns(line: str) -> Sequence[int]:
    """The column of each character of a line, and of its end: a tab goes on to the next fourth."""
    if "\t" not in line:
        return range(len(line) + 1)
    columns = [0]
    for mark in line:
        columns.append(columns[-1] + (4 - columns[-1] % 4 if mark == "\t" else 1))
    return columns


def _may_take(text: str, start: int, tick: int) -> bool:
    """Whether something from `start` on may take the backtick at `tick`."""
    if _MAY_TAKE_TICK.search(text, start, tick + 1):
        return True
    word = max(text.rfind(blank, start, tick) for blank in " \t\n\r<")  # an address has none
    return re.search(r"www\.|://", text[max(word, start) : tick]) is not None


_TAKEN = (" ", "\t")  # what a quote's mark takes with it


def _cells(row: str, start: int = 0) -> list[Span]:
    """Where the cells of a table's row are, without the blanks around them."""
    cells: list[Span] = []
    first = True
    begun = ended = -1
    escaped = False
    for i in range(start, len(row)):
        mark = row[i]
        if mark == "|" and not escaped:
            if begun >= 0 or not first:
                cells.append((max(begun, 0), max(ended, 0)))
            first, begun, ended = False, -1, -1
        elif escaped or mark not in " \t":
            begun = i if begun < 0 else begun
            ended = i + 1
        escaped = not escaped and mark == "\\"
    if begun >= 0:
        cells.append((begun, ended))
    return cells


def _dashes_under(head: str, line: str) -> bool:
    if line[0] not in "-:|" or _DASHES.match(line) is None:
        return False
    return len(_cells(head)) == len(_cells(line))


class _Reference:
    """Whether a paragraph is a link's reference (`[label]: destination "title"`), told line by
    line: the first that is no part of it starts something else."""

    def __init__(self, line: str) -> None:
        self.held = line  # what is not read yet
        self.stage = "label"
        self.title = ""  # what opened the title that is not closed yet
        self.rest_is_blank = False  # of the line its last part ends in
        self.look()

    @property
    def is_whole(self) -> bool:
        """Whether all there was of the paragraph is a reference."""
        return self.stage in ("link", "titled") and self.rest_is_blank

    def is_done(self, line: str) -> bool:
        """Whether it was one before `line`, which is no more of it."""
        if self.stage == "none":
            return False
        if self.stage == "titled":
            return True
        if self.stage == "link" and not self.title:
            assert self.rest_is_blank  # else it is `none`
            return not self.takes_title(line)
        if self.title:
            self.close(line)
            return False
        self.held += "\n" + line
        self.look()
        return False

    def look(self) -> None:
        if self.stage == "label":
            found = _LABEL.match(self.held[: _LABEL_MAX + 1])
            if found is None or found[2] is None:
                if len(self.held) > _LABEL_MAX or (found is None and "]" in self.held):
                    self.stage = "none"
                return
            if found[2] == "[" or self.held[found.end() : found.end() + 1] != ":":
                self.stage = "none"
                return
            self.held = self.held[found.end() + 1 :]
            self.stage = "destination"
        if self.stage == "destination":
            said = self.held.lstrip(" \t\n")
            if not said:
                return
            end = _destination(said)
            if end is None:
                self.stage = "none"
                return
            rest = said[end:]
            self.stage, self.rest_is_blank = "link", not rest.strip(" \t")
            if not self.rest_is_blank and not (rest[0] in " \t" and self.takes_title(rest)):
                self.stage = "none"

    def takes_title(self, line: str) -> bool:
        """Whether a title starts `line` that may be one; it is over, or goes on (`title`)."""
        said = line.lstrip(" \t")
        if said[0] not in _CLOSES:
            return False
        on_its_own = self.rest_is_blank
        self.title = said[0]
        self.close(said[1:])
        if on_its_own and self.stage != "titled":
            return False  # the line before it was all of it
        return self.stage != "none"

    def close(self, line: str) -> None:
        """Look for the title's end in `line`."""
        found = _CLOSES[self.title].match(line)
        if found is None:
            self.rest_is_blank = False
            return
        self.title = ""
        self.rest_is_blank = not line[found.end() :].strip(" \t")
        self.stage = "titled" if self.rest_is_blank else "none"


def _destination(text: str) -> int | None:
    """Where a link's destination ends that `text` starts with; None when none does."""
    if text[0] == "<":
        found = re.match(r"<(?:[^<>\\\n]|\\[^\n])*>", text)
        return None if found is None else found.end()
    deep = 0
    for found in re.finditer(r"\\?[^ \t\n]", text):
        if found.start() and text[found.start() - 1] in " \t\n":
            return found.start() - 1
        if found[0] == "(":
            deep += 1
        elif found[0] == ")":
            if not deep:
                return found.start() or None
            deep -= 1
    return len(text.rstrip(" \t\n"))
