"""Lake tables through deltalake: the only place the dataset plugin imports it.

deltalake's own messages can hold row values (a value that does not cast to its column, a
producer's exception text), so every error raised here names the exception's type only. A
table's folder is a `ScopedPath` storage gave; deltalake gets its read form, or its write
form where the write may change it.
"""

from __future__ import annotations

import contextlib
import errno
import functools
import operator
import threading
import time
from collections import deque
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, TypeVar
from urllib.parse import unquote

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.packages import needs
from toft.core.scoped_paths import ScopedPath
from toft.core.sql import ident
from toft_dataset.refs import DELTA_LOG, Located, table_not_found
from toft_dataset.types import IN_MAIN_OR_A_RUNTIME
from toft_dataset.types.delta.columns import Fit, fits, key_columns

if TYPE_CHECKING:
    import pyarrow as pa
    import pyarrow.dataset as pads

    from toft.dispatch.fetch import WriteMode

T = TypeVar("T")
RUN_ID_KEY = "toft.run_id"  # the commit's custom metadata: which toft run wrote it
# What a write holds of its rows. deltalake gathers batches of 4,096 rows or fewer until it has
# some 130,000 rows, however wide they are, and passes a bigger batch on as it is.
PIECE_BYTES = 16 * 2**20  # a batch, and a row group of wide rows, is about this big at most
FEW_ROWS = 5000  # but each has this many rows, however wide: a file takes 32,767 row groups
PART_BYTES = 32 * 2**20  # of a table's row groups, that one scan reads; two go on at once
QUEUED = 3  # batches of a write that may be held at once before its next rows are read
DRAIN_S = 10.0  # the longest wait for one of them to be let go
READ_ROWS = 10_000  # of a Parquet file at a time: its own numbers don't say how wide they are
EXACT_DIGITS = 15  # of a decimal, that a 64-bit float gives back as they were
GROUP_ROWS = 2**20  # the most rows of a row group: deltalake's own default
GROUP_BYTES = 64 * 2**20  # about the most of it, of rows of up to `WIDE_ROW` bytes
WIDE_ROW = 1024


@dataclass(frozen=True)
class Written:
    version: int
    rows: int
    batches: int
    # each column whose timestamps lost their part below the microsecond: how many did
    truncated: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Writable:
    """Rows a write takes: the version it would make, the types its rows are written as
    (`Fit`), and a merge's key columns as the rows name them. `table_id` is the table's own id,
    which a new table in its place does not have (None: there is no table yet)."""

    version: int
    fit: Fit
    table_id: str | None = None
    keys: tuple[str, ...] = ()


def deltalake() -> Any:
    with needs("deltalake", "lake tables cannot be read or written", IN_MAIN_OR_A_RUNTIME):
        import deltalake
        from deltalake import exceptions
    # Ctrl-C in the first import drops the package and keeps the parts it had: Python takes
    # them again then, but does not put them back on the package
    deltalake.exceptions = exceptions
    return deltalake


def _read_form(path: ScopedPath) -> str:
    return str(path.os_path_to_read())


def _write_form(path: ScopedPath) -> str:
    return str(path.os_path_to_write())


def exists(found: Located) -> bool:
    return (found.path / DELTA_LOG).is_dir()


def unopened(path: ScopedPath) -> str | None:
    """None when deltalake opens the table in `path` (its log read to the newest version);
    otherwise the type of what it raised, for `dataset.doctor --deep` (BAD_TABLE). Only the
    type: deltalake's message can hold paths and values."""
    dl = deltalake()
    try:
        dl.DeltaTable(_read_form(path))
    except Exception as exc:  # a boundary: whatever it raised is the finding, by its type
        return type(exc).__name__
    return None


def open_table(found: Located) -> Any:
    """The table at its version (`@N`) or the latest. The latest is opened first, also for
    `@N`: a damaged log is TABLE_UNREADABLE whatever version is asked for, and an N above
    the newest is refused before deltalake looks for it (it can search for a huge N for
    minutes)."""
    dl = deltalake()
    ref = found.ref
    try:
        table = dl.DeltaTable(_read_form(found.path))
    except dl.exceptions.TableNotFoundError:
        raise table_not_found(ref, found.lake_root) from None
    except dl.exceptions.DeltaError as exc:
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "TABLE_UNREADABLE",
            f"the Delta log of {ref.name} could not be read ({type(exc).__name__})",
            "If the lake's folder was changed outside toft, put the table back from a "
            "backup; otherwise report it with the run id.",
        ) from None
    newest = table.version()
    if ref.version is None or ref.version == newest:
        return table
    history = f"See its versions with: toft dataset history {ref.name}"
    if ref.version > newest:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "TABLE_VERSION_NOT_FOUND",
            f"{ref.name} has no version {ref.version}: its newest is {newest}",
            f"Read {ref.name}@{newest} or an older one, or leave out @ for the newest. {history}",
        )
    try:
        table.load_as_version(ref.version)
    except dl.exceptions.DeltaError:  # TableNotFoundError too: deltalake's word for it
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "TABLE_VERSION_NOT_FOUND",
            f"version {ref.version} of {ref.name} cannot be read: its log entry is gone",
            f"A cleaned-up log keeps only the newer versions. {history}",
        ) from None
    return table


