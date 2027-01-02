"""The pipeline operations. Every one runs in main, on the catalogs of the call's level.

`pipeline.run` is planned as a job is (`Handler.planned_in_main`): its plan reads the document
and names each call its steps will make, so what an explain shows is all it can do, and what
refuses one of them refuses the run before it reads a row (`toft_pipeline.plan`). It then runs the
steps (`toft_pipeline.runner`). A real run has a row in the run index as soon as its plan knows
which revision it is, before it asks about a table: `pipeline.record_run` writes it, and ends it
once, however the run ends. A dry run has none.

When a step's operation runs in a runtime, or the document names one, the whole run is one job
there (`toft_pipeline.own_runtime`), and still the one call and the one recorded run. The catalogs
are main's, so the job says how far it got in its progress, which `pipeline.runs` reads while it
goes; `pipeline.record_run` writes that into the run index as the job ends, whoever ends it, and
links the tables it wrote.

A save, a rename and a real run name the pipeline's artifact on their run, which `@last` reads.
Ported from debox dc3289409f21, `debox.pipelines.handlers`."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from toft.contracts import Issue, Status, json_value
from toft.core.days import run_day
from toft.core.errors import HandlerError
from toft.core.interrupts import unbroken
from toft.core.params import date_words_in
from toft.core.search import check_limit
from toft.dispatch import Handler, HandlerContext, Outcome, Planner, Request
from toft.dispatch.dispatcher import refuse_unless_caller
from toft.dispatch.named import to_run
from toft.dispatch.progress import write_progress
from toft_pipeline import report
from toft_pipeline.catalog import INTERRUPTED, RUNNING, PipelineCatalog, RevisionRow, RunRow
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.document import PipelineDocument, digest, read_json
from toft_pipeline.new import New, NewLook
from toft_pipeline.ops import OPS
from toft_pipeline.overview import NamesProfileOfPipelines, NeedsRunsOfPipelines, Overview
from toft_pipeline.own_runtime import made_for, needs_runtime, plan_runtime
from toft_pipeline.params import (
    DatesParams,
    DiffParams,
    ListParams,
    LoadParams,
    NamedParams,
    PrepareParams,
    RecordRunParams,
    RenameParams,
    RunParams,
    RunsParams,
    SaveParams,
    ShowParams,
)
from toft_pipeline.plan import (
    LAKE_WRITE,
    Asked,
    Ready,
    asked,
    dates_of,
    lake_tables,
    plan_steps,
    produced_by,
    ready,
    refused_as,
)
from toft_pipeline.ran_queries import RanQueries
from toft_pipeline.runner import run_pipeline
from toft_pipeline.saved import SavedPipelines
from toft_pipeline.touches import as_own, named_in
from toft_pipeline.uses import Uses

RECORD_RUN = "pipeline.record_run"
DATES = "pipeline.dates"
LINE = {
    "id": str,
    "name": str,
    "rev": int,
    "description": str,
    "saved_at": str,
    "problem": dict,
    "last_run": str,
    "last_status": str,
    "last_started": str,
    "inputs": str,
    "inputs_detail": dict,
}
STEP = {
    "id": str,
    "op": str,
    "inputs": list,
    "args": dict,
    "sql_sha256": str,
    "reads": str,
    "writes": str,
    "query": str,
    "makes": str,
}
VARIABLE = {"name": str, "kind": str, "required": bool, "is_date": bool}
REVISION = {"rev": int, "saved_at": str, "sha256": str, "description": str, "problem": dict}
PAST_RUN = {
    "run_id": str,
    "rev": int,
    "status": str,
    "started_at": str,
    "finished_at": str,
    "steps": dict,  # a list of records, which a table of the runs has as JSON text
    "writes": dict,
    "error": dict,
}


class PipelineHandler(Handler):
    module = "pipeline"
    safety_tier = "S0"

    @property
    def saved(self) -> SavedPipelines:
        return SavedPipelines(self.context)


class Save(PipelineHandler):
    """Keep a pipeline's document: a new pipeline, or a new revision of the one of its name.

    It is validated first, and every revision is kept. A document that the pipeline has kept
    before is that revision again, the latest from now on. A saved query is kept by the revision
    it is at now, so a run of the pipeline reads the same SQL whatever is saved later."""

    name = "pipeline.save"
    params_cls = SaveParams
    safety_tier = "S1"
    history_keys = ("id", "name", "rev", "sha256", "new", "changed", "dry_run")

    def on_handle(self, request: Request[SaveParams]) -> Outcome:
        p = request.params
        if p.dry_run:
            looked, moved = self.saved.look(p.document, new_only=p.if_exists == "fail")
            return Outcome(report={**looked, "dry_run": True}, warnings=moved)
        kept = self.saved.save(p.document, new_only=p.if_exists == "fail")
        said = {name: value for name, value in vars(kept).items() if name != "warnings"}
        return Outcome(report=said, warnings=kept.warnings, artifacts=(kept.id,))


class Load(PipelineHandler):
    """Load a pipeline's document, the latest or another revision, with why it can't run if so."""

    name = "pipeline.load"
    params_cls = LoadParams
    history_keys = ("id", "name", "rev", "sha256")
    reads_only = True

    def on_handle(self, request: Request[LoadParams]) -> Outcome:
        p, saved = request.params, self.saved
        if to_run(request.caller):  # a run's plan: it runs only its own level's
            saved.refuse_personal(p.name)
        loaded = saved.load(p.name, p.rev)
        kept = {
            "id": loaded.id,
            "name": loaded.name,
            "rev": loaded.rev,
            "latest": loaded.latest,
            "sha256": loaded.sha256,
            "saved_at": loaded.saved_at,
            "document": loaded.document.to_dict(),
            "ignored": list(loaded.unread),
        }
        return Outcome(report=kept, warnings=loaded.warnings)


class NamedIn(PipelineHandler):
    """Say what a pipeline's document names, and write it with a level's own names (hidden).

    It is what a copy of the pipeline in another level needs there, and what it is made of."""

    name = "pipeline.named"
    params_cls = NamedParams
    history_keys = ()
    reads_only = True
    hidden = True
    tables = {"names": {"type": str, "name": str, "revision": str, "made": bool}}

    def on_handle(self, request: Request[NamedParams]) -> Outcome:
        document = json_value(request.params.document)
        names = [dataclasses.asdict(one) for one in named_in(document)]
        return Outcome(report={"names": names, "document": as_own(document)})


class List(PipelineHandler):
    """List the pipelines by name, each with its last run and whether what it reads is newer.

    `inputs` says which tables a pipeline reads that are newer than its last good run, or that
    this is not known, as of a database. With --json, `inputs_detail` has all of it for a program:
    the state, and each name. From a tenant, personal's come after its own, as personal:NAME."""

    name = "pipeline.list"
    params_cls = ListParams
    reads_only = True
    tables = {"pipelines": LINE}

    def on_handle(self, request: Request[ListParams]) -> Outcome:
        found = self.saved.listing(inputs=request.params.inputs)
        lines = [dataclasses.asdict(line) for line in found.pipelines]
        return Outcome(
            report={"pipelines": lines},
            warnings=found.warnings,
            metrics={"pipelines": len(lines)},
        )


