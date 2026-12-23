"""The step of a person's own SQL: `sql`.

Its text goes to DuckDB as it is, and what reads every step's SELECT (`types/duckdb/engine`)
decides: it is one SELECT, or READ_ONLY_SQL. Main has no DuckDB to ask, so a pipeline is saved
with any text but a blank one.

Light: no driver."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.dsl import Compiled, VariableKind
from toft.core.params import Params
from toft.core.sql import without_end
from toft_pipeline.ops import Input, Op, OpKind, register
from toft_pipeline.steps.shared import bad_args


@dataclass(frozen=True, kw_only=True)
class SqlArgs(Params):
    """Make rows with one SELECT of your own, in DuckDB's SQL. It reads each input by its step's
    id, or as `input`; as `input_1`, `input_2` and so on when there are several. It reads
    nothing else: no file, no lake table, no other step. Give each column that is calculated a
    name, and end with ORDER BY when the order of the rows matters."""

    query: str = field(
        metadata={
            "help": "The SELECT, such as: select region, sum(amount) as total from input "
            "group by region."
        }
    )

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise bad_args("`query` is empty", 'Give one SELECT, such as "select * from input".')


def _sql(args: SqlArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]) -> Compiled:
    return Compiled(without_end(args.query))


register(Op("sql", OpKind.SQL, SqlArgs, max_inputs=None, sql="query", select=_sql))
