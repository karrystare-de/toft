"""What a module tells the global view of a level: how many of its things the level holds now
(`Held`), how much was done on each day (`Daily`), when something was last done there, and when its
owner is busy (`Busy`). Numbers, lengths of time and moments, and nothing else, under the names that
stand here.

A module that keeps records says in its `ModuleSpec.tally` which of these it tells, and by which
operation: one of this base (`TallyHandler`), hidden and child-only. The tenants module asks every
level's through the gateway (`TenantGateway.tally`) and lets no answer out that is anything else
(`toft.tenants.gate`)."""

from __future__ import annotations

from abc import abstractmethod
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from functools import cached_property
from typing import Any, NamedTuple

from toft.contracts import ExecutionResult
from toft.core.ages import stamp
from toft.core.ids import first_id
from toft.core.params import Params
from toft.dispatch.handler import Handler, Outcome, Request


class Held(StrEnum):
    """What a level holds now: how many, or how many bytes."""

    DOCUMENTS = "documents"
    TASKS = "tasks"
    OPEN_TASKS = "open_tasks"
    PROJECTS = "projects"
    LAKE_TABLES = "lake_tables"
    RUNTIMES = "runtimes"
    SCOPES = "scopes"
    PROFILES = "profiles"
    QUERIES = "queries"
    PIPELINES = "pipelines"
    LOOKUPS = "lookups"
    ENTRIES = "entries"  # of its schedule
    BYTES = "bytes"  # of every scope
    LAKE_BYTES = "lake_bytes"  # of those the lakes'
    UNREAD = "unread_folders"  # folders that could not be read, so that their bytes are in neither


class Daily(StrEnum):
    """What is told of each day: how much was done on it, or how it was as the day ended."""

    RUNS = "runs"
    FAILED = "failed"
    JOB_SECONDS = "job_seconds"
    JOBS_UNTIMED = "jobs_untimed"  # begun then, and not in `job_seconds`: nobody knows their time
    DONE = "done"
    OPEN = "open"
    OVERDUE = "overdue"
    CREATED = "created"
    CHANGED = "changed"  # how many documents: one, however often it was saved on the day
    CHANGED_BY_WEEK = "changed_by_week"  # each on the first day of a week that it was changed on
    CHANGED_BY_MONTH = "changed_by_month"  # and of a month: added up, their weeks and months
    MEETING_SECONDS = "meeting_seconds"  # up to now
    BLOCK_SECONDS = "block_seconds"  # of time blocks, up to now
    LAKE_SIZE = "lake_size"  # bytes, as the day ended
    LAKE_GROWTH = "lake_growth"  # bytes, less than nothing where more went than came


# what takes longer the more a level holds: told only to who asks for it (`TallyParams.sizes`)
SIZES = frozenset((Held.BYTES, Held.LAKE_BYTES, Held.UNREAD, Daily.LAKE_SIZE, Daily.LAKE_GROWTH))


@dataclass(frozen=True)
class Tallied:
    """`ModuleSpec.tally`: the module's operation that tells, and what it tells; `busy`: it says
    when the level's owner is busy, too."""

    operation: str
    held: tuple[Held, ...] = ()
    daily: tuple[Daily, ...] = ()
    busy: bool = False


@dataclass(frozen=True, kw_only=True)
class TallyParams(Params):
    since: str = field(metadata={"help": "The first day, as 2026-12-01."})
    until: str = field(metadata={"help": "The last day: today, but for `busy`."})
    sizes: bool = field(
        default=False, metadata={"help": "Tell what the files take too, which may take long."}
    )
    busy: bool = field(
        default=False,
        metadata={"help": "Tell when the level's owner is busy on those days, and nothing else."},
    )