def refuse_missing_files(found: Located, table: Any) -> None:
    """TABLE_UNREADABLE when a data file the opened version names is not in the table's
    folder. A read the log's statistics prune opens no file, so it would find nothing wrong:
    a `not_null` check of a table whose files are gone would pass."""
    # a folder's name escapes its partition's value, and the log every path, once more
    paths = table.get_add_actions(flatten=True).column("path").to_pylist()
    root = found.path.os_path_to_read()
    gone = sum(1 for path in paths if not (root / unquote(path)).is_file())
    if gone:
        ref = found.ref
        were = "data file of" if gone == 1 else "data files of"
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "TABLE_UNREADABLE",
            f"{gone} {were} {ref.name} (version {table.version()}) "
            f"{'is' if gone == 1 else 'are'} missing",
            "The table's folder was changed outside toft: put its files back from a backup, "
            f"or read a version whose files are all there (toft dataset history {ref.name}).",
        )


def to_filter(table: Any) -> pads.Dataset:
    """The table's files as an Arrow dataset, for a query that filters them.

    deltalake tells Arrow each file's smallest and largest values from the Delta log, so that a
    scan passes over files. The log has them as JSON numbers: NaN is left out, an infinity is
    null, and a decimal is right to `EXACT_DIGITS` only. Rows would be lost, and a NaN kept that
    no filter asked for. A table with such a column goes without them, and Arrow uses what each
    file itself says, which it reads right. (Of a struct's fields deltalake says nothing.)"""
    import pyarrow.dataset as pads

    given = table.to_pyarrow_dataset()
    if all(_exact_in_json(field.type) for field in given.schema):
        return given

    def bare(file: Any) -> Any:
        # a partition's values (another tool's table) are nowhere but in the expression
        keys = pads.get_partition_keys(file.partition_expression)
        same = [
            pads.field(k).is_null() if v is None else pads.field(k) == v for k, v in keys.items()
        ]
        kept = functools.reduce(operator.and_, same) if same else None
        return given.format.make_fragment(file.path, file.filesystem, kept)

    files = [bare(file) for file in given.get_fragments()]
    return pads.FileSystemDataset(files, given.schema, given.format, given.filesystem)


def _exact_in_json(type_: pa.DataType) -> bool:
    import pyarrow as pa

    if pa.types.is_decimal(type_):
        return type_.precision <= EXACT_DIGITS
    return not pa.types.is_floating(type_)


def arrow_value(value: Any) -> pa.Table | pa.RecordBatchReader:
    """The rows a write was given: a Table, a RecordBatch (as a table) or a reader."""
    import pyarrow as pa

    if isinstance(value, pa.RecordBatch):
        return pa.Table.from_batches([value])
    if isinstance(value, pa.Table | pa.RecordBatchReader):
        return value
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VALUE_NOT_ARROW",
        f"dataset.write needs the rows as its value, not a {type(value).__name__}",
        "Pass the rows as value=: a pyarrow.Table (or RecordBatch), e.g. "
        "s.dataset.write('sales.orders', value=table); from a list of rows, "
        "pyarrow.Table.from_pylist(rows). Read a pyarrow.RecordBatchReader into a table "
        "first: value=reader.read_all().",
    )


