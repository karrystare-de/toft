"""`[[name]]` in a text: a link to the artifact of that name, as a document writes one
(`mentions_in`), what each can mean (`readings`), and the text with other names in them
(`reworded`). The docs plugin reads its texts with these, and the artifacts module finds what
each names, so both read a link one way.

**What is one.** Two brackets on both sides, on one line, with something between them. None is one
that Markdown shows as it is typed: in a code block or a code span, or with a backslash before
it. `![[name]]`, which shows a file inside the text, mentions it too.

**What it means.** `[[name]]`, `[[name#heading]]` (a section of it), `[[name|words]]` (shown as
those words), and with the artifact's type or `personal:` before it: `[[query:orders]]`,
`[[personal:orders]]`. A name may hold a `#`, a `|` or a `:` itself, so no reading of the text
alone tells where it ends: `readings` gives each start of the target up to one of those, the
longest first, and the first that an artifact has as its name is what it means. So
`[[C# notes]]` needs nothing special. Only a bracket in a name needs a backslash (`escaped`).

Each takes a time that grows with the text's length alone, whatever is in it."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from toft.core.personal import personal_part

LONGEST = 1000  # characters between the brackets: more is no link
_NAME_MAX = 200  # an artifact's name is no longer
_MARK = r"[!-/:-@\[-`{-~]"  # what a backslash takes its meaning from, as in Markdown
_ESCAPED = re.compile(rf"\\({_MARK})")
# what a paragraph holds that says what the text after it is: an escaped mark, backticks, or the
# start of a link (of three brackets, the last two)
_TOKEN = re.compile(rf"\\{_MARK}|`+|\[\[(?!\[)")
_TARGET = re.compile(
    rf"((?:[^\[\]\\\r\n]|\\{_MARK}|\\(?!{_MARK})|\[(?!\[)|\](?!\])){{1,{LONGEST}}}+)\]\]"
)
_CUT = re.compile(r"\\?[#|]")
_TYPED = re.compile(r"\s*([a-z][a-z0-9_]*):")
_LINE = re.compile(r"([^\r\n]*)(?:\r\n|\r|\n|\Z)")
_QUOTE = re.compile(r"(?: {0,3}>[ \t]?)+")
_FENCE = re.compile(r"[ \t]*(`{3,}(?=[^`]*\Z)|~{3,})[ \t]*(.*)")
_POINT = re.compile(r"[ \t]*(?:[-+*]|\d{1,9}[.)])(?:[ \t]|\Z)")
_HEADING = re.compile(r" {0,3}#{1,6}(?:[ \t]|\Z)")
_FAR_IN = re.compile(r"(?: {4}| {0,3}\t)")
_MAY_HOLD_CODE = re.compile(r"`|~~~|^[> ]*(?: {4}|\t)", re.M)


@dataclass(frozen=True)
class Mention:
    """One link of a text: what is between its brackets, as written (`target`), and where that
    starts and ends in the text."""

    start: int
    end: int
    target: str


@dataclass(frozen=True)
class Reading:
    """One thing a target can mean: the artifact `name`, of `type` when one is given, of personal
    when `personal`; at its section `heading`. `start` and `end` are where the name is in the
    target, as written."""

    name: str
    type: str | None
    personal: bool
    heading: str | None
    start: int
    end: int


def mentions_in(text: str) -> Iterator[Mention]:
    """The links of a Markdown text, in order."""
    if "[[" not in text:
        return
    if not _MAY_HOLD_CODE.search(text):  # most texts, and the long ones: no line by line
        yield from _links(text, 0, len(text))
        return
    for start, end in _prose(text):
        yield from _links(text, start, end)


def readings(target: str) -> Iterator[Reading]:
    """What `target` can mean: the first of these that an artifact is called is it."""
    part = personal_part(target.lstrip())
    first = 0 if part is None else len(target) - len(part)
    cuts = [(len(target), ""), *((m.start(), m[0][-1]) for m in _CUT.finditer(target, first))]
    after = len(target)
    for end, mark in sorted(cuts, reverse=True):
        heading = plain(target[end:after].lstrip("\\")[1:]) if mark == "#" else ""
        if mark == "|":
            after = end
        kind = _TYPED.match(target, first, end)
        for type_, start in ((None, first), *([(kind[1], kind.end())] if kind else [])):
            name = plain(target[start:end])
            if 0 < len(name) <= _NAME_MAX:
                blank = len(target[start:end]) - len(target[start:end].lstrip())
                stop = start + len(target[start:end].rstrip())
                yield Reading(name, type_, part is not None, heading or None, start + blank, stop)


def reworded(text: str, targets: Mapping[str, str]) -> str:
    """`text` with another target in each link whose target `targets` has: nothing else of it is
    another."""
    parts, at = [], 0
    for one in mentions_in(text) if targets else ():
        other = targets.get(one.target)
        if other is not None:
            parts += [text[at : one.start], other]
            at = one.end
    return "".join([*parts, text[at:]])


def escaped(name: str) -> str:
    """`name` as a target holds it: with a backslash before each bracket, and before a backslash
    that would take the next character's meaning."""
    return re.sub(rf"[\[\]]|\\(?={_MARK}|\Z)", r"\\\g<0>", name)