class Span:
    """The days from `since` to `until`, both with it, by the clock of this computer: a day of 23
    or of 25 hours is as long as it was. Every module of every level is given one of its own, and
    most ask it little, so it works out what it is asked for."""

    def __init__(self, since: date, until: date) -> None:
        self.since, self.until = since, until
        self.days = [since + timedelta(days=n) for n in range((until - since).days + 1)]

    @cached_property
    def moments(self) -> list[float]:
        """In seconds since 1970, each day's midnight and the one after the last day."""
        return [_midnight(day).timestamp() for day in (*self.days, self.until + timedelta(days=1))]

    @cached_property
    def _starts(self) -> list[str]:
        """These as a catalog writes them, with no zone and no part of a second: less than every
        form that a catalog has of that moment."""
        return [f"{at:%Y-%m-%dT%H:%M:%S}" for at in self._utc()]

    @cached_property
    def _ids(self) -> list[str]:
        """And as the least id that is made then."""
        return [first_id(at) for at in self._utc()]

    def _utc(self) -> Iterator[datetime]:
        return (datetime.fromtimestamp(at, UTC) for at in self.moments)

    def __len__(self) -> int:
        return len(self.days)

    @property
    def begins(self) -> str:
        """The first day's midnight, to compare a catalog's times in UTC with as text."""
        return self._starts[0]

    @property
    def ends(self) -> str:
        """The midnight after the last day."""
        return self._starts[-1]

    def day_of(self, stored: str) -> int:
        """Which of the days `stored`, a catalog's time in UTC, falls on, from 0: -1 for one
        before them, and their number for one after them."""
        return bisect_right(self._starts, stored) - 1

    def made_on(self, id_: str) -> int:
        """Which of the days the thing with this id was made on, told as `day_of` tells it."""
        return bisect_right(self._ids, id_) - 1

    def counted(self, stored: Iterable[str]) -> list[int]:
        """How many of `stored`, a catalog's times, fall on each day."""
        return self.count(self.day_of(one) for one in stored)

    def count(self, days: Iterable[int]) -> list[int]:
        """How many of `days`, each as `day_of` tells it, are each day."""
        found = [0] * (many := len(self))
        for day in days:
            if 0 <= day < many:
                found[day] += 1
        return found

    def seconds(self, begin: datetime, end: datetime) -> dict[int, float]:
        """The seconds from `begin` to `end` that fall on each day, of the days that have some."""
        first, last = begin.timestamp(), end.timestamp()
        found = {}
        for day in range(max(0, bisect_right(self.moments, first) - 1), len(self)):
            start, stop = self.moments[day], self.moments[day + 1]
            if start >= last:
                break
            if (took := min(last, stop) - max(first, start)) > 0:
                found[day] = took
        return found


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time()).astimezone()


@dataclass(frozen=True)
class Tally:
    """What an operation of this kind reports. Of `daily`, a list is as long as the days are many,
    and None in it says that this can't be known of the day. A number that can't be known now is
    None too, never 0 and never what the rest come to: `unread` says why, in an error's code."""

    held: Mapping[Held, int | None] = field(default_factory=dict)
    daily: Mapping[Daily, Sequence[int | None]] = field(default_factory=dict)
    first: str | None = None  # when the first thing it keeps was made or done: a catalog's time
    last_active: str | None = None  # when something was last done there: one, too
    unread: str | None = None  # what kept some of it from being read, as FOLDER_UNREADABLE

    def report(self) -> dict[str, Any]:
        return {
            "held": {str(name): number for name, number in self.held.items()},
            "daily": {str(name): list(days) for name, days in self.daily.items()},
            "first": self.first,
            "last_active": self.last_active,
            "unread": self.unread,
        }


@dataclass(frozen=True)
class Busy:
    """When the level's owner is busy: from when until when, and nothing of what it is. `times` are
    moments, `days` whole days, the first and the last; `left_out`: how many more there may be, as
    nobody can say when they are."""

    times: Sequence[tuple[datetime, datetime]] = ()
    days: Sequence[tuple[date, date]] = ()
    left_out: int = 0

    def report(self) -> dict[str, Any]:
        return {
            "times": [[stamp(at) for at in one] for one in self.times],
            "days": [[day.isoformat() for day in one] for one in self.days],
            "left_out": self.left_out,
        }


class TallyHandler(Handler):
    """Tell the global view how much the module keeps here, in numbers and moments alone.

    It makes no catalog, and what a level has nothing of is 0."""

    params_cls = TallyParams
    safety_tier = "S0"
    hidden = True
    child_only = True
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[TallyParams]) -> Outcome:
        p = request.params
        span = Span(date.fromisoformat(p.since), date.fromisoformat(p.until))
        if p.busy:
            return Outcome(report=self.busy(span).report())
        return Outcome(report=self.tally(span, sizes=p.sizes).report())

    def away(self, type_: str) -> set[str]:
        """The ids of the level's artifacts of this type that no list shows, as they are archived
        or superseded: they are not counted."""
        return set(self.context.read("artifacts.away", type=type_).report["ids"])

    @abstractmethod
    def tally(self, span: Span, *, sizes: bool) -> Tally:
        """What its `ModuleSpec.tally` says it tells; without `sizes`, nothing of `SIZES`."""

    def busy(self, span: Span) -> Busy:
        """When the level's owner is busy on these days: of a module whose `ModuleSpec.tally` says
        that it tells it, which is asked and no other."""
        raise NotImplementedError


class Told(NamedTuple):
    """What one module of a level answered."""

    module: str
    tallied: Tallied
    result: ExecutionResult