class Show(PipelineHandler):
    """Show a pipeline: its steps, what each takes and does, its variables and its revisions."""

    name = "pipeline.show"
    params_cls = ShowParams
    history_keys = ("id", "name", "rev", "latest", "count")
    reads_only = True
    tables = {"steps": STEP, "variables": VARIABLE, "revisions": REVISION}

    def on_handle(self, request: Request[ShowParams]) -> Outcome:
        p = request.params
        check_limit(p.limit)
        shown = self.saved.show(p.name, p.rev, p.limit)
        return Outcome(report=json_value(dataclasses.asdict(shown)))


class Runs(PipelineHandler):
    """List a pipeline's real runs, the newest first, each with what its steps did and wrote.

    A run that is going shows the steps it has done so far."""

    name = "pipeline.runs"
    params_cls = RunsParams
    history_keys = ("id", "name")
    reads_only = True
    tables = {"runs": PAST_RUN}

    def on_handle(self, request: Request[RunsParams]) -> Outcome:
        p = request.params
        check_limit(p.limit)
        id_, name, runs = self.saved.runs(p.name, p.limit)
        lines = [json_value(dataclasses.asdict(run)) for run in runs]
        for line in lines:
            del line["pipeline_id"]
        return Outcome(report={"id": id_, "name": name, "runs": lines})


