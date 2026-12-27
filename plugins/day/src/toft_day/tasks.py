"""The day's tasks: those that are to be done today and those that were before, with who is to be
chased, and how what each is about ran last."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from toft.core.personal import personal_part
from toft_day.asked import Asked, Report

TASKS = 200  # lines; `total` counts the rest
RUNS = ("pipeline", "preset")  # what a task can be about that runs


def tasks(asked: Asked) -> Report:
    until, level = f"..{asked.day}", {"level": asked.own_level} if asked.own else {}

    def read(due: str, limit: int, **which: Any) -> Report:
        return asked.read("work.list", due=due, limit=limit, today=str(asked.day), **which, **level)

    found = read(until, TASKS)
    due, total = found["tasks"], found["total"]
    late, to_chase = (sum(one[which] for one in due) for which in ("late", "to_chase"))
    if total > len(due):
        late = read("late", 1)["total"]
        to_chase = read(until, 1, status="waiting")["total"]
    about = ran_last(asked, [one["id"] for one in due])
    lines = [line(asked, one, about) for one in due]
    report: Report = {"due": lines, "total": total, "late": late, "to_chase": to_chase}
    if not total:
        report["hint"] = asked.none(
            "Nothing is due. Plan something: toft work add 'Call Anna today'"
        )
    elif total > len(due):
        report["hint"] = f"{total - len(due)} more: toft work list --due ..today"
    return report


def line(asked: Asked, one: Mapping[str, Any], about: Mapping[str, list[Report]] | None) -> Report:
    note, runs = chase(one), None if about is None else about.get(one["id"], [])
    if asked.wide:
        return {**one, "note": note, "runs": runs}
    return {
        "title": one["title"],
        "due": one["due"],
        "late": one["late"],
        "note": note,
        "last_run": None if not runs else ", ".join(map(_in_words, runs)),
        "id": one["id"],
    }


def chase(task: Mapping[str, Any]) -> str | None:
    """What is to be done about a task that waits for somebody, from the day it was given on."""
    if not task["to_chase"]:
        return None
    who = task["waiting_for"]
    return f"Chase: {who}" if who else "Chase it"


def _in_words(run: Mapping[str, Any]) -> str:
    how = (run["last_status"] or "never ran") if run["known"] else "not known"
    return f"{run['name']}: {how}"


def ran_last(asked: Asked, ids: Collection[str]) -> dict[str, list[Report]] | None:
    """For each of these tasks that links to a pipeline or a preset, each of those with its last
    run; None when that is not known, as a warning says then."""
    if not ids:
        return {}
    said = asked.read_beside("what the tasks are about", "artifacts.linked", ids=list(ids))
    if said is None:
        return None
    links = [one for one in said["links"] if one["end_type"] in RUNS and one["status"] == "active"]
    last: dict[str, Mapping[str, Any]] = {}
    of = {one["end_type"] for one in links}
    if "pipeline" in of and (read := asked.read_beside(_LAST, "pipeline.list", inputs=False)):
        last |= {one["id"]: one | {"last_at": one["last_started"]} for one in read["pipelines"]}
    if "preset" in of and (read := asked.read_beside(_LAST, "runs.presets")):
        last |= {one["id"]: one | {"last_at": one["last_run_at"]} for one in read["presets"]}
    found: dict[str, dict[str, Report]] = {}
    for one in links:
        found.setdefault(one["of"], {})[one["id"]] = _run(asked, one, last.get(one["id"]))
    return {task: list(runs.values()) for task, runs in found.items()}


_LAST = "how what a task is about ran last"


def _run(asked: Asked, link: Mapping[str, Any], last: Mapping[str, Any] | None) -> Report:
    away = asked.own_level == "tenant" and personal_part(link["id"]) is not None
    return {
        "type": link["end_type"],
        "id": link["id"],
        "name": link["name"],
        "known": last is not None and not away,  # personal's runs stand in Personal alone
        "last_status": last and last["last_status"],
        "last_run": last and last["last_run"],
        "last_at": last and last["last_at"],
    }
