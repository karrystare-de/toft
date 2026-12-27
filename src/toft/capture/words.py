"""What the window takes a text for before toft has read it, and what it says: the same as the
console's box (`console/src/screens/inbox/capturing.ts` and `words.ts`). One table of cases,
`console/tests/capture.json`, is run through both, so that neither goes its own way. What a line
says at its end is no rule of this file: `inbox.read` says it."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from pathlib import PurePath
from typing import Any, Literal, NamedTuple

type Kind = Literal["note", "task", "idea", "link", "file", "log"]


class KindOf(NamedTuple):
    kind: Kind
    letter: str  # Alt and it: the same as in the console
    label: str
    hint: str  # in the empty box


KINDS = (
    KindOf("note", "N", "Note", "A thought, a finding, a line to keep…"),
    KindOf("task", "T", "Task", "Ask the DBA about the lock fri !high #oracle"),
    KindOf("idea", "E", "Idea", "What if…"),
    KindOf("link", "L", "Link", "https://"),
    KindOf("file", "F", "File", "What it is, in a few words. It can stay empty."),
    KindOf("log", "G", "Today’s log", "What just happened. The time is put in front."),
)
OF_KIND = {one.kind: one for one in KINDS}
KEEP_OPEN = "K"  # its letter


class Why(NamedTuple):
    """Why something is not done, and how to fix it: an error of toft's, as the window shows it."""

    code: str
    message: str
    hint: str = ""


# -- what a text is --------------------------------------------------------------------------------

# a file's mark U+FEFF is blank to the console's language, and not to Python
_LONE_ADDRESS = re.compile(r"[\s\ufeff]*https?://[^\s\ufeff]+[\s\ufeff]*", re.IGNORECASE)
_ADDRESS = re.compile(r"https?://\S", re.IGNORECASE)
_NAMELESS = re.compile(r"image\.\w+")


def is_address(text: str) -> bool:
    """Whether a text is a web address and nothing else, which makes it a link."""
    return _LONE_ADDRESS.fullmatch(text) is not None


def lines_of(text: str) -> int:
    return sum(1 for line in text.split("\n") if line.strip())


def name_of_file(name: str, is_picture: bool, now: datetime) -> str:
    """What a file is called here. A picture of the clipboard has no name but `image.png`, whatever
    it shows: it is named by the time instead."""
    if name and not (is_picture and _NAMELESS.fullmatch(name)):
        return name
    ending = PurePath(name).suffix or (".png" if is_picture else "")
    return f"{now:%Y-%m-%d %H.%M}{ending}"


def missing(kind: Kind, text: str, has_file: bool) -> Why | None:
    """What is not there yet for something to be captured."""
    if kind == "file":
        if has_file:
            return None
        return Why(
            "VALUE_REQUIRED",
            "there is no file yet",
            "Paste or choose one. Or pick another kind.",
        )
    if not text.strip():
        return Why(
            "VALUE_REQUIRED",
            "there is nothing to capture yet",
            "Type a few words. Nothing else is needed.",
        )
    if kind == "link" and not _ADDRESS.match(text.strip()):
        return Why(
            "INVALID_PARAMS",
            "a link begins with http:// or https://",
            "Paste the whole address first, or make it a note with Alt+N.",
        )
    return None


# -- days and sizes --------------------------------------------------------------------------------

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def month_day(day: date, today: date) -> str:
    """`24 Dec`, and its year when that is not today's. No `strftime`: the names of days and months
    are the console's, whatever language the system has."""
    year = "" if day.year == today.year else f" {day.year}"
    return f"{day.day} {_MONTHS[day.month - 1]}{year}"


def short_day(day: date, today: date) -> str:
    return f"{_DAYS[day.weekday()]} {month_day(day, today)}"


def near(day: date, today: date) -> str:
    """`today`, `tomorrow`, `yesterday`, else `Thu 24 Dec`."""
    words = {0: "today", 1: "tomorrow", -1: "yesterday"}
    return words.get((day - today).days) or short_day(day, today)


def moment(at: datetime, now: datetime) -> str:
    """When something was typed: `14:05`, `yesterday 17:52`, `21 Dec 09:14`."""
    clock = f"{at:%H:%M}"
    if at.date() == now.date():
        return clock
    if (now.date() - at.date()).days == 1:
        return f"yesterday {clock}"
    return f"{month_day(at.date(), now.date())} {clock}"


def human_size(size: int) -> str:
    """`512 B`, `3.0 MiB`."""
    amount, units = float(size), ["B", "KiB", "MiB", "GiB", "TiB"]
    while amount >= 1024 and len(units) > 1:
        amount /= 1024
        units.pop(0)
    return f"{size} B" if units[0] == "B" else f"{amount:.1f} {units[0]}"


# -- what the window says --------------------------------------------------------------------------

# as the console shows another program's text (`console/src/text.ts`): what would act, or shows
# nothing, by its number
_HIDDEN = re.compile(
    "[\x80-\x9f\xad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u2028-\u202e"
    "\u2060-\u206f\u2800\u3164\ufeff\uffa0\ufff9-\ufffb]"
)
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f]")


def visible(text: str) -> str:
    """`text` with nothing in it that acts or hides."""
    text = re.sub(r"\r\n?", "\n", text)
    text = _CONTROL.sub(lambda c: f"^{chr(ord(c[0]) ^ 0x40)}", text)
    return _HIDDEN.sub(lambda c: f"⟨{ord(c[0]):04X}⟩", text)


def shortly(text: str, most: int = 60) -> str:
    """The first line of a text, as a title in a sentence."""
    line = text.strip().partition("\n")[0]
    return visible(line if len(line) <= most else line[: most - 2].rstrip() + "…")


def many(count: int, one: str) -> str:
    return f"{count} {one}{'' if count == 1 else 's'}"


def label_of(level: str) -> str:
    return "Personal" if level == "personal" else level


def said_of_read(one: Mapping[str, str], today: date) -> str:
    """What one thing that was read off a line comes to: `Due tomorrow`, `High priority`,
    `#oracle`."""
    what, value = one["what"], one["value"]
    if what == "day":
        return f"Due {near(date.fromisoformat(value), today)}"
    return f"#{value}" if what == "tag" else f"{value[:1].upper()}{value[1:]} priority"


def stay_words(left: Sequence[Mapping[str, str]]) -> str | None:
    """Of a day and a priority that a line ends in and that stay in its title, as it is no task."""
    if not left:
        return None
    words = " and ".join(f"“{visible(one['words'])}”" for one in left)
    if len(left) > 1:
        return f"{words} stay in the title: only a task has a day or a priority."
    what = "day" if left[0]["what"] == "day" else "priority"
    return f"{words} stays in the title: only a task has a {what}."


def saved_to(report: Mapping[str, Any], level: str) -> str:
    """Where a capture went, large: `Saved to acme’s Inbox`."""
    if report.get("kind") == "log":
        return f"Added to today’s log of {label_of(level)}"
    return f"Saved to {label_of(level)}’s Inbox"


def saved_what(report: Mapping[str, Any], text: str) -> str:
    """What it is there: `Task: Compare the row counts`."""
    if report.get("kind") == "log":
        return f"{report.get('at') or ''} {shortly(text)}".strip()
    kind = OF_KIND.get(report.get("kind", "note"), KINDS[0])
    return f"{kind.label}: {shortly(str(report.get('name', '')))}"
