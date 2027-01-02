"""Parquet files into Arrow, a batch at a time (pyarrow.parquet, imported where it is used).

A small file can declare columns that unpack to gigabytes (a value of 1 MiB in 1,600 rows,
written without a dictionary, zips to 77 KB), and a page of it is unpacked whole: a column chunk
over `LARGE` that declares more than 100 times its packed size is PARQUET_UNSAFE from the
metadata, before a page is read (the archives' rule, `listing.expands_too_much`). Data does pack
so well, as an API's answers, so a smaller one is read: toft writes none larger
(`toft.dispatch.row_files`). A batch holds `fetch_size` rows at most,
and fewer when the row group's rows are large: as many as BATCH_BYTES holds, by the bytes the
metadata declares a row, so fetch_one never decodes a whole row group.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING

from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sizes import human_size
from toft.dispatch.archive_listing import RATIO, expands_too_much
from toft_files.configs import FilesConfig
from toft_files.reading import Tagged, Warn, opened, same_columns, same_type, unreadable
from toft_files.sources import Input

if TYPE_CHECKING:
    import pyarrow as pa
    import pyarrow.parquet as pq

CODE = "PARQUET_UNREADABLE"
LARGE = 256 << 20  # what a column chunk may declare, however little it holds
BATCH_BYTES = 64 << 20  # what one batch may declare, at most (a row larger is one batch)


def read(
    inputs: Sequence[Input], options: Config | None, config: FilesConfig, warn: Warn
) -> Tagged:
    """Each file's rows in order, `fetch_size` at most per batch, with the first file's
    columns in its order, every column nullable (files written by different tools differ
    there). A later file with other columns or types is SCHEMA_MISMATCH. Parquet has no
    options. Each file is opened through its scoped path, so a link swapped in is refused."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    target: pa.Schema | None = None
    any_rows = False
    for index, item in enumerate(inputs):
        with opened(item, CODE) as raw:
            try:
                file = pq.ParquetFile(raw)
            except (pa.ArrowException, OSError) as exc:
                raise unreadable(CODE, item.label, exc) from None
            with file:
                _refuse_unsafe(file.metadata, item)
                if target is None:
                    target = pa.schema([f.with_nullable(True) for f in file.schema_arrow])
                else:
                    _match(file.schema_arrow, target, inputs[0], item)
                for batch in _batches(file, config.fetch_size, item):
                    any_rows = True
                    columns = batch.select(target.names).columns  # the first file's order
                    yield index, pa.RecordBatch.from_arrays(columns, schema=target)
    if not any_rows and target is not None:  # no rows at all: the columns still
        yield 0, pa.RecordBatch.from_pylist([], schema=target)


@contextmanager
def footer_and_rows(
    item: Input, rows: int
) -> Iterator[tuple[pa.Schema, int, Iterator[pa.RecordBatch]]]:
    """What files.show shows of a file: its columns and row count, from its footer, and its
    rows from the first, at most `rows` a batch; refused as a read refuses it."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    with opened(item, CODE) as raw:
        try:
            file = pq.ParquetFile(raw)
        except (pa.ArrowException, OSError) as exc:
            raise unreadable(CODE, item.label, exc) from None
        with file:
            _refuse_unsafe(file.metadata, item)
            yield file.schema_arrow, file.metadata.num_rows, _batches(file, rows, item)


def _batches(file: pq.ParquetFile, rows: int, item: Input) -> Iterator[pa.RecordBatch]:
    for group in range(file.metadata.num_row_groups):
        size = _batch_rows(file.metadata.row_group(group), rows)
        batches = file.iter_batches(batch_size=size, row_groups=[group])
        while (batch := _next(batches, item)) is not None:
            yield batch


def _refuse_unsafe(metadata: pq.FileMetaData, item: Input) -> None:
    """PARQUET_UNSAFE for a column chunk that declares far more bytes than it holds."""
    for group in range(metadata.num_row_groups):
        row_group = metadata.row_group(group)
        for i in range(row_group.num_columns):
            chunk = row_group.column(i)
            size, packed = chunk.total_uncompressed_size, chunk.total_compressed_size
            if size > LARGE and expands_too_much(size, packed):
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "PARQUET_UNSAFE",
                    f"{item.label}: its column `{chunk.path_in_schema}` unpacks to "
                    f"{human_size(size)} from {human_size(packed)}, more than {RATIO} times",
                    "The file expands far more than data does: check that it is the file you "
                    "meant, or write it again in smaller row groups (pyarrow's row_group_size).",
                )


def _batch_rows(row_group: pq.RowGroupMetaData, most: int) -> int:
    """The rows a batch of `row_group` takes: `most`, or as many as BATCH_BYTES holds by the
    bytes the group declares a row; one at least."""
    if not row_group.num_rows:
        return most
    per_row = row_group.total_byte_size / row_group.num_rows
    return max(1, min(most, int(BATCH_BYTES // max(per_row, 1))))


def _next(batches: Iterator[pa.RecordBatch], item: Input) -> pa.RecordBatch | None:
    import pyarrow as pa

    try:
        return next(batches, None)
    except (pa.ArrowException, OSError) as exc:  # a damaged page
        raise unreadable(CODE, item.label, exc) from None


def _match(schema: pa.Schema, target: pa.Schema, first: Input, item: Input) -> None:
    same_columns(first, item, target.names, schema.names)
    for field in target:
        same_type(first, item, field.name, field.type, schema.field(field.name).type)