@contextlib.contextmanager
def parquet_rows(file: ScopedPath) -> Iterator[pa.RecordBatchReader]:
    """The rows of Parquet file `file`, which the calling operation made, a few at a time. It
    is open until the block ends, on every path. One that is not there is
    VALUE_NOT_FOUND, and one that is no Parquet file VALUE_UNREADABLE; what fails as its rows
    are read is the write's to say (VALUE_STREAM_FAILED)."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    with contextlib.ExitStack() as held:
        try:
            raw = held.enter_context(file.open("rb"))
            # or it keeps the bytes of every row group it has read until it is closed
            rows = held.enter_context(pq.ParquetFile(raw, pre_buffer=False, buffer_size=2**20))
        except FileNotFoundError:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "VALUE_NOT_FOUND",
                "the file with the rows to write is not in the calling operation's temp scope",
                "Nothing was written. Run the operation again; if it repeats, report it with the "
                "run id.",
            ) from None
        except (pa.ArrowException, OSError) as exc:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "VALUE_UNREADABLE",
                f"the file with the rows to write is no Parquet file ({type(exc).__name__})",
                "Nothing was written. Run the operation again; if it repeats, report it with the "
                "run id.",
            ) from None
        yield pa.RecordBatchReader.from_batches(rows.schema_arrow, rows.iter_batches(READ_ROWS))


def read_batches(found: Located, size: int) -> tuple[int, Iterator[pa.RecordBatch]]:
    """The version read (the latest, or `@N`) and its rows in batches of up to `size`,
    one empty batch when it has none. The table is opened now, the files as they are read."""
    table = open_table(found)
    return table.version(), _batches(table, size)


def _batches(table: Any, size: int) -> Iterator[pa.RecordBatch]:
    import pyarrow as pa

    dataset, empty = table.to_pyarrow_dataset(), True
    scans = (part.to_batches(batch_size=size) for part in _parts(dataset))
    scan = next(scans, None)
    while scan is not None:
        after = next(scans, None)  # it begins now, to be under way when this one ends
        for batch in scan:
            empty = False
            yield batch
        scan = after
    if empty:  # the verbs keep the columns from it
        yield pa.RecordBatch.from_pylist([], schema=dataset.schema)


def _parts(dataset: pads.FileSystemDataset) -> Iterator[pads.FileSystemDataset]:
    """The dataset's row groups in their order, some `PART_BYTES` of them at a time, for a scan
    each. One scan of them all reads on while nobody takes its rows, until it holds 1 GiB of
    them, whatever it is told of reading ahead."""
    import pyarrow.dataset as pads

    def part(files: list[Any]) -> pads.FileSystemDataset:
        return pads.FileSystemDataset(files, dataset.schema, dataset.format, dataset.filesystem)

    def some(file: Any, groups: list[int]) -> list[Any]:
        return [file.subset(row_group_ids=groups)] if groups else []

    files: list[Any] = []
    weight = 0
    for file in dataset.get_fragments():
        groups: list[int] = []
        for group in file.row_groups:
            if weight and weight + group.total_byte_size > PART_BYTES:
                yield part(files + some(file, groups))
                files, groups, weight = [], [], 0
            groups.append(group.id)
            weight += group.total_byte_size
        files += some(file, groups)
    if files:
        yield part(files)


def describe(found: Located) -> dict[str, Any]:
    """Version, rows, files, bytes and columns, from the Delta log (no data file is read).
    The add actions also hold each file's min and max values: never report those."""
    import pyarrow as pa
    import pyarrow.compute as pc

    table = open_table(found)
    files = pa.table(table.get_add_actions(flatten=True))
    schema = _schema(table)
    return {
        "version": table.version(),
        "rows": int(pc.sum(files.column("num_records")).as_py() or 0),
        "files": files.num_rows,
        "bytes": int(pc.sum(files.column("size_bytes")).as_py() or 0),
        "columns": [{"name": f.name, "type": str(f.type)} for f in schema],
    }


def history(found: Located, limit: int) -> list[dict[str, Any]]:
    """The newest `limit` versions: when, what, the rows written (a merge's are the new rows it
    was given) and the toft run. Never the operation's parameters: a delete's or a merge's
    predicate can hold values."""
    commits = []
    for commit in open_table(found).history(limit):
        counts = commit.get("operationMetrics") or {}
        rows = counts.get("num_added_rows", counts.get("num_source_rows"))
        run_id = commit.get(RUN_ID_KEY)
        commits.append(
            {
                "version": int(commit["version"]),
                "at": datetime.fromtimestamp(commit["timestamp"] / 1000, UTC).isoformat(),
                "operation": str(commit.get("operation")),
                "rows": None if rows is None else int(rows),
                "run_id": None if run_id is None else str(run_id),
            }
        )
    return sorted(commits, key=lambda c: c["version"], reverse=True)


def dry_run(
    found: Located,
    data: pa.Table | pa.RecordBatchReader,
    *,
    mode: WriteMode,
    batch_rows: int,
    scratch: ScopedPath,
) -> Written:
    """What a write would make (version, rows, batches), writing nothing to the table. The
    schema is tried as a write tries it (`fit_for_write`), and every batch is cast as a
    write casts it, so a dry run fails exactly when the write would."""
    fits = fit_for_write(found, data.schema, mode, scratch)
    return Written(fits.version, *count(data, batch_rows, fits.fit))


