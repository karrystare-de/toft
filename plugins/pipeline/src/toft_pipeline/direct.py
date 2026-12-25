"""Direct functions: an op on Arrow tables the caller holds, `toft.pipeline.filter(table, "a > 1")`.

One runs in the caller's process, in a DuckDB of its own that opens no file
(`types/duckdb/tables`). It dispatches nothing, so there is no run and no temp scope, and its rows
stay in memory. What makes them is the op's own `select`, or `batches` of one in Python, which a
run's step uses too, over the same columns; so a step does to a table what it does in a pipeline.

A source or a write works through an operation of another module, which only a run may call for it.
So `toft.pipeline.lake("sales.orders")` is a step for a pipeline's list, and any other op called
without a table is one too.

Light: DuckDB is imported when a function runs."""

from __future__ import annotations

import sys
import warnings
from collections.abc import Callable, Mapping, Sequence
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from toft.core.dsl import VariableKind
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import describe
from toft.core.rules import VERDICT_COLUMNS
from toft_pipeline._common import NOT_UNICODE, WRITE_AGAIN, all_unicode, bad_args
from toft_pipeline.builder import Handle, Operations, Pipeline, is_input
from toft_pipeline.calls import (
    Holds,
    OpCall,
    WorksOn,
    hinted,
    holds_inputs,
    in_words,
    method,
    read_call,
    refuse_count,
    usage,
)
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.document import Step
from toft_pipeline.names import read_args, variables_named
from toft_pipeline.ops import Op, OpKind, Reading, Unread
from toft_pipeline.report import not_one_value, not_read
from toft_pipeline.validation import has_both

if TYPE_CHECKING:
    import pyarrow as pa

_ON_TABLES = WorksOn(Holds.TABLE, "pyarrow.Table")  # named, not imported: it loads with a table
_STEP_NOTE = "A step for a pipeline: put it in `Pipeline(name, [...])`."
_TABLE_NOTE = (
    "Runs on {rows} you hold, in this process, and returns {gives}. Without a table it is a step "
    "for a pipeline: put it in `Pipeline(name, [...])`."
)
_ABOVE = 4  # the frames from `_warn` up to the caller's line: `_warn`, `_run`, `call`, `made`
_FINDINGS = "its findings: Rows, one verdict per rule, as `toft.dataset.check` gives them"


def direct_function(
    op: Op, config: PipelineConfig, operations: Operations, more: str = ""
) -> Callable[..., Any]:
    """The direct function of `op`, whose DuckDB takes what `config` allows a step's. A check's
    findings are shown as `operations` shows records, and the hint of a call without a table
    ends with `more`."""
    on = _ON_TABLES if op.on_rows else None

    def call(*given: Any, **named: Any) -> Any:
        has_table = any(map(is_input, (*given, *named.values())))
        with hinted(f"pipeline.{op.name}", "" if has_table else more):
            if has_table and not op.on_rows:
                raise _only_a_step(op)
            asked = read_call(op, given, named, is_input, on)
            if not asked.inputs:
                return _step(op, asked)
            return _run(op, asked, config, operations)

    if on is None:
        return method(op, call, on=None, returns=Step, note=_STEP_NOTE, named=True)
    is_check = op.kind is OpKind.CHECK
    note = _TABLE_NOTE.format(
        rows="an Arrow table" if op.max_inputs == 1 else "Arrow tables",
        gives=_FINDINGS if is_check else "an Arrow table",
    )
    returns = "toft.api.rows.Rows" if is_check else on.of
    return method(op, call, on=on, returns=returns, note=note, named=False)


def _only_a_step(op: Op) -> HandlerError:
    """The refusal of a table given to an op that works on none: a constant, a source or a write. It
    names the operation the op's steps go through, which is one whatever their args say: so it is
    asked for with none."""
    if op.call is None:
        return bad_args(
            "it takes no table: it only makes a step, for a pipeline",
            f"A step is made so: {usage(op, None)}.",
        )
    operation = op.call(SimpleNamespace(**{f.name: None for f in describe(op.args)})).operation
    now = "read rows now" if op.kind is OpKind.SOURCE else "write a table you hold"
    return bad_args(
        "it takes no table: it only makes a step, for a pipeline",
        f"To {now}, call toft.{operation}. A step is made so: {usage(op, None)}.",
    )


