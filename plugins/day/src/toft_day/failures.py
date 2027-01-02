"""The failures the owner has not seen: those of the last three days, and, after a longer time away,
every one since they last looked. Each goes as they say that they have seen it (`toft_day.seeing`).

One after which the same call went well is mended, and not among them: the day says how many such
there were (`mended`), and a page has them too (`mended_runs`). Which those are, `runs.failures`
says.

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

# runs, and as many from before the last three days, and of those that ran well since; `total` and
# `mended` count the rest
SHOWN = 50
_SEEN = "Once you have seen one: toft day seen RUN_ID"
TOLD = ("operation", "about", "dry_run", "status", "ended", "error")  # and its id


def failures(asked: Asked) -> Report:
    seen = _window(asked).reaching(asked.back_to)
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
        "runs": [_wide(one, seen) if asked.wide else line(one) for one in runs],
        "total": total,
        "since": local_time(seen.back_to or seen.since) if not asked.wide else seen.since,
        "back_to": seen.back_to,
        "older": older,
    }
    if mended := said["mended"]:
        report["mended"] = mended
        if asked.wide:
            report["mended_runs"] = [_wide(one, seen) for one in said["mended_runs"]]
    if refused := said["refused"]:
        report["refused"] = refused
    report["hint"] = _hint(asked, total, older, mended, refused)
    return report


def _hint(asked: Asked, total: int, older: int, mended: int, refused: int) -> str:
    told = bool(mended) and not asked.wide  # who asked for all there is has them
    well = [f"{mended} failed and ran well since: toft today failures --wide"] if told else []
    if not total:
        none = "Nothing is left to look at" if mended else "Nothing failed since then"
        more = [*well, *([said_refused(refused)] if refused else [])]
        return asked.none(". ".join([none, *(more or ["Every run: toft runs list"])]))
    what = (
        f"{older} ended more than three days ago, while you were away"
        if older
        else "What happened: toft runs show RUN_ID, and toft runs log RUN_ID"
    )
    return ". ".join([what, _SEEN, *well])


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


def _wide(run: Mapping[str, Any], seen: Window) -> Report:
    return whole(run) | {"older": _is_older(run, seen)}


def whole(run: Mapping[str, Any]) -> Report:
    """A failed run with all there is of it. When the same call ran well since is told as a person
    reads it (`ran_well`), and for a page by its moment and its run too."""
    well = run["ran_well"]
    if well is None:
        return dict(run)
    told = {"ran_well": local_time(well["at"]), "ran_well_at": well["at"]}
    return {**run, **told, "ran_well_run": well["run_id"]}


def line(run: Mapping[str, Any], more: tuple[str, ...] = ()) -> Report:
    """What a person reads of it in a terminal, with `more` of it."""
    told = whole(run)
    ended = run["ended_at"] and local_time(run["ended_at"])
    return {key: ended if key == "ended" else told[key] for key in (*TOLD, *more, "run_id")}
