"""The days of the global view, put together by week, by day and by month: what a level did in each,
and how it was as each ended."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from typing import Any, Literal, NamedTuple

from toft.core.days import monday
from toft.dispatch import Daily, Span

By = Literal["week", "day", "month"]
WEEKS, DAYS, MONTHS = 9, 15, 2  # how many there are of each, the one that goes on with them
# how it was as a day ended: a week ends as its last day did. Of all others the days are added
_AS_IT_ENDED = {Daily.OPEN, Daily.OVERDUE, Daily.LAKE_SIZE}
# what is not the sum of its days: a document that was changed on five days of a week is one of that
# week. It is told by a number of its own, and goes by the same name
_ITS_OWN: Mapping[str, Mapping[By, Daily]] = {
    Daily.CHANGED: {"week": Daily.CHANGED_BY_WEEK, "month": Daily.CHANGED_BY_MONTH},
}
_NOT_BY_NAME = {own for each in _ITS_OWN.values() for own in each.values()}
# what may be on a day before the level was made, as the entries of an imported calendar
_BEFORE_IT_TOO = {Daily.MEETING_SECONDS, Daily.BLOCK_SECONDS}


def _weeks(today: date) -> list[date]:
    return [monday(today) - timedelta(weeks=n) for n in reversed(range(WEEKS))]


def _days(today: date) -> list[date]:
    return [today - timedelta(days=n) for n in reversed(range(DAYS))]


def _months(today: date) -> list[date]:
    found = [today.replace(day=1)]
    while len(found) < MONTHS:
        found.insert(0, (found[0] - timedelta(days=1)).replace(day=1))
    return found


_FIRST_DAYS: Mapping[By, Callable[[date], list[date]]] = {
    "week": _weeks, "day": _days, "month": _months,
}  # fmt: skip


def span_of(by: Sequence[By], today: date) -> Span:
    """All days that these take, up to today."""
    return Span(min(_FIRST_DAYS[one](today)[0] for one in by), today)


class Life(NamedTuple):
    """From which to which of a span's days a level was there: from the one it was made on, or the
    first thing in it, to the one it was archived on."""

    first: int
    last: int


def trends(
    level: str, daily: Mapping[str, Sequence[int | None]], by: Sequence[By], span: Span, life: Life
) -> list[dict[str, Any]]:
    """One line for each week, day or month in which the level was there: `begins` is its first
    day. A number is None when it is not known of one of the days it is made of; and so is the time
    of jobs of which none has one that is known."""
    lines = []
    for one in by:
        begins = _FIRST_DAYS[one](span.until)
        for begin, end in zip(begins, [*begins[1:], span.until + timedelta(days=1)], strict=True):
            first = (begin - span.since).days
            last = min((end - span.since).days - 1, life.last)
            days = range(max(first, life.first), last + 1)
            if days:
                all_days = range(first, last + 1)
                told = {
                    name: _put_together(
                        name,
                        daily[_ITS_OWN.get(name, {}).get(one, name)],
                        all_days if name in _BEFORE_IT_TOO else days,
                    )
                    for name in daily
                    if name not in _NOT_BY_NAME
                }
                if told.get(Daily.JOBS_UNTIMED) and told[Daily.JOB_SECONDS] == 0:
                    told[Daily.JOB_SECONDS] = None  # all there was, nobody knows the time of
                lines.append({"level": level, "by": one, "begins": begin.isoformat(), **told})
    return lines


def _put_together(name: str, numbers: Sequence[int | None], days: range) -> int | None:
    if name in _AS_IT_ENDED:
        return numbers[days[-1]]
    known = [n for day in days if (n := numbers[day]) is not None]
    return sum(known) if len(known) == len(days) else None
