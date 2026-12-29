"""The failures the owner has not seen: those of the last three days, and, after a longer time away,
every one since they last looked. Each goes as they say that they have seen it (`toft_day.seeing`).

What a person typed and toft refused before anything ran is no failure: they read why at once. The
card says how many such there were (`refused`)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft_day.asked import Asked, Report, local_time
from toft_day.catalog import DayCatalog, Window, window

SHOWN = 50  # runs, and as many from before the last three days; `total` counts the rest
_SEEN = "Once you have seen one: toft day seen RUN_ID"
TOLD = ("operation", "about", "status", "ended", "error", "ran_well", "run_id")


def failures(asked: Asked) -> Report:
    seen = _window(asked)
    said = asked.read("runs.failures", **seen.asks(), limit=SHOWN)
    runs, total = said["failures"], said["total"]
    older = sum(_is_older(one, seen) for one in runs)
    if total > len(runs) and seen.back_to is not None:
        # those from a time away show in any case: they stay until each was seen
        away = asked.read("runs.failures", **seen.asks(), until=seen.early, limit=SHOWN)
        have = {one["run_id"] for one in runs}
        runs += [one for one in away["failures"] if one["run_id"] not in have]
        older = away["total"]
    report: Report = {
        "runs": [
            {**one, "older": _is_older(one, seen)} if asked.wide else _line(one) for one in runs
        ],
        "total": total,
        # one that does not show may have run well too, which nobody looked for
        "to_look_at": total - sum(one["ran_well"] is not None for one in runs),
        "since": local_time(seen.back_to or seen.since) if not asked.wide else seen.since,
        "back_to": seen.back_to,
        "older": older,
    }
    if refused := said["refused"]:
        report["refused"] = refused
    if not total and refused:
        report["hint"] = asked.none(f"Nothing failed since then. {said_refused(refused)}")
    elif not total:
        report["hint"] = asked.none("Nothing failed since then. Every run: toft runs list")
    elif older:
        report["hint"] = f"{older} ended more than three days ago, while you were away. {_SEEN}"
    else:
        report["hint"] = f"What happened: toft runs show RUN_ID, and toft runs log RUN_ID. {_SEEN}"
    return report


def said_refused(calls: int) -> str:
    """Where the calls are that toft refused as they were typed, which nothing here lists."""
    many = "1 call was" if calls == 1 else f"{calls} calls were"
    return f"{many} refused as typed: toft runs list --status failed"


def _is_older(run: Mapping[str, Any], seen: Window) -> bool:
    """Whether it ended before the last three days, and shows until it was seen."""
    return bool((run["ended_at"] or run["started_at"]) < seen.early)


def _window(asked: Asked) -> Window:
    """What shows now. When it can't be read when the owner last looked, the last three days, and a
    warning says so: the page doesn't lose what failed today for that."""
    try:
        catalog = DayCatalog.existing(cast(TenantContext, asked.context.tenant))
        if catalog is None:
            return window(None, (), asked.at)
        with catalog:
            return catalog.window(asked.at)
    except HandlerError as exc:
        issue = Issue.from_error(exc)
        message = (
            "only the failures of the last three days show, as it is not known when you last "
            f"looked: {issue.message}"
        )
        asked.lacks(Issue(issue.code, message, issue.hint, issue.category))
        return window(None, (), asked.at)


def _line(run: Mapping[str, Any]) -> Report:
    well = run["ran_well"]
    line = {
        **run,
        "ended": None if run["ended_at"] is None else local_time(run["ended_at"]),
        "ran_well": None if well is None else local_time(well["at"]),
    }
    return {key: line[key] for key in TOLD}
