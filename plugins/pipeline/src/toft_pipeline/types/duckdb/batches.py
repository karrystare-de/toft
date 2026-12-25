"""A step in Python (`Op.batches`) over its input's rows, of a run's step file (`in_files`) or of a
table in memory (`in_memory`): the same work on the same columns, as DuckDB has them.

It never holds the whole of a file: its rows come some `PIECE_BYTES` at a time, and what the step
makes of them is written as a row group of about as much. A dataset's scanner would read ahead of
the step, and hold the rows until it is done."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping

import pyarrow as pa

from toft.core.arrow import PIECE_BYTES, parquet_reader
from toft.core.dsl import Compiled
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.values import write_parquet
from toft_pipeline.ops import Reshaped, Unread
from toft_pipeline.types.duckdb.engine import StepFiles
from toft_pipeline.types.duckdb.tables import Tables, as_read

BATCH_ROWS = 10_000  # that a step is given at a time, and fewer when they are wide
_GROUP_ROWS = 122_880  # the most of a row group, as in the file of an SQL step

type Work = Callable[[pa.RecordBatchReader], Reshaped]


def in_files(files: StepFiles, step: str, file: str, work: Work) -> tuple[int, tuple[Unread, ...]]:
    """What `work` makes of the rows of `step`, into the new file `file`: how many they are, and
    what it says of the text it read. A file that is not finished, for an error or a Ctrl-C between
    two batches, is not left there."""
    schema, types = files.arrow_schema(step), files.types(step)
    with files.file_of(step).open("rb") as raw, parquet_reader(raw, BATCH_ROWS) as held:
        given = (_as_duckdb_has_it(batch, schema, types) for batch in held)
        made = work(pa.RecordBatchReader.from_batches(schema, given))
        count = write_parquet(files.new_file(file), _groups(made))
    return count, made.unread()


def in_memory(tables: Tables, work: Work) -> tuple[pa.Table, tuple[Unread, ...]]:
    """What `work` makes of the one table of `tables`, and what it says of the text it read."""
    (rows,) = tables.inputs
    table = tables.select(Compiled(f"SELECT * FROM {rows.view}"))
    batches = table.to_batches(max_chunksize=BATCH_ROWS)
    made = work(pa.RecordBatchReader.from_batches(table.schema, batches))
    return pa.Table.from_batches(made.rows, made.schema), made.unread()


def _groups(made: Reshaped) -> Iterator[pa.Table]:
    """The rows as the file's row groups; one with no rows when there are none at all."""
    held: list[pa.RecordBatch] = []
    rows = weight = groups = 0
    for batch in made.rows:
        held.append(batch)
        rows, weight = rows + batch.num_rows, weight + batch.nbytes
        if rows > _GROUP_ROWS - BATCH_ROWS or weight >= PIECE_BYTES:
            yield pa.Table.from_batches(held, made.schema)
            held, rows, weight, groups = [], 0, 0, groups + 1
    if held or not groups:
        yield pa.Table.from_batches(held, made.schema)


def _as_duckdb_has_it(
    batch: pa.RecordBatch, schema: pa.Schema, types: Mapping[str, str]
) -> pa.RecordBatch:
    """`batch` of a step's file with the columns of `schema`, which are of the DuckDB `types`. A
    file that a source wrote says which Arrow types its columns had, and DuckDB does not look at
    that."""
    if batch.schema.types == schema.types:
        return pa.RecordBatch.from_arrays(batch.columns, schema=schema)
    columns = []
    for place, field in enumerate(schema):
        try:
            table = as_read(pa.Table.from_batches([batch.select([place])]))
            columns.append(table.column(0).cast(field.type).combine_chunks())
        except (pa.ArrowException, HandlerError):  # Arrow's words hold the value, or its own types
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "COLUMN_NOT_READ",
                f"a value in the column `{field.name}` can't be read as the {types[field.name]} "
                "that it is in a pipeline",
                "Leave the column out with a `drop` step before this one, or bring it in as text.",
            ) from None
    return pa.RecordBatch.from_arrays(columns, schema=schema)
