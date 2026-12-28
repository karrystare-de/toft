"""`pipeline.overview`: what a page that lists pipelines says of each: how its last run went and
where it stopped, how the runs before it did, which tables and queries it reads and writes, and
whether one of those is newer than that run read.

`pipeline.list` tells a person where to look. A page shows more of each at once, and what it is
looked for by. A pipeline whose latest revision can't be read hides no other: that line has its
`problem`, and names nothing.

It holds names, numbers and a run's own error: no value of a variable, a bind or a rule, and no
row. From a tenant the tables and queries of personal's pipelines have `personal:` before them,
as those of the tenant's own lakes are others (light: no driver)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import PREFIX, personal_part, read_levels
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.needed_runs import NeedsRuns
from toft.dispatch.profiles import NamesProfile, Naming, Unread
from toft_pipeline.catalog import LastRun, PipelineCatalog, RunRow
from toft_pipeline.inputs import IN_PERSONAL, UNREAD, Inputs, inputs_of
from toft_pipeline.saved import UPGRADE, PipelineLine, SavedPipelines
from toft_pipeline.touches import connects_with, touched

RUNS_BEFORE = 6


@dataclass(frozen=True, kw_only=True)
class OverviewParams(Params):
    before: int = field(
        default=RUNS_BEFORE,
        metadata={"help": "Tell of this many runs before the last one."},
    )


@dataclass(frozen=True, kw_only=True)
class RunBefore:
    run_id: str
    status: str
    started_at: str


@dataclass(frozen=True, kw_only=True)
class LastRunLine:
    """A pipeline's newest real run: how many steps have `done` their work, the step that `failed`
    (None: none did, or the run was refused before the first) with how many rules of level error
    its rows broke, and the steps whose rows broke some of level warn."""

    run_id: str
    rev: int
    status: str
    started_at: str
    finished_at: str | None
    done: int
    failed: str | None
    broken: int
    warned: tuple[Mapping[str, Any], ...]
    writes: tuple[Mapping[str, Any], ...]
    error: Mapping[str, Any] | None


@dataclass(frozen=True, kw_only=True)
class OverviewLine:
    """A pipeline: what `pipeline.list` says of it, how many `steps` its latest revision has (None
    when it can't be read) and what they read and write, each once, its runs, and whether its
    `inputs` are newer than its last good run (`toft_pipeline.inputs`)."""

    id: str
    name: str
    rev: int | None
    description: str | None
    saved_at: str | None
    problem: Issue | None
    steps: int | None = None
    reads: tuple[str, ...] = ()
    writes: tuple[str, ...] = ()
    last: LastRunLine | None = None
    before: tuple[RunBefore, ...] = ()
    inputs: Inputs = UNREAD


class Overview(Handler):
    """Tell of each pipeline what a page that lists them shows."""

    name = "pipeline.overview"
    module = "pipeline"
    params_cls = OverviewParams
    safety_tier = "S0"
    reads_only = True
    hidden = True

    def on_handle(self, request: Request[OverviewParams]) -> Outcome:
        before = request.params.before
        if before < 0:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`before` is below 0",
                "Give how many runs to tell of before the last one, or 0 for none.",
            )
        saved = SavedPipelines(self.context)
        listing = saved.listing()
        told: dict[str, OverviewLine] = {}
        for level in read_levels(PipelineCatalog, saved.tenant, UPGRADE, "pipelines"):
            if level.catalog is not None:
                told |= _Level(saved, level.catalog, level.personal).lines(
                    [line for line in listing.pipelines if _is_personals(line) is level.personal],
                    before,
                )
        lines = [told.get(line.id) or _line(line) for line in listing.pipelines]
        return Outcome(
            report={"pipelines": [dataclasses.asdict(line) for line in lines]},
            warnings=listing.warnings,
        )


class NamesProfileOfPipelines(NamesProfile):
    """Tell the pipelines whose latest revision connects with a vault profile."""

    name = "pipeline.names_profile"
    module = "pipeline"
    show = "toft pipeline show NAME"

    def naming(self, profile: str) -> Iterator[Naming]:
        saved = SavedPipelines(self.context)
        listed = saved.named.every(personal=False)[0]
        catalog = PipelineCatalog.existing(saved.tenant)
        if catalog is None:
            yield from (Unread("pipeline", one.name.name) for one in listed)
            return
        with catalog:
            latest = catalog.every_latest()
            for one in listed:
                steps = catalog.steps(latest.get(one.id, (None, None))[1])
                told = [None] if steps is None else [connects_with(s, profile) for s in steps]
                if any(told):
                    yield Naming("pipeline", one.name.name)
                elif None in told:
                    yield Unread("pipeline", one.name.name)


class NeedsRunsOfPipelines(NeedsRuns):
    """Tell each pipeline's last run, which its page leads to."""

    name = "pipeline.needs_runs"
    module = "pipeline"

    def needed(self) -> list[str]:
        catalog = PipelineCatalog.existing(SavedPipelines(self.context).tenant)
        if catalog is None:
            return []
        with catalog:
            return catalog.runs_needed()


def _is_personals(line: PipelineLine) -> bool:
    return personal_part(line.id) is not None


def _line(line: PipelineLine, **more: Any) -> OverviewLine:
    said = ("id", "name", "rev", "description", "saved_at", "problem")
    return OverviewLine(**{name: getattr(line, name) for name in said}, **more)


class _Level:
    """The pipelines of the call's level, or of personal read from a tenant."""

    def __init__(self, saved: SavedPipelines, catalog: PipelineCatalog, personal: bool) -> None:
        self.saved, self.catalog, self.personal = saved, catalog, personal

    def lines(self, listed: Iterable[PipelineLine], before: int) -> dict[str, OverviewLine]:
        latest, runs = self.catalog.every_latest(), self.catalog.every_recent_run(before + 1)
        read = []
        for line in listed:
            row = latest.get(personal_part(line.id) or line.id, (None, None))[1]
            read.append((line, self.catalog.steps(row)))
        inputs = {} if self.personal else inputs_of(self.saved.context, self.catalog, read)
        found = {}
        for line, steps in read:
            id_ = personal_part(line.id) or line.id
            met = [touched(step) for step in steps or ()]
            last, *others = runs.get(id_) or [None]
            found[line.id] = _line(
                line,
                steps=None if steps is None else len(steps),
                reads=self._named(name for one in met for name in (one.reads, one.query)),
                writes=self._named(one.writes for one in met),
                last=None if last is None else self._last(last),
                before=tuple(self._before(run) for run in others if run is not None),
                inputs=inputs.get(line.id, IN_PERSONAL),
            )
        return found

    def _named(self, names: Iterable[str | None]) -> tuple[str, ...]:
        prefix = PREFIX if self.personal else ""
        return tuple(dict.fromkeys(prefix + name for name in names if name is not None))

    def _before(self, run: LastRun) -> RunBefore:
        status = self.saved.standing(run.run_id, run.status, self.personal)[0]
        return RunBefore(run_id=run.run_id, status=status, started_at=run.started_at)

    def _last(self, of: LastRun) -> LastRunLine | None:
        kept = self.catalog.run(of.run_id)
        if kept is None:  # taken away meanwhile
            return None
        run: RunRow = self.saved.now(kept, self.personal)
        failed = next((step for step in run.steps if step.get("error")), None)
        warned = ((step["id"], _rules(step, "warn")) for step in run.steps)
        named = self._named
        return LastRunLine(
            run_id=run.run_id,
            rev=run.rev,
            status=run.status,
            started_at=run.started_at,
            finished_at=run.finished_at,
            done=len(run.steps),
            failed=None if failed is None else failed["id"],
            broken=0 if failed is None else _rules(failed, "error"),
            warned=tuple({"step": step, "rules": rules} for step, rules in warned if rules),
            writes=tuple({**one, "table": named([str(one["table"])])[0]} for one in run.writes),
            error=run.error,
        )


def _rules(step: Mapping[str, Any], level: str) -> int:
    """How many rules of a level the step's rows broke."""
    found = step.get("findings") or ()
    return sum(1 for one in found if isinstance(one, Mapping) and one.get("level") == level)
