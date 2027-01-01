"""Runs a pipeline document, step by step, with no step's rows held in memory.

Each step's rows are a Parquet file, `<step-id>.parquet`, in the run's temp scope; memory holds
only what a later step needs to know of it (`_Output`). A source brings its rows in through its
own operation, which streams them into the file (`fetch_all`'s `to_parquet`); an SQL step's
file is written by DuckDB as it reads its inputs' files, and no others; a step in Python reads its
input's file and writes its own here, a batch at a time; a check tests its input's
file with a DuckDB like it, and hands the file on; and a write gives it to `dataset.write`. A slice
is an SQL step beside the chain, of a lake table that it reads first when its args name one: its
file is what later steps read as a list variable, or by the name of a temporary table, and one
value is held in memory, to bind it. All that is another module's are children of the one call that
runs the pipeline, so a run in main is one dispatch and one recorded run, with what its steps ran
recorded under it. Each is a call the run's plan named (`toft_pipeline.plan`): the plan and the run
make it with the same code, and one the plan did not name is refused.

A run ends in a report, failed or not (`run_pipeline`). DuckDB is closed first and the temp
scope then discarded, so a run leaves nothing but what it wrote to a lake. Writes to several
tables are not one transaction: those before a failure stay, and the error says which.

No warning or error holds a variable's value, a literal of an expression or a source's credential.
A dry run's sample rows and the values of its variables, and the rows a check or a contract found
wrong, are in the report only, under `samples`, `variable_values` and `verdicts`: the operation
that gives it keeps those out of run history (`history_keys`), and the outcome's level is the
strictest of what the report shows.

Light: DuckDB is imported by `types/duckdb`, when a run starts."""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from toft.contracts import ExecutionResult, Issue, Status, json_value
from toft.core.classification import Classification, strictest
from toft.core.dsl import LIST_COLUMN, VariableKind
from toft.core.errors import HandlerError
from toft.core.interrupts import committed, finishes, interruptible, is_done, unbroken
from toft.core.rules import RuleNotRun
from toft.core.sql import SQL_ERROR, ident
from toft.dispatch.calls import own_temp
from toft.dispatch.dispatcher import unexpected_error
from toft.dispatch.handler import HandlerContext, Outcome, Request
from toft.dispatch.writes import LakeWrite, say_left, warn_of
from toft_pipeline import report
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.names import own_sql
from toft_pipeline.ops import (
    Call,
    Input,
    OpKind,
    Reading,
    StepFile,
    Unread,
    file_name,
    lake_file_name,
)
from toft_pipeline.plan import Ready, Runnable, keep_rows, read_by
from toft_pipeline.sql_names import unread
from toft_pipeline.steps.joining import LOOKUP_MISSING
from toft_pipeline.validation import source_binds
from toft_pipeline.values import as_variable

if TYPE_CHECKING:
    from toft_pipeline.types.duckdb.engine import StepFiles

SAMPLE_ROWS = 5  # of each step's, in a dry run's report
SHOWN_VALUES = 20  # of a list variable's


# a write's call differs from the one planned in one way only: the level of its rows
NOT_GRANTED = "NOT_GRANTED"

# Told as each step ends: what every step did so far, and what is written so far. What goes wrong
# with telling it is a warning of the run's, and stops nothing
type StepDone = Callable[[Sequence[report.StepLine], Sequence[report.Write]], Sequence[Issue]]


def _nothing(steps: Sequence[report.StepLine], writes: Sequence[report.Write]) -> Sequence[Issue]:
    return ()


