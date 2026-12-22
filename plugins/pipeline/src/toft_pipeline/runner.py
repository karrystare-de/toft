"""Runs a pipeline document, step by step, with no step's rows held in memory.

Each step's rows are a Parquet file, `<step-id>.parquet`, in the run's temp scope; memory holds
only what a later step needs to know of it (`_Output`). A source brings its rows in through its
own operation, which streams them into the file (`fetch_all`'s `to_parquet`); an SQL step's
file is written by DuckDB as it reads its inputs' files, and no others; and a write gives the file
to `dataset.write`. All of it are children of the one call that runs the pipeline, so a run in
main is one dispatch and one recorded run, with what its steps ran recorded under it.

A run ends in a report, failed or not (`run_pipeline`). DuckDB is closed first and the temp
scope then discarded, so a run leaves nothing but what it wrote to a lake. Writes to several
tables are not one transaction: those before a failure stay, and the error says which.

No report, warning or error holds a variable's value, a literal of an expression or a source's
credential. A dry run's sample rows, and the rows a contract found wrong, are in the report
only, under `samples` and `verdicts`: the operation that gives it keeps those out of run
history (`history_keys`), and the outcome's level is the strictest of what the report shows.

Light: DuckDB is imported by `types/duckdb`, when a run starts."""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from toft.contracts import ExecutionResult, Issue, Status, json_value
from toft.core.classification import Classification, strictest
from toft.core.dsl import VariableKind
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql import ident
from toft.dispatch.calls import own_temp
from toft.dispatch.dispatcher import unexpected_error
from toft.dispatch.handler import HandlerContext, Outcome, Request
from toft_pipeline import report
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.document import PipelineDocument, Step
from toft_pipeline.ops import OPS, Call, Input, Op, OpKind, StepFile, child_call, file_name
from toft_pipeline.validation import read_args, variable_kinds

if TYPE_CHECKING:
    from toft_pipeline.types.duckdb.engine import StepFiles

SAMPLE_ROWS = 5  # of each step's, in a dry run's report


def run_pipeline(
    context: HandlerContext,
    request: Request,
    document: PipelineDocument,
    *,
    dry_run: bool = False,
    rows: int | None = None,
) -> Outcome:
    """Run every step of `document`, for the operation `request` calls. A dry run reads at most
    `rows` rows of each source (`PipelineConfig.dry_run_rows` when None), writes nothing, and
    tests each write's contract all the same.

    A document that may not run is refused here, before a row is read. After that the outcome
    says how it went: its report has the pipeline's `name`, `dry_run`, `steps`
    (`report.StepLine`: each one's id, op, rows, columns with their types, `first_rows`,
    seconds, findings and error), `failed` (the id of the first step that failed), `variables`
    (each one's name and kind), `writes` (`report.Write`: each one's step, table, version and
    rows), `samples` (in a dry run the first rows of each step, by its id) and `verdicts` (all
    that a write's contract said, each with its `step` and `first_rows`). Only the last two
    hold rows."""
    document.validate()
    kinds = variable_kinds(document.vars)
    _refuse_lists(kinds)
    steps = [_runnable(step) for step in document.order()]
    config: PipelineConfig = context.config
    cap = None
    if dry_run:
        cap = config.dry_run_rows if rows is None else rows
    from toft_pipeline.types.duckdb import engine

    with (
        own_temp(context, request, purpose="pipeline") as temp,
        engine.opened(temp.folder, memory_bytes=config.memory_bytes, threads=config.threads) as db,
    ):
        outcome = _Run(context, request, document, kinds, db, cap).outcome(steps)
    return dataclasses.replace(outcome, warnings=(*outcome.warnings, *temp.left))


@dataclass(frozen=True)
class _Runnable:
    """A step with its op and its args, read."""

    step: Step
    op: Op
    args: Any

    @property
    def id(self) -> str:
        return self.step.id

    @property
    def name(self) -> str:
        return f"step `{self.id}` ({self.op.name})"

    def call(self, rows: StepFile | None = None, cap: int | None = None) -> Call:
        return child_call(self.id, self.op, self.args, rows=rows, cap=cap)


@dataclass(frozen=True)
class _Output:
    """All that memory holds of a step's rows: their file in the temp scope with their level,
    their columns with their DuckDB types, and how many there are. `first_rows` is the dry
    run's cap when it cut a source they come from."""

    file: StepFile
    columns: Mapping[str, str]
    count: int
    first_rows: int | None = None