def _step(op: Op, asked: OpCall) -> Step:
    """The step a call without a table makes. Its args are read now, while the line that is
    wrong is the one that runs; a pipeline reads the rest as it takes the step."""
    read_args(op, asked.args)
    return Step(op=op.name, args=asked.args, id=asked.id)


def _run(op: Op, asked: OpCall, config: PipelineConfig, operations: Operations) -> Any:
    if op.select is None and op.batches is None and op.check is None:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "STEP_NOT_RUNNABLE",
            f"this toft can save a pipeline with a `{op.kind}` step like it, and not run it yet",
            "Use a newer toft.",
        )
    if asked.id is not None:
        raise bad_args("`id` names a step, and with a table there is none", "Leave `id` out.")
    if op.lake_table(asked.args) is not None:
        raise has_both(op)
    tables = [_table(op, n, given) for n, given in enumerate(asked.inputs, 1)]
    refuse_count(op, len(tables), _ON_TABLES)
    args = read_args(op, asked.args)
    for name, value in asked.args.items():
        if not all_unicode([value]):  # as no pipeline holds one
            raise bad_args(f"`{name}` {NOT_UNICODE}", WRITE_AGAIN)
    _refuse_variables(op, asked.args)
    from toft_pipeline.types.duckdb import batches
    from toft_pipeline.types.duckdb import tables as memory

    with memory.opened(tables, memory_bytes=config.memory_bytes, threads=config.threads) as db:
        if op.columns is not None:  # what it refuses, as a pipeline is refused before it runs
            op.columns(args, tuple(frozenset(given.columns) for given in db.inputs))
        if (make := op.batches) is not None:
            (rows,) = db.inputs
            made, missed = batches.in_memory(db, lambda held: make(args, rows, held))
            _warn(op, missed)
            return made
        if op.check is None:
            query = op.select(args, db.inputs, {})
            if isinstance(query, Reading):
                _warn(op, query.unread)
                query = query.query
            made = db.select(query)
            kept = None if op.makes is None else op.makes(args)
            if kept is not None and kept.kind is VariableKind.SCALAR and made.num_rows != 1:
                raise not_one_value(kept.name, made.num_rows, in_a_run=False)
            return made
        found = [verdict.to_dict() for verdict in db.verdicts(op.check(args))]
    return operations.as_rows(found, VERDICT_COLUMNS)


def _warn(op: Op, unread: Sequence[Unread]) -> None:
    """Tell the caller, as Python warns, of the rows whose text the function could not read.

    Each call tells its own: Python keeps what a line has shown and shows it once, so a loop over
    two tables would say nothing of the second one's nulls. The caller's filters hold."""
    line = sys._getframe(_ABOVE)
    for issue in not_read(unread):
        warnings.warn_explicit(
            f"{issue.code}: pipeline.{op.name}: {issue.message} (hint: {issue.hint})",
            UserWarning,
            line.f_code.co_filename,
            line.f_lineno,
            module=line.f_globals.get("__name__"),
            registry={},  # what this line has shown before, which is nothing
        )


def _table(op: Op, place: int, given: Any) -> pa.Table:
    import pyarrow as pa

    if isinstance(given, pa.Table):
        return given
    if isinstance(given, pa.RecordBatch):
        return pa.Table.from_batches([given])
    raise bad_args(
        f"input {place} is {in_words(given)}, and a direct function works on a pyarrow.Table",
        _way_to_a_table(op, given),
    )


def _way_to_a_table(op: Op, given: Any) -> str:
    """The hint for what was given where a table is taken."""
    if isinstance(given, Handle | Pipeline):
        return f"For a step in a pipeline, call its own method, or its handle's: p.{op.name}(...)."
    if given is None:
        return (
            "That is what a call that returns nothing gives. Give the table itself: "
            f"{usage(op, _ON_TABLES)}."
        )
    if isinstance(given, str):
        return "For a lake table, read it first: toft.dataset.fetch_all(table='sales.orders')."
    if holds_inputs(given, is_input):
        return f"Give them one by one: {usage(op, _ON_TABLES)}."
    if isinstance(given, list | tuple):
        return "Make rows a table first: pyarrow.Table.from_pylist(rows)."
    return "Make it one first: pyarrow.table(data)."


def _refuse_variables(op: Op, args: Mapping[str, Any]) -> None:
    for place, name in variables_named(op, args, lookups=False):
        raise bad_args(
            f"{place} names the variable `{name}`, and only a pipeline has variables",
            f"Write the value itself, or build a Pipeline with vars={{'{name}': ...}}.",
        )
