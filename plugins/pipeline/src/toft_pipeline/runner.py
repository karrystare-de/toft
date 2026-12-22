"""Runs a pipeline document, step by step, with no step's rows held in memory.

Each step's rows are a Parquet file, `<step-id>.parquet`, in the run's temp scope; memory holds
only what a later step needs to know of it (`_Kept`). A source brings its rows in through its
own operation, which streams them into the file (`fetch_all`'s `to_parquet`); an SQL step's
file is written by the run's DuckDB as it reads its inputs' files; and a write gives the file
to `dataset.write`. All of it are children of the one call that runs the pipeline, so a run in
main is one dispatch and one recorded run, with what its steps ran recorded under it.

A run ends in a report, failed or not (`run_pipeline`). DuckDB is closed first and the temp
scope then discarded, so a run leaves nothing but what it wrote to a lake. Writes to several
tables are not one transaction: those before a failure stay, and the error says which.

No report, warning or error holds a variable's value, a literal of an expression or a source's
credential. A dry run's sample rows, and the rows a contract found wrong, are in the report
only: the operation that gives it keeps them out of run history (`history_keys`), and the
outcome's level is the strictest of what the report shows.

Light: DuckDB is imported by `types/duckdb`, when a run starts."""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from toft.contracts import ExecutionResult, Issue, Status, json_value
from toft.core.classification import Classification, strictest
from toft.core.dsl import VariableKind
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql import ident
from toft.dispatch.calls import own_temp
from toft.dispatch.dispatcher import unexpected_error
from toft.dispatch.handler import HandlerContext, Outcome, Request, child_result
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.document import PipelineDocument, Step
from toft_pipeline.ops import OPS, Call, Input, Op, OpKind
from toft_pipeline.validation import read_args, variable_kinds

if TYPE_CHECKING:
    from toft_pipeline.types.duckdb.engine import StepRows