@dataclass(frozen=True)
class _Ran:
    """How a step went. `output` is what the steps after it take, None when it has none;
    `count` the rows its line gives; `verdicts` all that its contract said; `wrote` its write,
    when that was committed, and `error` why it failed, which can be both."""

    output: _Output | None = None
    count: int | None = None
    verdicts: Sequence[Mapping[str, Any]] = ()
    wrote: report.Write | None = None
    error: Issue | None = None


def _refuse_lists(kinds: Mapping[str, VariableKind]) -> None:
    lists = [f"`{name}`" for name, kind in kinds.items() if kind is VariableKind.LIST]
    if lists:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "LIST_VARIABLE_NOT_RUNNABLE",
            f"the variable {lists[0]} is a list: this toft can save it, and not run it yet",
            "Name each value in the expression instead, as in status in ('new', 'paid').",
        )


def _runnable(step: Step) -> _Runnable:
    op = OPS[step.op]
    ready = _Runnable(step, op, read_args(op, step.args))
    if op.kind not in _RUNNERS or (op.select is None and op.call is None):
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "STEP_NOT_RUNNABLE",
            f"{ready.name}: this toft can save a pipeline with a `{op.kind}` step like it, and "
            "not run it yet",
            "Run a pipeline without it, or a newer toft.",
        )
    return ready


