"""The text of the document that a week's review is kept as: the level's template for a review, with
the owner's notes and what the week held as it was finished, each under the section that is for it.

**The template decides what it has.** Its sections stay, in their order and with what stands under
them, and a list goes after that. A list whose section it hasn't is left out, as the save of such a
template says. Notes are never left out: they stand last then, under a heading of their own, and
also when what they hold would take in what comes after them, as a code block with no end does.

What a person called something is written as text: it is no link, no heading and no HTML there, and
a document that is renamed later leaves the review as it was. The notes are theirs, and stay as they
were typed. They are found again in the text for the undo of a finish (`notes_of`)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import islice, pairwise
from typing import Any

from toft.core.days import WEEKDAYS, day_text, month_day
from toft.core.markdown import outline_of, section_in
from toft_day.asked import Report
from toft_day.deciding import day_of
from toft_day.weeks import Week

type Line = Mapping[str, Any]

TITLE, ABOUT = "Weekly review", "The weekly review of"
NOTES, DONE = "Notes", "Done"  # sections that toft fills, as `toft_docs.kinds` names them
BLANK, GAP = "\n\n", "\n\n\n"  # between two parts; and before the notes, and after them
_GAPS = re.compile(r"\n{3,}")
MOST = 500  # lines of a list; it says how many more there are


def title_of(week: Week) -> str:
    return f"{TITLE} {week.name}"


def about(week: Week) -> str:
    """The document's description, which says of which week it is the review."""
    return f"{ABOUT} {day_text(week.monday)} to {day_text(week.sunday)}"


@dataclass(frozen=True, kw_only=True)
class Held:
    """What a week held as it was finished: each as a part of `day.week` has it, all of it."""

    done: Report
    dropped: Sequence[Line]
    planned: Sequence[Line]  # until the end of next week
    later: int  # how many have a day after that
    written: Report
    failed: Report


def text_of(begun: str, week: Week, today: date, notes: str, held: Held) -> str:
    """The review's text. `begun`: the text that a document of its title begins with."""
    begun = _gaps_filled(begun)
    parts, places = _parts(begun, _lists(held))
    title = next(iter(outline_of(begun).headings), None)
    titled = title is not None and title.level == 1 and 1 not in places.values()
    first = 2 if titled else 1  # after the title and what stands under it, and before all sections
    parts.insert(first, f"{about(week)}, finished on {day_text(today)}.")
    at = places.get(NOTES)
    notes = notes.strip("\r\n")
    if not notes.strip():
        return _joined(parts) + "\n"
    if at is not None:
        at += 1  # that line stands before all sections
    if at is None or _takes_in(notes):
        parts.append(f"## {NOTES}" if at is None else parts.pop(at))
        at = len(parts) - 1
    rest = _joined(parts[at + 1 :])
    return f"{_joined(parts[: at + 1])}{GAP}{notes}{GAP}{rest}" + ("\n" if rest else "")


def _gaps_filled(begun: str) -> str:
    """`begun` with a blank on all but the first of the empty lines running in its code, which show
    the same: they stay as many as the level wrote, and none is taken for the `GAP` at the notes."""
    code = outline_of(begun).code
    return _GAPS.sub(
        lambda gap: BLANK + " \n" * (len(gap[0]) - 2) if code.has(gap.start()) else BLANK, begun
    )


def _parts(begun: str, lists: Mapping[str, str]) -> tuple[list[str], dict[str, int]]:
    """What stands before the first heading, and each heading with what stands under it, a list
    too when it is for one; and which of them is for the notes and for each list."""
    lines, headings = begun.split("\n"), outline_of(begun).headings
    starts = [0, *(one.line for one in headings), len(lines)]
    parts = ["\n".join(lines[start:end]) for start, end in pairwise(starts)]
    found = {name: section_in(begun, name) for name in (NOTES, *lists)}
    places = {name: headings.index(one) + 1 for name, one in found.items() if one is not None}
    for name, place in places.items():
        parts[place] = _joined([parts[place], lists.get(name, "")])
    return parts, places


def _takes_in(notes: str) -> bool:
    """Whether what the notes hold would take in what comes after them."""
    after = f"{notes}{GAP}## {DONE}"
    return len(outline_of(after).headings) == len(outline_of(notes).headings)


def notes_of(text: str) -> str:
    """The notes in a text that `text_of` made: nothing else there has two empty lines running, but
    what is before them and after them."""
    return text.partition(GAP)[2].rpartition(GAP)[0]


def _joined(parts: Iterable[str]) -> str:
    kept = filter(None, (one.strip("\n") for one in parts))
    return _GAPS.sub(BLANK, BLANK.join(kept))


def _lists(held: Held) -> dict[str, str]:
    """What stands under each section that toft fills."""
    done, written, failed = held.done, held.written, held.failed
    planned = _list(map(_planned, held.planned), len(held.planned), "No task has a day soon.")
    documents = _list(
        map(_document, written["documents"]), written["total"], "No document was made or changed."
    )
    days = ", ".join(_day(one["day"]) for one in written["logs"])
    return {
        DONE: _list(map(_closed, done["tasks"]), done["total"], "No task was marked done."),
        "Dropped": _list(map(_closed, held.dropped), len(held.dropped), "No task was dropped."),
        "Planned": _joined([planned, f"With a later day: {held.later:,}." if held.later else ""]),
        "Written": _joined([documents, f"The daily logs of {days}." if days else ""]),
        "Failed": _failed(failed),
    }


def _failed(failed: Report) -> str:
    deleted = failed.get("deleted")  # some of the week's runs were: nobody knows what they came to
    listed = _list(map(_run, failed["runs"]), failed["total"], "" if deleted else "No run failed.")
    return _joined([listed, deleted or ""])


def _list(lines: Iterable[str], total: int, none: str) -> str:
    """Each line as a point of a list, and how many more there are."""
    kept = [f"- {line}" for line in islice(lines, MOST)]
    if left := total - len(kept):
        kept.append(f"- and {left:,} more")
    return "\n".join(kept) or none


def _closed(one: Line) -> str:
    of = f", of {as_text(one['part_of'])}" if one["part_of"] else ""
    return f"{as_text(one['title'])}{of}"


def _planned(one: Line) -> str:
    on = _day(day_of(one))
    return f"{as_text(one['title'])}: {f'a time block on {on}' if one['time_block'] else on}"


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
