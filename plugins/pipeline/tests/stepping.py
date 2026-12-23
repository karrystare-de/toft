"""What the tests of steps share: a step run as a direct function and in a pipeline, which must give
the same rows and refuse the same args, and a pipeline refused as it is saved."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from toft.core.errors import HandlerError
from toft_pipeline.document import PipelineDocument

from .running import chain, run_over

SECRET = "SECRET-SENTINEL-84"


def shown(table: pa.Table) -> list[tuple[str, pa.DataType, str]]:
    """Each column with its type and its values as text: NaN, -0.0 and a nanosecond differ from
    what is near them, which `==` on Python values would not say."""
    columns = zip(table.schema, table.columns, strict=True)
    return [
        (f.name, f.type, c.combine_chunks().to_string(window=10**6, container_window=10**6))
        for f, c in columns
    ]


def same(s: Any, table: Any, op: str, **args: Any) -> pa.Table:
    """The rows of the direct function on `table` (or on each of several), once they are those of
    the same step in a run."""
    direct = getattr(s.pipeline, op)(*_each(table), **args)
    assert shown(direct) == shown(run_over(s, table, (op, args)))
    return direct


def both_refuse(s: Any, table: Any, op: str, **args: Any) -> tuple[HandlerError, HandlerError]:
    """The refusals of the direct function and of the same step in a run."""
    direct = refusal(lambda: getattr(s.pipeline, op)(*_each(table), **args))
    return direct, refusal(lambda: run_over(s, table, (op, args)))


def all_refuse(s: Any, table: Any, op: str, **args: Any) -> str:
    """What a direct function, a run, and a pipeline as it is saved refuse the step with; there
    the columns are known, as a step before it selects them. The message without who refused,
    which is the same each time."""
    direct, ran = both_refuse(s, table, op, **args)
    saved = refusal(lambda: pipeline_with(_each(table), op, args).validate())
    assert direct.code == "INVALID_PARAMS" and direct.hint and ran.hint and saved.hint
    assert saved.code == "INVALID_PIPELINE" and saved.message.startswith(f"step `it` ({op}): ")
    said = direct.message.removeprefix(f"pipeline.{op}: ")
    assert ran.message.removeprefix(f"step `over` ({op}): ") == said
    assert saved.message.removeprefix(f"step `it` ({op}): ") == said
    return said


def _each(table: Any) -> list[pa.Table]:
    return [table] if isinstance(table, pa.Table) else list(table)


def pipeline_with(tables: list[pa.Table], op: str, args: Any) -> PipelineDocument:
    """A pipeline with the step, over inputs whose columns are `tables`'."""
    steps: list[dict[str, Any]] = []
    for n, table in enumerate(tables, 1):
        steps.append({"id": f"l{n}", "op": "lake", "args": {"table": "sales.orders"}})
        columns = {"columns": list(table.column_names)}
        steps.append({"id": f"t{n}", "op": "select", "inputs": [f"l{n}"], "args": columns})
    taken = [f"t{n}" for n in range(1, len(tables) + 1)]
    steps.append({"id": "it", "op": op, "inputs": taken, "args": args})
    return PipelineDocument.from_dict(chain(*steps))


def refusal(call: Any) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        call()
    assert SECRET not in str(e.value) + (e.value.hint or "")
    return e.value
