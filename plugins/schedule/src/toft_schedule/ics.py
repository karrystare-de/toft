"""The text of a calendar file (iCalendar, RFC 5545), as blocks of lines: a calendar, its events and
time zones, and what is in those. What they mean is `toft_schedule.events`'.

It reads the whole file or refuses it: one that is cut short, or broken in the middle, has events
that nobody would miss. A line that is none stays with its block (`Block.unread`), so the event it
is in can say so."""

from __future__ import annotations

import codecs
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError

EVENTS_MAX = 20_000
BLOCKS_MAX = 200_000  # alarms too
DEPTH_MAX = 8  # a calendar, an event, an alarm: three are all there is
WHOLE = "Export the calendar as .ics again, or save the invitation again, and import that file."

_FOLDED = re.compile(rb"\n[ \t]")  # by bytes: some fold in the middle of a letter
_NAME = re.compile(r"[A-Za-z0-9-]+")
_VALUE = r'(?:"[^"]*"|[^";:,]*)'
_PARAM = re.compile(rf";([A-Za-z0-9-]+)=({_VALUE}(?:,{_VALUE})*)")
_ESCAPED = re.compile(r"\\(.)", re.DOTALL)


@dataclass(frozen=True)
class Line:
    """`DTSTART;TZID=Europe/Oslo:20261224T143000`: a name, its params, and its value as it is
    written."""

    name: str
    params: dict[str, str]
    value: str

    @property
    def text(self) -> str:
        """The value of a text line, without its escapes."""
        return _ESCAPED.sub(lambda m: "\n" if m[1] in "nN" else m[1], self.value)


@dataclass
class Block:
    """What stands between `BEGIN:name` and `END:name`."""

    name: str
    lines: dict[str, list[Line]] = field(default_factory=dict)
    blocks: list[Block] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)  # lines that are none

    def one(self, name: str) -> Line | None:
        """Its line `name`; the first, when it has several."""
        found = self.lines.get(name)
        return found[0] if found else None

    def all(self, name: str) -> list[Line]:
        return self.lines.get(name, [])

    def word(self, name: str) -> str:
        """The value of a line that holds one word, in capitals; "" when there is none."""
        line = self.one(name)
        return "" if line is None else line.value.strip().upper()

    def within(self, name: str) -> list[Block]:
        return [block for block in self.blocks if block.name == name]


def refused(message: str, hint: str = WHOLE) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "NOT_A_CALENDAR", message, hint)


def calendars(data: bytes) -> list[Block]:
    """The calendars of a file; NOT_A_CALENDAR for any other, and for one that is not whole."""
    top = Block("")
    inside = [top]
    events = blocks = 0
    for text in _lines(data):
        line = _line(text)
        if len(inside) == 1 and (line is None or (line.name, line.value) != _BEGIN):
            if top.blocks:
                raise refused("that file goes on after its calendar ends: it is broken")
            raise refused(
                "that file is no calendar",
                "Give the .ics file that a calendar exports or an invitation comes with: it begins "
                "with BEGIN:VCALENDAR.",
            )
        if line is None:
            inside[-1].unread.append(text)
        elif line.name == "BEGIN":
            block = Block(line.value.strip().upper())
            events, blocks = events + (block.name == "VEVENT"), blocks + 1
            if events > EVENTS_MAX or blocks > BLOCKS_MAX or len(inside) > DEPTH_MAX:
                raise refused(
                    f"that file holds more than {EVENTS_MAX:,} events" if events > EVENTS_MAX
                    else "that file holds more than a calendar does",
                    "Export a shorter time of the calendar, and import that.",
                )  # fmt: skip
            inside[-1].blocks.append(block)
            inside.append(block)
        elif line.name == "END":
            if line.value.strip().upper() != inside.pop().name:
                raise refused("that file is broken: a part of it ends that didn't begin")
        else:
            inside[-1].lines.setdefault(line.name, []).append(line)
    if len(inside) > 1:
        raise refused("that file ends in the middle of its calendar: it was cut short")
    if not top.blocks:
        raise refused("that file is empty")
    return top.blocks


_BEGIN = ("BEGIN", "VCALENDAR")


def _lines(data: bytes) -> Iterator[str]:
    data = data.removeprefix(codecs.BOM_UTF8).replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    try:
        text = _FOLDED.sub(b"", data).decode("utf-8")
    except UnicodeDecodeError:
        raise refused(
            "that file is not in UTF-8, so its letters can't be told",
            "Save it as UTF-8 in an editor, and import that file.",
        ) from None
    return (line for line in text.split("\n") if line.strip())


def _line(text: str) -> Line | None:
    named = _NAME.match(text)
    if named is None:
        return None
    params: dict[str, str] = {}
    at = named.end()
    while (param := _PARAM.match(text, at)) is not None:
        params.setdefault(param[1].upper(), param[2].strip('"'))
        at = param.end()
    if text[at : at + 1] != ":":
        return None
    name = named[0].upper()
    value = text[at + 1 :]
    return Line(name, params, value.strip().upper() if name in ("BEGIN", "END") else value)