def count(
    data: pa.Table | pa.RecordBatchReader, batch_rows: int, fit: Fit
) -> tuple[int, int, dict[str, int]]:
    """The rows and the batches a write would pass to deltalake, and the timestamps it would
    cut, read through once and cast to the types they are written as (`Fit`), so a value
    the write would refuse is refused here too."""
    pieces = _Pieces(data, batch_rows, fit)
    try:
        for _ in pieces:
            pass
    except Exception:
        if pieces.failed is None:  # not the producer: a bug, reported by its type
            raise
        raise _stream_failed(pieces.failed) from None
    return pieces.rows, pieces.batches, dict(fit.truncated)


def fit_for_write(
    found: Located,
    schema: pa.Schema,
    mode: WriteMode,
    scratch: ScopedPath,
    keys: Sequence[str] = (),
) -> Writable:
    """SCHEMA_MISMATCH unless rows of `schema` can be written with `mode`; the version the
    write would make, and the types it writes them as. The columns of an append or a merge must
    fit the table's (`require_append_fits`), once a merge's `keys` are among them
    (`key_columns`); then the rows' types are tried on an empty copy of the table in
    `scratch` (a writable folder of the call's own), where deltalake refuses missing and
    extra columns. A merge needs the table's files too (`refuse_missing_files`)."""
    if not exists(found):
        named = key_columns(found.ref.name, keys, schema, None)
        return Writable(0, Fit(found.ref.name, schema, None), keys=named)
    dl = deltalake()
    table = open_table(found)
    table_id, version = _identity(table)
    if mode == "overwrite":
        return Writable(version + 1, _fit(found, table, schema, None), table_id)
    current = _schema(table)
    named = key_columns(found.ref.name, keys, schema, current)
    if mode == "merge":  # it reads the table's files, and an append none
        refuse_missing_files(found, table)
    fit = _fit(found, table, schema, current)  # TYPE_NOT_IN_DELTA before SCHEMA_MISMATCH
    require_append_fits(found, current, schema)
    # nothing to remove afterwards: the call's scratch folder goes with the call
    probe = _write_form(scratch / f"probe-{new_id()}")
    try:
        dl.write_deltalake(probe, current.empty_table())
        dl.write_deltalake(probe, fit.schema.empty_table(), mode="append")
    except dl.exceptions.SchemaMismatchError:
        raise schema_mismatch(found, current, schema) from None
    return Writable(version + 1, fit, table_id, named)


def _fit(found: Located, table: Any, given: pa.Schema, current: pa.Schema | None) -> Fit:
    """How rows of `given` are written to `table` (None: there is none yet)."""
    partitions = () if table is None else table.metadata().partition_columns
    return Fit(found.ref.name, given, current, partitions)


def unchanged(found: Located, seen: Writable) -> bool:
    """Whether the table is still as `fit_for_write` saw it when it gave `seen` (none, or at
    the version before the one it would make), so what it said still holds. Only the table's
    log is read."""
    if not exists(found):
        return seen.version == 0
    return _identity(open_table(found)) == (seen.table_id, seen.version - 1)


def _identity(table: Any) -> tuple[str, int]:
    """Which table this is, and at which version: a table made in another's place starts at
    version 0 again, with an id of its own."""
    return table.metadata().id, table.version()


def require_append_fits(found: Located, current: pa.Schema, given: pa.Schema) -> None:
    """SCHEMA_MISMATCH when a column of `given` does not `fit` the table's column of that
    name: deltalake would cast it to the table's type, also when that changes its values."""
    if any(not fits(field.type, type_) for field, type_ in _shared(current, given)):
        raise schema_mismatch(found, current, given)


def _shared(current: pa.Schema, given: pa.Schema) -> list[tuple[pa.Field, pa.DataType]]:
    """Each column of `given` that the table has too, with the table's type. By position:
    `given` may hold a name twice (the table's names are unique)."""
    names = set(current.names)
    return [(field, current.field(field.name).type) for field in given if field.name in names]


