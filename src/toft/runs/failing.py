"""`runs.failures`: what went wrong in a level since a moment, the last to end first, for the screen
that the day begins on (the day plugin's `day.show`).

**What counts.** A run that nothing else made and that failed; one that was interrupted, as nobody
saw it end; and one that did only a part of what it was to change. A look that found something (a
doctor, which ends `partial` too) is none.

**Since a moment** is by when a run ended, not by when it began: a job of two days that failed
this morning is this morning's. When an interrupted one ended is not known until its session is
finished, and it is told until then, however old it is. One whose job goes on without it is none
yet, and one whose job was cancelled then is none at all (`toft.runs.left_jobs`).

**A refusal is told only to who wants it** (`refusals`): a call that a person typed and that toft
refused before anything ran, as a name was wrong or taken, or a value (`_REFUSED`). They read why
at once, and typed it again. What ran is none, whatever it failed at: a job, a call that has
something to tell in its report, one that took `AT_ONCE_S` or longer. Nor is a pipeline, a kit or
the call of a preset, as what stands in one was not typed with the call; nor a call that nobody
typed, or of which that is not known (`runs.typed`).

**One that was mended is left out for who asks only for what is to be looked at** (`mended`): the
same call ended well after it (`ran_well`), whatever the day. That one rule is here, for Today, for
its counts, and for what is left once some were seen. A good run is looked for of each of them
then, and not only of those that are told, so that both numbers are right.

**Nothing is left out in silence**: `total` says how many there are, `left_out` how many of those
that the caller named (`but`, what its reader has seen) there were beside them, `refused` how many
refusals, `mended` how many that ran well since (`mended_runs`: which), and `deleted` that runs of
then were deleted (`runs.gc`), so there may have been more."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cache, cached_property
from typing import Any

from toft.core.ages import parse_moment, stamp
from toft.core.kept import holds_back, id_of, no_part
from toft.core.params import Params, day_fields, named_by_day
from toft.dispatch import Dispatcher
from toft.dispatch.handler import has_late_params
from toft.runs.catalog import (
    CANCELLED,
    INTERRUPTED,
    RUNNING,
    ListedRow,
    RunCatalog,
    process_runs,
    status_of,
)
from toft.runs.left_jobs import ended_jobs, going_on
from toft.runs.listing import wide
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
    mended: bool = field(
        default=True,
        metadata={
            "help": "Tell also of those whose same call ended well since. False leaves them out "
            "of the others and tells them apart (`mended_runs`), whatever `well` says."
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
            none = {"failures": [], "total": 0, "left_out": 0, "refused": 0}
            return {**none, "mended": 0, "mended_runs": [], "deleted": None}
        until = None if p.until is None else parse_moment(p.until, "until")
        works = _works(self.context.dispatcher)
        found = _since(cat, since, until, p.but_refused, works)
        jobs = ended_jobs(cat, (id_ for id_, one in found.items() if one.status == INTERRUPTED))
        settled = {run_id for run_id, job in jobs.items() if job.status == CANCELLED}
        for run_id in settled.union(going_on(cat, process_runs).values()):  # or its job goes on
            if run_id in found and found[run_id].status == INTERRUPTED:
                del found[run_id]
        if p.ids is not None:
            found = {run_id: found[run_id] for run_id in found if run_id in set(p.ids)}
        refused = set() if p.refusals else {id_ for id_, one in found.items() if one.is_refusal}
        but = refused.union(p.but)
        left = [run_id for run_id in found if run_id not in but]
        # whether one was mended decides where it stands: then it is asked of each, shown or not
        asked = left if not p.mended else left[: p.limit] if p.well else []
        well = _ran_well(cat, _calls(cat, self.context.dispatcher, asked)) if asked else {}
        mended = [] if p.mended else [run_id for run_id in left if run_id in well]
        to_look_at = [run_id for run_id in left if run_id not in well] if mended else left
        in_runtime = runtime_operations(self.context.dispatcher)

        def lines(ids: list[str]) -> list[Report]:
            return [
                {
                    **line(row, found[row.id].status),
                    **wide(row, in_runtime, row.handing_params_json),
                    **({"error": jobs[row.id].said()} if row.id in jobs else {}),
                    "ended_at": row.finished_at,
                    "ran_well": well.get(row.id),
                }
                for row in _rows(cat, ids[: p.limit])
            ]

        return {
            "failures": lines(to_look_at),
            "total": len(to_look_at),
            "left_out": len(found) - len(left) - len(refused),
            "refused": len(refused),
            "mended": len(mended),
            "mended_runs": lines(mended),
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


# A run, and what it was asked for: one that another run handed its work to, as `query.fetch_many`
# does to the database's own, was asked for what that one was.
_ASKED = """
    SELECT r.rowid AS came, r.id, r.operation, r.environment, r.rerun_of,
        r.started_at, r.finished_at,
        coalesce(h.operation, r.operation) AS asks, coalesce(h.params_json, r.params_json) AS params
    FROM runs r LEFT JOIN runs h ON h.id = r.handed_by"""


@dataclass(frozen=True, kw_only=True)
class _Asked:
    """A run as the call that it was: the operation that it `asks`, with these `params`."""

    came: int  # `toft.runs.order`
    id: str
    operation: str
    environment: str | None
    rerun_of: str | None
    started_at: str
    finished_at: str | None
    asks: str
    params: str

    @cached_property
    def given(self) -> Mapping[str, Any]:
        return json.loads(self.params)

    def day(self, days: Sequence[str]) -> str:
        """The day that a file of it is named by: the one it has, in one of the params `days`, or
        else the one here that it began on (an older toft kept no other)."""
        began = parse_moment(self.started_at, "started_at").astimezone().date()
        return next((self.given[name] for name in days if self.given.get(name)), began.isoformat())


@dataclass(frozen=True, kw_only=True)
class _Params:
    """What of an operation's params tells one call of it from another. `beside`: those that are no
    part of what a call asked for (`no_part`). `id_of`: the one that says by its id which thing the
    call names, and the one with that name. `days`: those that hold the call's day, which is no part
    of it by itself where it names the call's file (`_Asked.day`)."""

    cls: type[Params]
    beside: tuple[str, ...]
    id_of: tuple[str, str] | None
    days: tuple[str, ...]

    def marks(self, run: _Asked) -> Iterator[tuple[str, ...]]:
        """What two runs of the same call have in common, by the name of its thing or by its id:
        runs with none of them in common are two calls."""
        given = {name: run.given[name] for name in run.given if name not in self.beside}
        for day in self.days:
            given.pop(day, None)
        id_, name = self.id_of or ("", "")
        its_id = given.pop(id_, None)
        yield run.asks, json.dumps(given, sort_keys=True)
        if its_id is not None:
            given.pop(name, None)
            yield run.asks, json.dumps(given, sort_keys=True), str(its_id)


