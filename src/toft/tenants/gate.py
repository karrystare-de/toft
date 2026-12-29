"""The one gate for what a level tells the global view. Only counts, dates and lengths of time leave
a tenant (the design, "The global view"), so nothing here trusts a module to have told no more:

- an answer has the fields that stand in `toft.dispatch.tally`, of those the ones the module said it
  tells, and each holds a whole number that a level may come to, or a moment as a catalog writes
  one, of a year that a computer's clock reaches. A module whose answer has anything else has given
  no answer;
- when a level's owner is busy is told in moments, to the minute, and in days;
- of a failure only its code goes on, and only one of those named here. An error's message and hint
  name files, scopes and tables, and a code that nobody here knows could be made of such a name;
- a warning and a value of an answer are not looked at: they stay where they are.

What a module prints, logs or warns of while it counts comes out where toft runs, as it does of
every operation, and is not held back here: standard output is the whole process's, and in the
console other calls write to it at the same moment. So no module does it, which a test holds
(`tests/unit/test_overview.py`)."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from toft.core.ages import stamp
from toft.dispatch.tally import SIZES, Daily, Held, Told

# why a level, or one module's part of it, could not be read, as far as anybody is told
CODES = frozenset({
    "CATALOG_BUSY", "CATALOG_CORRUPT", "CATALOG_OUTDATED", "CATALOG_TOO_NEW", "CATALOG_UNAVAILABLE",
    "ENTRY_DAMAGED", "ENTRY_UNREGISTERED", "FOLDER_CLOSED", "FOLDER_UNREADABLE",
    "LAKE_FOLDER_MISSING",
    "LAKE_UNREADABLE", "LEVEL_BEING_RESTORED", "LEVEL_MISSING", "SCOPE_FOLDER_MISSING",
    "ZONE_UNKNOWN",
})  # fmt: skip
NOT_COUNTED = "NOT_COUNTED"  # any other
_MOST = 2**53  # no count is larger, nor told by a page as it is; a text can be written as a number
_YEARS = range(1970, 3000)  # Windows has no local time before; no entry has a day after
_MOMENT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?\+00:00", re.ASCII)
_DAY = re.compile(r"\d{4}-\d\d-\d\d", re.ASCII)
_KEYS = {"held", "daily", "first", "last_active", "unread"}
_BUSY = {"times", "days", "left_out"}


@dataclass
class Passed:
    """What one level told. None is what is not known: a day that no record tells of, what no
    module here tells, and what a module could not read; `unread` says why, by that module (None:
    the whole level). `first` is when the first thing there was made or done, if any tells it."""

    held: dict[str, int | None]
    daily: dict[str, list[int | None]]
    first: str | None = None
    last_active: str | None = None
    unread: dict[str | None, str] = field(default_factory=dict)


def code_of(code: str) -> str:
    return code if code in CODES else NOT_COUNTED


def closed(code: str, days: int, *, sizes: bool) -> Passed:
    """What is told of a level that could not be read at all, for `code`."""
    out = _nothing(days, sizes)
    out.unread[None] = code_of(code)
    return out


def passed(told: Sequence[Told], days: int, *, sizes: bool) -> Passed:
    """What of `told` may leave its level; `days` long is every list of days."""
    out = _nothing(days, sizes)
    for module, tallied, result in told:
        held, daily = _wanted(tallied.held, sizes), _wanted(tallied.daily, sizes)
        if not result.ok or not _is_tally(result.report, held, daily, days):
            out.unread[module] = code_of(result.errors[0].code if result.errors else "")
            continue
        out.held |= result.report["held"]
        out.daily |= result.report["daily"]
        if (why := result.report["unread"]) is not None or None in result.report["held"].values():
            out.unread[module] = code_of(why or "")
        if (at := result.report["last_active"]) is not None:
            at = stamp(datetime.fromisoformat(at))
            out.last_active = max(at, out.last_active or at)
        if (at := result.report["first"]) is not None:
            at = stamp(datetime.fromisoformat(at))
            out.first = min(at, out.first or at)
    return out


@dataclass
class Taken:
    """When a level's owner is busy, as far as is known: moments, the first and the last of the
    whole days, and by module how many more there may be that nobody can say the time of. `unread`
    as in `Passed`."""

    times: list[tuple[datetime, datetime]] = field(default_factory=list)
    days: list[tuple[date, date]] = field(default_factory=list)
    left_out: dict[str, int] = field(default_factory=dict)
    unread: dict[str | None, str] = field(default_factory=dict)


def not_told(code: str) -> Taken:
    """What is told of a level that could not be read at all, for `code`."""
    return Taken(unread={None: code_of(code)})


def busy(told: Sequence[Told]) -> Taken:
    """What of `told`, the answers to when a level's owner is busy, may leave the level."""
    out = Taken()
    for module, _, result in told:
        if not result.ok or not _is_busy(result.report):
            out.unread[module] = code_of(result.errors[0].code if result.errors else "")
            continue
        out.times += [(_minute(a), _minute(b)) for a, b in result.report["times"]]
        out.days += [
            (date.fromisoformat(a), date.fromisoformat(b)) for a, b in result.report["days"]
        ]
        if result.report["left_out"]:
            out.left_out[module] = result.report["left_out"]
    return out


