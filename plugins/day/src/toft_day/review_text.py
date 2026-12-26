"""The text of the document that a week's review is kept as: the owner's notes first, and then what
the week held as it was finished.

What a person called something is written as text: it is no link, no heading and no HTML there, and
a document that is renamed later leaves the review as it was. The notes are theirs, and stay as they
were typed. When what they hold would take in what comes after them, as a code block with no end
does, they stand last. They are found again in the text for the undo of a finish (`notes_of`)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import islice
from typing import Any

from toft.core.days import WEEKDAYS, day_text, month_day
from toft.core.markdown import outline_of
from toft_day.asked import Report
from toft_day.weeks import Week

type Line = Mapping[str, Any]

NOTES, DONE, BLANK = "## Notes", "## Done", "\n\n"
MOST = 500  # lines of a list; it says how many more there are


def title_of(week: Week) -> str:
    return f"Weekly review {week.name}"


def about(week: Week) -> str:
    """The document's description. It says which week it is the review of, so the document of a
    finish that was cut short is known again."""
    return f"The weekly review of {day_text(week.monday)} to {day_text(week.sunday)}"


@dataclass(frozen=True, kw_only=True)
class Held:
    """What a week held as it was finished: each as a part of `day.week` has it, all of it."""

    done: Report
    dropped: Sequence[Line]
    planned: Sequence[Line]  # until the end of next week
    later: int  # how many have a day after that
    written: Report
    failed: Report


def text_of(week: Week, today: date, notes: str, held: Held) -> str:
    begins = f"{about(week)}, finished on {day_text(today)}."
    lists, notes = _lists(held), notes.strip("\r\n")
    if not notes.strip():
        return _joined(begins, *lists)
    text = _joined(begins, NOTES, notes, *lists)
    ends_there = _headings(_joined(notes, DONE)) > _headings(notes)  # `DONE` is one, after them
    return text if ends_there else _joined(begins, *lists, NOTES, notes)


def _headings(text: str) -> int:
    return len(outline_of(text).headings)


def notes_of(text: str) -> str:
    """The notes in a text that `text_of` made. No line of its lists begins as a heading does, so
    they are what stands before the last `DONE`, or after the first `NOTES`."""
    _, _, after = text.partition(BLANK)
    if after.startswith(NOTES + BLANK):
        return after.removeprefix(NOTES + BLANK).rpartition(BLANK + DONE + BLANK)[0]
    return after.partition(BLANK + NOTES + BLANK)[2].rstrip("\n")


def _joined(*parts: str) -> str:
    return BLANK.join(parts) + "\n"


def _lists(held: Held) -> list[str]:
    done, written, failed = held.done, held.written, held.failed
    parts = [DONE, _list(map(_closed, done["tasks"]), done["total"], "No task was marked done.")]
    if held.dropped:
        parts += ["## Dropped", _list(map(_closed, held.dropped), len(held.dropped))]
    parts += [
        "## Planned",
        _list(map(_planned, held.planned), len(held.planned), "No task has a day soon."),
        *([f"With a later day: {held.later:,}."] if held.later else []),
        "## Written",
        _list(map(_document, written["documents"]), written["total"],
              "No document was made or changed."),
    ]  # fmt: skip
    if written["logs"]:
        days = ", ".join(_day(one["day"]) for one in written["logs"])
        parts.append(f"The daily logs of {days}.")
    return [
        *parts,
        "## Failed",
        _list(map(_run, failed["runs"]), failed["total"], "No run failed."),
    ]


def _list(lines: Iterable[str], total: int, none: str = "") -> str:
    """Each line as a point of a list, and how many more there are."""
    kept = [f"- {line}" for line in islice(lines, MOST)]
    if left := total - len(kept):
        kept.append(f"- and {left:,} more")
    return "\n".join(kept) or none


def _closed(one: Line) -> str:
    of = f", of {as_text(one['part_of'])}" if one["part_of"] else ""
    return f"{as_text(one['title'])}{of}"


def _planned(one: Line) -> str:
    return f"{as_text(one['title'])}: {_day(one['due'])}"


def _document(one: Line) -> str:
    return f"{as_text(one['title'])} ({one['kind']}{', new' if one['new'] else ''})"


def _run(one: Line) -> str:
    about_ = f" {as_text(one['about'])}" if one["about"] else ""
    well = ", which ran well since" if one["ran_well"] else ""
    return f"{as_text(one['operation'])}{about_}{well}"


def _day(day: str) -> str:
    """`Mon 21 Dec`."""
    on = date.fromisoformat(day)
    return f"{WEEKDAYS[on.weekday()]} {month_day(on)}"


# what Markdown gives a meaning wherever it stands, and what begins a block at the start of a
# list's point: a heading, a list in the list, a line across it
_MARK = re.compile(r"[\\`*\[\]<>~|]|_(?![^\W_])|(?<![^\W_])_|&(?=#?\w+;)|!(?=\[)")
_BEGINS = re.compile(r"\A(?:(?=[#+=-])|[0-9]+(?=[.)](?:\s|\Z)))")


def as_text(name: object) -> str:
    """`name` as Markdown that says the same letters and does nothing else."""
    return _BEGINS.sub(r"\g<0>\\", _MARK.sub(r"\\\g<0>", str(name).strip()))