@dataclass(frozen=True, kw_only=True)
class _Bad:
    """A run that failed, as far as another one may be the same call. `of`: what tells one from
    another. `is_whole`: history has all that it was asked for; another call may have the same
    params otherwise. `by_day`: its file is named by its day."""

    run: _Asked
    of: _Params
    is_whole: bool
    by_day: bool

    @property
    def days(self) -> tuple[str, ...]:
        """The params that hold its day, when that is compared by itself."""
        return self.of.days if self.by_day else ()

    def is_done_by(self, good: _Asked) -> bool:
        """Whether `good` did what this one was to do: a re-run of it, or the same call, in the
        same environment; and either of the same day, where that names its file."""
        bad = self.run
        if good.operation != bad.operation or good.came <= bad.came:
            return False
        if self.by_day and good.day(self.days) != bad.day(self.days):
            return False
        if good.rerun_of == bad.id:
            return True
        return (
            self.is_whole
            and (good.asks, good.environment) == (bad.asks, bad.environment)
            and self._is_given_as(good)
        )

    def _is_given_as(self, good: _Asked) -> bool:
        """Whether both have the same params, but for those beside, and a day that was compared by
        itself. With an id in both, that says whether they are of the same thing; else
        its name does, as a terminal gives."""
        both = (self.run.given, good.given)
        apart = {*self.of.beside, *self.days}
        if self.of.id_of is not None:
            id_, name = self.of.id_of
            apart.add(name if None not in [given.get(id_) for given in both] else id_)
        mine, its = ({n: given[n] for n in given if n not in apart} for given in both)
        return mine == its


def _calls(cat: RunCatalog, dispatcher: Dispatcher, ids: Sequence[str]) -> list[_Bad]:
    """These runs, each as the call that it was."""
    where = " WHERE r.id IN (SELECT value FROM json_each(?))"
    runs = cat.query(_ASKED + where, (json.dumps(ids),), row=_Asked)
    asked = {run.asks for run in runs}
    classes = {
        handler.name: handler.params_cls
        for module in dispatcher.modules()
        for handler in module.handlers
        if handler.name in asked and not has_late_params(handler)
    }

    @cache
    def params_of(asks: str) -> _Params:
        # of an operation that is no longer there, and of a kit, whose script is not to be loaded
        # for this, the marks in the record say it alone
        cls = classes.get(asks, Params)
        days = tuple(dict.fromkeys(day_fields(cls).values()))
        return _Params(cls=cls, beside=no_part(cls), id_of=id_of(cls), days=days)

    @cache  # one call may have failed all night
    def told(asks: str, params: str) -> tuple[bool, bool]:
        given = json.loads(params)
        return not holds_back(params_of(asks).cls, given), bool(named_by_day(given))

    def call(run: _Asked) -> _Bad:
        is_whole, by_day = told(run.asks, run.params)
        return _Bad(run=run, of=params_of(run.asks), is_whole=is_whole, by_day=by_day)

    return [call(run) for run in runs]


