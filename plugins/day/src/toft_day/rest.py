"""The other parts of the day: what waits in the Inbox, the pipelines whose inputs are newer than
what they last read, and how old the last backup is."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft_day.asked import Asked, Report, local_time

CAPTURES = 3  # the last ones; `total` counts the rest
# what the backups' doctor finds that is no reason to back up today
NOT_TODAY = ("BACKUP_SAME_DISK", "BACKUP_LEFTOVER")


def inbox(asked: Asked) -> Report:
    waiting = asked.read("inbox.list", limit=CAPTURES)["captures"]
    lines = waiting if asked.wide else [_capture(one) for one in waiting]
    total = len(waiting)
    if total == CAPTURES:
        counts = asked.read("artifacts.counts", unsorted=True, level=asked.own_level)["counts"]
        total = next((one["artifacts"] for one in counts if one["filter"] == "total"), total)
    report: Report = {"total": total, "captures": lines}
    hint = asked.none("Nothing waits. Keep a thought: toft capture 'Ask Bo about the lock'")
    return report | {"hint": hint if not total else "Sort them: toft inbox list"}


def _capture(one: Mapping[str, Any]) -> Report:
    return {
        "name": one["name"],
        "kind": one["kind"],
        "captured": local_time(one["captured"]),
        "id": one["id"],
    }


def pipelines(asked: Asked) -> Report:
    every = asked.read("pipeline.list", inputs=True)["pipelines"]
    behind = [one for one in every if one["inputs_detail"]["state"] == "newer"]
    # toft knows no version of a database, an address or a file
    not_known = sum(one["inputs_detail"]["state"] == "not_known" for one in every)
    if behind:
        hint = "Run one: toft pipeline run NAME"
    elif not every:
        hint = asked.none("There are no pipelines here. Make one: plugins/pipeline/README.md")
    else:
        hint = asked.none("No table is known to be newer than what a pipeline read of it last.")
        if not_known:
            hint += f" Of {not_known} that nobody can say: toft pipeline list tells why."
    return {
        "behind": [_behind(asked, one) for one in behind],
        "total": len(every),
        "not_known": not_known,
        "hint": hint,
    }


def _behind(asked: Asked, one: Mapping[str, Any]) -> Report:
    inputs = one["inputs_detail"]
    if asked.wide:
        kept = ("id", "name", "rev", "last_run", "last_status", "last_started", "problem")
        return {key: one[key] for key in kept} | {
            "newer": list(inputs["newer"]),
            "after": list(inputs["after"]),
        }
    return {
        "name": one["name"],
        "newer": ", ".join(table["table"] for table in inputs["newer"]),
        "after": ", ".join(inputs["after"]) or None,
        "last_run": one["last_started"] and local_time(one["last_started"]),
    }


def backup(asked: Asked) -> Report:
    result = asked.context.read("backup.doctor")
    found = [one for one in result.warnings if one.code not in NOT_TODAY]
    report: Report = {
        "newest": result.report.get("newest"),
        "old": any(one.code == "BACKUP_OLD" for one in found),
    }
    if asked.wide:
        problems = [{"code": one.code, "message": one.message, "hint": one.hint} for one in found]
        return report | {"problems": problems}
    report["problems"] = [one.message for one in found]  # whole: a table would cut them
    return report | {"hint": found[0].hint} if found else report