class Diff(PipelineHandler):
    """Compare two revisions of a pipeline: what changed in its document from A to B."""

    name = "pipeline.diff"
    params_cls = DiffParams
    # the changes hold what the document's args do: history keeps how many there are
    history_keys = ("id", "name", "a", "b", "changed")
    reads_only = True

    def on_handle(self, request: Request[DiffParams]) -> Outcome:
        p = request.params
        found = dataclasses.asdict(self.saved.diff(p.name, p.a, p.b))
        return Outcome(report={**found, "changed": len(found["changes"])})


class Rename(PipelineHandler):
    """Give a pipeline another name; its revisions, runs, tags and links stay with it."""

    name = "pipeline.rename"
    params_cls = RenameParams
    safety_tier = "S1"

    def on_handle(self, request: Request[RenameParams]) -> Outcome:
        p = request.params
        id_, name = self.saved.rename(p.name, p.to)
        return Outcome(report={"name": name, "id": id_}, artifacts=(id_,))


class Prepare(PipelineHandler):
    """Make the runtime a run of a pipeline needs, or bring it up to date, and run nothing.

    The next run then waits for no download and no build. It is the pipeline's own runtime, or the
    one its document names, which must have what the pipeline needs already. A pipeline whose
    every step runs in main needs none. What a step of it would be refused for, such as a table
    that is gone, is a warning."""

    name = "pipeline.prepare"
    params_cls = PrepareParams
    safety_tier = "S1"
    history_keys = ("id", "name", "rev", "runs_in", "installed", "removed", "dry_run")

    def on_handle(self, request: Request[PrepareParams]) -> Outcome:
        p = request.params
        loaded = self.context.dispatch("pipeline.load", name=p.name, rev=p.rev).report
        which = {name: loaded[name] for name in ("id", "name", "rev")}
        done = self.context.dispatch(
            "runtimes.ensure",
            operation=Run.name,
            params={"name": loaded["name"], "rev": loaded["rev"]},
            dry_run=p.dry_run,
            made_for=made_for(loaded["id"]) if loaded["rev"] == loaded["latest"] else None,
        )
        made = {k: v for k, v in done.report.items() if k not in ("operation", "unused")}
        report = {**which, "runtime": None, "features": [], "installed": [], "removed": [], **made}
        notes = []
        if report["runs_in"] == "main":
            notes.append("every step of it runs in main: there is nothing to build")
        if unused := done.report["unused"]:
            notes.append(f"nothing uses its runtime any more: toft runtimes remove {unused}")
        return Outcome(
            report={**report, **({"note": "; ".join(notes)} if notes else {})},
            warnings=done.warnings,
        )


class Dates(PipelineHandler):
    """Say what each date word would be in a run that starts now (hidden).

    `wrong` has each value that was given and can't be read, by the name of its variable."""

    name = DATES
    params_cls = DatesParams
    reads_only = True
    recorded = False  # a page that shows it asks again as long as it is open
    hidden = True
    tables = {
        "dates": report.TABLES["dates"],
        "wrong": {"name": str, "param": str, "message": str, "hint": str},
    }

    def on_handle(self, request: Request[DatesParams]) -> Outcome:
        p = request.params
        if p.document is not None:
            document = PipelineDocument.from_dict(p.document, strict=True)
        else:
            assert p.name is not None  # its params say so
            document = self.saved.load(p.name, p.revision).document
        today = run_day(p.today)
        dates, wrong = dates_of(document, p.vars, today)
        says = {
            "today": today.isoformat(),
            "now": self.context.called_at.date().isoformat(),
            "dates": [dated.to_dict() for dated in dates],
            "wrong": [
                {"name": name, "param": why.param, "message": why.message, "hint": why.hint}
                for name, why in wrong.items()
            ],
        }
        return Outcome(report=says)