class _Left:
    """The failed calls for which no good run was found yet. A good run is compared with those alone
    that have a mark in common with it (`_Params.marks`): else a thousand calls that failed while a
    server was down, and that a thousand runs did well later, would be a million comparisons."""

    def __init__(self, calls: Sequence[_Bad]) -> None:
        self.calls = {call.run.id: call for call in calls}
        self._params = {call.run.asks: call.of for call in calls}
        self._marks = {
            call.run.id: tuple(call.of.marks(call.run)) for call in calls if call.is_whole
        }
        self._alike: dict[tuple[str, ...], dict[str, _Bad]] = defaultdict(dict)
        for id_, marks in self._marks.items():
            for mark in marks:
                self._alike[mark][id_] = self.calls[id_]

    def done_by(self, good: _Asked) -> list[str]:
        """Those that `good` did, by the ids of their runs: they are left no more."""
        of = self._params.get(good.asks)
        alike = [self._alike.get(mark, {}) for mark in of.marks(good)] if of else []
        again = self.calls.get(good.rerun_of or "")
        calls = {id_: call for some in alike for id_, call in some.items()}
        calls |= {again.run.id: again} if again else {}
        done = [id_ for id_, call in calls.items() if call.is_done_by(good)]
        for id_ in done:
            del self.calls[id_]
            for mark in self._marks.get(id_, ()):
                del self._alike[mark][id_]
        return done


def _ran_well(cat: RunCatalog, calls: Sequence[_Bad]) -> dict[str, Report]:
    """By the id of each of these runs, the first run after it that did well what it was to do
    (`_Bad.is_done_by`). None there is, for one whose params history does not hold whole, unless
    it was re-run.

    One pass through the later good runs of their operations, for all of them: there may be a
    hundred thousand. It ends once each has its own."""
    left = _Left(calls)
    found: dict[str, Report] = {}
    after = min((call.run.came for call in calls), default=0)
    while left.calls:
        most = max(GOOD, len(left.calls))  # as many as they may need: each look reads them all
        good = _good(cat, list(left.calls.values()), after, most)
        for one in good:
            well = {"run_id": one.id, "at": one.finished_at}
            found |= dict.fromkeys(left.done_by(one), well)
        if len(good) < most:
            break
        after = good[-1].came
    return found


GOOD = 500  # runs read at once, at the least
# `{given}`: a run's params without those beside, an id, and the day of its file; `{its_id}`:
# that id (`_by_operation`). What it finds is looked at once more (`_Bad.is_done_by`).
_GOOD = f"""
    WITH asked AS ({_ASKED}), bad AS MATERIALIZED (
        SELECT id, operation, asks, coalesce(environment, '') AS environment,
            CASE WHEN is_whole THEN {{given}} END AS given,
            CASE WHEN is_whole THEN {{its_id}} END AS its_id
        FROM (SELECT value ->> 0 AS id, value ->> 1 AS is_whole FROM json_each(?))
        JOIN asked USING (id)
    )
    SELECT asked.* FROM runs JOIN asked USING (id)
    WHERE runs.rowid > ? AND runs.status = 'success' AND runs.parent_run_id IS NULL
        AND json_extract(params, '$.dry_run') IS NOT 1  -- that did nothing of it
        AND runs.operation IN (SELECT operation FROM bad)
        AND (runs.rerun_of IN (SELECT id FROM bad)
            OR (asks, coalesce(asked.environment, ''), {{given}})
                IN (SELECT asks, environment, given FROM bad)
            OR (asks, {{its_id}}) IN (SELECT asks, its_id FROM bad WHERE its_id IS NOT NULL))
    ORDER BY runs.rowid LIMIT ?"""


def _good(cat: RunCatalog, calls: Sequence[_Bad], after: int, most: int) -> list[_Asked]:
    """The next good runs, `most` of them, that may be what one of `calls` was to do."""
    ids = {call.run.asks: (call.of.id_of[0],) for call in calls if call.of.id_of is not None}
    days = {call.run.asks: call.days for call in calls if call.days}
    apart = {
        call.run.asks: (*call.of.beside, *ids.get(call.run.asks, ()), *days.get(call.run.asks, ()))
        for call in calls
    }
    given, names = _by_operation("json_remove(params{})", apart, "params")
    its_id, id_names = _by_operation("json_extract(params{})", ids, "NULL")
    of = json.dumps([[call.run.id, call.is_whole] for call in calls])
    params = (*names, *id_names, of, after, *names, *id_names, most)
    return cat.query(_GOOD.format(given=given, its_id=its_id), params, row=_Asked)


def _by_operation(
    does: str, fields: Mapping[str, Sequence[str]], other: str
) -> tuple[str, list[str]]:
    """What SQL `does` with those `fields` of a run's params that are named for the operation it
    asks, and `other` for a run of another one or with none; and what is bound in that."""
    named = {operation: names for operation, names in fields.items() if names}
    if not named:
        return other, []
    cases = [f"WHEN ? THEN {does.format(', ?' * len(names))}" for names in named.values()]
    bound = [one for op, names in named.items() for one in (op, *(f"$.{n}" for n in names))]
    return f"CASE asks {' '.join(cases)} ELSE {other} END", bound


HANDLERS = (Failures,)
