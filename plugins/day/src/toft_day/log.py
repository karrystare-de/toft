"""The day's log: its plan with what is ticked and the state of each task a line links to, and its
last entries. It is only read: the log is made when its owner asks for it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft_day.asked import Asked, Report
from toft_day.plan import KEY, About, closes, read_plan, says, words

LEFT_OUT = ("day",)  # the answer says it


def log(asked: Asked) -> Report:
    read = asked.read("docs.daily_lines", day=str(asked.day))
    now = read_plan(asked, read["plan"], asked.day)
    plan = [(one, None if now is None else now.about(one)) for one in read["plan"]]
    hint = _hint(read)
    if asked.wide:
        report = {key: value for key, value in read.items() if key not in LEFT_OUT}
        report |= {"plan": [_whole(*one) for one in plan], "entries": report.pop("log")}
    else:
        report = {
            "title": read["title"],
            "id": read["id"],
            "plan": [_line(*one) for one in plan],
            "plan_after": read["plan_after"],
            "unticked": read["unticked"],
            "unticked_elsewhere": read["unticked_elsewhere"],
            "entries": [{"at": one["at"], "text": words(one)} for one in read["log"]],
            "entries_before": read["log_before"],
        }
        if offer := read["offer"]:
            report["offer"] = offer
    return report if hint is None else report | {"hint": hint}


def _whole(line: Mapping[str, Any], about: About | None) -> Report:
    """A line as a page has it, with what it is about and which task a tick of it marks done.
    `tasks` is None when that is not known."""
    links = [one for one in line["links"] if one["type"] == "task"]
    return {
        **line,
        "says": says(line, about),
        "links": len(links),
        "tasks": None if about is None and links else list(about.tasks) if about else [],
        "alike": about.alike if about else 0,
        "closes": closes(line, about),
    }


def _line(line: Mapping[str, Any], about: About | None) -> Report:
    if about is None:
        state = "not known" if any(one["type"] == "task" for one in line["links"]) else ""
    elif about.alike and about.links == 1:
        state = f"{about.alike} open tasks are called so"
    else:
        state = ", ".join(one["status"] for one in about.tasks)
    text = "  " * line["deep"] + words(line)
    return {
        "line": line["line"],
        "key": line["key"][:KEY] or None,
        "ticked": line["ticked"],
        "text": text,
        "task": state or None,
    }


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
    left = next((one for one in read["plan"] if one["ticked"] is False), None)
    if left is None or read["read_only"]:
        return None
    return f"Tick a line by its number and key: toft day tick {left['line']} {left['key'][:KEY]}"
