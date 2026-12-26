"""What the schedule has on the day, by the hour: what is over, what is on now and what is next."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from toft_day.asked import Asked, Report

TOLD = ("when", "state", "title", "id")


def schedule(asked: Asked) -> Report:
    level = {"level": asked.own_level} if asked.own else {}
    # the tasks that are due have a part of their own, and fail there
    found = asked.read("schedule.list", when=str(asked.day), tasks=False, **level)["entries"]
    coming = [begins for one in found if one["at"] and (begins := _moment(one["start"])) > asked.at]
    next_ = min(coming, default=None)
    lines = [{**one, "when": when(asked, one), "state": state(asked, one, next_)} for one in found]
    report: Report = {"total": len(lines)}
    if asked.wide:
        now = asked.at.astimezone().isoformat(timespec="minutes")
        report = {"entries": lines, "now": now, **report}
    else:
        report = {"entries": [{key: one[key] for key in TOLD} for one in lines], **report}
        at_hand = [one for one in lines if one["join"] and one["state"] in ("on now", "next")]
        if at_hand:  # whole: a table would cut an address
            report["join"] = [f"{one['title']}: {one['join']}" for one in at_hand]
    if not lines:
        report["hint"] = asked.none(
            "Nothing is on today. Add something: "
            "toft schedule create 'DBA review' --day today --at 14:30"
        )
    return report


def when(asked: Asked, one: Mapping[str, Any]) -> str:
    """When it is on that day: `14:30-15:15`, or from or until when, of what lasts over midnight."""
    day = str(asked.day)
    before, after = one["day"] < day, one["last_day"] > day
    if one["at"] is None or before and after:
        return "all day"
    until = "24:00" if one["until"] == "00:00" else one["until"]  # it ends with its last day
    if before:
        return f"until {until}"
    if one["until"] is None:
        return str(one["at"])
    return f"from {one['at']}" if after else f"{one['at']}-{until}"


def state(asked: Asked, one: Mapping[str, Any], next_: datetime | None) -> str | None:
    """`over`, `on now` or `next`, by the moment of the call; None for what comes later, and for
    whole days."""
    if one["at"] is None:
        return None
    start, end = _moment(one["start"]), _moment(one["end"])
    if start > asked.at:
        return "next" if start == next_ else None
    return "on now" if asked.at < end else "over"


def _moment(at: str) -> datetime:
    return datetime.fromisoformat(at)
