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
import itertools
import operator
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, TypeVar

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.packages import needs
from toft.core.scoped_paths import ScopedPath
from toft_dataset.refs import DELTA_LOG, Located, table_not_found
from toft_dataset.types import IN_MAIN_OR_A_RUNTIME
from toft_dataset.types.delta.columns import Fit, fits

if TYPE_CHECKING:
    import pyarrow as pa
    import pyarrow.dataset as pads

    from toft.dispatch.fetch import WriteMode

T = TypeVar("T")
RUN_ID_KEY = "toft.run_id"  # the commit's custom metadata: which toft run wrote it
# What a write holds of its rows. deltalake gathers batches of 4,096 rows or fewer until it has
# some 130,000 rows, however wide they are, and passes a bigger batch on as it is.
PIECE_BYTES = 16 * 2**20  # a batch of wide rows, and a row group of them, is about this big
FEW_ROWS = 5000  # but a batch has this many rows, however wide
QUEUED = 3  # batches of a file's rows that may be held at once before the next is read
DRAIN_S = 10.0  # the longest wait for one of them to be let go
EXACT_DIGITS = 15  # of a decimal, that a 64-bit float gives back as they were
GROUP_ROWS = 2**20  # the most rows of a row group: deltalake's own default


@dataclass(frozen=True)
class Written:
    version: int
    rows: int
    batches: int
    # each column whose timestamps lost their part below the microsecond: how many did
    truncated: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Writable:
    """Rows a write takes: the version it would make, and the types its rows are written as
    (`Fit`)."""

    version: int
    fit: Fit


