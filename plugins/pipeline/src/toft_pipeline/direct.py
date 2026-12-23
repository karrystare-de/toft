"""Direct functions: an op on Arrow tables the caller holds, `toft.pipeline.filter(table, "a > 1")`.

One runs in the caller's process, in a DuckDB of its own that opens no file
(`types/duckdb/tables`). It dispatches nothing, so there is no run and no temp scope, and its rows
stay in memory. What makes them is the op's own `select`, which a run's step uses too, over the
same columns; so a step does to a table what it does in a pipeline.

A source or a write works through an operation of another module, which only a run may call for it.
So `toft.pipeline.lake("sales.orders")` is a step for a pipeline's list, and any other op called
without a table is one too.

Light: DuckDB is imported when a function runs."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from toft.core.dsl import parse
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import describe
from toft.core.rules import VERDICT_COLUMNS, RuleType
from toft_pipeline._common import expression_at
from toft_pipeline.builder import Handle, Operations, Pipeline, is_input
from toft_pipeline.calls import (
    Holds,
    OpCall,
    WorksOn,
    bad_call,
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
from toft_pipeline.ops import Op, OpKind
from toft_pipeline.validation import expressions, read_args

if TYPE_CHECKING:
    import pyarrow as pa

_ON_TABLES = WorksOn(Holds.TABLE, "pyarrow.Table")  # named, not imported: it loads with a table
_STEP_NOTE = "A step for a pipeline: put it in `Pipeline(name, [...])`."
_TABLE_NOTE = (
    "Runs on {rows} you hold, in this process, and returns {gives}. Without a table it is a step "
    "for a pipeline: put it in `Pipeline(name, [...])`."
)
_FINDINGS = "its findings: Rows, one verdict per rule, as `toft.dataset.check` gives them"


def direct_function(
    op: Op, config: PipelineConfig, operations: Operations, more: str = ""
) -> Callable[..., Any]:
    """The direct function of `op`, whose DuckDB takes what `config` allows a step's. A check's
    findings are shown as `operations` shows records, and the hint of a call without a table
    ends with `more`."""
    on = _ON_TABLES if op.call is None else None

    def call(*given: Any, **named: Any) -> Any:
        has_table = any(map(is_input, (*given, *named.values())))
        with hinted(f"pipeline.{op.name}", "" if has_table else more):
            if has_table and op.call is not None:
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
    """The refusal of a table given to a source or a write. It names the operation the op's
    steps go through, which is one whatever their args say: so it is asked for with none."""
    assert op.call is not None
    operation = op.call(SimpleNamespace(**{f.name: None for f in describe(op.args)})).operation
    now = "read rows now" if op.kind is OpKind.SOURCE else "write a table you hold"
    return bad_call(
        "it takes no table: it only makes a step, for a pipeline",
        f"To {now}, call toft.{operation}. A step is made so: {usage(op, None)}.",
    )


def _step(op: Op, asked: OpCall) -> Step:
    """The step a call without a table makes. Its args are read now, while the line that is
    wrong is the one that runs; a pipeline reads the rest as it takes the step."""
    read_args(op, asked.args)
    return Step(op=op.name, args=asked.args, id=asked.id)


def _run(op: Op, asked: OpCall, config: PipelineConfig, operations: Operations) -> Any:
    if op.select is None and op.check is None:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "STEP_NOT_RUNNABLE",
            f"this toft can save a pipeline with a `{op.kind}` step like it, and not run it yet",
            "Use a newer toft.",
        )
    if asked.id is not None:
        raise bad_call("`id` names a step, and with a table there is none", "Leave `id` out.")
    tables = [_table(op, n, given) for n, given in enumerate(asked.inputs, 1)]
    refuse_count(op, len(tables), _ON_TABLES)
    args = read_args(op, asked.args)
    _refuse_variables(op, asked.args)
    from toft_pipeline.types.duckdb import tables as memory

    with memory.opened(tables, memory_bytes=config.memory_bytes, threads=config.threads) as db:
        if op.columns is not None:  # what it refuses, as a pipeline is refused before it runs
            op.columns(args, tuple(frozenset(given.columns) for given in db.inputs))
        if op.check is None:
            return db.select(op.select(args, db.inputs, {}))
        check = op.check(args)
        _refuse_other_tables(check.rules)
        found = [verdict.to_dict() for verdict in db.verdicts(check)]
    return operations.as_rows(found, VERDICT_COLUMNS)


def _table(op: Op, place: int, given: Any) -> pa.Table:
    import pyarrow as pa

    if isinstance(given, pa.Table):
        return given
    if isinstance(given, pa.RecordBatch):
        return pa.Table.from_batches([given])
    raise bad_call(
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


def _refuse_other_tables(rules: Iterable[Mapping[str, Any]]) -> None:
    """A rule that looks in another table: there is no lake here to find it in."""
    for n, rule in enumerate(rules, 1):
        if rule["type"] == RuleType.RELATIONSHIP:
            raise bad_call(
                f"rule {n} ({rule['type']}) reads another table, and there is only the one given",
                "Write the table to a lake and check it there: toft.dataset.check(table=..., "
                "rules=[...]).",
            )


def _refuse_variables(op: Op, args: Mapping[str, Any]) -> None:
    for place, text in expressions(op, args):
        with expression_at(place):
            variables = parse(text).variables
        for name in variables:
            raise bad_call(
                f"{place} names the variable `{name}`, and only a pipeline has variables",
                f"Write the value itself, or build a Pipeline with vars={{'{name}': ...}}.",
            )