def write(
    found: Located,
    data: pa.Table | pa.RecordBatchReader,
    *,
    mode: WriteMode,
    run_id: str,
    batch_rows: int,
) -> Written:
    """Append to or overwrite the table (made if missing); overwrite replaces its columns
    too. The commit carries `run_id`. Batches go to deltalake at most `batch_rows` at a time.
    A merge comes here for a table's first rows only (`merge`), and fails when one is there.

    The version reported is the one this write committed, also when another writer commits
    to the table at the same time: deltalake moves the DeltaTable it writes through to its
    own commit. A table's first write has no DeltaTable to pass, so it reads the version
    again, and a writer racing that first write can make it a later one. deltalake makes the
    table's folder before it reads a row, so a first write that fails removes it again
    (`_remove_made`)."""
    import pyarrow as pa

    dl = deltalake()
    made = not found.path.exists()
    pieces = _Pieces(data, batch_rows, None)
    extra = {"schema_mode": "overwrite"} if mode == "overwrite" else {}
    tries = {"max_commit_retries": 0} if mode == "merge" else {}  # or it is added to a new one
    table = None
    try:
        if mode != "merge":
            table = _existing(found)  # in the try: a damaged log is TABLE_NOT_WRITTEN, as before
        current = None if table is None or mode != "append" else _schema(table)
        pieces.fit = _fit(found, table, data.schema, current)  # TYPE_NOT_IN_DELTA first
        if current is not None:  # deltalake casts what does not fit
            require_append_fits(found, current, data.schema)
        with _counting_pool() as pool:
            rows = _HandedOn(pieces, pool)
            dl.write_deltalake(
                _write_form(found.path) if table is None else table,
                pa.RecordBatchReader.from_batches(pieces.fit.schema, iter(rows)),
                mode="error" if mode == "merge" else mode,
                commit_properties=dl.CommitProperties({RUN_ID_KEY: run_id}, **tries),
                writer_properties=dl.WriterProperties(max_row_group_size=rows.group_rows),
                **extra,
            )
    except HandlerError as exc:
        raise _and_left(exc, _remove_made(found, made)) from None
    except Exception as exc:  # deltalake's text can hold values: report the type only
        left = _remove_made(found, made)
        failed = _why_not(found, pieces, data.schema, exc)
        if failed is None:
            raise
        raise _and_left(failed, left) from None
    written = dl.DeltaTable(_read_form(found.path)) if table is None else table
    return Written(written.version(), pieces.rows, pieces.batches, dict(pieces.fit.truncated))


def _why_not(
    found: Located, pieces: _Pieces, given: pa.Schema, exc: Exception
) -> HandlerError | None:
    """The error of a write of `given`'s columns that `exc` ended, by its type only; None for a
    bug, not the table: the Dispatcher names its type (UNEXPECTED_ERROR)."""
    dl = deltalake()
    if pieces.failed is not None:
        return _stream_failed(pieces.failed)
    if not _from_the_writer(exc):
        return None
    if isinstance(exc, dl.exceptions.SchemaMismatchError):
        return schema_mismatch(found, _schema(dl.DeltaTable(_read_form(found.path))), given)
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "TABLE_NOT_WRITTEN",
        f"{found.ref.name} was not written ({type(exc).__name__})",
        "Nothing was written. Check that every value fits its column's type (see them "
        f"with: toft dataset show {found.ref.name}), or replace the table with "
        "--mode overwrite; if it repeats, report it with the run id.",
    )


def merge(
    found: Located,
    data: pa.Table | pa.RecordBatchReader,
    *,
    seen: Writable,
    nulls: Collection[str],
    run_id: str,
    batch_rows: int,
) -> Written | None:
    """Merge the rows into the table as `seen` saw it: each takes the place of every row with
    its key, or is added when there is none. Its keys come once (`duckdb.engine.new_keys`,
    which gives `nulls` too: the keys some row has no value for). No rows make no version.

    None when the table is not as it was seen, now or as the merge commits: another tool wrote
    it, or a write that takes no lock. deltalake would commit after some of those, though the
    rows were matched, and the contract tested, without them.

    deltalake holds every row of each file with a match in memory, and Ctrl-C is answered once
    it is done."""
    import pyarrow as pa

    if seen.table_id is None:
        try:
            return write(found, data, mode="merge", run_id=run_id, batch_rows=batch_rows)
        except HandlerError:
            if exists(found):  # another write made it
                return None
            raise
    dl = deltalake()
    pieces = _Pieces(data, batch_rows, seen.fit)
    try:
        table = _existing(found)
        if table is None or _identity(table) != (seen.table_id, seen.version - 1):
            return None
        rows = _HandedOn(pieces, None)
        columns = {f"t.{ident(name)}": f"s.{ident(name)}" for name in seen.fit.schema.names}
        merging = table.merge(
            pa.RecordBatchReader.from_batches(seen.fit.schema, iter(rows)),
            _same_key(seen, nulls),
            source_alias="s",
            target_alias="t",
            commit_properties=dl.CommitProperties({RUN_ID_KEY: run_id}, max_commit_retries=0),
            writer_properties=dl.WriterProperties(max_row_group_size=rows.group_rows),
        )
        merging.when_matched_update(columns).when_not_matched_insert(columns).execute()
    except Exception as exc:
        failed = _why_not(found, pieces, data.schema, exc)
        if failed is None:
            raise
        if pieces.failed is None and not unchanged(found, seen):
            return None
        raise failed from None
    return Written(table.version(), pieces.rows, pieces.batches, dict(seen.fit.truncated))


