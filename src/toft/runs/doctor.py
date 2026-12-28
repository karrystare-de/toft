"""`runs.doctor`, which `toft doctor` runs: what is out of step in a level's run history, and one
that has grown large."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cache, partial
from typing import cast

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.params import Params
from toft.core.personal import from_tenant
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.dispatch import Outcome, Request, refuse_changes
from toft.dispatch.doctor import DoctorNote, Finding, of_personal, report_of
from toft.runs.catalog import (
    INTERRUPTED,
    MIB,
    LiveRun,
    RunCatalog,
    end_left,
    process_runs,
    status_of,
    utc_now,
)
from toft.runs.ends import TellsEnds
from toft.runs.presets import UPGRADE

REPAIR = "toft runs doctor --repair"
LONG = timedelta(hours=24)  # a run that goes on for longer may hang
LARGE = 256 * MIB  # of a file of the run history
OLD = timedelta(days=90)  # what `runs.gc` takes unless told otherwise
NAMED = 3  # so many runs are named, and the others counted


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={"help": "Fix what is found; without it, only list it and how to fix it."},
    )


class Doctor(TellsEnds):
    """List what is out of step in the level's run history, or fix it (--repair).

    RUNS_INTERRUPTED: runs that never got an end, as their process was killed, and no session is
    left to give them one; repair ends them as interrupted. RUNS_LOG_ORPHANED: logs whose run is
    gone; repair deletes them. RUNS_INDEX_STALE: the index of which run changed what is out of
    step; repair makes it anew from the runs. RUNS_HISTORY_LARGE: the history takes more than
    256 MB; toft runs gc deletes old runs, and only you can say so. From a tenant, also why
    personal's runs can't be read. A run that goes on for more than a day is only noted, as it
    may have to."""

    name = "runs.doctor"
    module = "runs"
    params_cls = DoctorParams
    changes_with = ("--repair",)
    safety_tier = "S0"
    history_keys = ("found",)

    def on_handle(self, request: Request[DoctorParams]) -> Outcome:
        tenant, repair = cast(TenantContext, self.context.tenant), request.params.repair
        if repair:
            refuse_changes(tenant, self.name)
        catalog = RunCatalog.existing(tenant)
        findings, notes = list[Finding](), list[DoctorNote]()
        live, runs = list[LiveRun](), 0
        if catalog is not None:
            with catalog:
                live, runs = catalog.live(), catalog.count()
                findings = [*self._out_of_step(catalog), *_large(catalog)]
        told = cache(process_runs)
        gone = [run for run in live if status_of(run, told) == INTERRUPTED]
        findings = [*self._left(gone), *findings]
        if from_tenant(tenant):
            findings += of_personal(RunCatalog, UPGRADE, "runs")
        since = stamp(utc_now() - LONG)
        notes = [_long(run) for run in live if run not in gone and run.started_at < since]
        said = report_of(findings, repair=repair, notes=notes)
        return dataclasses.replace(said, report={"runs": runs, **said.report})

    def _left(self, gone: Sequence[LiveRun]) -> Iterator[Finding]:
        """The runs that nobody will end: a session that is open still ends its own as it is
        finished, and the next session ends a job that nobody was told the end of."""
        if not gone:
            return
        sessions = {one["token"] for one in self.context.read("sessions.list").report["sessions"]}
        jobs = self.context.read("sessions.waiting_jobs").report["untold"]
        left = [run for run in gone if run.session_id not in sessions and run.id not in jobs]
        if left:
            some = ", ".join(f"{run.id} ({run.operation})" for run in left[:NAMED])
            more = f" and {len(left) - NAMED} more" if len(left) > NAMED else ""
            yield Finding(
                "RUNS_INTERRUPTED",
                f"{_runs(len(left))} never got an end, as the process was gone: {some}{more}",
                f"{REPAIR} ends them as interrupted; what one did: toft runs show {left[0].id}",
                partial(self._end, [run.id for run in left]),
            )

    def _end(self, ids: Sequence[str]) -> Sequence[Issue]:
        with RunCatalog.for_tenant(cast(TenantContext, self.context.tenant)) as catalog:
            ended = end_left(catalog, ids)
        return self._tell(ended).warnings

    def _out_of_step(self, catalog: RunCatalog) -> Iterator[Finding]:
        if logs := catalog.logs_of_none():
            yield Finding(
                "RUNS_LOG_ORPHANED",
                f"{logs} log{'' if logs == 1 else 's'} of runs that are gone",
                f"{REPAIR} deletes them",
                partial(self._mend, RunCatalog.drop_logs_of_none),
            )
        if (why := catalog.touched_problem()) is not None:
            yield index_stale(why, partial(self._mend, RunCatalog.touched_anew))

    def _mend(self, how: Callable[[RunCatalog], None]) -> None:
        with RunCatalog.for_tenant(cast(TenantContext, self.context.tenant)) as catalog:
            how(catalog)


def index_stale(why: str, mend: Callable[[], None] | None = None) -> Finding:
    return Finding(
        "RUNS_INDEX_STALE",
        f"the index of which run changed what is out of step ({why}): toft may name the wrong run, "
        "or none, as the last that changed something. The runs themselves are whole",
        f"{REPAIR} makes it anew from the runs",
        mend,
    )


def _runs(many: int) -> str:
    return f"{many} run{'' if many == 1 else 's'}"


def _long(run: LiveRun) -> DoctorNote:
    return DoctorNote(
        code="RUN_GOES_ON",
        message=f"run {run.id} ({run.operation}) goes on for more than a day",
        hint=f"See what it does: toft runs log {run.id}. Stop it: toft runs cancel {run.id}",
    )


def _large(catalog: RunCatalog) -> Iterator[Finding]:
    """A history that takes much room, with what makes it smaller."""
    if (size := catalog.size()) <= LARGE:
        return
    logs = catalog.log_bytes()
    old = catalog.ended_before(stamp(utc_now() - OLD))
    what = f"the run history takes {human_size(size)}"
    gc = "toft runs gc" if old else "toft runs gc --older-than 30d"
    fix = f"Delete old runs: {gc} (with --dry-run it only says which)"
    if logs > size / 2:
        what += f", of which logs take {human_size(logs)}"
        fix += ". Or keep fewer logs: toft.init(runs=RunsConfig(keep_log_days=7))"
    yield Finding("RUNS_HISTORY_LARGE", what, fix)