class Run(PipelineHandler):
    """Run a saved pipeline: each step in order, as one recorded run.

    It runs in main when every step can, and else as one job, in a runtime of its own that is made
    for it (`toft pipeline prepare` makes it ahead). The job outlives its session.

    With dry_run it reads the first rows of each source, runs every step and writes nothing; a
    document that was never saved can only be run so."""

    name = "pipeline.run"
    params_cls = RunParams
    safety_tier = "S1"
    planned_in_main = True
    may_be_job = True
    ends_with = RECORD_RUN
    days_by = DATES
    # never `samples`, `variable_values` or `verdicts`, which hold what is in rows; the run index
    # has `steps` and `writes`
    history_keys = ("id", "name", "rev", "sha256", "dry_run", "failed")
    result_names = report.NAMES
    tables = report.TABLES

    @classmethod
    def plan(cls, params: RunParams, planner: Planner) -> None:
        config = planner.config
        assert isinstance(config, PipelineConfig)
        what = _begun(params, planner, config)
        if what.unfit is not None:
            planner.goes_on(what.unfit)
        with refused_as(what.unfit):
            run = ready(what, planner.ask)
        planner.mark_open(*run.constants)  # the owner wrote them in the document
        if run.is_job:
            plan_runtime(run.asked, planner)
            if planner.as_job():
                return
        plan_steps(run, planner)

    def on_handle(self, request: Request[RunParams]) -> Outcome:
        def ask(operation: str, /, **params: Any) -> Mapping[str, Any]:
            return self.context.dispatch(operation, **params).report

        config = self.context.config
        assert isinstance(config, PipelineConfig)
        what = asked(request.params, ask, config)
        run = ready(what, ask)
        self.context.mark_open(*run.constants)  # as the plan did, which a job's runtime never saw
        revision = {"id": what.id, "rev": what.rev, "sha256": what.sha256}
        if what.dry_run:
            done = run_pipeline(self.context, request, run)
            return dataclasses.replace(done, report={**revision, **done.report})
        assert what.id is not None  # the params run a document only with dry_run
        kept = _Kept(self.context, request, run)
        done = run_pipeline(self.context, request, run, step_done=kept.step_done)
        return dataclasses.replace(
            done, report={**revision, **done.report}, artifacts=(what.id, *done.artifacts)
        )


@unbroken  # so a run that Ctrl-C stops as its document is loaded is in the run index as well
def _begun(params: RunParams, planner: Planner, config: PipelineConfig) -> Asked:
    """What the call asks for, and that a real run of it began, as soon as that is known."""
    what = asked(params, planner.ask, config, features_only=planner.features_only)
    if not what.dates and not date_words_in(params.vars):  # a text may look like one
        planner.day_unused("today")
    if what.id is not None:
        planner.at_end(pipeline=what.id, rev=what.rev)
    return what


class _Kept:
    """What a real run keeps of itself as it goes: its row in the run index, and the link of
    each lake table it wrote to it, made as the write is done, so it stands when a later step
    fails. A job keeps its progress instead, for `pipeline.record_run` to do both. Nothing it can't
    keep stops the run: that is a warning."""

    def __init__(self, context: HandlerContext, request: Request, run: Ready) -> None:
        self.context, self.request, self.asked = context, request, run.asked
        self.run_id, self.is_job, self.tables = request.run_id, run.is_job, run.lake_tables
        self.linked: set[str] = set()
        self.behind = False  # whether it has said that the index can't be written

    def step_done(
        self, steps: Sequence[report.StepLine], writes: Sequence[report.Write]
    ) -> Sequence[Issue]:
        said = self._went_on(steps, writes)
        return said if self.is_job else [*said, *self._link(writes)]

    def _went_on(
        self, steps: Sequence[report.StepLine], writes: Sequence[report.Write]
    ) -> Sequence[Issue]:
        said = {
            name: [one.to_dict() for one in s] for name, s in (("steps", steps), ("writes", writes))
        }
        lines, wrote = report.kept(said)
        try:
            if self.is_job:
                write_progress(self.request, {"steps": lines, "writes": wrote})
            else:
                self._index(lines, wrote)
        except (HandlerError, OSError) as exc:
            if self.behind:
                return ()
            self.behind = True
            why = exc.message if isinstance(exc, HandlerError) else type(exc).__name__
            why = f"the run index can't be written ({why}): it does not show every step"
            return (Issue("STEPS_NOT_KEPT", why, "The run goes on, and its report has them all."),)
        return ()

    def _index(
        self, lines: Sequence[Mapping[str, Any]], wrote: Sequence[Mapping[str, Any]]
    ) -> None:
        with PipelineCatalog.for_tenant(self.context.tenant) as catalog:
            if not catalog.run_went_on(self.run_id, lines, wrote):  # its start was not written
                assert self.asked.id is not None and self.asked.rev is not None
                catalog.start_run(self.run_id, self.asked.id, self.asked.rev)
                catalog.run_went_on(self.run_id, lines, wrote)

    def _link(self, writes: Sequence[report.Write]) -> Sequence[Issue]:
        """Link the table the last write went to, the first time the run writes it."""
        table = self.tables.get(writes[-1].step) if writes else None
        if table is None or table in self.linked:
            return ()
        self.linked.add(table)
        return _linked(self.context, table, self.run_id)


