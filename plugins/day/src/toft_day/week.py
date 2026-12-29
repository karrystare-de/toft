"""`day.week`: a week as its review looks back at it, in four parts: what got done, what is still
open, what was written and what failed.

It is read as the day is (`toft_day.show`): each part by itself, and one that can't be read, or is
not whole, is named, never told as an empty one. A week is Monday to Sunday by this computer's days,
and a level looks back at its own things alone. What got done, was written and failed is of the days
of that week; what is still open is as it is now, of a week before the last one without what was
made after it (`toft_day.deciding`)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial
from typing import Any

from toft.core.ages import stamp
from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Request
from toft_day import clock
from toft_day.asked import Asked, Report, local_time
from toft_day.catalog import NO_FAILURE
from toft_day.closed import closed
from toft_day.deciding import EVERY, Open, still_open
from toft_day.failures import said_refused
from toft_day.finished import reviews, told
from toft_day.left_behind import rests
from toft_day.show import gathered, parts_wanted
from toft_day.update import of_week
from toft_day.weeks import WEEK_HELP, Week, week_named

LINES = 50  # of each list in a terminal; each says how many there are
WIDE = 500  # and for a page, but for what is to decide, of which it has every one
JUST_BEFORE = timedelta(milliseconds=1)  # `runs.failures` has what ended after a moment


def done(asked: Asked, week: Week) -> Report:
    tasks, dropped = (closed(asked, week.monday, week.sunday, how) for how in ("done", "dropped"))
    report: Report = {
        "tasks": _lines(asked, tasks, _task_done),
        "total": len(tasks),
        "dropped": len(dropped),
    }
    if not tasks:
        report["hint"] = asked.none("No task got done. When one is: toft work set-status done TASK")
    return _more(report, "tasks", "toft work list --status done --closed "
                 f"{week.monday}..{week.sunday} --subtasks")  # fmt: skip


def _task_done(one: Mapping[str, Any]) -> Report:
    return {
        "title": one["title"],
        "closed": local_time(one["closed_at"]),
        "part_of": one["part_of"],
        "id": one["id"],
    }


def open_(asked: Asked, week: Week) -> Report:
    left = still_open(asked, week)
    most = EVERY if asked.wide else LINES
    planned: Report = {
        "last": left.last,
        "total": len(left.planned),
        "tasks": _lines(asked, left.soon, _task_planned),
    }
    if not left.soon:
        planned["hint"] = asked.none(
            "No task has a day until then. Give one: toft work set-due mon TASK"
        )
    report: Report = {
        "to_decide": left.to_decide,
        "tasks": _lines(asked, left.tasks, _task_open, most),
        "captures": _lines(asked, left.captures, _capture, most),
        "planned": planned,
    }
    if left.unlisted:
        report["unlisted"] = left.unlisted
    if left.later:
        report["later"] = left.later  # made after the week, so of a later review
    if not left.to_decide:
        report["hint"] = asked.none(
            "Nothing is left to plan or to drop. What is planned: toft day show tasks"
        )
        return report
    hidden = left.to_decide - left.unlisted - len(report["tasks"]) - len(report["captures"])
    rest = f"{hidden} more: toft day week --parts open --wide. " if hidden else ""
    report["hint"] = rest + how_to_decide(left)
    return report


def how_to_decide(left: Open) -> str:
    """What to do about what is left, of each kind there is."""
    how = []
    if left.tasks:
        how.append(
            "Plan a task (toft work set-due mon TASK, or a time block of the schedule about it) or "
            "drop it (toft work set-status dropped TASK)."
        )
    if left.captures:
        how.append(
            "File a capture (toft inbox sort CAPTURE) or delete it (toft inbox delete CAPTURE)."
        )
    if left.unlisted:
        how.append(
            f"Bring back {left.unlisted} task(s) of which a half is lost (toft work doctor "
            "--repair; of one that stopped halfway, a minute after that)."
        )
    return " ".join(how)


def _task_open(one: Mapping[str, Any]) -> Report:
    return {
        "title": one["title"],
        "due": one["due"],
        "waiting_for": one["waiting_for"],
        "part_of": one["part_of"],
        "steps": len(one["steps"]),
        "id": one["id"],
    }


def _task_planned(one: Mapping[str, Any]) -> Report:
    return {key: one[key] for key in ("title", "due", "time_block", "id")}


def _capture(one: Mapping[str, Any]) -> Report:
    return {
        "name": one["name"],
        "kind": one["kind"],
        "captured": local_time(one["captured"]),
        "id": one["id"],
    }


def written(asked: Asked, week: Week) -> Report:
    """The documents of the week, but for the reviews: they are of the weeks, not of the work. Nor
    is what a finish left that was cut short."""
    but = [*reviews(asked), *(one.id for one in rests(asked))]
    said = asked.read(
        "docs.written", first=str(week.monday), last=str(week.sunday), but=but,
        limit=WIDE if asked.wide else LINES,
    )  # fmt: skip
    report: Report = {
        "documents": _lines(asked, said["documents"], _document),
        "total": said["total"],
        "logs": said["logs"] if asked.wide else len(said["logs"]),
    }
    if not said["total"]:
        report["hint"] = asked.none(
            "No document was made or changed. Write one: toft docs new 'A title'"
        )
    return _more(report, "documents", "toft docs list")


def _document(one: Mapping[str, Any]) -> Report:
    kept = {key: one[key] for key in ("title", "kind", "new", "versions", "id")}
    return kept | ({"draft": True} if one["draft"] else {})


def failed(asked: Asked, week: Week) -> Report:
    """The runs that ended badly in the week. One whose end nobody saw is of the week it began."""
    begins = stamp(week.begins)
    read = asked.read(
        "runs.failures", since=stamp(week.begins - JUST_BEFORE), until=stamp(week.ends),
        limit=EVERY, **NO_FAILURE,
    )  # fmt: skip
    found = [one for one in read["failures"] if (one["ended_at"] or one["started_at"]) >= begins]
    report: Report = {
        "runs": _lines(asked, found, _run),
        "total": len(found),
        "still": sum(one["ran_well"] is None for one in found),
    }
    if read["deleted"] is not None:  # runs of the week, so nobody knows whether more failed
        report["deleted"] = read["deleted"]
    if refused := read["refused"]:
        report["refused"] = refused
    if found:
        report["hint"] = "What happened: toft runs show RUN_ID, and toft runs log RUN_ID"
    elif "deleted" not in report:
        more = said_refused(refused) if refused else "Every run: toft runs list"
        report["hint"] = asked.none(f"Nothing failed. {more}")
    return report


def _run(one: Mapping[str, Any]) -> Report:
    well = one["ran_well"]
    return {
        "operation": one["operation"],
        "about": one["about"],
        "status": one["status"],
        "ended": one["ended_at"] and local_time(one["ended_at"]),
        "error": one["error"],
        "ran_well": well and local_time(well["at"]),
        "run_id": one["run_id"],
    }


def _lines(
    asked: Asked,
    found: Any,
    line: Callable[[Mapping[str, Any]], Report],
    most: int | None = None,
) -> list[Report]:
    """The first of them: whole ones for a page, and what a person reads for a terminal."""
    kept = list(found[: most or (WIDE if asked.wide else LINES)])
    return kept if asked.wide else [line(one) for one in kept]


def _more(report: Report, lines: str, how: str) -> Report:
    left = report["total"] - len(report[lines])
    return report | {"hint": f"{left} more: {how}"} if left else report


# the parts of the week, in the order that a terminal prints them
PARTS: dict[str, Callable[[Asked, Week], Report]] = {
    "done": done,
    "open": open_,
    "written": written,
    "failed": failed,
}
# what it has only when it is asked for by name
NAMED: dict[str, Callable[[Asked, Week], Report]] = {"update": of_week}


@dataclass(frozen=True, kw_only=True)
class WeekParams(Params):
    week: str = field(default="this", metadata={"help": f"Which: {WEEK_HELP}", "positional": True})
    parts: list[str] = field(
        default_factory=list,
        metadata={
            "help": f"Only these parts (default: every one): {', '.join(PARTS)}. Or `update`: what "
            "to tell others of it."
        },
    )
    wide: bool = field(
        default=False, metadata={"help": "All there is of each line, as the console's page has it."}
    )


class ShowWeek(Handler):
    """Show a week: what got done, what is still open, what was written and what failed.

    What is still open is as it is now (of a week before the last one, without what was made after
    it: `later`), and says how many of it have no day to come and no time block: those are to plan
    or to drop before the week can be finished. A week that was finished has nothing left to decide,
    and shows it only when it is asked for. Only this level's own things are here; personal's are in
    personal. A part that can't be read is named under `not_known`, and
    one of which something is missing under `not_whole`, with why."""

    name = "day.week"
    module = "day"
    params_cls = WeekParams
    safety_tier = "S0"
    reads_only = True
    recorded = False

    def on_handle(self, request: Request[WeekParams]) -> Outcome:
        p = request.params
        asked = Asked(context=self.context, at=clock.now(), wide=p.wide, own=True)
        week = week_named(p.week, asked.day)
        report: Report = {
            "week": week.name,
            "first": str(week.monday),
            "last": str(week.sunday),
            "over": asked.day > week.sunday,
        }
        if p.wide:
            report |= {"day": str(asked.day), "at": stamp(asked.at)}
        wanted = parts_wanted(p.parts, PARTS, NAMED, "week")
        report |= told(asked, week)
        if report.get("finished") and not p.parts:
            wanted.remove("open")
        reads = {name: partial((PARTS | NAMED)[name], week=week) for name in wanted}
        return gathered(asked, report, reads)


HANDLERS = (ShowWeek,)
