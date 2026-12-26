"""When there is time, and for what: `schedule.free` lists the hours that no entry takes, on the
days and in the hours that the config names, and `schedule.unplanned` the tasks that are due and
have no time set aside.

Meetings and time blocks take their time, personal's too; one of whole days takes its days. A
deadline takes none, nor does what is marked so (`free`), as a birthday is. What toft could not read
may be on in an hour that looks free, so each warning of the lists is one here too. An hour that is
over is not free any more."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from toft.contracts import Issue
from toft.core.days import WEEKDAYS, monday
from toft.core.errors import HandlerError, about
from toft.core.personal import own_part
from toft.dispatch import Outcome, Request
from toft_schedule import clock
from toft_schedule.base import ScheduleRead
from toft_schedule.changes import ABOUT
from toft_schedule.configs import ScheduleConfig
from toft_schedule.listing import DUE, due_tasks
from toft_schedule.occurring import next_ones
from toft_schedule.params import FreeParams, UnplannedParams
from toft_schedule.reading import Read, days_of, moments
from toft_schedule.telling import Line
from toft_schedule.times import length_text, parse_length

QUARTER = 15  # minutes: a day that has begun is free from the next quarter of an hour

type Gap = tuple[datetime, datetime]  # in UTC


def gaps(start: datetime, end: datetime, busy: Iterable[Gap], least: timedelta) -> Iterator[Gap]:
    """What is left of the time from `start` to `end` in pieces of `least` or more."""
    at = start
    for begins, ends in sorted(busy):
        if min(begins, end) - at >= least:
            yield at, min(begins, end)
        at = max(at, ends)
    if end - at >= least:
        yield at, end


def next_quarter(now: datetime) -> datetime:
    """The next quarter of an hour, or this minute when it is one."""
    whole = now.replace(second=0, microsecond=0)
    if whole < now:
        whole += timedelta(minutes=1)
    return whole + timedelta(minutes=-whole.minute % QUARTER)


class Free(ScheduleRead):
    """List the hours that are free, between the meetings and the time blocks.

    Monday to Friday from 09:00 to 17:00, unless the config of `schedule` says otherwise, and an
    hour or more: --length "30 min" for less."""

    name = "schedule.free"
    params_cls = FreeParams
    tables = {
        "free": {"day": str, "at": str, "until": str, "length": str, "minutes": int},
        "full": {"day": str, "why": str},
    }

    def on_handle(self, request: Request[FreeParams]) -> Outcome:
        p, its, here = request.params, self.entries, clock.zone()
        config = self.context.config
        assert isinstance(config, ScheduleConfig)
        with about("length"):
            least = timedelta(minutes=parse_length(p.length, "length", all_day=False))
        start, end = days_of(p.when, clock.today())
        busy, whole, warnings = self.taken(Read(its, start, end, here))
        now, free, full = next_quarter(clock.now()), list[Line](), list[Line]()
        for day in (start + timedelta(days=n) for n in range((end - start).days + 1)):
            if WEEKDAYS[day.weekday()] not in config.free_days:
                continue
            opens, closes = (at_clock(day, at, here) for at in config.hours)
            opens = max(opens, now)
            if opens >= closes:
                if day == clock.today():
                    full.append({"day": str(day), "why": "over for today"})
                continue
            if (why := whole.get(day)) is not None:
                full.append({"day": str(day), "why": why})
                continue
            found = [line_of(one, here) for one in gaps(opens, closes, busy, least)]
            free += found
            if not found:
                full.append({"day": str(day), "why": "nothing long enough"})
        report = {
            "from": str(start), "to": str(end), "zone": here.key,
            "length": length_text(int(least.total_seconds()) // 60, all_day=False),
            "free": free, "full": full, "days": list(config.free_days),
            "hours": f"{config.free_from}-{config.free_until}",
        }  # fmt: skip
        return Outcome(report=report, warnings=warnings)

    def taken(self, read: Read) -> tuple[list[Gap], dict[date, str], tuple[Issue, ...]]:
        """The times that are taken; the days that are, each with the title of what takes it; and
        what could not be read."""
        busy, whole, warnings = list[Gap](), dict[date, str](), list[Issue]()
        for personal in (False, True) if self.entries.level(False) == "tenant" else (False,):
            try:
                found = list(read.found(personal))
            except HandlerError as exc:
                if not personal:
                    raise
                message = f"personal's entries are left out, and may take some of it: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
                continue
            for one, title, _ in found:
                if one.kind == "deadline" or one.free:
                    continue
                own = None if one.change is None else one.change.title
                if not one.span.all_day:
                    busy.append(moments(one.span))
                    continue
                for n in range((one.span.last - one.span.first).days + 1):
                    whole.setdefault(one.span.first + timedelta(days=n), own or title)
        return busy, whole, (*warnings, *read.warnings())


def at_clock(day: date, at: time, here: ZoneInfo) -> datetime:
    """That time of the day by the clock here, in UTC; midnight is the end of the day."""
    ends = at == time.max
    wall = datetime.combine(day + timedelta(days=ends), time.min if ends else at, here)
    return wall.astimezone(UTC)


def line_of(one: Gap, here: ZoneInfo) -> Line:
    begins, ends = (at.astimezone(here) for at in one)
    minutes = int((one[1] - one[0]).total_seconds()) // 60
    return {
        "day": str(begins.date()),
        "at": f"{begins:%H:%M}",
        "until": f"{ends:%H:%M}" if ends.date() == begins.date() else "24:00",
        "length": length_text(minutes, all_day=False),
        "minutes": minutes,
    }


class Unplanned(ScheduleRead):
    """List the tasks due this week, or late, that no time is set aside for.

    Time is set aside by a time block that is about the task and is not over: toft schedule create
    TITLE --day fri --at 10:00 --kind time_block --about TASK. A task that waits for someone is not
    listed, nor are subtasks."""

    name = "schedule.unplanned"
    params_cls = UnplannedParams
    tables = {"tasks": DUE}

    def on_handle(self, request: Request[UnplannedParams]) -> Outcome:
        today = clock.today()
        until = monday(today) + timedelta(days=6)
        if request.params.when is not None:
            with about("when"):
                until = days_of(request.params.when, today)[1]
        due, warnings = due_tasks(self.context, f"..{until}", level=self.entries.level(False))
        due = [one for one in due if one["status"] != "waiting" and not one["parent_id"]]
        planned = self.planned([one["id"] for one in due])
        report: dict[str, Any] = {
            "until": str(until),
            "tasks": [one for one in due if one["id"] not in planned],
        }
        return Outcome(report=report, warnings=tuple(warnings))

    def planned(self, tasks: list[str]) -> set[str]:
        """Those of `tasks` that a time block is about, one that is not over."""
        its, here, now = self.entries, clock.zone(), clock.now()
        catalog = its.catalog() if tasks else None
        if catalog is None:
            return set()
        linked = self.context.dispatch(
            "artifacts.linked", ids=tasks, direction="in", type=ABOUT
        ).report["links"]
        with catalog:
            rows = catalog.entries({own_part(link["id"]) for link in linked})
            days = catalog.days(list(rows))
        active = {id_ for id_, one in its.about(list(rows)).items() if one["status"] == "active"}
        ahead = set()
        for id_ in active:
            if rows[id_].kind != "time_block":
                continue
            try:
                left = next_ones(rows[id_], days[id_], clock.today(), here, 2)
            except HandlerError:  # nobody can say when it is: the lists say so
                continue
            if any(one.span.end.astimezone(UTC) > now for one in left):
                ahead.add(id_)
        return {link["of"] for link in linked if own_part(link["id"]) in ahead}


HANDLERS = (Free, Unplanned)
