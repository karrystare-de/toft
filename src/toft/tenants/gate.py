"""The one gate for what a level tells the global view. Only counts, dates and lengths of time leave
a tenant (the design, "The global view"), so nothing here trusts a module to have told no more:

- an answer has the fields that stand in `toft.dispatch.tally`, of those the ones the module said it
  tells, and each holds a whole number, or a moment as a catalog writes one. A module whose answer
  has anything else has given no answer;
- of a failure only its code goes on, and only one of those named here. An error's message and hint
  name files, scopes and tables, and a code that nobody here knows could be made of such a name;
- a warning, a value and a log are not looked at: they stay where they are."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from toft.core.ages import stamp
from toft.dispatch.tally import SIZES, Daily, Held, Told

# why a level, or one module's part of it, could not be read, as far as anybody is told
CODES = frozenset({
    "CATALOG_BUSY", "CATALOG_CORRUPT", "CATALOG_OUTDATED", "CATALOG_TOO_NEW", "CATALOG_UNAVAILABLE",
    "FOLDER_UNREADABLE", "LEVEL_BEING_RESTORED", "LEVEL_MISSING",
})  # fmt: skip
NOT_COUNTED = "NOT_COUNTED"  # any other
_MOST = 2**63  # no count is larger; a text can be written as a number
_MOMENT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?\+00:00", re.ASCII)
_KEYS = {"held", "daily", "last_active"}


@dataclass
class Passed:
    """What one level told. None is what is not known: a day that no record tells of, what no
    module here tells, and all that a module tells which could not be read; `unread` says why, by
    that module (None: the whole level)."""

    held: dict[str, int | None]
    daily: dict[str, list[int | None]]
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
        if (at := result.report["last_active"]) is not None:
            at = stamp(datetime.fromisoformat(at))
            out.last_active = max(at, out.last_active or at)
    return out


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
        and all(_is_count(n) and n >= 0 for n in report["held"].values())
        and all(isinstance(one, list) and len(one) == days for one in lists)
        and all(n is None or _is_count(n) for one in lists for n in one)
        and (report["last_active"] is None or _is_moment(report["last_active"]))
    )


def _is_count(value: object) -> bool:
    return type(value) is int and -_MOST < value < _MOST


def _is_moment(value: object) -> bool:
    if not isinstance(value, str) or _MOMENT.fullmatch(value) is None:
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True
