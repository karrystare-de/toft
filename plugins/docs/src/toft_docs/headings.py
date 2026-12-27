"""The headings of a text as a link to a section finds them (`Headings`): the same that the page
goes to when `[[name#section]]` is pressed (`sectionAt` of the console's `editor/sections.ts`), so
no link that works is told to be broken, and none is offered that leads to no place there.

**A text is read by its lines**, and not as Markdown is (`toft.core.markdown.outline_of`): a heading
in a `<details>`, in a comment or under a point of a list is one that the page goes to. Both sides
are held together by one list of texts, `console/tests/headings.json`, which the tests of both
read. JavaScript counts other characters as blanks than Python does, so they are named here."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

from toft.core.markdown import Heading

LONGEST = 1000  # letters of a line that may be a heading, as a browser counts them
_WIDE = "".join(map(chr, range(0x2000, 0x200B)))
BLANK = f"\t\n\v\f\r \u00a0\u1680{_WIDE}\u2028\u2029\u202f\u205f\u3000\ufeff"
_BLANKS = re.compile(f"[{BLANK}]+")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)", re.S)
_HEADING = re.compile(r" {0,3}(#{1,6})[ \t]+([^\u2028\u2029]*?)(?:[ \t]+#+)?[ \t]*")
_UNDERLINE = re.compile(r" {0,3}(=+|-+)[ \t]*")
_SIGNS = re.compile(r"[*_~`\\\[\]#|^]")
_ENDS = re.compile(r"\r\n|\r|\n")


def words_of_heading(heading: str) -> str:
    """A heading by its words alone: a link needs none of the signs in it, and no capitals."""
    plain = _SIGNS.sub("", unicodedata.normalize("NFC", heading))
    return _BLANKS.sub(" ", plain).strip(" ").lower()


class Headings:
    """Those of one text, in its order: read once, however many links ask for one."""

    def __init__(self, text: str) -> None:
        self.each = list(_headings(_ENDS.split(text)))
        self.first: dict[str, int] = {}  # which is the first of each words
        for n, one in enumerate(self.each):
            self.first.setdefault(words_of_heading(one.title), n)

    def at(self, heading: str) -> int | None:
        """Which of them a link that names `heading` leads to: the first of these words."""
        wanted = words_of_heading(heading)
        return self.first.get(wanted) if wanted else None


def _headings(lines: list[str]) -> Iterator[Heading]:
    fence, above = "", ""  # the marks that closed code begins with, and what may be underlined
    for n, line in enumerate(lines):
        if len(line) > LONGEST // 2 and len(line.encode("utf-16-le", "replace")) // 2 > LONGEST:
            above = ""
            continue
        fenced = _FENCE.fullmatch(line)
        mark, rest = (fenced[1], fenced[2]) if fenced else ("", "")
        if fence:
            if mark.startswith(fence) and not rest.strip(BLANK):
                fence = ""
            continue
        if mark and not (mark[0] == "`" and "`" in rest):
            fence, above = mark, ""
            continue
        said = _HEADING.fullmatch(line)
        if said:
            yield Heading(n, n + 1, len(said[1]), said[2])
        under = _UNDERLINE.fullmatch(line) if above else None
        if under:
            yield Heading(n - 1, n + 1, 1 if under[1][0] == "=" else 2, above)
        above = "" if said else line.strip(BLANK)
