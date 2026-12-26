"""The day's log: its plan with what is ticked and the state of each task a line links to, and its
last entries. It is only read: the log is made when its owner asks for it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft_day.asked import Asked, Report
from toft_day.tasks import states
from toft_day.ticking import closes, linked

LEFT_OUT = ("day",)  # the answer says it


def log(asked: Asked) -> Report:
    read = asked.read("docs.daily_lines", day=str(asked.day))
    named = {id_ for one in read["plan"] for id_ in linked(one)}
    now = states(asked, sorted(named))
    hint = _hint(read)
    if asked.wide:
        plan = [_whole(one, _tasks(one, now)) for one in read["plan"]]
        report = {key: value for key, value in read.items() if key not in LEFT_OUT}
        report |= {"plan": plan, "entries": report.pop("log")}
    else:
        report = {
            "title": read["title"],
            "id": read["id"],
            "plan": [_line(one, _tasks(one, now)) for one in read["plan"]],
            "plan_after": read["plan_after"],
            "unticked": read["unticked"],
            "unticked_elsewhere": read["unticked_elsewhere"],
            "entries": [{"at": one["at"], "text": words(one)} for one in read["log"]],
            "entries_before": read["log_before"],
        }
        if offer := read["offer"]:
            report["offer"] = offer
    return report if hint is None else report | {"hint": hint}


def words(line: Mapping[str, Any]) -> str:
    return "".join(part["text"] for part in line["says"])


def _tasks(line: Mapping[str, Any], now: Mapping[str, Report] | None) -> list[Report] | None:
    """The tasks a line of the plan links to, as they are now; None when that is not known."""
    ids = linked(line)
    if now is None and ids:
        return None
    return [now[id_] for id_ in ids if now and id_ in now]


def _whole(line: Mapping[str, Any], tasks: Sequence[Report] | None) -> Report:
    """A line as a page has it, with which task a tick of it marks done."""
    shown = {key: value for key, value in line.items() if key != "links"}  # `tasks` says them
    return {**shown, "tasks": tasks, "closes": closes(line, tasks)}


def _line(line: Mapping[str, Any], tasks: Sequence[Report] | None) -> Report:
    state = "not known" if tasks is None else ", ".join(one["status"] for one in tasks)
    text = "  " * line["deep"] + words(line)
    return {"line": line["line"], "ticked": line["ticked"], "text": text, "task": state or None}


def _many(lines: int) -> str:
    return "1 line" if lines == 1 else f"{lines} lines"


def _hint(read: Mapping[str, Any]) -> str | None:
    if read["id"] is None:
        make = "Make it from its template: toft docs daily"
        if offer := read["offer"]:
            return (
                f"There is no log of today yet, and the last one, of {offer['day']}, has "
                f"{_many(offer['lines'])} not ticked, which can be carried over. {make}"
            )
        return f"There is no log of today yet. {make}"
    if read["status"] != "active":
        return f"Today's log is in the trash. Bring it back: toft docs restore {read['id']}"
    if offer := read["offer"]:
        return (
            f"The log of {offer['day']} has {_many(offer['lines'])} not ticked. Carry them over: "
            "toft docs daily-carry (--dry-run shows them, --leave leaves them there)"
        )
    if not read["plan"] and not read["log"]:
        return "The log is empty. Write in it: toft log 'Restarted the slot'"
    return None