class _Run:
    """One run: its steps in order, and what its report says of them."""

    def __init__(
        self,
        context: HandlerContext,
        request: Request,
        document: PipelineDocument,
        kinds: Mapping[str, VariableKind],
        db: StepFiles,
        cap: int | None,
    ) -> None:
        self.context, self.request, self.document = context, request, document
        self.kinds, self.db, self.cap = kinds, db, cap
        self.dry_run = cap is not None
        self.outputs: dict[str, _Output] = {}  # by the step's id
        self.lines: list[report.StepLine] = []
        self.writes: list[report.Write] = []
        self.samples: dict[str, list[dict[str, Any]]] = {}
        self.verdicts: list[dict[str, Any]] = []
        self.cut: list[str] = []  # the sources a dry run read no further than its cap
        self.warnings: list[Issue] = []
        self.errors: list[Issue] = []
        self.artifacts: list[str] = []
        self.levels: list[Classification] = []  # of everything the report may show

    def outcome(self, steps: Sequence[_Runnable]) -> Outcome:
        for ready in steps:
            if not self._run_step(ready):
                break
        if self.cap is not None and self.cut:
            self.warnings.append(report.first_rows_only(self.cut, self.cap))
        return Outcome(
            status=Status.FAILED if self.errors else Status.SUCCESS,
            report={
                "name": self.document.name,
                "dry_run": self.dry_run,
                "steps": [line.to_dict() for line in self.lines],
                "failed": next((line.id for line in self.lines if line.error is not None), None),
                "variables": [
                    {"name": name, "kind": str(kind)} for name, kind in sorted(self.kinds.items())
                ],
                "writes": [write.to_dict() for write in self.writes],
                "samples": self.samples,
                "verdicts": self.verdicts,
            },
            warnings=tuple(self.warnings),
            errors=tuple(self.errors),
            metrics={
                "steps": sum(line.error is None for line in self.lines),
                "rows": sum(write.rows for write in self.writes),
            },
            classification=strictest(*self.levels) if self.levels else None,
            artifacts=tuple(dict.fromkeys(self.artifacts)),
        )

    def _run_step(self, ready: _Runnable) -> bool:
        """Run a step and add what the report says of it; whether the run goes on. A step's
        failure ends here, whatever it is, as the report must still say what was written before
        it. Ctrl-C goes on: the run is recorded cancelled, with its writes under it.

        A dry run is for finding all that is wrong, so it goes on after a write that is refused,
        whatever refused it: that changed no table, and the steps after it take the rows it was
        given. After any other step that fails there are no rows to go on with."""
        start = time.perf_counter()
        try:
            ran = _RUNNERS[ready.op.kind](self, ready, [self.outputs[i] for i in ready.step.inputs])
            if self.dry_run and ran.error is None:
                self.samples[ready.id] = self.db.sample(ready.id, SAMPLE_ROWS)
        except HandlerError as exc:
            ran = _Ran(error=Issue.from_error(exc))
        except Exception as exc:
            error = unexpected_error(self.request.run_id, self.request.operation, exc)
            ran = _Ran(error=error)
        self._report(ready, ran, round(time.perf_counter() - start, 3))
        return ran.error is None or (self.dry_run and ran.output is not None)

    def _report(self, ready: _Runnable, ran: _Ran, seconds: float) -> None:
        """Keep a step's output for the steps after it, and say in the report how it went."""
        output, error = ran.output, ran.error
        first_rows = None
        if output is not None:
            self.outputs[ready.id] = output
            self.levels.append(output.file.level)
            first_rows = output.first_rows
        self.lines.append(
            report.StepLine(
                ready.id,
                ready.op.name,
                seconds,
                rows=ran.count,
                columns=None if output is None else output.columns,
                first_rows=first_rows,
                findings=report.findings(ran.verdicts),
                error=error,
            )
        )
        self.verdicts += [
            {"step": ready.id, "first_rows": first_rows, **json_value(v)} for v in ran.verdicts
        ]
        if error is not None:
            error = report.of_step(error, ready.name, first_rows)
            if not self.dry_run:
                error = report.with_writes(error, self.writes, ran.wrote)
            self.errors.append(error)
        if ran.wrote is not None:
            self.writes.append(ran.wrote)

    # -- a step --------------------------------------------------------------------------------

    def _read(self, ready: _Runnable, inputs: Sequence[_Output]) -> _Ran:
        """A source: its rows as they come, into the step's file. A dry run's cap is the rows
        it is asked for, and no row past them is taken from a source that gives more."""
        call = ready.call(cap=self.cap)
        res = self._child(ready, call)
        error = report.child_error(res, None)
        if error is not None:
            return _Ran(error=error)
        file, count = file_name(ready.id), int(res.metrics["rows"])
        # nothing says whether a source had more than it was asked for
        cut = count == call.params["max_rows"] and call != ready.call()
        if cut:
            self.cut.append(ready.name)
        rows = StepFile(file, strictest(res.classification), ready.name)
        columns = self.db.show(ready.id, file)
        return _Ran(_Output(rows, columns, count, self.cap if cut else None), count)

    def _select(self, ready: _Runnable, inputs: Sequence[_Output]) -> _Ran:
        """An SQL step: its SELECT over its inputs' files, into its own. Its rows are as strict
        as the strictest input."""
        assert ready.op.select is not None
        views = tuple(
            Input(ident(name), given.columns)
            for name, given in zip(ready.step.inputs, inputs, strict=True)
        )
        query, file = ready.op.select(ready.args, views, self.kinds), file_name(ready.id)
        count = self.db.make(query, self.document.vars, file, ready.step.inputs)
        columns = self.db.show(ready.id, file)
        level = strictest(*(given.file.level for given in inputs))
        level_from = next(
            (given.file.level_from for given in inputs if given.file.level is level), ready.name
        )
        first_rows = next((given.first_rows for given in inputs if given.first_rows), None)
        rows = StepFile(file, level, level_from)
        return _Ran(_Output(rows, columns, count, first_rows), count)

    def _write(self, ready: _Runnable, inputs: Sequence[_Output]) -> _Ran:
        """A write: its input's file, through the operation every other write goes through. The
        steps after it take the rows it took, how many of them it wrote.

        One that answers with an error and what it wrote was committed: it failed after that."""
        (given,) = inputs
        output = dataclasses.replace(given, columns=self.db.show(ready.id, given.file.name))
        res = self._child(ready, ready.call(given.file, self.cap), given.first_rows)
        wrote = None
        if res.ok:
            done = {name: res.report[name] for name in ("table", "version", "rows")}
            wrote = report.Write(ready.id, **done)
        return _Ran(
            output,
            None if wrote is None else wrote.rows,
            res.report.get("verdicts", ()),
            wrote,
            report.child_error(res, given.file),
        )

    def _child(
        self, ready: _Runnable, call: Call, first_rows: int | None = None
    ) -> ExecutionResult:
        """Run a step's operation as a child of the run, whose warnings, level and artifacts
        are the run's too. `first_rows` is its input's."""
        res = self.context.dispatch(call.operation, check=False, **call.params)
        if res.classification is not None:  # its verdicts hold rows of the target's as well
            self.levels.append(Classification(res.classification))
        self.warnings += [report.of_step(w, ready.name, first_rows) for w in res.warnings]
        self.artifacts += res.artifacts
        return res


_RUNNERS: Mapping[OpKind, Callable[[_Run, _Runnable, Sequence[_Output]], _Ran]] = {
    OpKind.SOURCE: _Run._read,
    OpKind.SQL: _Run._select,
    OpKind.WRITE: _Run._write,
}