def _linked(
    context: HandlerContext, table: str, run_id: str, *, job: bool = False, unnamed: bool = False
) -> Sequence[Issue]:
    """Link a lake table to the run that wrote it; a warning when that can't be done. A new table
    has no artifact yet when a `job` left no result, as main registers one from that, or when a run
    in main was killed as it wrote it: it gets one here. `unnamed`: no write in run history names
    this table as what it changed (`_unnamed`), so that is done here too, for what asks history when
    a table was written."""
    link = produced_by(table, run_id)
    done = context.dispatch("artifacts.link", check=False, **link)
    if job and any(error.code == "ARTIFACT_NOT_FOUND" for error in done.errors):
        done, unnamed = context.dispatch("dataset.register", check=False, table=table), True
        done = context.dispatch("artifacts.link", check=False, **link) if done.ok else done
    # a cancel and its kernel may tell of one end at once, and one of them makes the link
    if unnamed and done.ok and "note" not in done.report:
        context.dispatch("dataset.register", check=False, table=table, written=True)
    if done.ok:
        return ()
    return (_not_linked(table, ", ".join(dict.fromkeys(error.code for error in done.errors))),)


def _unnamed(told: Mapping[str, Any], write: Mapping[str, Any]) -> bool:
    """Whether run history lacks what a write of a job changed. A job's calls come with its result,
    so those of one that was stopped never do (what is told then is its progress, which has no
    revision); and a table that the job made had no artifact yet for its write to name."""
    return "rev" not in (told.get("report") or {}) or write.get("version") == 0


def _not_linked(table: str, why: str) -> Issue:
    return Issue(
        "RUN_NOT_LINKED",
        f"{table} was written, and not linked to this run ({why})",
        f"Its rows are there, and its history names the run: toft dataset history {table}",
    )