def _minute(moment: str) -> datetime:
    """The moment without the part of it that nobody reads."""
    return datetime.fromisoformat(moment).replace(second=0, microsecond=0)


def _is_busy(report: Mapping[str, Any]) -> bool:
    return (
        set(report) == _BUSY
        and _is_count(report["left_out"])
        and report["left_out"] >= 0
        and _are_pairs(report["times"], _is_moment)
        and _are_pairs(report["days"], _is_day)
    )


def _are_pairs(value: object, is_one: Callable[[object], bool]) -> bool:
    """Whether it is a list of from and until, each of which `is_one`."""
    return isinstance(value, list) and all(
        isinstance(pair, list) and len(pair) == 2 and all(map(is_one, pair)) and pair[0] <= pair[1]
        for pair in value
    )


def _nothing(days: int, sizes: bool) -> Passed:
    return Passed(
        dict.fromkeys(_wanted(Held, sizes)),
        {name: [None] * days for name in _wanted(Daily, sizes)},
    )


def _wanted(names: Iterable[Held | Daily], sizes: bool) -> list[str]:
    return [str(name) for name in names if sizes or name not in SIZES]


def _is_tally(
    report: Mapping[str, Any], held: Sequence[str], daily: Sequence[str], days: int
) -> bool:
    if set(report) != _KEYS or not all(isinstance(report[key], dict) for key in ("held", "daily")):
        return False
    lists = report["daily"].values()
    return (
        set(report["held"]) == {*held}
        and set(report["daily"]) == {*daily}
        and all(n is None or (_is_count(n) and n >= 0) for n in report["held"].values())
        and all(isinstance(one, list) and len(one) == days for one in lists)
        and all(
            n is None or (_is_count(n) and (n >= 0 or name == Daily.LAKE_GROWTH))
            for name, one in report["daily"].items()
            for n in one
        )
        and all(report[at] is None or _is_moment(report[at]) for at in ("first", "last_active"))
        and (report["unread"] is None or isinstance(report["unread"], str))
    )


def _is_count(value: object) -> bool:
    return type(value) is int and -_MOST <= value <= _MOST


def _is_moment(value: object) -> bool:
    return _reads_as(value, _MOMENT, datetime.fromisoformat)


def _is_day(value: object) -> bool:
    return _reads_as(value, _DAY, date.fromisoformat)


def _reads_as(value: object, form: re.Pattern[str], read: Callable[[str], date]) -> bool:
    if not isinstance(value, str) or form.fullmatch(value) is None:
        return False
    try:
        return read(value).year in _YEARS
    except ValueError:
        return False
