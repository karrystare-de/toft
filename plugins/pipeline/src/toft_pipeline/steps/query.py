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
from toft.core.sql_text import DUCKDB, without_end
from toft_pipeline._common import bad_args
from toft_pipeline.ops import Input, Op, OpKind, register
from toft_pipeline.sql_names import has_parameter, with_variables


@dataclass(frozen=True, kw_only=True)
class SqlArgs(Params):
    """Make rows with one SELECT of your own, in DuckDB's SQL. It reads each input by its step's
    id, or as `input`; as `input_1`, `input_2` and so on when there are several. It reads
    nothing else: no file, no lake table, no other step. `:since` in it is the variable `since`,
    and a list goes after `in`: region in :regions. Give each column that is calculated a name, and
    end with ORDER BY when the order of the rows matters. DuckDB rounds a number to the type of
    another, as in coalesce(price, total): cast both to one type that holds them, or use `map`."""

    query: str = field(
        metadata={
            "help": "The SELECT, such as: select region, sum(amount) as total from input "
            "group by region."
        }
    )

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise bad_args("`query` is empty", 'Give one SELECT, such as "select * from input".')
        if has_parameter(self.query):
            raise bad_args(
                "`query` has a parameter of DuckDB's own, and nothing gives it a value",
                "Name a variable of the pipeline instead of $since or ?: amount > :least. A $ or a "
                "? that is text goes in quotes.",
            )


def _sql(args: SqlArgs, inputs: tuple[Input, ...], kinds: Mapping[str, VariableKind]) -> Compiled:
    return with_variables(without_end(args.query, DUCKDB), kinds)


register(Op("sql", OpKind.SQL, SqlArgs, max_inputs=None, sql="query", select=_sql))