SAMPLE_ROWS = 5  # of each step's, in a dry run's report
CONTRACT_FAILED = "CONTRACT_FAILED"
_SHOWN_WRITES = 10  # the most an error's hint names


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
    says how it went: its report has the pipeline's `name`, `dry_run`, `steps` (each one's id,
    op, rows, columns with their types, seconds, findings and error; in a dry run a `sample`),
    `failed` (the id of the first step that failed), `variables` (each one's name and kind)
    and `writes` (each one's step, table, version and rows)."""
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
    def name(self) -> str:
        return f"step `{self.step.id}` ({self.op.name})"


@dataclass(frozen=True)
class _Kept:
    """All that memory holds of a step that ran: its file in the temp scope, its columns with
    their DuckDB types, how many rows, their level and the step that level came in with."""

    file: str
    columns: Mapping[str, str]
    rows: int
    level: Classification
    level_from: str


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
    ready = _Runnable(step, op, read_args(op, step))
    if op.select is None and op.call is None:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "STEP_NOT_RUNNABLE",
            f"{ready.name}: this toft can save a pipeline with this step, and not run it yet",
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
        held: StepRows,
        cap: int | None,
    ) -> None:
        self.context, self.request, self.document = context, request, document
        self.kinds, self.held, self.cap = kinds, held, cap
        self.dry_run = cap is not None
        self.kept: dict[str, _Kept] = {}
        self.lines: list[dict[str, Any]] = []
        self.writes: list[dict[str, Any]] = []
        self.warnings: list[Issue] = []
        self.errors: list[Issue] = []
        self.artifacts: list[str] = []
        self.levels: list[Classification] = []  # of everything the report may show

    def outcome(self, steps: Sequence[_Runnable]) -> Outcome:
        for ready in steps:
            if not self._go(ready):
                break
        failed = next((line["id"] for line in self.lines if line["error"] is not None), None)
        return Outcome(
            status=Status.FAILED if self.errors else Status.SUCCESS,
            report={
                "name": self.document.name,
                "dry_run": self.dry_run,
                "steps": self.lines,
                "failed": failed,
                "variables": [
                    {"name": name, "kind": str(kind)} for name, kind in sorted(self.kinds.items())
                ],
                "writes": self.writes,
            },
            warnings=tuple(self.warnings),
            errors=tuple(self.errors),
            metrics={
                "steps": sum(line["error"] is None for line in self.lines),
                "rows": sum(write["rows"] for write in self.writes),
            },
            classification=strictest(*self.levels) if self.levels else None,
            artifacts=tuple(dict.fromkeys(self.artifacts)),
        )

    def _go(self, ready: _Runnable) -> bool:
        """Run a step and add its line to the report; whether the run goes on. A step's failure
        ends here, whatever it is, as the report must still say what was written before it.
        Ctrl-C goes on: the run is recorded cancelled, with its writes under it."""
        line: dict[str, Any] = {
            "id": ready.step.id,
            "op": ready.op.name,
            "rows": None,
            "columns": None,
            "seconds": None,
            "findings": [],
            "error": None,
        }
        self.lines.append(line)
        start, issue = time.perf_counter(), None
        try:
            kept = self._run(ready, line)
            self._show(ready, kept, line)
        except HandlerError as exc:
            issue = Issue.from_error(exc)
        except Exception as exc:
            issue = unexpected_error(self.request.run_id, self.request.operation, exc)
        finally:
            line["seconds"] = round(time.perf_counter() - start, 3)
        if issue is None:
            return True
        line["error"] = {"code": issue.code, "message": issue.message}
        self.errors.append(self._said(ready, issue))
        # a dry run is for finding all that is wrong: a failed contract wrote nothing and
        # changed no row, so the steps after it can be tried
        return self.dry_run and issue.code == CONTRACT_FAILED

    def _said(self, ready: _Runnable, issue: Issue) -> Issue:
        """A step's error as the run's: it names the step, and what was written before it."""
        hint = issue.hint or ""
        if self.writes and not self.dry_run:
            shown = [f"{w['table']} version {w['version']}" for w in self.writes[:_SHOWN_WRITES]]
            more = len(self.writes) - len(shown)
            shown += [f"{more} more"] if more else []
            hint = f"Written before it, and kept: {', '.join(shown)}. {hint}"
        return dataclasses.replace(
            issue, message=f"{ready.name}: {issue.message}", hint=hint.strip() or None
        )

    # -- a step --------------------------------------------------------------------------------

    def _run(self, ready: _Runnable, line: dict[str, Any]) -> _Kept:
        inputs = [self.kept[name] for name in ready.step.inputs]
        if ready.op.kind is OpKind.SQL:
            return self._select(ready, inputs)
        if ready.op.kind is OpKind.SOURCE:
            return self._read(ready, line)
        return self._write(ready, inputs, line)

    def _show(self, ready: _Runnable, kept: _Kept, line: dict[str, Any]) -> None:
        """Keep what the step made for the steps after it, and say it in the report."""
        self.kept[ready.step.id] = kept
        self.levels.append(kept.level)
        line.update(rows=kept.rows, columns=dict(kept.columns))
        if self.dry_run:
            line["sample"] = self.held.sample(ready.step.id, SAMPLE_ROWS)

    def _read(self, ready: _Runnable, line: dict[str, Any]) -> _Kept:
        """A source: its rows as they come, into the step's file. A dry run's cap is the rows
        it is asked for, and no row past them is taken from a source that gives more."""
        call, file = _call_of(ready), _file_of(ready)
        res = self._child(ready, line, call, to_parquet=file, max_rows=self.cap)
        level = strictest(res.classification)
        columns = self.held.show(ready.step.id, file)
        return _Kept(file, columns, int(res.metrics["rows"]), level, ready.name)

    def _select(self, ready: _Runnable, inputs: Sequence[_Kept]) -> _Kept:
        """An SQL step: its SELECT over its inputs' files, into its own. Its rows are as strict
        as the strictest input."""
        assert ready.op.select is not None
        views = tuple(
            Input(ident(name), kept.columns)
            for name, kept in zip(ready.step.inputs, inputs, strict=True)
        )
        query, file = ready.op.select(ready.args, views, self.kinds), _file_of(ready)
        rows = self.held.make(query, self.document.vars, file)
        columns = self.held.show(ready.step.id, file)
        level = strictest(*(kept.level for kept in inputs))
        level_from = next((k.level_from for k in inputs if k.level is level), ready.name)
        return _Kept(file, columns, rows, level, level_from)

    def _write(self, ready: _Runnable, inputs: Sequence[_Kept], line: dict[str, Any]) -> _Kept:
        """A write: its input's file, through the operation every other write goes through. The
        steps after it take the rows it took."""
        (rows,) = inputs
        kept = dataclasses.replace(rows, columns=self.held.show(ready.step.id, rows.file))
        self.kept[ready.step.id] = kept  # for a dry run's next steps, when its contract fails
        res = self._child(
            ready,
            line,
            _call_of(ready),
            parquet=rows.file,
            classification=rows.level,
            level_from=rows.level_from,
            dry_run=self.dry_run,
        )
        done = {name: res.report[name] for name in ("table", "version", "rows")}
        self.writes.append({"step": ready.step.id, **done})
        self.artifacts += res.artifacts
        return kept

    def _child(
        self, ready: _Runnable, line: dict[str, Any], call: Call, **given: Any
    ) -> ExecutionResult:
        """Run a step's operation as a child of the run, with what it found in the step's line;
        its error raised, naming the child run."""
        res = self.context.dispatch(call.operation, check=False, **call.params, **given)
        line["findings"] = [
            json_value(v) for v in res.report.get("verdicts", ()) if not v["passed"]
        ]
        if res.classification is not None:  # its findings hold rows of the target's as well
            self.levels.append(Classification(res.classification))
        self.warnings += [
            dataclasses.replace(w, message=f"{ready.name}: {w.message}") for w in res.warnings
        ]
        return child_result(res)


def _file_of(ready: _Runnable) -> str:
    return f"{ready.step.id}.parquet"


def _call_of(ready: _Runnable) -> Call:
    assert ready.op.call is not None
    return ready.op.call(ready.args)
