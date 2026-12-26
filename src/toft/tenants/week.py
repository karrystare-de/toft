"""`tenant.week`: when the owner is busy in one week, over all levels (the design, "The global
schedule"). Of an entry it tells the time and the length, whichever level it is of: the gate lets
nothing else out (`toft.tenants.gate`). What personal's are is in personal's own schedule.

An archived tenant is not in it: nobody has a meeting there any more."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from toft.core.days import day_text, monday, parse_day
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Outcome, Request
from toft.tenants import gate, service, uncounted
from toft.tenants.base import TenantCommand

_FIRST = date(1970, 1, 5)  # a Monday: Windows reckons no local time of the year before


@dataclass(frozen=True, kw_only=True)
class WeekParams(Params):
    day: str | None = field(
        default=None,
        metadata={
            "help": "A day of the week to show: 28 Dec, 2026-12-28, next week; left out, today.",
            "positional": True,
        },
    )


class Week(TenantCommand):
    """Show when you are busy in a week, over all levels: from when until when, and never what for.

    The meetings and the time blocks of personal and of each tenant that is not archived, whole days
    first, by this computer's clock. What takes no time is not here: a deadline, or a birthday.
    What personal's are, toft --tenant personal schedule list tells. A level whose entries can't all
    be read is told in `unread`: an hour that looks free may not be."""

    name = "tenant.week"
    params_cls = WeekParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    full_help = True
    tables = {
        "busy": {
            "day": str, "at": str, "until": str, "minutes": int, "level": str, "all_day": bool,
            "last_day": str,
        },
        "unread": {"level": str, "module": str, "code": str},
    }  # fmt: skip

    def on_handle(self, request: Request[WeekParams]) -> Outcome:
        now = self.context.called_at.astimezone()
        day = now.date()
        if request.params.day is not None:
            day = parse_day(request.params.day, "day", day)
        first = monday(day)
        if first < _FIRST:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`day` is before {day_text(_FIRST)}: no earlier week is told",
                "Your entries of then are in the schedule of each level: toft --tenant NAME "
                f"schedule list {day}",
            )
        last = first + timedelta(days=6)
        report: dict[str, Any] = {
            "from": first.isoformat(), "to": last.isoformat(),
            "now": now.isoformat(timespec="minutes"), "busy": [], "unread": [],
        }  # fmt: skip
        warnings = []
        for row in service.list_tenants(toft_home()):
            if row["status"] != "active":
                continue
            level, taken = row["name"], self._taken(row["name"], first, last)
            report["busy"] += _lines(level, taken)
            codes = {**taken.unread, **dict.fromkeys(taken.left_out, uncounted.LEFT_OUT)}
            report["unread"] += [
                {"level": level, "module": module, "code": code} for module, code in codes.items()
            ]
            warnings += uncounted.warnings(level, taken.unread)
            if many := sum(taken.left_out.values()):
                warnings.append(uncounted.left_out(level, many))
        report["busy"].sort(key=_order)
        return Outcome(report=report, warnings=tuple(warnings))

    def _taken(self, level: str, first: date, last: date) -> gate.Taken:
        days = {"since": first.isoformat(), "until": last.isoformat()}
        try:
            answers = self.context.tally_level(level, **days, busy=True)
        except HandlerError as exc:
            return gate.not_told(exc.code)
        return gate.busy(answers)


def _order(line: Mapping[str, Any]) -> tuple[Any, ...]:
    """The whole days of a day first, then by the moment: an hour that comes twice is in order."""
    moments = (datetime.fromisoformat(line[end]) for end in ("start", "end"))
    return line["day"], not line["all_day"], *moments


def _lines(level: str, taken: gate.Taken) -> list[dict[str, Any]]:
    """The times by this computer's clock, under the names that the schedule has for them."""
    whole = [
        {
            "level": level, "day": first.isoformat(), "at": None, "until": None,
            "last_day": last.isoformat(), "all_day": True, "minutes": None,
            "start": first.isoformat(), "end": last.isoformat(),
        }
        for first, last in taken.days
    ]  # fmt: skip
    return whole + [_timed(level, begin, end) for begin, end in taken.times]


def _timed(level: str, begin: datetime, end: datetime) -> dict[str, Any]:
    start, stop = begin.astimezone(), end.astimezone()
    # one that ends at midnight ends with the day before
    last = (max(begin, end - timedelta(minutes=1))).astimezone().date()
    return {
        "level": level, "day": start.date().isoformat(), "at": f"{start:%H:%M}",
        "until": f"{stop:%H:%M}", "last_day": last.isoformat(), "all_day": False,
        "minutes": int((end - begin).total_seconds()) // 60,
        "start": start.isoformat(timespec="minutes"), "end": stop.isoformat(timespec="minutes"),
    }  # fmt: skip
