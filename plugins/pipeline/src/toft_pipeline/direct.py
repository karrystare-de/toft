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

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from toft.core.dsl import parse
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.rules import Verdict
from toft_pipeline.builder import Handle, is_input
from toft_pipeline.calls import TABLE, OpCall, bad_call, hinted, method, read_call, usage
from toft_pipeline.configs import PipelineConfig
from toft_pipeline.document import Step
from toft_pipeline.ops import Op, OpKind
from toft_pipeline.validation import expressions, read_args, takes

if TYPE_CHECKING:
    import pyarrow as pa

    from toft_pipeline.types.duckdb.tables import Tables

_AN_ARROW_TABLE = "pyarrow.Table"  # named, not imported: it loads with the first table
_STEP_NOTE = "A step for a pipeline: put it in `Pipeline(name, [...])`."
_TABLE_NOTE = (
    "Runs on {rows} you hold, in this process, and returns {gives}. Without a table it is a step "
    "for a pipeline: put it in `Pipeline(name, [...])`."
)
_FINDINGS = "its findings, a Verdict for each rule"


def direct_function(op: Op, config: PipelineConfig) -> Callable[..., Any]:
    """The direct function of `op`, whose DuckDB takes what `config` allows a step's."""

    def call(*given: Any, **named: Any) -> Any:
        with hinted(f"pipeline.{op.name}"):
            asked = read_call(op, given, named, is_input)
            if not asked.inputs:
                return _step(op, asked)
            return _run(op, asked, config)

    if op.call is not None:
        return method(op, call, takes=None, returns=Step, note=_STEP_NOTE, named=True)
    is_check = op.kind is OpKind.CHECK
    return method(
        op,
        call,
        takes=TABLE,
        of=_AN_ARROW_TABLE,
        returns=list[Verdict] if is_check else _AN_ARROW_TABLE,
        note=_TABLE_NOTE.format(
            rows="an Arrow table" if op.max_inputs == 1 else "Arrow tables",
            gives=_FINDINGS if is_check else "an Arrow table",
        ),
        named=False,
    )


def _step(op: Op, asked: OpCall) -> Step:
    """The step a call without a table makes. Its args are read now, while the line that is
    wrong is the one that runs; a pipeline reads the rest as it takes the step."""
    read_args(op, asked.args)
    return Step(op=op.name, args=asked.args, id=asked.id)


def _run(op: Op, asked: OpCall, config: PipelineConfig) -> pa.Table | list[Verdict]:
    if op.call is not None:
        operation = op.call(read_args(op, asked.args)).operation
        raise bad_call(
            "it takes no table: it only makes a step, for a pipeline",
            f"Call toft.{operation} for a table you hold, or build a pipeline with the step.",
        )
    if op.kind not in _RUNNERS or (op.select is None and op.check is None):
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "STEP_NOT_RUNNABLE",
            f"this toft can save a pipeline with a `{op.kind}` step like it, and not run it yet",
            "Use a newer toft.",
        )
    if asked.id is not None:
        raise bad_call("`id` names a step, and with a table there is none", "Leave `id` out.")
    tables = [_table(op, n, given) for n, given in enumerate(asked.inputs, 1)]
    most = op.max_inputs
    if len(tables) < op.min_inputs or (most is not None and len(tables) > most):
        raise bad_call(f"it takes {takes(op)}, and was given {len(tables)}", f"Use {usage(op)}.")
    args = read_args(op, asked.args)
    _refuse_variables(op, asked.args)
    from toft_pipeline.types.duckdb import tables as memory

    with memory.opened(tables, memory_bytes=config.memory_bytes, threads=config.threads) as db:
        if op.columns is not None:  # what it refuses, as a pipeline is refused before it runs
            op.columns(args, tuple(frozenset(given.columns) for given in db.inputs))
        return _RUNNERS[op.kind](op, args, db)


def _table(op: Op, place: int, given: Any) -> pa.Table:
    import pyarrow as pa

    if isinstance(given, pa.Table):
        return given
    if isinstance(given, pa.RecordBatch):
        return pa.Table.from_batches([given])
    if isinstance(given, Handle):
        raise bad_call(
            f"input {place} is a handle, and a direct function works on a table",
            f"For a step in the handle's pipeline, call its own method: handle.{op.name}(...).",
        )
    raise bad_call(
        f"input {place} is a {type(given).__name__}, and no pyarrow.Table",
        "Make it one first: pyarrow.table(data).",
    )


def _refuse_variables(op: Op, args: Mapping[str, Any]) -> None:
    for place, text in expressions(op, args):
        for name in parse(text).variables:
            raise bad_call(
                f"{place} names the variable `{name}`, and only a pipeline has variables",
                f"Write the value itself, or build a Pipeline with vars={{'{name}': ...}}.",
            )


def _select(op: Op, args: Any, db: Tables) -> pa.Table:
    assert op.select is not None
    return db.select(op.select(args, db.inputs, {}))


def _check(op: Op, args: Any, db: Tables) -> Sequence[Verdict]:
    assert op.check is not None
    return db.verdicts(op.check(args))


_RUNNERS: Mapping[OpKind, Callable[[Op, Any, Tables], Any]] = {
    OpKind.SQL: _select,
    OpKind.CHECK: _check,
}
