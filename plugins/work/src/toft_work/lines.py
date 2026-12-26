"""The words at a line's end that say something of a task: a day, a priority and tags.

`Ask the DBA fri !high #oracle` is "Ask the DBA", due on Friday, of high priority, with a tag.
They are read from the end of the line on, in any order, up to the first word that is none of
them, so nothing in the middle of a line is ever taken out of it. They are English words only.

**Where it is in doubt, the word stays in the title**, and so does all that is before it. A day
nobody asked for is worse than one that is to be typed again:

- a word that belongs to the one before it: `Reply by fri`, `Notes of 24 Dec`, `Look into #oracle`;
- a day that is over, as it says what the title is about; one that may be a name or a word of
  another language (`toft.core.days.day_at_end`);
- two days, or two priorities: neither is read;
- a tag without a letter (`#1234` is a number of something), or one that can't be kept;
- the first word: a task has a title.

One reader has them all: this one. Whoever asks for a line, the command line, a screen or another
module, asks `work.read_line`."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from datetime import date

from toft.core.days import day_at_end, parse_day
from toft.core.descriptions import checked_tags
from toft.core.errors import HandlerError
from toft.dispatch import Outcome, Request
from toft_work import clock
from toft_work.base import WorkRead
from toft_work.catalog import PRIORITIES
from toft_work.params import AddParams, LineParams, Said

# what a word after it belongs to
_BEFORE = frozenset({
    "a", "an", "the", "this", "that", "these", "those", "my", "our", "your", "his", "her", "its",
    "their", "every", "each", "next", "last", "past", "by", "for", "on", "of", "in", "at", "to",
    "into", "from", "until", "till", "since", "before", "after", "about", "with", "without",
    "within", "through", "between", "during", "against", "and", "or", "nor", "but", "than", "as",
    "is", "are", "was", "be", "vs", "via", "per", "not", "no", "-", "\u2013", "\u2014", "&", "+",
    "/", "=", ">", "<", "|", "\u2192",
})  # fmt: skip
_TAG = re.compile(r"#(?=.*[^\W\d_])[\w-]+(?:/[\w-]+)*")
_PRIORITY = re.compile(rf"!({'|'.join(PRIORITIES)})", re.ASCII | re.IGNORECASE)


@dataclass(frozen=True)
class Read:
    """One thing that was read: its words as they were typed, and what they say (a day as
    2026-12-25)."""

    what: Said
    words: str
    value: str


@dataclass(frozen=True)
class Line:
    """A line as it was read: the title that is left, what was read, and what was understood but
    left in the title. Both in the order of the line."""

    title: str
    read: tuple[Read, ...]
    left: tuple[Read, ...]

    def of(self, what: Said) -> list[str]:
        return [one.value for one in self.read if one.what == what]


def read_line(
    line: str, today: date, keep: Collection[str] = (), leave: Collection[Said] = ()
) -> Line:
    """What the first line of `line` says at its end. `keep`: words (as `Read.words` has them)
    that its writer wants in the title. `leave`: what is only understood, and stays in the title."""
    first = _first(line)
    kept = {_as_words(word) for word in keep}
    words = [word.span() for word in re.finditer(r"\S+", first)]
    end = len(first)
    found: list[tuple[int, int, Read]] = []  # from the last to the first, with where it stands
    in_title: set[int] = set()  # those of them that stay in it
    said: dict[Said, int] = {}  # which of them the day and the priority are
    while words and (at := _last(first, words, today)) is not None:
        start, one = at
        here = len(found)
        found.append((start, end, one))
        end = start
        while words[-1][0] >= start:
            words.pop()
        if _as_words(one.words) in kept:
            in_title.add(here)
        elif one.what != "tag" and one.what in said:  # two of them
            in_title |= {here, said.pop(one.what)}
            break
        elif one.what != "tag":
            said[one.what] = here
    left = {i for i, (_, _, o) in enumerate(found) if i not in in_title and o.what in leave}
    in_title |= left
    if len(in_title) == len(found):  # nothing is taken: it is as it was typed
        return Line(first, (), _once(found, left))
    rest = [first[:end], *(first[found[i][0] : found[i][1]] for i in sorted(in_title)[::-1])]
    return Line(
        " ".join(each.strip() for each in rest).rstrip(" \t,;"),
        _once(found, set(range(len(found))) - in_title),
        _once(found, left),
    )


def read_on(p: AddParams | LineParams) -> date:
    """The day that the line is read on: it means the same after midnight as it did when it was
    shown."""
    today = clock.today()
    return parse_day(p.read_on, "read_on", today) if p.read_on else today


def lines_after(line: str) -> int:
    """How many lines with words come after the first one, which alone is read."""
    return sum(1 for one in line.strip().split("\n")[1:] if one.strip())


def _as_words(text: str) -> str:
    """`text` as it is compared: which space, comma or full stop stands between two words, or how
    a letter with a mark was typed, says nothing. The console's AddLine.vue does the same."""
    return re.sub(r"[\s,;.]+", " ", unicodedata.normalize("NFC", text)).strip().casefold()


def _first(line: str) -> str:
    """The first line that has a word, without the space around it."""
    return unicodedata.normalize("NFC", line).strip().split("\n", 1)[0].strip()


def _last(line: str, words: Sequence[tuple[int, int]], today: date) -> tuple[int, Read] | None:
    """What the last of `words` (where each stands in `line`) say, and where that begins; None
    when they are part of the title."""
    start, end = words[-1]
    typed = line[start:end].rstrip(",")
    if priority := _PRIORITY.fullmatch(typed):
        one = Read("priority", typed, priority[1].lower())
    elif typed.startswith("#"):
        if (tag := _tag(typed)) is None:
            return None
        one = Read("tag", typed, tag)
    else:
        if (day := day_at_end(line[:end], today)) is None or day[1] < today:
            return None
        start = day[0]
        one = Read("day", line[start:end].rstrip(","), str(day[1]))
    before = next((line[a:b] for a, b in reversed(words) if a < start), "")
    if not before or before.casefold() in _BEFORE or before.endswith(":"):
        return None
    return start, one


def _tag(words: str) -> str | None:
    if not _TAG.fullmatch(words):
        return None
    try:
        (tag,) = checked_tags([words[1:]])
    except HandlerError:  # it is too long, or looks like a secret: whoever keeps the title says so
        return None
    return tag


def _once(found: Sequence[tuple[int, int, Read]], which: Collection[int]) -> tuple[Read, ...]:
    """Those of `found`, in the line's order, each once: `#oracle #Oracle` is one tag."""
    once: dict[tuple[str, str], Read] = {}
    for i in sorted(which, reverse=True):
        once.setdefault((found[i][2].what, found[i][2].value.casefold()), found[i][2])
    return tuple(once.values())


class ReadLine(WorkRead):
    """Read a day, a priority and tags off a line's end, as `toft work add` does."""

    name = "work.read_line"
    params_cls = LineParams
    hidden = True

    def on_handle(self, request: Request[LineParams]) -> Outcome:
        p = request.params
        today = read_on(p)
        line = read_line(p.line, today, p.keep, p.leave)
        day, priority = line.of("day"), line.of("priority")
        report = {
            "title": line.title,
            "due": day[0] if day else None,
            "priority": priority[0] if priority else None,
            "tags": line.of("tag"),
            "read": [asdict(one) for one in line.read],
            "left": [asdict(one) for one in line.left],
            "read_on": str(today),
        }
        return Outcome(report=report)