def deltalake() -> Any:
    with needs("deltalake", "lake tables cannot be read or written", IN_MAIN_OR_A_RUNTIME):
        import deltalake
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
    paths = table.get_add_actions(flatten=True).column("path").to_pylist()
    gone = sum(1 for path in paths if not (found.path / path).is_file())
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
def parquet_rows(file: ScopedPath, size: int) -> Iterator[pa.RecordBatchReader]:
    """The rows of Parquet file `file`, which the calling operation made, up to `size` at a
    time. It is open until the block ends, on every path. One that is not there is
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
        yield pa.RecordBatchReader.from_batches(rows.schema_arrow, _by_weight(rows, size))


def _by_weight(rows: Any, size: int) -> Iterator[pa.RecordBatch]:
    """The file's rows in batches of `size`, or of as many as weigh `PIECE_BYTES` (but
    `FEW_ROWS` at least): a number of rows alone says nothing of how much memory they take.

    A file is read faster than a table is written, and deltalake lets its batches queue; so
    this waits while `QUEUED` of them are still held."""
    import pyarrow as pa

    pool, step, waits = _pieces_pool(), min(size, FEW_ROWS // 2), True
    held: list[pa.RecordBatch] = []

    def piece() -> list[pa.RecordBatch]:
        """Those held, as one batch (or as more, where a text column passes Arrow's 2 GiB)."""
        # two batches or more: `combine_chunks` copies them into the pool, which counts them
        made = pa.Table.from_batches(held).combine_chunks(pool).to_batches()
        held.clear()
        return made

    count = weight = 0
    for batch in rows.iter_batches(step):
        held.append(batch)
        count, weight = count + batch.num_rows, weight + batch.nbytes
        if count + step > size or (weight >= PIECE_BYTES and count >= FEW_ROWS):
            yield from piece()
            # never less than for wide rows: another write's batches are in the pool too
            waits = waits and _drained(pool, QUEUED * max(weight, PIECE_BYTES))
            count = weight = 0
    if held:
        yield from piece()


@functools.cache
def _pieces_pool() -> pa.MemoryPool:
    """Counts the bytes of the batches handed on and not yet let go. One for the process, never
    freed: a batch goes back to its pool, which must still be there."""
    import pyarrow as pa

    return pa.proxy_memory_pool(pa.default_memory_pool())


def _drained(pool: pa.MemoryPool, most: int) -> bool:
    """Wait until `pool` holds `most` bytes or fewer. False when it still holds more after
    `DRAIN_S`: the reader keeps its batches, so the rows go on without waiting."""
    until = time.monotonic() + DRAIN_S
    while pool.bytes_allocated() > most:
        if time.monotonic() > until:
            return False
        time.sleep(0.002)
    return True


def read_batches(found: Located, size: int) -> tuple[int, Iterator[pa.RecordBatch]]:
    """The version read (the latest, or `@N`) and its rows in batches of up to `size`,
    one empty batch when it has none. The table is opened now, the files as they are read."""
    table = open_table(found)
    return table.version(), _batches(table.to_pyarrow_dataset(), size)


def _batches(dataset: Any, size: int) -> Iterator[pa.RecordBatch]:
    import pyarrow as pa

    empty = True
    for batch in dataset.to_batches(batch_size=size, **_as_they_are_read()):
        empty = False
        yield batch
    if empty:  # the verbs keep the columns from it
        yield pa.RecordBatch.from_pylist([], schema=dataset.schema)


def _as_they_are_read() -> dict[str, Any]:
    """How a scan holds only the batches it is at: by default pyarrow reads 16 batches and 4
    files ahead, and each file's columns whole, which for wide rows is the whole table."""
    import pyarrow.dataset as pads

    streamed = pads.ParquetFragmentScanOptions(pre_buffer=False, use_buffered_stream=True)
    return {"batch_readahead": 1, "fragment_readahead": 1, "fragment_scan_options": streamed}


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
    """The newest `limit` versions: when, what, rows added and the toft run. Never the
    operation's parameters: a delete's or a merge's predicate can hold values."""
    commits = []
    for commit in open_table(found).history(limit):
        added = (commit.get("operationMetrics") or {}).get("num_added_rows")
        run_id = commit.get(RUN_ID_KEY)
        commits.append(
            {
                "version": int(commit["version"]),
                "at": datetime.fromtimestamp(commit["timestamp"] / 1000, UTC).isoformat(),
                "operation": str(commit.get("operation")),
                "rows": None if added is None else int(added),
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
    found: Located, schema: pa.Schema, mode: WriteMode, scratch: ScopedPath
) -> Writable:
    """SCHEMA_MISMATCH unless rows of `schema` can be written with `mode`; the version the
    write would make, and the types it writes them as. An append's columns must fit the
    table's (`require_append_fits`); then the rows' types are tried on an empty copy of the table in
    `scratch` (a writable folder of the call's own), where deltalake refuses missing and
    extra columns."""
    if not exists(found):
        return Writable(0, Fit(found.ref.name, schema, None))
    dl = deltalake()
    table = open_table(found)
    if mode != "append":
        return Writable(table.version() + 1, Fit(found.ref.name, schema, None))
    current = _schema(table)
    fit = Fit(found.ref.name, schema, current)  # TYPE_NOT_IN_DELTA before SCHEMA_MISMATCH
    require_append_fits(found, current, schema)
    # nothing to remove afterwards: the call's scratch folder goes with the call
    probe = _write_form(scratch / f"probe-{new_id()}")
    try:
        dl.write_deltalake(probe, current.empty_table())
        dl.write_deltalake(probe, fit.schema.empty_table(), mode="append")
    except dl.exceptions.SchemaMismatchError:
        raise schema_mismatch(found, current, schema) from None
    return Writable(table.version() + 1, fit)


def unchanged(found: Located, seen: Writable) -> bool:
    """Whether the table is still as `fit_for_write` saw it when it gave `seen` (none, or at
    the version before the one it would make), so what it said still holds. Only the table's
    log is read."""
    if not exists(found):
        return seen.version == 0
    return open_table(found).version() + 1 == seen.version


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
    table = None
    try:
        table = _existing(found)  # in the try: a damaged log is TABLE_NOT_WRITTEN, as before
        current = None if table is None or mode != "append" else _schema(table)
        pieces.fit = Fit(found.ref.name, data.schema, current)  # TYPE_NOT_IN_DELTA first
        if current is not None:  # deltalake casts what does not fit
            require_append_fits(found, current, data.schema)
        reader = pa.RecordBatchReader.from_batches(pieces.fit.schema, iter(pieces))
        dl.write_deltalake(
            _write_form(found.path) if table is None else table,
            reader,
            mode=mode,
            commit_properties=dl.CommitProperties(custom_metadata={RUN_ID_KEY: run_id}),
            writer_properties=dl.WriterProperties(max_row_group_size=pieces.group_rows()),
            **extra,
        )
    except HandlerError as exc:
        raise _and_left(exc, _remove_made(found, made)) from None
    except Exception as exc:  # deltalake's text can hold values: report the type only
        left = _remove_made(found, made)
        if pieces.failed is not None:
            raise _and_left(_stream_failed(pieces.failed), left) from None
        if not _from_the_writer(exc):
            raise  # a bug, not the table: the Dispatcher names its type (UNEXPECTED_ERROR)
        if isinstance(exc, dl.exceptions.SchemaMismatchError):
            current = _schema(dl.DeltaTable(_read_form(found.path)))
            raise _and_left(schema_mismatch(found, current, data.schema), left) from None
        failed = HandlerError(
            ErrorCategory.EXTERNAL,
            "TABLE_NOT_WRITTEN",
            f"{found.ref.name} was not written ({type(exc).__name__})",
            "Nothing was written. Check that every value fits its column's type (see them "
            f"with: toft dataset show {found.ref.name}), or replace the table with "
            "--mode overwrite; if it repeats, report it with the run id.",
        )
        raise _and_left(failed, left) from None
    written = dl.DeltaTable(_read_form(found.path)) if table is None else table
    return Written(written.version(), pieces.rows, pieces.batches, dict(pieces.fit.truncated))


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
    again = functools.partial(parquet_rows, path, batch_rows)
    with contextlib.closing(Staged(kept.schema, kept, dict(fit.truncated), again)) as found:
        yield found


def _spool(data: pa.RecordBatchReader, path: ScopedPath, batch_rows: int, fit: Fit) -> None:
    """Every batch of the reader, cast by `fit`, into one Parquet file. A producer that fails
    is VALUE_STREAM_FAILED (or its own HandlerError), as in a write."""
    import pyarrow.parquet as pq

    pieces = _Pieces(data, batch_rows, fit)
    try:
        with pq.ParquetWriter(_write_form(path), fit.schema) as out:
            for piece in pieces:
                out.write_batch(piece)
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
        import pyarrow as pa

        self._table = data if isinstance(data, pa.Table) else None
        self._batches: Iterator[pa.RecordBatch] = iter(
            data.to_batches() if isinstance(data, pa.Table) else data
        )
        self._size = size
        self.fit = fit
        self.rows = 0
        self.batches = 0
        self.failed: BaseException | None = None

    def __iter__(self) -> Iterator[pa.RecordBatch]:
        table = self._table
        if self.fit is not None and table is not None:
            self._fitted(lambda: self.fit.require(table, every=True))  # the count is theirs
        while (batch := self._next()) is not None:
            for start in range(0, batch.num_rows, self._size):
                piece = batch.slice(start, self._size)
                self.rows += piece.num_rows
                self.batches += 1
                yield piece if self.fit is None else self._fitted(lambda p=piece: self.fit(p))

    def group_rows(self) -> int:
        """How many rows a row group of the table's files gets: deltalake holds one until it is
        full, so rows as wide as the first batch's get groups of about `PIECE_BYTES`."""
        first = self._next()
        if first is None:
            return GROUP_ROWS
        self._batches = itertools.chain((first,), self._batches)
        width = first.nbytes // max(first.num_rows, 1) or 1
        return max(1, min(GROUP_ROWS, PIECE_BYTES // width))

    def _next(self) -> pa.RecordBatch | None:
        """The value's next batch, None after its last."""
        try:
            return next(self._batches, None)
        except Exception as exc:
            self.failed = exc
            raise

    def _fitted(self, cast: Callable[[], T]) -> T:
        """`cast()`, its refusal kept in `failed` for the writer's caller to raise."""
        try:
            return cast()
        except HandlerError as exc:
            self.failed = exc
            raise