def _same_key(seen: Writable, nulls: Collection[str]) -> str:
    """When a row of the table (`t`) and a new one (`s`) have the same key: null is null, any
    NaN any other, and 0.0 is -0.0, as DuckDB has it, which tests the contract on the merged
    rows. deltalake compares a NaN's bits. A null takes a comparison that reads every file, so
    only a key with one among the new rows gets it."""
    import pyarrow as pa

    def same(name: str) -> str:
        type_ = seen.fit.schema.field(name).type
        old, new = f"t.{ident(name)}", f"s.{ident(name)}"
        if pa.types.is_floating(type_):
            nan = f"CAST('NaN' AS {'REAL' if type_ == pa.float32() else 'DOUBLE'})"
            old, new = f"nanvl({old}, {nan})", f"nanvl({new}, {nan})"
        return f"({old} {'IS NOT DISTINCT FROM' if name in nulls else '='} {new})"

    return " AND ".join(map(same, seen.keys))


def table_gone(found: Located) -> HandlerError:
    """TABLE_GONE: the table was there when its write began, and no longer is. Writing on would
    make a new table in its place, without the dropped one's contract."""
    name = found.ref.name
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TABLE_GONE",
        f"{name} was dropped while this write ran: nothing was written",
        "Bring it back with toft dataset restore TRASH_ID (toft storage trash-list shows the "
        f"dropped tables), then write again; or write again to make a new table {name}. If its "
        "folder was removed by hand, toft dataset doctor --repair clears its old contract "
        "first.",
    )


@dataclass
class Staged:
    """New rows a write reads twice, for its contract and for the table, already cast by the
    write's `Fit`, so the contract sees the values the table will hold: a Table, or a reader's
    rows kept in a Parquet file and read back as an Arrow dataset. `truncated` is what the
    cast cut; the write's own cast then changes nothing."""

    schema: pa.Schema
    source: Any  # the pa.Table, or the Arrow dataset: what DuckDB registers
    truncated: dict[str, int] = field(default_factory=dict)
    # opens the file's rows once more, when they are in one
    again: Callable[[], contextlib.AbstractContextManager[pa.RecordBatchReader]] | None = None
    _open: contextlib.ExitStack = field(default_factory=contextlib.ExitStack)

    def rows(self) -> pa.Table | pa.RecordBatchReader:
        """The rows again, from the start: for the write, or for a dry run's count."""
        return self.source if self.again is None else self._open.enter_context(self.again())

    def close(self) -> None:
        self._open.close()


@contextlib.contextmanager
def staged(
    data: pa.Table | pa.RecordBatchReader, scratch: ScopedPath, batch_rows: int, fit: Fit
) -> Iterator[Staged]:
    """The new rows cast by `fit`, to be read twice. A reader is read once, here, into a
    Parquet file in `scratch` (a folder of the call's own, which goes with the call), so its
    rows need not fit in memory; every reader of that file is closed when the block ends
    (Windows keeps an open file). A value the cast refuses is refused here, before the
    contract is checked."""
    import pyarrow as pa
    import pyarrow.dataset as pads

    if isinstance(data, pa.Table):
        rows = pa.Table.from_batches(list(_Pieces(data, batch_rows, fit)), schema=fit.schema)
        yield Staged(rows.schema, rows, dict(fit.truncated))
        return
    path = scratch / f"rows-{new_id()}.parquet"
    _spool(data, path, batch_rows, fit)
    kept = pads.dataset(_read_form(path), format="parquet")
    again = functools.partial(parquet_rows, path)
    with contextlib.closing(Staged(kept.schema, kept, dict(fit.truncated), again)) as found:
        yield found


