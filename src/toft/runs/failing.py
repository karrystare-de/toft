"""`runs.failures`: what went wrong in a level since a moment, the last to end first, for the screen
that the day begins on (the day plugin's `day.show`).

**What counts.** A run that nothing else made and that failed; one that was interrupted, as nobody
saw it end; and one that did only a part of what it was to change. A look that found something (a
doctor, which ends `partial` too) is none.

**Since a moment** is by when a run ended, not by when it began: a job of two days that failed
this morning is this morning's. When an interrupted one ended is not known until its session is
finished, and it is told until then, however old it is.

**A refusal is told only to who wants it** (`refusals`): a call that a person typed and that toft
refused before anything ran, as a name was wrong or taken, or a value (`_REFUSED`). They read why
at once, and typed it again. What ran is none, whatever it failed at: a job, a call that has
something to tell in its report, one that took `AT_ONCE_S` or longer. Nor is a pipeline, a kit or
the call of a preset, as what stands in one was not typed with the call; nor a call that nobody
typed, or of which that is not known (`runs.typed`).

**Nothing is left out in silence**: `total` says how many there are, `left_out` how many of those
that the caller named (`but`, what its reader has seen) there were beside them, `refused` how many
refusals, and `deleted` that runs of then were deleted (`runs.gc`), so there may have been more."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cache

from toft.core.ages import parse_moment, stamp
from toft.core.kept import holds_back
from toft.core.params import Params
from toft.dispatch import Dispatcher
from toft.dispatch.handler import has_late_params
from toft.runs.catalog import (
    RUNNING,
    ListedRow,
    RunCatalog,
    process_runs,
    status_of,
)
from toft.runs.listing import wide
from toft.runs.order import beginnings
from toft.runs.reading import (
    Read,
    Report,
    limit_field,
    line,
    older_deleted,
    refuse_below_one,
    runtime_operations,
)

# seconds: who waits longer for a call may have turned away from it, and what it did until then was
# work (a query of the lake runs in main, and may fail at its last row)
AT_ONCE_S = 3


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
    refusals: bool = field(
        default=True,
        metadata={
            "help": "Tell also of a call that a person typed and that was refused at once (within "
            f"{AT_ONCE_S} s), before anything ran: a wrong name, a name that is taken, a value "
            "that won't do."
        },
    )
    ids: list[str] | None = field(
        default=None, metadata={"help": "Only those of these runs, each by its whole id."}
    )
    well: bool = field(
        default=True,
        metadata={
            "help": "Look for a later run of each that went well (`ran_well`), which reads through "
            "the later runs of its operation. Not for who only counts them."
        },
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
    is_refusal: int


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
            return {"failures": [], "total": 0, "left_out": 0, "refused": 0, "deleted": None}
        until = None if p.until is None else parse_moment(p.until, "until")
        works = _works(self.context.dispatcher)
        found = _since(cat, since, until, p.but_refused, works)
        if p.ids is not None:
            found = {run_id: found[run_id] for run_id in found if run_id in set(p.ids)}
        refused = set() if p.refusals else {id_ for id_, one in found.items() if one.is_refusal}
        but = refused.union(p.but)
        left = [run_id for run_id in found if run_id not in but]
        in_runtime = runtime_operations(self.context.dispatcher)
        rows = _rows(cat, left[: p.limit])
        well = _ran_well(cat, rows, _calls(self.context.dispatcher, rows)) if p.well else {}
        return {
            "failures": [
                {
                    **line(row, found[row.id].status),
                    **wide(row, in_runtime, row.handing_params_json),
                    "ended_at": row.finished_at,
                    "ran_well": well.get(row.id),
                }
                for row in rows
            ],
            "total": len(left),
            "left_out": len(found) - len(left) - len(refused),
            "refused": len(refused),
            "deleted": older_deleted(cat, since),
        }


def _works(dispatcher: Dispatcher) -> list[str]:
    """The operations that carry out what stands elsewhere, and was not typed with the call: a
    pipeline's document, a kit's script."""
    return [
        handler.name
        for module in dispatcher.modules()
        for handler in module.handlers
        if handler.may_be_job or has_late_params(handler)
    ]


# A call that a person typed and that was refused before anything ran: it has no runtime and nothing
# to tell, it was over at once, and its error says that what was typed is wrong. NULL, for a result
# that history does not hold whole, is no.
_REFUSED = """coalesce(status = 'failed' AND typed = 1 AND runtime IS NULL AND preset IS NULL
    AND operation NOT IN (SELECT value FROM json_each(?))
    AND (julianday(finished_at) - julianday(started_at)) * 86400 < ?
    AND CASE WHEN json_valid(result_json) THEN result_json -> '$.report' = '{}'
        AND (result_json ->> '$.errors[0].category' IN ('INVALID_INPUT', 'NOT_FOUND')
            OR result_json ->> '$.errors[0].code' GLOB '*EXISTS') END, 0)"""


def _since(
    cat: RunCatalog,
    since: str,
    until: datetime | None,
    but_refused: list[str],
    works: list[str],
) -> dict[str, _Ended]:
    """The runs that went wrong since then by their ids, the last to end first, each with its
    status as readers are shown it."""
    rows = cat.query(
        "SELECT id, status, started_at, finished_at, pid, process_started,"
        f" {_REFUSED} AS is_refusal FROM runs"
        # both first, for the index `runs_told_apart`: a long history has few of these
        " WHERE parent_run_id IS NULL AND status IN ('failed', 'partial', ?)"
        " AND (status = ? AND finished_at IS NULL"
        " OR status IN ('failed', ?) AND finished_at > ?"
        " OR status = 'partial' AND finished_at > ? AND safety_tier != 'S0')"
        " AND NOT (status = 'failed' AND operation IN (SELECT value FROM json_each(?)))",
        (
            json.dumps(works),
            AT_ONCE_S,
            RUNNING,
            RUNNING,
            RUNNING,
            since,
            since,
            json.dumps(but_refused),
        ),
        row=_Ended,
    )
    runs = cache(process_runs)
    found = [(row, status) for row in rows if (status := status_of(row, runs)) != RUNNING]
    if until is not None:
        found = [one for one in found if (one[0].finished_at or one[0].started_at) < stamp(until)]
    # one whose end is not known may have ended just now
    found.sort(key=lambda one: (one[0].finished_at or "~", one[0].id), reverse=True)
    return {row.id: replace(row, status=status) for row, status in found}


def _rows(cat: RunCatalog, ids: list[str]) -> list[ListedRow]:
    rows = cat.query(
        "SELECT runs.*, 0 AS children, NULL AS parent_operation, (SELECT params_json FROM runs h"
        " WHERE h.id = runs.handed_by) AS handing_params_json"
        " FROM runs WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),),
        row=ListedRow,
    )
    place = {run_id: at for at, run_id in enumerate(ids)}
    return sorted(rows, key=lambda row: place[row.id])


def _calls(dispatcher: Dispatcher, rows: Sequence[ListedRow]) -> dict[str, str | None]:
    """By the id of each of these runs its params, when history holds them whole; None for one
    that lacks a value the call had: another call may have the same params then."""
    asked = {row.operation for row in rows}
    classes = {
        handler.name: handler.params_cls
        for module in dispatcher.modules()
        for handler in module.handlers
        if handler.name in asked and not has_late_params(handler)
    }
    # of an operation that is no longer there, and of a kit, whose script is not to be loaded for
    # this, the marks in the record say it alone
    lacking = {
        row.id
        for row in rows
        if holds_back(classes.get(row.operation, Params), json.loads(row.params_json))
    }
    return {row.id: None if row.id in lacking else row.params_json for row in rows}


def _ran_well(
    cat: RunCatalog, rows: Sequence[ListedRow], calls: Mapping[str, str | None]
) -> dict[str, Report]:
    """By the id of each of these runs, the first run after it that did well what it was to do: a
    re-run of it, or the same call (`calls`: `_calls`). None there is, for one whose params history
    does not hold whole, unless it was re-run.

    One pass through the later good runs of their operations, for all of them: there may be a
    hundred thousand. It ends once each has its own."""
    left = {row.id: row for row in rows}
    found: dict[str, Report] = {}
    came = {id_: one.came for id_, one in beginnings(cat, left).items()}
    after = min(came.values(), default=0)
    while left:
        asked = json.dumps([[id_, row.operation, calls[id_]] for id_, row in left.items()])
        good = cat.query(_GOOD, (asked, after, GOOD), row=_Good)
        for one in good:
            after = one.came
            its = [id_ for id_, row in left.items() if _is_it(one, row, calls[id_])]
            for id_ in [id_ for id_ in its if one.came > came[id_]]:
                del left[id_]
                found[id_] = {"run_id": one.id, "at": one.finished_at}
        if len(good) < GOOD:
            break
    return found


GOOD = 500  # runs read at once
_GOOD = """
    WITH bad AS MATERIALIZED (
        SELECT value ->> 0 AS id, value ->> 1 AS operation, value ->> 2 AS call FROM json_each(?)
    )
    SELECT rowid AS came, id, operation, params_json, rerun_of, finished_at FROM runs
    WHERE rowid > ? AND status = 'success' AND parent_run_id IS NULL
        AND operation IN (SELECT operation FROM bad)
        AND (rerun_of IN (SELECT id FROM bad) OR params_json IN (SELECT call FROM bad))
    ORDER BY rowid LIMIT ?"""


@dataclass(frozen=True, kw_only=True)
class _Good:
    came: int  # `toft.runs.order`
    id: str
    operation: str
    params_json: str
    rerun_of: str | None
    finished_at: str


def _is_it(good: _Good, bad: ListedRow, call: str | None) -> bool:
    is_same = good.rerun_of == bad.id or good.params_json == call
    return is_same and good.operation == bad.operation


HANDLERS = (Failures,)
