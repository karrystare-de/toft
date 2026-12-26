"""`runs.failures`: what went wrong in a level since a moment, the last to end first, for the screen
that the day begins on (the day plugin's `day.show`).

**What counts.** A run that nothing else made and that failed; one that was interrupted, as nobody
saw it end; and one that did only a part of what it was to change. A look that found something (a
doctor, which ends `partial` too) is none.

**Since a moment** is by when a run ended, not by when it began: a job of two days that failed
this morning is this morning's. When an interrupted one ended is not known until its session is
finished, and it is told until then, however old it is.

**Nothing is left out in silence**: `total` says how many there are, `left_out` how many of those
that the caller named (`but`, what its reader has seen) there were beside them."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache

from toft.core.ages import parse_moment, stamp
from toft.core.params import Params
from toft.runs.catalog import (
    RUNNING,
    ListedRow,
    RunCatalog,
    process_runs,
    status_of,
)
from toft.runs.listing import wide
from toft.runs.reading import Read, Report, limit_field, line, refuse_below_one, runtime_operations

# what `toft.core.params.sanitize` writes in place of a value: such a call may be another one
_NOT_KEPT = re.compile(r"<redacted>|<\d+ not recorded>")


@dataclass(frozen=True, kw_only=True)
class FailuresParams(Params):
    since: str = field(metadata={"help": "The moment, a UTC timestamp: 2026-12-24T08:00:00+00:00"})
    until: str | None = field(
        default=None, metadata={"help": "Only those that ended before this moment."}
    )
    but: list[str] = field(
        default_factory=list, metadata={"help": "Runs to leave out, each by its whole id."}
    )
    but_refused: list[str] = field(
        default_factory=list,
        metadata={
            "help": "Operations that tell who asks what they refused: a failed run of one is none "
            "here. One that was interrupted is."
        },
    )
    ids: list[str] | None = field(
        default=None, metadata={"help": "Only those of these runs, each by its whole id."}
    )
    limit: int = limit_field(50)


@dataclass(frozen=True, kw_only=True)
class _Ended:
    """A run that may be one of them, as far as that is told by."""

    id: str
    status: str
    started_at: str
    finished_at: str | None
    pid: int | None
    process_started: str | None


class Failures(Read):
    """The runs that failed since a moment, or were interrupted, and whether the same call ended
    well after that (modules only)."""

    name = "runs.failures"
    params_cls = FailuresParams
    hidden = True

    def run(self, cat: RunCatalog | None, p: FailuresParams) -> Report:
        refuse_below_one(p.limit)
        since = stamp(parse_moment(p.since, "since"))
        if cat is None:
            return {"failures": [], "total": 0, "left_out": 0}
        until = None if p.until is None else parse_moment(p.until, "until")
        found = _since(cat, since, until, p.but_refused)
        if p.ids is not None:
            found = {run_id: found[run_id] for run_id in found if run_id in set(p.ids)}
        but = set(p.but)
        left = [run_id for run_id in found if run_id not in but]
        in_runtime = runtime_operations(self.context.dispatcher)
        return {
            "failures": [
                {
                    **line(row, found[row.id]),
                    **wide(row, in_runtime, row.handing_params_json),
                    "ended_at": row.finished_at,
                    "ran_well": _ran_well(cat, row),
                }
                for row in _rows(cat, left[: p.limit])
            ],
            "total": len(left),
            "left_out": len(found) - len(left),
        }


def _since(
    cat: RunCatalog, since: str, until: datetime | None, but_refused: list[str]
) -> dict[str, str]:
    """The ids of the runs that went wrong since then, the last to end first, each with its
    status."""
    rows = cat.query(
        "SELECT id, status, started_at, finished_at, pid, process_started FROM runs"
        " WHERE parent_run_id IS NULL AND (status = ? AND finished_at IS NULL"  # `runs_told_apart`
        " OR status IN ('failed', ?) AND finished_at > ?"
        " OR status = 'partial' AND finished_at > ? AND safety_tier != 'S0')"
        " AND NOT (status = 'failed' AND operation IN (SELECT value FROM json_each(?)))",
        (RUNNING, RUNNING, since, since, json.dumps(but_refused)),
        row=_Ended,
    )
    runs = cache(process_runs)
    found = [(row, status) for row in rows if (status := status_of(row, runs)) != RUNNING]
    if until is not None:
        found = [one for one in found if (one[0].finished_at or one[0].started_at) < stamp(until)]
    # one whose end is not known may have ended just now
    found.sort(key=lambda one: (one[0].finished_at or "~", one[0].id), reverse=True)
    return {row.id: status for row, status in found}


def _rows(cat: RunCatalog, ids: list[str]) -> list[ListedRow]:
    rows = cat.query(
        "SELECT runs.*, 0 AS children, NULL AS parent_operation, (SELECT params_json FROM runs h"
        " WHERE h.id = runs.handed_by) AS handing_params_json"
        " FROM runs WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),),
        row=ListedRow,
    )
    return sorted(rows, key=lambda row: ids.index(row.id))


def _ran_well(cat: RunCatalog, row: ListedRow) -> Report | None:
    """The first run after this one that did well what it was to do: a re-run of it, or the same
    call. None for a call whose params history does not hold whole, unless it was re-run."""
    whole = _NOT_KEPT.search(row.params_json) is None
    well = cat.one(
        "SELECT id, finished_at FROM runs WHERE operation = ? AND id > ? AND status = 'success'"
        " AND parent_run_id IS NULL AND (rerun_of = ? OR (? AND params_json = ?))"
        " ORDER BY id LIMIT 1",
        (row.operation, row.id, row.id, whole, row.params_json),
    )
    return None if well is None else {"run_id": well["id"], "at": well["finished_at"]}


HANDLERS = (Failures,)