def _spool(data: pa.RecordBatchReader, path: ScopedPath, batch_rows: int, fit: Fit) -> None:
    """Every batch of the reader, cast by `fit`, into one Parquet file. A producer that fails
    is VALUE_STREAM_FAILED (or its own HandlerError), as in a write."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pieces = _Pieces(data, batch_rows, fit)
    try:
        with pq.ParquetWriter(_write_form(path), fit.schema) as out:
            for parts in pieces.by_weight():
                out.write_table(pa.Table.from_batches(parts))
    except Exception:
        if pieces.failed is None:  # not the producer: reported by its type
            raise
        raise _stream_failed(pieces.failed) from None


def _remove_made(found: Located, made: bool) -> str | None:
    """Remove the table folder a write made, once it is over, if nothing was written: no
    Delta log in it, and empty. A folder that was there, or that holds a file (a concurrent
    first write's), is left: toft never removes what it may not have written. What kept an
    empty one (the OS, or a link at its name) comes back as a sentence for the error's hint;
    None when nothing is left to say."""
    if not made or exists(found):
        return None
    try:
        found.path.rmdir()
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno in (errno.ENOTEMPTY, errno.EEXIST):  # a file in it: not this write's
            return None
        why = type(exc).__name__
    except HandlerError as exc:
        why = exc.code
    else:
        return None
    return (
        f"The empty folder this write made stayed ({why}): remove the folder "
        f"{found.ref.table} in the lake's folder by hand (toft storage show {found.scope} "
        "gives its path), or write the table again."
    )


def _and_left(error: HandlerError, left: str | None) -> HandlerError:
    """`error`, its hint followed by what `_remove_made` left, if anything."""
    if left is None:
        return error
    hint = left if error.hint is None else f"{error.hint} {left}"
    return HandlerError(error.category, error.code, error.message, hint)


def _schema(table: Any) -> pa.Schema:
    """The table's columns, from its log: no data file is listed or read."""
    import pyarrow as pa

    return pa.schema(table.schema().to_arrow())


def _existing(found: Located) -> Any | None:
    """The table a write goes to, or None when it has none yet (the write makes it)."""
    dl = deltalake()
    try:
        return dl.DeltaTable(_write_form(found.path))
    except dl.exceptions.TableNotFoundError:
        return None


def _from_the_writer(exc: Exception) -> bool:
    """A failed write as deltalake reports it: a DeltaError, an Arrow error, or a bare
    Exception, which deltalake 1.7 raises when a value does not cast to its column."""
    import pyarrow as pa

    delta_error = deltalake().exceptions.DeltaError
    return isinstance(exc, delta_error | pa.ArrowException) or type(exc) is Exception


def _stream_failed(failed: BaseException | None) -> HandlerError:
    """The producer's own error when it is a HandlerError (safe, with its hint); otherwise
    VALUE_STREAM_FAILED, naming its type only."""
    if isinstance(failed, HandlerError):
        return failed
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VALUE_STREAM_FAILED",
        f"reading the value failed ({type(failed).__name__})",
        "The value's data source failed while it was read; nothing was written. Fix or "
        "re-run what produced it, then retry.",
    )


def schema_mismatch(found: Located, current: pa.Schema, given: pa.Schema) -> HandlerError:
    name = found.ref.name
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SCHEMA_MISMATCH",
        f"the data's columns do not match {name}: {_differences(current, given)}",
        f"Write the table's columns (see them with: toft dataset show {name}), or replace "
        "the table, columns too, with --mode overwrite (older versions stay readable).",
    )


def _differences(current: pa.Schema, given: pa.Schema) -> str:
    """Which columns differ, by name and type only: the missing and extra ones, and those
    whose type does not `fit` the table's."""
    extra = [n for n in given.names if n not in current.names]
    missing = [n for n in current.names if n not in given.names]
    changed = [
        f"{field.name} ({field.type} for {type_})"
        for field, type_ in _shared(current, given)
        if not fits(field.type, type_)
    ]
    parts = []
    if extra:
        parts.append(f"the table has no {', '.join(extra)}")
    if missing:
        parts.append(f"the data has no {', '.join(missing)}")
    if changed:
        parts.append("types differ: " + ", ".join(changed))
    return "; ".join(parts) or "they differ"