def run_pipeline(
    context: HandlerContext, request: Request, run: Ready, *, step_done: StepDone = _nothing
) -> Outcome:
    """Run every step of `run`, for the operation `request` calls. A dry run reads at most its
    cap of each source, writes nothing, and tests each write's contract all the same.

    The outcome says how it went: its report has the pipeline's `name`, `dry_run`, `steps`
    (`report.StepLine`: each one's id, op, rows, columns with their types, `first_rows`,
    seconds, findings, error and the version it read), `failed` (the id of the first step that
    failed), `variables` (each one's name and kind, the binds of its sources too), `dates` (of a run
    with date words: each one with the day it was, by its variable, its bind or the step whose
    file's path has it), `writes`
    (`report.Write`: each one's step, table, version and rows), `variable_values` (in a dry run
    what each variable holds: its name and kind, with its value or the first `SHOWN_VALUES` of a
    list and how many it has), `samples` (in a dry run the first rows of each step, by its id) and
    `verdicts` (all that a check or a write's contract said, each with its `step` and
    `first_rows`). Only the last three hold what is in rows."""
    config: PipelineConfig = context.config
    from toft_pipeline.types.duckdb import engine

    with (
        own_temp(context, request, purpose="pipeline") as temp,
        engine.opened(temp.folder, memory_bytes=config.memory_bytes, threads=config.threads) as db,
    ):
        outcome = _Run(context, request, run, db, step_done).outcome()
    return dataclasses.replace(outcome, warnings=(*outcome.warnings, *temp.left))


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
    `count` the rows its line gives; `verdicts` all that its rules said; `wrote` its write,
    when that was committed, and `error` why it failed, which can be both; `read` the version of
    the lake table it read, and `query_read` those of the tables its query did."""

    output: _Output | None = None
    count: int | None = None
    verdicts: Sequence[Mapping[str, Any]] = ()
    wrote: report.Write | None = None
    error: Issue | None = None
    read: Mapping[str, Any] | None = None
    query_read: tuple[Mapping[str, Any], ...] | None = None


class _Run:
    """One run: its steps in order, and what its report says of them."""

    def __init__(
        self,
        context: HandlerContext,
        request: Request,
        run: Ready,
        db: StepFiles,
        step_done: StepDone,
    ) -> None:
        self.context, self.request, self.run, self.db = context, request, run, db
        self.asked, self.step_done, self.values = run.asked, step_done, run.values
        self.cap, self.dry_run = run.asked.cap, run.asked.dry_run
        self.outputs: dict[str, _Output] = {}  # by what later steps call them (`Runnable.output`)
        self.sliced: dict[str, _Output] = {}  # the slices that are variables, by their names
        # each lake table's version that was read, with the step that first did; none once it is
        # written
        self.seen: dict[str, tuple[str, Mapping[str, Any]]] = {}
        # the run's last write to each lake table, with its step, until a step reads the table
        self.unread: dict[str, tuple[str, report.Write]] = {}
        self.lines: list[report.StepLine] = []
        self.writes: list[report.Write] = []
        self.samples: dict[str, list[dict[str, Any]]] = {}
        self.verdicts: list[dict[str, Any]] = []
        self.cut: list[str] = []  # the sources a dry run read no further than its cap
        self.warnings: list[Issue] = [*run.asked.warnings]
        self.errors: list[Issue] = []
        self.artifacts: list[str] = []
        self.levels: list[Classification] = []  # of everything the report may show

    def outcome(self) -> Outcome:
        for name, value in self.asked.values.items():
            if self.asked.kinds[name] is VariableKind.LIST:
                self.db.keep_list(name, value)
        try:
            for ready in self.run.steps:
                if not self._step(ready):
                    break
        except BaseException as stop:  # Ctrl-C: a job's writes main says, from what the job did
            if self.writes and not self.run.is_job:
                wrote = (LakeWrite(one.table, "", one.version) for one in self.writes)
                say_left(stop, warn_of(write.left() for write in wrote))
            raise
        if self.cap is not None and self.cut:
            self.warnings.append(report.first_rows_only(self.cut, self.cap))
        return Outcome(
            status=Status.FAILED if self.errors else Status.SUCCESS,
            report={
                "name": self.asked.document.name,
                "dry_run": self.dry_run,
                "steps": [line.to_dict() for line in self.lines],
                "failed": next((line.id for line in self.lines if line.error is not None), None),
                "variables": [
                    *(
                        {"name": name, "kind": str(kind)}
                        for name, kind in sorted(self.asked.kinds.items())
                    ),
                    *(
                        {"name": name, "kind": report.BIND}
                        for name in sorted(source_binds(self.asked.document.steps))
                    ),
                ],
                **({"dates": dates} if (dates := self._dates()) else {}),
                "writes": [write.to_dict() for write in self.writes],
                "variable_values": self._shown_values() if self.dry_run else [],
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

    def _dates(self) -> list[dict[str, str]]:
        """What each date word of the run is in it."""
        return [dated.to_dict() for dated in self.asked.dates]

    def _shown_values(self) -> list[dict[str, Any]]:
        """The value of each variable that has one by the end of the run, a list by its first
        values and how many it has."""
        shown = []
        for name, kind in sorted(self.asked.kinds.items()):
            if kind is VariableKind.LIST and self.db.has_list(name):
                values, count = self.db.first_of(name, SHOWN_VALUES)
                shown.append({"name": name, "kind": str(kind), "value": values, "count": count})
            elif kind is VariableKind.SCALAR and name in self.values:
                value = self.db.shown(self.values[name])
                shown.append({"name": name, "kind": str(kind), "value": value, "count": None})
        return shown

    @finishes
    def _step(self, ready: Runnable) -> bool:
        """Run a step and tell what it did; whether the run goes on. Ctrl-C stops the step's own
        work at once, and waits for the rest: a write that was committed as it came is told of as
        any other is, though the run ends there. After the last step, or one that failed, it comes
        too late: the run ends as it would have."""
        try:
            goes_on = self._run_step(ready)
            if not goes_on or ready is self.run.steps[-1]:
                is_done()
            return goes_on
        finally:
            self.warnings += unbroken(self.step_done)(self.lines, self.writes)

    def _run_step(self, ready: Runnable) -> bool:
        """Run a step and add what the report says of it; whether the run goes on. A step's
        failure ends here, whatever it is, as the report must still say what was written before
        it. Ctrl-C goes on: the run is recorded cancelled, with its writes under it.

        A dry run is for finding all that is wrong, so it goes on after a check that rows break
        and after a write that is refused, whatever refused it: that changed no table, and the
        steps after it take the rows it was given. After any other step that fails there are no
        rows to go on with."""
        start = time.perf_counter()
        inputs = read_by(ready, self.outputs, self.sliced) if self.run.runs(ready) else []
        # the operation that writes is stopped by itself, and what it answers must not be lost. One
        # that reads (a source's) commits nothing: Ctrl-C ends it where it is, and it closes what it
        # has open
        work = self._ran if ready.op.kind is OpKind.WRITE else interruptible(self._ran)
        try:
            ran = work(ready, inputs)
        except HandlerError as exc:
            ran = _Ran(error=Issue.from_error(exc))
        except Exception as exc:
            error = unexpected_error(self.request.run_id, self.request.operation, exc)
            ran = _Ran(error=error)
        except BaseException as stop:
            if (made := committed(stop)) is not None:
                given = inputs[0]
                wrote = report.Write(ready.id, made["table"], made["version"], given.count)
                late = _Ran(given, given.count, wrote=wrote)
                self._report(ready, late, round(time.perf_counter() - start, 3))
            raise
        self._report(ready, ran, round(time.perf_counter() - start, 3))
        return ran.error is None or (self.dry_run and ran.output is not None)

    def _report(self, ready: Runnable, ran: _Ran, seconds: float) -> None:
        """Keep a step's output for the steps after it, and say in the report how it went."""
        output, error = ran.output, ran.error
        first_rows = None
        if output is not None:
            keep_rows(ready, output, self.outputs, self.sliced)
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
                read=ran.read,
                query_read=ran.query_read,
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
            if not self.dry_run:
                self.seen.pop(ran.wrote.table, None)
                self.unread[ran.wrote.table] = (ready.name, ran.wrote)

    # -- a step --------------------------------------------------------------------------------

    def _ran(self, ready: Runnable, inputs: Sequence[_Output]) -> _Ran:
        if not self.run.runs(ready):
            return _Ran()
        ran = _RUNNERS[ready.op.kind](self, ready, inputs)
        # a variable's values are shown as such (`_shown_values`)
        if self.dry_run and ran.error is None and ready.variable is None:
            self.samples[ready.id] = self.db.sample(ready.output, SAMPLE_ROWS)
        return ran

    def _read(self, ready: Runnable, inputs: Sequence[_Output]) -> _Ran:
        """A source: its rows as they come, into the step's file."""
        return self._fetched(ready, file_name(ready.id))

    def _fetched(self, ready: Runnable, file: str) -> _Ran:
        """What a source gives, or the lake table a slice cuts, in the new file `file`, by the
        step's id. A dry run's cap is the rows it is asked for, and no row past them is taken from
        a source that gives more."""
        call = ready.call(self.asked)
        res = self._child(ready, call)
        error = report.child_error(res, None)
        if error is None and call.params["max_rows"] is None and report.is_cut(res):
            error = report.source_truncated()  # no part of a source is written as if it were all
        if error is not None:
            if ready.version is not None:
                error = report.version_gone(error, str(ready.read_table), ready.version)
            return _Ran(error=error)
        count = int(res.metrics["rows"])
        # nothing says whether a source had more than it was asked for
        in_full = ready.call(dataclasses.replace(self.asked, cap=None))
        cut = count == call.params["max_rows"] and call != in_full
        if cut:
            self.cut.append(ready.name)
        rows = StepFile(file, strictest(res.classification), ready.name)
        columns = self.db.show(ready.id, file)
        output = _Output(rows, columns, count, self.cap if cut else None)
        read, of_query = report.read_from(res.report), report.query_read(res.report)
        if read is not None and ready.names_no_version:
            self._compare(ready, read)
        for one in of_query or ():
            if not one["names"]:
                self._compare(ready, one)
        return _Ran(output, count, read=read, query_read=of_query)

    def _compare(self, ready: Runnable, read: Mapping[str, Any]) -> None:
        """Say so when a step before this one read or wrote another version of its table. The run
        chooses one for all that read it, but it can't for those after a write of its own, nor for a
        table that was dropped and made anew."""
        table, version = read["table"], read["version"]
        wrote_by, wrote = self.unread.pop(table, ("", None))
        name, earlier = self.seen.setdefault(table, (ready.name, read))
        if wrote is not None and wrote.version != version:
            told = report.not_as_written(table, version, wrote.version, wrote_by)
        elif earlier["version_id"] != read["version_id"]:
            told = report.two_versions(table, version, earlier["version"], name)
        else:
            return
        self.warnings.append(report.of_step(told, ready.name, None))

    def _select(self, ready: Runnable, inputs: Sequence[_Output]) -> _Ran:
        """An SQL step: its SELECT over its inputs' files, into its own. Its rows are as strict
        as the strictest of what it reads."""
        own = self._own(ready, inputs)
        try:
            count, missed = self._made(ready, ready.args, own)
        except HandlerError as exc:
            # in a dry run the table to look in may be cut before the key that is missing
            cut = inputs[1].first_rows if len(own) > 1 else None
            if exc.code != LOOKUP_MISSING or cut is None:
                raise
            args = dataclasses.replace(ready.args, on_missing="null")
            count, missed = self._made(ready, args, own)
            self.warnings.append(report.of_step(report.not_looked_up(cut), ready.name, None))
        columns = self.db.show(ready.id, file_name(ready.id))
        counts = [given.count for _, given in own]
        if ready.op.name == "join" and count > sum(counts):
            multiplied = report.rows_multiplied(count, counts)
            self.warnings.append(report.of_step(multiplied, ready.name, None))
        return self._told(ready, self._output(ready, inputs, columns, count), missed)

    def _reshape(self, ready: Runnable, inputs: Sequence[_Output]) -> _Ran:
        """A step in Python: what it makes of its input's rows as it reads their file, a batch at a
        time, into its own."""
        from toft_pipeline.types.duckdb import batches

        assert (make := ready.op.batches) is not None
        ((name, given),) = self._own(ready, inputs)
        rows, file = Input(ident(name), given.columns), file_name(ready.id)
        count, missed = batches.in_files(
            self.db, name, file, lambda held: make(ready.args, rows, held)
        )
        columns = self.db.show(ready.id, file)
        return self._told(ready, self._output(ready, inputs, columns, count), missed)

    def _told(self, ready: Runnable, ran: _Ran, missed: Sequence[Unread]) -> _Ran:
        """What a step that reads text gave, with what it says of the rows whose text it `missed`:
        a warning, and a finding of the step."""
        first_rows = None if ran.output is None else ran.output.first_rows
        self.warnings += [
            report.of_step(issue, ready.name, first_rows) for issue in report.not_read(missed)
        ]
        return dataclasses.replace(ran, verdicts=report.unread_verdicts(missed))

    def _made(
        self, ready: Runnable, args: Any, inputs: Sequence[tuple[str, _Output]]
    ) -> tuple[int, Sequence[Unread]]:
        """Write what a step's SELECT gives over `inputs`, each after its name, to the step's file;
        how many rows it has, and what it says of the text it read."""
        assert ready.op.select is not None
        views = tuple(
            Input(
                ident(name),
                given.columns,
                self.db.type_of(name, self.values),
                self.db.look(name),
            )
            for name, given in inputs
        )
        names = [name for name, _ in inputs]
        try:
            made = ready.op.select(args, views, self.asked.kinds)
            read = made if isinstance(made, Reading) else Reading(made, ())
            query = read.query
            if ready.variable is not None:
                query = dataclasses.replace(query, sql=as_variable(query.sql))
            file = file_name(ready.id)
            return self.db.make(query, self.values, file, names, ready.tables), read.unread
        except HandlerError as exc:
            for _, text in own_sql(ready.op, ready.step.args) if exc.code == SQL_ERROR else ():
                exc.hint = unread(text, self.asked.kinds, exc.message) or exc.hint
            raise

    @staticmethod
    def _own(ready: Runnable, read: Sequence[_Output]) -> list[tuple[str, _Output]]:
        """A step's inputs of all it `read`, each after its name: one it takes twice is there
        twice."""
        return list(zip(ready.step.inputs, read, strict=False))

    @staticmethod
    def _output(
        ready: Runnable, inputs: Sequence[_Output], columns: Mapping[str, str], count: int
    ) -> _Ran:
        """The rows a step made of all it read, which `inputs` holds."""
        first_rows = next((given.first_rows for given in inputs if given.first_rows), None)
        rows = ready.rows([given.file for given in inputs])
        return _Ran(_Output(rows, columns, count, first_rows), count)

    def _slice(self, ready: Runnable, inputs: Sequence[_Output]) -> _Ran:
        """A slice: a part of its input's rows, or of a lake table's, in a file that the steps after
        it read by a name: as a table, or as a variable's values."""
        if not ready.reads_lake:
            return self._cut(ready, inputs, self._own(ready, inputs))
        fetched = self._fetched(ready, lake_file_name(ready.id))
        if fetched.output is None:
            return fetched
        cut = self._cut(ready, [fetched.output, *inputs], [(ready.id, fetched.output)])
        return dataclasses.replace(cut, read=fetched.read)

    def _cut(
        self, ready: Runnable, inputs: Sequence[_Output], own: Sequence[tuple[str, _Output]]
    ) -> _Ran:
        """The part that a slice takes of `own`, under its name."""
        count, _ = self._made(ready, ready.args, own)
        columns = self.db.show(ready.output, file_name(ready.id))
        name = ready.variable
        if name is None:
            return self._output(ready, inputs, columns, count)
        made = self._output(ready, inputs, {name: columns[LIST_COLUMN]}, count)
        if self.asked.kinds[name] is VariableKind.LIST:
            self.db.take_list(name, ready.output)
            return made
        self.db.keep_type(name, columns[LIST_COLUMN])
        cut = made.output.first_rows
        if not count and cut is not None:
            self.values[name] = None
            self.warnings.append(report.of_step(report.no_value_yet(name, cut), ready.name, None))
            return made
        if count != 1:
            raise report.not_one_value(name, count)
        self.values[name] = self.db.value(ready.output, name)
        return made

    def _check(self, ready: Runnable, inputs: Sequence[_Output]) -> _Ran:
        """A check: whether its input's rows keep its rules. They go on as they are, unless a rule
        of level error is broken."""
        assert ready.op.check is not None
        given = inputs[0]
        if ready.op.columns is not None:
            ready.op.columns(ready.args, (frozenset(given.columns),))
        try:
            found = self.db.verdicts(ready.op.check(ready.args), ready.step.inputs)
        except RuleNotRun as exc:
            raise report.rule_not_run(exc) from None
        self.warnings += [
            report.of_step(issue, ready.name, given.first_rows)
            for issue in report.check_warnings(found)
        ]
        output = dataclasses.replace(given, columns=self.db.show(ready.id, given.file.name))
        verdicts = [verdict.to_dict() for verdict in found]
        return _Ran(output, given.count, verdicts, error=report.check_failed(found))

    def _write(self, ready: Runnable, inputs: Sequence[_Output]) -> _Ran:
        """A write: its input's file, through the operation every other write goes through. The
        steps after it take the rows it took, how many of them it wrote.

        One that answers with an error and what it wrote was committed: it failed after that."""
        given = inputs[0]
        output = dataclasses.replace(given, columns=self.db.show(ready.id, given.file.name))
        res = self._child(ready, ready.call(self.asked, given.file), given.first_rows)
        if [error.code for error in res.errors] == [NOT_GRANTED]:
            return _Ran(output, error=report.level_changed(given.file))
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

    def _child(self, ready: Runnable, call: Call, first_rows: int | None = None) -> ExecutionResult:
        """Run a step's operation as a child of the run, whose warnings, level and artifacts
        are the run's too. `first_rows` is its input's."""
        res = self.context.dispatch(call.operation, check=False, **call.params)
        if res.classification is not None:  # its verdicts hold rows of the target's as well
            self.levels.append(Classification(res.classification))
        self.warnings += [report.of_step(w, ready.name, first_rows) for w in res.warnings]
        self.artifacts += res.artifacts
        return res


_RUNNERS: Mapping[OpKind, Callable[[_Run, Runnable, Sequence[_Output]], _Ran]] = {
    OpKind.SOURCE: _Run._read,
    OpKind.SQL: _Run._select,
    OpKind.PYTHON: _Run._reshape,
    OpKind.CHECK: _Run._check,
    OpKind.WRITE: _Run._write,
    OpKind.SLICE: _Run._slice,
}