class RecordRun(PipelineHandler):
    """Write in the run index that a run began, or how it ended, once.

    The Dispatcher runs it as each real run is known to be one, and as it ends; the runs module,
    for one whose process was killed or whose job was cancelled. A run whose start could not be
    written gets its row as it ends. Of one that was killed before anything knew its pipeline
    there is nothing to write, which is a warning.

    A job could write nothing here itself: what its steps did is in the result it is told of, or
    in its progress. The tables its write steps name (the document's, never what a job says) are
    linked to the run now. So is what a run in main wrote right before its process was killed, which
    run history has."""

    name = RECORD_RUN
    params_cls = RecordRunParams
    safety_tier = "S0"  # it ends a run in a tenant that was archived meanwhile too
    hidden = True
    child_only = True
    recorded = False

    def on_handle(self, request: Request[RecordRunParams]) -> Outcome:
        refuse_unless_caller(
            request,
            self.name,
            ("pipeline", "runs"),
            "A run records itself: toft pipeline run NAME, and toft pipeline runs NAME lists them.",
        )
        p = request.params
        told = request.value if isinstance(request.value, Mapping) else {}
        steps, writes = report.kept(told.get("report") or {})
        with PipelineCatalog.for_tenant(self.context.tenant) as catalog:
            if p.pipeline is not None and p.rev is not None:
                catalog.start_run(p.run, p.pipeline, p.rev)
            if p.status == RUNNING:
                return Outcome(report={"run": p.run, "recorded": True})
            run = catalog.run(p.run)
            if run is None:
                gone = {"run": p.run, "recorded": False}
                return Outcome(report=gone, warnings=(_unknown(p.run),))
            row = catalog.revision(run.pipeline_id, run.rev)
            document = None if row is None else _document_of(catalog, row)
            is_job = row is not None and _was_job(row, document)
            tables: Mapping[str, str] | None = {}
            # a run in main has told of its steps itself, and linked its tables, if it had the time:
            # of one that had, nothing is late
            late: Sequence[Issue] = ()
            if p.status == INTERRUPTED and not is_job:
                late = self.tell_late(catalog, run, _tables_of(document) or {})
            ended = catalog.end_run(p.run, p.status, _ended_by(told))
            if is_job:
                if steps:
                    catalog.run_went_on(p.run, steps, writes)
                # what is kept, not what is told: who told first may have been killed right here
                writes = (catalog.run(p.run) or run).writes
                tables = _tables_of(document) if writes else {}
        wrote: dict[str, bool] = {}  # each table, and whether no write in history names it
        for write in writes:
            if table := (tables or {}).get(str(write.get("step"))):
                wrote[table] = wrote.get(table, False) or _unnamed(told, write)
        warnings = [
            warning
            for table, unnamed in wrote.items()
            for warning in _linked(self.context, table, p.run, job=True, unnamed=unnamed)
        ]
        # a table without its link: a job's end is told again, as long as that is worth a try
        said = {"run": p.run, "recorded": ended, "tell_again": bool(warnings)}
        warnings += late
        if tables is None:  # which none is worth
            names = dict.fromkeys(str(write.get("table")) for write in writes)
            why = f"revision {run.rev} of the pipeline can't be read any more"
            warnings = [_not_linked(name, why) for name in names]
        return Outcome(report=said, warnings=tuple(warnings))

    def tell_late(
        self, catalog: PipelineCatalog, run: RunRow, tables: Mapping[str, str]
    ) -> Sequence[Issue]:
        """Keep and link what a run in main wrote and had no time to tell: its process was killed
        after a write, before the index had it or the table was linked. `tables`: by its steps."""
        writes = list(run.writes)
        shown = self.context.read("runs.show", check=False, run_id=run.run_id).report
        calls = [call for call in shown.get("children", ()) if call["operation"] == LAKE_WRITE]
        unnamed = set()
        # its write steps made one call each, in their order
        for (step, table), call in list(zip(tables.items(), calls, strict=False))[len(writes) :]:
            history = self.context.read("dataset.history", check=False, table=table).report
            for one in history.get("versions", ()):  # none of its own when it wrote nothing
                if one["run_id"] == call["run_id"]:
                    said = {name: one[name] for name in ("version", "rows")}
                    writes.append({"step": step, "table": table, **said})
                    catalog.run_went_on(run.run_id, run.steps, writes)
                    if call["status"] != Status.SUCCESS:
                        unnamed.add(table)
        return [
            why
            for table in dict.fromkeys(str(one["table"]) for one in writes)
            for why in _linked(self.context, table, run.run_id, job=True, unnamed=table in unnamed)
        ]


def _was_job(row: RevisionRow, document: PipelineDocument | None) -> bool:
    """Whether a run of this revision is a job (`needs_runtime`). The row's own ops say it when the
    document can't be read any more: of one that only some of its steps need a runtime for, that it
    is, as more is looked for after a job."""
    if document is not None:
        return needs_runtime(document)
    return any(op in OPS and OPS[op].in_runtime for op in row.ops)


def _document_of(catalog: PipelineCatalog, row: RevisionRow) -> PipelineDocument | None:
    """The document of a revision; None when it can't be read any more, or is not the one that was
    saved."""
    stored = catalog.document(row)
    if digest(stored) != row.sha256:
        return None
    try:
        return PipelineDocument.from_dict(read_json(stored.decode("utf-8")))
    except (HandlerError, UnicodeDecodeError):
        return None


def _tables_of(document: PipelineDocument | None) -> Mapping[str, str] | None:
    """The lake table each write step of a document writes, by the step's id; None when it can't be
    read any more."""
    try:
        return None if document is None else lake_tables(document)
    except HandlerError:
        return None


def _unknown(run: str) -> Issue:
    return Issue(
        "RUN_NOT_INDEXED",
        f"run {run} of a pipeline ended before toft knew which pipeline it was: `toft pipeline "
        "runs` does not list it",
        f"Run history has it, with the name it was called with: toft runs show {run}. It wrote "
        "nothing.",
    )


def _ended_by(result: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The first error of a run's result (JSON, with no secret of the call in it)."""
    errors = result.get("errors")
    if not errors:
        return None
    return {name: errors[0].get(name) for name in ("code", "message", "hint")}


HANDLERS: tuple[type[Handler], ...] = (
    New,
    NewLook,
    Save,
    Load,
    NamedIn,
    List,
    Overview,
    RanQueries,
    Uses,
    NamesProfileOfPipelines,
    NeedsRunsOfPipelines,
    Show,
    Runs,
    Diff,
    Rename,
    Prepare,
    Dates,
    Run,
    RecordRun,
)