def plain(written: str) -> str:
    """A name or a heading as it is, of how a target writes it: in NFC, without its backslashes
    and the blanks around it."""
    return unicodedata.normalize("NFC", _ESCAPED.sub(r"\1", written)).strip()


def _links(text: str, start: int, end: int) -> Iterator[Mention]:
    """The links of one paragraph."""
    at = text.find("[[", start, end)
    if at < 0:
        return
    ticks: dict[int, list[int]] | None = None  # where each run of so many backticks starts
    at = start
    while (token := _TOKEN.search(text, at, end)) is not None:
        at = token.end()
        if token[0] == "[[":
            if (found := _TARGET.match(text, at, end)) is not None:
                yield Mention(*found.span(1), found[1])
                at = found.end()
        elif token[0][0] == "`":
            if ticks is None:
                ticks = {}
                for run in re.compile("`+").finditer(text, at - len(token[0]), end):
                    ticks.setdefault(len(run[0]), []).append(run.start())
            same = ticks.get(len(token[0]), [])
            closing = bisect_left(same, at)
            if closing < len(same):  # a code span; without its end, it is a backtick
                at = same[closing] + len(token[0])


def _prose(text: str) -> Iterator[tuple[int, int]]:
    """Where each paragraph of the text starts and ends: what is no code block. A point of a list
    and a heading are each one of their own, as a code span ends with it."""
    begun: int | None = None  # where the paragraph being read starts
    fence, quoted = "", False  # what opened the code block being read, and whether in a quote
    in_list, blank = False, True
    end = 0
    for line in _LINE.finditer(text):
        start, end = line.span(1)
        quote = _QUOTE.match(text, start, end)
        said = text[quote.end() if quote else start : end]
        if fence:
            if quoted and not quote:
                fence = ""  # it ended with its quote
            else:
                mark = _FENCE.match(said)
                if mark and mark[1].startswith(fence) and not mark[2]:
                    fence = ""
                continue
        is_blank = not said.strip()
        opened = None if is_blank else _FENCE.match(said)
        point = not is_blank and _POINT.match(said) is not None
        far_in = _FAR_IN.match(said) is not None
        code = far_in and blank and not in_list
        if begun is not None and (is_blank or opened or point or code or _HEADING.match(said)):
            yield begun, start
            begun = None
        if opened and not (far_in and not in_list):
            fence, quoted = opened[1], quote is not None
        elif not is_blank and not code:
            begun = start if begun is None else begun
            in_list = point or (in_list and (not blank or said[0] in " \t"))
        # code far in goes on after a line of it, as after a blank one
        blank = is_blank or code
    if begun is not None:
        yield begun, end