class _Pieces:
    """The value's batches cut to at most `size` rows each, counted, and cast by `fit` to
    the types they are written as (as they are when it is None). A producer that fails, or
    a value the cast refuses, is kept in `failed`: deltalake reports it in its own words,
    which can hold values."""

    def __init__(self, data: pa.Table | pa.RecordBatchReader, size: int, fit: Fit | None) -> None:
        self._source = data
        self._size = size
        self.fit = fit
        self.rows = 0
        self.batches = 0
        self.failed: BaseException | None = None

    @property
    def in_memory(self) -> bool:
        """Whether the pieces are parts of a table the caller holds anyway: one written with
        the types it has."""
        import pyarrow as pa

        source, fit = self._source, self.fit
        return isinstance(source, pa.Table) and (fit is None or fit.schema.equals(source.schema))

    def __iter__(self) -> Iterator[pa.RecordBatch]:
        import pyarrow as pa

        source = self._source
        if self.fit is not None and isinstance(source, pa.Table):
            self._fitted(lambda: self.fit.require(source, every=True))  # the count is theirs
        batches = iter(source.to_batches() if isinstance(source, pa.Table) else source)
        while True:
            try:
                batch = next(batches)
            except StopIteration:
                return
            except Exception as exc:
                self.failed = exc
                raise
            for start in range(0, batch.num_rows, self._size):
                piece = batch.slice(start, self._size)
                self.rows += piece.num_rows
                self.batches += 1
                yield piece if self.fit is None else self._fitted(lambda p=piece: self.fit(p))

    def by_weight(self) -> Iterator[list[pa.RecordBatch]]:
        """The pieces joined where they are small and cut where they are wide, each as the parts
        it is made of: up to `size` rows, or as many as weigh `PIECE_BYTES`, but `FEW_ROWS` at
        least."""
        parts: list[pa.RecordBatch] = []
        rows = weight = 0
        most = max(self._size, FEW_ROWS)
        for piece in self:
            step = max(FEW_ROWS, PIECE_BYTES * piece.num_rows // max(piece.nbytes, 1))
            for start in range(0, piece.num_rows, step):
                part = piece.slice(start, step)
                if rows >= FEW_ROWS and rows + part.num_rows > most:
                    yield parts
                    parts, rows, weight = [], 0, 0
                parts.append(part)
                rows, weight = rows + part.num_rows, weight + part.nbytes
                if rows >= FEW_ROWS and (rows >= most or weight >= PIECE_BYTES):
                    yield parts
                    parts, rows, weight = [], 0, 0
        if parts:
            yield parts

    def _fitted(self, cast: Callable[[], T]) -> T:
        """`cast()`, its refusal kept in `failed` for the writer's caller to raise."""
        try:
            return cast()
        except HandlerError as exc:
            self.failed = exc
            raise


class _HandedOn:
    """A write's rows as deltalake gets them, and `group_rows`, the rows of a row group.

    deltalake takes batches faster than it writes them and lets them queue. So each is a copy
    in `pool`, which counts what deltalake still holds, and the next rows are read once that is
    `QUEUED` pieces or fewer. Rows of a table in memory go as they are: nothing more is held.
    So do all rows with no pool: a merge keeps them until it is done."""

    def __init__(self, pieces: _Pieces, pool: pa.MemoryPool | None) -> None:
        self._pieces, self._pool = pieces, pool
        self._kept = 0  # what deltalake keeps for good, as far as was seen
        self._rest = self._copied()
        self._first: deque[pa.RecordBatch] = deque()
        self.group_rows = self._sized()

    def __iter__(self) -> Iterator[pa.RecordBatch]:
        while self._first:
            yield self._first.popleft()
        yield from self._rest

    def _sized(self) -> int:
        """How many rows a row group gets: deltalake takes one number for the whole write. As
        many as weigh `GROUP_BYTES` (`PIECE_BYTES` of wide rows, for a read holds a row group),
        by the first `PIECE_BYTES` of rows: one row, or a small batch, says little of the rest.
        Wider rows that come later make bigger groups; a file is closed at some 100 MB, and its
        row group with it."""
        rows = weight = 0
        for batch in self._rest:
            self._first.append(batch)
            rows, weight = rows + batch.num_rows, weight + batch.nbytes
            if weight >= PIECE_BYTES:
                break
        width = weight / max(rows, 1)
        if not width:
            return GROUP_ROWS
        about = PIECE_BYTES if width > WIDE_ROW else GROUP_BYTES
        return max(FEW_ROWS, min(GROUP_ROWS, int(about / width)))

    def _copied(self) -> Iterator[pa.RecordBatch]:
        import pyarrow as pa

        as_it_is = self._pool is None or self._pieces.in_memory
        for parts in self._pieces.by_weight():
            if as_it_is and len(parts) == 1:
                yield parts.pop()
                continue
            if len(parts) == 1:  # one alone would not be copied
                parts[:] = parts[0].slice(0, 1), parts[0].slice(1)
            # more than one where a text column passes Arrow's 2 GiB
            made = deque(pa.Table.from_batches(parts).combine_chunks(self._pool).to_batches())
            parts.clear()
            weight = sum(batch.nbytes for batch in made)
            while made:
                yield made.popleft()
            self._wait(QUEUED * max(weight, PIECE_BYTES))

    def _wait(self, most: int) -> None:
        """Until deltalake holds `most` bytes or fewer. What it has not let go of after `DRAIN_S`
        it keeps: the write goes on, and that much more may be held."""
        if self._pool is None:
            return
        until = time.monotonic() + DRAIN_S
        while (held := self._pool.bytes_allocated()) > self._kept + most:
            if time.monotonic() > until:
                self._kept = held
                return
            time.sleep(0.002)


_POOLS: list[pa.MemoryPool] = []  # those no write uses now
_POOLS_LOCK = threading.Lock()


@contextlib.contextmanager
def _counting_pool() -> Iterator[pa.MemoryPool]:
    """A pool that counts this write's bytes alone. None is ever freed: a buffer goes back to
    its pool, also one that a failed write left with deltalake. So a pool is used again, once
    nothing is in it."""
    import pyarrow as pa

    with _POOLS_LOCK:
        pool = next((pool for pool in _POOLS if not pool.bytes_allocated()), None)
        if pool is None:
            pool = pa.proxy_memory_pool(pa.default_memory_pool())
        else:
            _POOLS.remove(pool)
    try:
        yield pool
    finally:
        with _POOLS_LOCK:
            _POOLS.append(pool)
