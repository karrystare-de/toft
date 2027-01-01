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
import re
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, TypeVar
from urllib.parse import unquote

from toft.core.arrow import inner_types, parquet_reader
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import is_done, start_thread, too_late
from toft.core.packages import needs
from toft.core.scoped_paths import ReadOnlyPath, ScopedPath
from toft.core.sql import ident
from toft_dataset.refs import DELTA_LOG, Located, Onto, TableRef, is_there, table_not_found
from toft_dataset.types import IN_MAIN_OR_A_RUNTIME
from toft_dataset.types.delta import commits, damage
from toft_dataset.types.delta.columns import (
    Fit,
    OutsideCalendar,
    Side,
    fits,
    key_columns,
    outside_calendar,
    within_calendar,
)
from toft_dataset.types.delta.commits import BROKEN_KEY, CONTRACT_KEY, RUN_ID_KEY

if TYPE_CHECKING:
    import pyarrow as pa
    import pyarrow.dataset as pads
    import pyarrow.fs as pafs

    from toft.dispatch.fetch import WriteMode

T = TypeVar("T")
# What a write holds of its rows. deltalake gathers batches of 4,096 rows or fewer until it has
# some 130,000 rows, however wide they are, and passes a bigger batch on as it is.
PIECE_BYTES = 16 * 2**20  # a batch, and a row group of wide rows, is about this big at most
FEW_ROWS = 5000  # but each has this many rows, however wide: a file takes 32,767 row groups
PART_BYTES = 32 * 2**20  # of a table's row groups, that one scan reads; two go on at once
QUEUED = 3  # batches of a write that may be held at once before its next rows are read
DRAIN_S = 10.0  # the longest wait for one of them to be let go
SCANNED = 8 * 2**20  # about the most of a batch of a scan that few rows are ahead of
SCAN_ROWS = 2**17  # the rows of one, as Arrow has them
TEXT_BYTES = 32  # of a text or of bytes, where only the type is known
TURN = 128  # batches a task of deltalake's takes before it lets another have its thread (tokio)
READ_ROWS = 10_000  # of a Parquet file at a time, and fewer when they are wide
EXACT_DIGITS = 15  # of a decimal, that a 64-bit float gives back as they were
GROUP_ROWS = 2**20  # the most rows of a row group: deltalake's own default
GROUP_BYTES = 64 * 2**20  # about the most of it, of rows of up to `WIDE_ROW` bytes
WIDE_ROW = 1024
_COUNT = re.compile(r"[0-9]{1,18}")  # of rows, that a commit tells: a whole 64-bit number
RULE_BROKEN = "failed validation check"  # in deltalake's text for a CHECK some row breaks
# in its text for a file or a folder that could not be made, whatever the error's type
NO_FILE_MADE = ("LocalFileSystem error", "Could not create local directory")
# for the error of a write that was beaten to its commit (only an append's files are known)
FILES_LEFT = (
    " What it had written stays in the table's folder, in files no version names, as they can't "
    "be told from those of a write under way; the dataset README says how to remove them."
)


@dataclass(frozen=True)
class Written:
    version: int
    rows: int
    batches: int
    # each column whose timestamps lost their part below the microsecond: how many did
    truncated: dict[str, int] = field(default_factory=dict)
    # how many rows the table had that an append went to (None: any other write, or not known)
    had: int | None = None


@dataclass(frozen=True)
class Writable:
    """Rows a write takes: the version it would make, the types its rows are written as
    (`Fit`), and a merge's key columns as the rows name them. `table_id` is the table's own id,
    which a new table in its place does not have (None: there is no table yet)."""

    version: int
    fit: Fit
    table_id: str | None = None
    keys: tuple[str, ...] = ()

    @property
    def identity(self) -> tuple[str, int] | None:
        """The table these rows were fitted to (`_identity`); None: there was none yet."""
        return None if self.now is None else (self.table_id, self.now)

    @property
    def now(self) -> int | None:
        """The version that the table was at; None: there was none yet."""
        return None if self.table_id is None else self.version - 1


def deltalake() -> Any:
    with needs("deltalake", "lake tables cannot be read or written", IN_MAIN_OR_A_RUNTIME):
        if sys.platform == "win32" and "deltalake" not in sys.modules:
            _load_deltalake_to_stay()
        import deltalake
        from deltalake import exceptions
    # Ctrl-C in the first import drops the package and keeps the parts it had: Python takes
    # them again then, but does not put them back on the package
    deltalake.exceptions = exceptions
    return deltalake


def _load_deltalake_to_stay() -> None:
    """Import deltalake on a thread that lasts as long as the process.

    On Windows its memory allocator (mimalloc) counts on the thread that loaded it: once that one
    has ended, a later thread crashes the process (deltalake 1.5.1 to 1.7.0, not 1.5.0). Calls
    come on threads that end: a script's own, or the console's for a doctor. The main thread
    stays anyway."""
    if threading.current_thread() is threading.main_thread():
        return
    loaded: Future[None] = Future()

    def load() -> None:
        try:
            import deltalake  # noqa: F401
        except BaseException as exc:
            loaded.set_exception(exc)
            return
        loaded.set_result(None)
        threading.Event().wait()  # for ever: it is a daemon, which holds up no exit

    threading.Thread(target=load, name="toft-deltalake", daemon=True).start()
    loaded.result()


def _read_form(path: ScopedPath) -> str:
    return str(path.os_path_to_read())


def _write_form(path: ScopedPath) -> str:
    return str(path.os_path_to_write())


def newest_version(found: Located) -> int:
    """The table's newest version, by its log's names alone; -1 when there is no table."""
    return commits.newest(found.path)


def refuse_unlisted_log(found: Located) -> None:
    """TABLE_UNREADABLE when the folder of the table's log is held open or may not be read."""
    try:
        commits.newest(found.path)
    except OSError as exc:
        raise damage.why_unopened(found, exc) from None


def has_version(found: Located) -> bool:
    """Whether the table is there with a version to read. A log with none in it is there, and
    the next write makes the table."""
    return is_there(found) and not commits.has_none(found.path)


def version_made_by(found: Located, run_id: str, *, after: int) -> int | None:
    """The version, later than `after`, that this run committed, if it did."""
    return commits.made_by(found.path, run_id, after=after)


def looked_into(found: Located) -> HandlerError | list[FarDays]:
    """What a read of the table would fail with before it opens a data file (`open_whole`), for
    `dataset.doctor --deep`; or its columns with a day or a moment outside the calendar: none
    when nothing is wrong with it so far, or when it was dropped meanwhile."""
    try:
        read = open_whole(found)
        return _in_one([*_far_days(read.table), *_far_unsaid(read)])
    except HandlerError as exc:
        dropped = exc.code == "TABLE_NOT_FOUND" and not is_there(found)
        return [] if dropped or exc.code == "TABLE_GONE" else exc
    except Exception as exc:  # a boundary: whatever it raised is the finding, by its type
        return damage.why_unopened(found, exc)


@dataclass(frozen=True)
class FarDays:
    """A column that holds a day or a moment outside the calendar, and on which sides."""

    column: str
    type: pa.DataType
    sides: tuple[Side, ...]

    def kept(self, column: str) -> str:
        """The SQL that puts the first or the last there is in its place; `column` is its name
        there (`within_calendar`)."""
        return within_calendar(column, self.type, self.sides)


def say_the_way_out(error: HandlerError, caller: str | None) -> None:
    """Have the hint of a refused day or moment say what `caller`, the module that gave the rows,
    can do (`OutsideCalendar`)."""
    if isinstance(error, OutsideCalendar):
        error.say_the_way_out(caller)


def _in_one(found: Iterable[FarDays]) -> list[FarDays]:
    """`found` with each column once, and all the sides that were found of it."""
    columns: dict[str, FarDays] = {}
    for one in found:
        had = columns.get(one.column, one)
        both = {*had.sides, *one.sides}
        columns[one.column] = replace(one, sides=tuple(side for side in Side if side in both))
    return list(columns.values())


def _far_days(table: Any) -> list[FarDays]:
    """The columns whose days deltalake can't give Arrow, so that it gives none of the table's
    files (`to_pyarrow_dataset`): the smallest or the largest of a file's by the log, or a
    partition's, is outside Python's calendar. No write of toft's makes one (`Fit`); another
    tool's may, and toft's did until December 2026."""
    import pyarrow as pa

    kinds = {field.name: field.type for field in _schema(table)}
    dated = {n for n, t in kinds.items() if pa.types.is_date32(t) or pa.types.is_timestamp(t)}
    if not dated:
        return []
    files = pa.table(table.get_add_actions(flatten=True))
    sides: dict[str, set[Side]] = {}
    for name, values in zip(files.column_names, files.columns, strict=True):
        what, _, column = name.partition(".")
        told = what in ("min", "max", "partition")  # not a moment's end (`_far_unsaid`)
        if column in dated and told and values.type == kinds[column]:
            for chunk in values.chunks:
                sides.setdefault(column, set()).update(outside_calendar(chunk))
    found = {name: tuple(side for side in Side if side in sides.get(name, ())) for name in kinds}
    return [FarDays(name, kinds[name], out) for name, out in found.items() if out]


def _far_unsaid(read: Whole) -> list[FarDays]:
    """The columns with a day or a moment outside the calendar in files of which the log lacks an
    end (`_ends_unsaid`): another tool left it out, or it is such a moment, of which deltalake says
    only that there is none. So that column is read, of the files it is so for."""
    import pyarrow as pa
    import pyarrow.dataset as pads

    unsaid = _ends_unsaid(read.table)
    dated = [
        field
        for field in _schema(read.table)
        if field.name in unsaid
        and (pa.types.is_date32(field.type) or pa.types.is_timestamp(field.type))
    ]
    if not dated:
        return []
    given = _untold(read, _disk(read))
    files, found = list(given.get_fragments()), []
    for one in dated:
        own = [f for f, so in zip(files, unsaid[one.name].to_pylist(), strict=True) if so]
        column = pads.FileSystemDataset(own, pa.schema([one]), given.format, given.filesystem)
        batches = _told(read, _batches(column, READ_ROWS))
        there = {side for batch in batches for side in outside_calendar(batch.column(0))}
        if there:
            found.append(FarDays(one.name, one.type, tuple(s for s in Side if s in there)))
    return found


def _ends_unsaid(table: Any) -> dict[str, pa.ChunkedArray]:
    """The columns of which the log lacks the smallest or the largest value for a file that may have
    one, each with the files it is so for (true), in the log's order.

    deltalake tells Arrow that such an end is null, and Arrow then passes over the whole file under
    any filter on the column. No reader takes a moment outside the years 0 to 9999 as the log has
    it ("+10000-01-01 ..."), and other tools leave out what they like (Spark a flag's ends)."""
    import pyarrow as pa
    import pyarrow.compute as pc

    files = pa.table(table.get_add_actions(flatten=True))
    said = [name.partition(".") for name in files.column_names]
    nulls = {
        column: files.column(n) for n, (what, _, column) in enumerate(said) if what == "null_count"
    }
    own = set(_schema(table).names)  # a struct's fields are not told to Arrow
    found = _structs_unsaid(table)
    for n, (what, _, column) in enumerate(said):
        if what not in ("min", "max") or column not in own or not files.column(n).null_count:
            continue
        only_nulls = pc.equal(nulls[column], files.column("num_records"))
        lacking = pc.and_(files.column(n).is_null(), pc.invert(pc.fill_null(only_nulls, False)))
        if pc.any(lacking).as_py():
            found[column] = pc.or_(found[column], lacking) if column in found else lacking
    return found


def _structs_unsaid(table: Any) -> dict[str, pa.ChunkedArray]:
    """`_ends_unsaid` of the struct columns. Of one that has the end of some field, or of which the
    log says that no field has any, deltalake tells Arrow nothing. One that the log leaves out as a
    whole (Spark a struct of flags) is null to it, so no filter on it finds what it should."""
    import pyarrow as pa
    import pyarrow.compute as pc

    structs = [field.name for field in _schema(table) if pa.types.is_struct(field.type)]
    if not structs:
        return {}
    files = pa.table(table.get_add_actions(flatten=False))
    found: dict[str, pa.ChunkedArray] = {}
    for what in ("min", "max"):
        ends = files.column(what) if what in files.column_names else None
        said = {field.name for field in ends.type} if ends is not None else set()
        for column in said.intersection(structs):
            lacking = pc.struct_field(ends, [column]).is_null()
            if pc.any(lacking).as_py():
                found[column] = pc.or_(found[column], lacking) if column in found else lacking
    return found


def open_table(found: Located) -> Any:
    """The table at its version (`@N`) or the latest. The latest is opened first, also for
    `@N`: a damaged log is TABLE_UNREADABLE whatever version is asked for, and an N above
    the newest is refused before deltalake looks for it (it can search for a huge N for
    minutes)."""
    dl = deltalake()
    ref = found.ref
    table = _latest(found, _read_form(found.path))
    if table is None:
        raise _no_version(found) if is_there(found) else table_not_found(found)
    newest = table.version()
    if ref.version is None or ref.version == newest:
        damage.refuse_emptied(found, newest)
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
    except (dl.exceptions.DeltaError, OSError) as exc:
        gone = commits.gone(found.path, ref.version)
        if gone is None:
            raise damage.why_unopened(found, exc) from None
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "TABLE_VERSION_NOT_FOUND",
            f"version {ref.version} of {ref.name} cannot be read: "
            + (
                "its log entry is gone" if gone == ref.version else "log entries before it are gone"
            ),
            f"A cleaned-up log keeps only the newer versions. {history}",
        ) from None
    damage.refuse_emptied(found, ref.version)
    return table


def _no_version(found: Located) -> HandlerError:
    """TABLE_NOT_FOUND for a table whose log's folder is there, with nothing in it."""
    name = found.ref.name
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "TABLE_NOT_FOUND",
        f"{name} has no version: its Delta log is empty",
        "A first write that was stopped leaves that: write the table again. If it had rows, its "
        "folder was changed outside toft: put it back from a backup.",
    )


def _latest(found: Located, path: str) -> Any | None:
    """The table in the folder `path`, at its latest version; None when it holds none. A log
    that can't be read is TABLE_UNREADABLE (`damage.why_unopened`)."""
    if not is_there(found):  # deltalake's word for a file there is not the same on every system
        return None
    dl = deltalake()
    try:
        return dl.DeltaTable(path)
    except dl.exceptions.TableNotFoundError:
        return None
    except (dl.exceptions.DeltaError, OSError) as exc:
        raise damage.why_unopened(found, exc) from None


@dataclass(frozen=True)
class Whole:
    """A table at the version it was opened at, all of whose files were there then. A read keeps
    it to the end: what is found to be wrong is then of that version, whatever is there now."""

    found: Located
    table: Any  # deltalake's

    @property
    def version(self) -> int:
        return self.table.version()


def open_whole(found: Located) -> Whole:
    """The table at its version (`@N`) or the latest, its files looked for (none is opened):
    `open_table`, then `damage.refuse_lost_files`."""
    table = open_table(found)
    damage.refuse_lost_files(found, table)
    return Whole(found, table)


def refuse_damaged_files(read: Whole) -> None:
    """TABLE_UNREADABLE when a row of the table can't be read. It reads them all, so it is for a
    call that failed, to say why: what the engines say of a damaged file names no table, and it
    can hold values."""
    damage.refuse_lost_files(read.found, read.table)
    for _ in read_batches(read, READ_ROWS):
        pass


def _dataset(read: Whole) -> pads.FileSystemDataset:
    """The table's files as an Arrow dataset (`_files_of`)."""
    return _files_of(read)[0]


def _files_of(read: Whole) -> tuple[pads.FileSystemDataset, bool]:
    """The table's files as an Arrow dataset, and whether it says of each file its smallest and
    largest values: not when one of those is a day that Python has not (`_untold`).
    TABLE_UNREADABLE when it uses a feature of Delta that Arrow does not read.

    Arrow's threads read on after a scan is dropped, and let go of its bytes after its last
    row. deltalake has them read through Python, which ends a thread that asks for it once the
    process ends: that crashes the process on Linux, and on macOS it never ends. So there Arrow
    opens the files itself. On Windows an ended thread does no harm, and a file that Arrow
    holds open would keep the table from being dropped."""
    folder = _disk(read)
    try:
        given = read.table.to_pyarrow_dataset(filesystem=folder)
        told = True
    except deltalake().exceptions.DeltaError as exc:
        raise damage.unsupported(read.found, exc) from None
    except ValueError:  # Arrow's own for a value it can't take is one too
        if not _far_days(read.table):
            raise
        given, told = _untold(read, folder), False
    if folder is not None and any(map(damage.like_a_url, given.files)):
        given = _with_whole_paths(given, _read_form(read.found.path))
    return given, told


def _disk(read: Whole) -> pafs.FileSystem | None:
    """Where Arrow opens the table's files itself (`_files_of`); None: by deltalake's own way."""
    import pyarrow.fs as pafs

    if sys.platform == "win32":
        return None
    return pafs.SubTreeFileSystem(_read_form(read.found.path), pafs.LocalFileSystem())


def _untold(read: Whole, folder: pafs.FileSystem | None) -> pads.FileSystemDataset:
    """The table's files as `to_pyarrow_dataset` gives them, but for the smallest and the largest
    values, which it can't. A partition's values stay: they are nowhere else."""
    import pyarrow as pa
    import pyarrow.dataset as pads
    import pyarrow.fs as pafs
    from deltalake.fs import DeltaStorageHandler

    files = pa.table(read.table.get_add_actions(flatten=True))
    keys = {
        name: files.column(f"partition.{name}") for name in read.table.metadata().partition_columns
    }
    disk = folder or pafs.PyFileSystem(DeltaStorageHandler(_read_form(read.found.path)))
    kind = pads.ParquetFileFormat()
    made = []
    for n, path in enumerate(files.column("path").to_pylist()):
        same = [
            pads.field(name) == values[n] if values[n].is_valid else pads.field(name).is_null()
            for name, values in keys.items()
        ]
        kept = functools.reduce(operator.and_, same) if same else None
        made.append(kind.make_fragment(unquote(path), disk, kept))
    return pads.FileSystemDataset(made, _schema(read.table), kind, disk)


def _with_whole_paths(given: pads.FileSystemDataset, root: str) -> pads.FileSystemDataset:
    """The dataset with each file by its whole path. Arrow takes one in a folder for a URL when
    it begins like one, as `order:id=1/...` does, and refuses it; never one that begins at `/`."""
    import pyarrow.dataset as pads
    import pyarrow.fs as pafs

    disk = pafs.LocalFileSystem()
    files = [
        given.format.make_fragment(f"{root}/{file.path}", disk, file.partition_expression)
        for file in given.get_fragments()
    ]
    return pads.FileSystemDataset(files, given.schema, given.format, disk)


def to_filter(read: Whole, few_ahead: Callable[[], bool] = lambda: False) -> pads.Dataset:
    """The table's files as an Arrow dataset, for a query that filters them.

    deltalake tells Arrow each file's smallest and largest values from the Delta log, so that a
    scan passes over files. The log has them as JSON numbers: NaN is left out, an infinity is
    null, and a decimal is right to `EXACT_DIGITS` only. Rows would be lost, and a NaN kept that
    no filter asked for. A table with such a column goes without them, and so does one for which
    the log lacks some (`_ends_unsaid`): Arrow uses what each file itself says, which it reads
    right.

    `few_ahead` is asked as a scan begins: when it says yes, one of wide columns has few rows read
    before anyone takes them (`_ahead_by_weight`)."""
    import pyarrow.dataset as pads

    def scanned(files: Iterable[Any]) -> pads.Dataset:
        rows = _ahead_by_weight()(list(files), given.schema, given.format, given.filesystem)
        rows.few_ahead = few_ahead
        return rows

    given, told = _files_of(read)
    exact = all(_exact_in_json(field.type) for field in given.schema)
    if not told or (exact and not _ends_unsaid(read.table)):
        return scanned(given.get_fragments())

    def bare(file: Any) -> Any:
        # a partition's values (another tool's table) are nowhere but in the expression
        keys = pads.get_partition_keys(file.partition_expression)
        same = [
            pads.field(k).is_null() if v is None else pads.field(k) == v for k, v in keys.items()
        ]
        kept = functools.reduce(operator.and_, same) if same else None
        return given.format.make_fragment(file.path, file.filesystem, kept)

    return scanned(bare(file) for file in given.get_fragments())


@functools.cache
def _ahead_by_weight() -> type[pads.FileSystemDataset]:
    """The class of a dataset that DuckDB asks for a scan of a query's columns. Arrow's scan reads
    16 batches of `SCAN_ROWS` of each of four files ahead, whatever they weigh, which DuckDB does
    not count as its own: of 60 columns 2 GiB, when who takes them is the slower. With `few_ahead` a
    batch of wide rows has fewer, and one file is read at a time. Where the rows are taken as fast
    as they come, as by a sum, that only takes longer."""
    import pyarrow.dataset as pads

    class AheadByWeight(pads.FileSystemDataset):
        few_ahead: Callable[[], bool]

        def scanner(self, columns: Any = None, filter: Any = None, **how: Any) -> pads.Scanner:
            if not self.few_ahead():
                return super().scanner(columns=columns, filter=filter, **how)
            asked = self.schema.names if columns is None else list(columns)
            kept = [self.schema.field(name) for name in asked if name in self.schema.names]
            rows = int(SCANNED / max(1.0, sum(_weight(field.type) for field in kept)))
            if rows < SCAN_ROWS:
                how = {"batch_size": max(rows, FEW_ROWS), "fragment_readahead": 1, **how}
            return super().scanner(columns=columns, filter=filter, **how)

    return AheadByWeight


def _weight(type_: pa.DataType) -> float:
    """About how many bytes a value of it takes, as far as its type tells."""
    try:
        return type_.bit_width / 8
    except ValueError:  # its values differ in length, or it holds others
        return sum(map(_weight, inner_types(type_))) or TEXT_BYTES


def typed_otherwise(files: pads.FileSystemDataset) -> set[str]:
    """The columns that one of the files has with another type than the table's, as a merge writes
    a text; all of them when a file can't be looked into, which its scan will say. What is read
    of a file here (its footer) is kept for the scan."""
    import pyarrow as pa

    own = {field.name: field.type for field in files.schema}
    others: set[str] = set()
    try:
        for file in files.get_fragments():
            others |= {f.name for f in file.physical_schema if own.get(f.name, f.type) != f.type}
    except (OSError, pa.ArrowException):
        return set(own)
    return others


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

    with contextlib.ExitStack() as held:
        try:
            raw = held.enter_context(file.open("rb"))
            rows = held.enter_context(parquet_reader(raw, READ_ROWS))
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
        yield rows


def read_batches(read: Whole, size: int) -> Iterator[pa.RecordBatch]:
    """The table's rows in batches of up to `size`, one empty batch when it has none. Its files
    are opened as they are read, and one that can't be then ends the rows with TABLE_UNREADABLE
    (`damage.why_unread`)."""
    return _told(read, _batches(_dataset(read), size))


def _told(read: Whole, batches: Iterator[pa.RecordBatch]) -> Iterator[pa.RecordBatch]:
    """`batches` of the table, a failed read of a file told by what is wrong with it."""
    import pyarrow as pa

    try:
        yield from batches
        return
    except (OSError, pa.ArrowException) as exc:
        ended: BaseException = exc
    # out here, or the error would keep the read's own: the files that one holds open, and their
    # paths, which hold values
    failed = damage.why_unread(read.found, read.table, ended)
    del ended
    raise failed


def _batches(dataset: pads.FileSystemDataset, size: int) -> Iterator[pa.RecordBatch]:
    import pyarrow as pa

    empty = True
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
        _read_footer(file)
        for group in file.row_groups:
            if weight and weight + group.total_byte_size > PART_BYTES:
                yield part(files + some(file, groups))
                files, groups, weight = [], [], 0
            groups.append(group.id)
            weight += group.total_byte_size
        files += some(file, groups)
    if files:
        yield part(files)


def _read_footer(file: Any) -> None:
    """Have `file` know its row groups, by its footer, which is read on a thread of its own. The
    rows of a write are asked for on one of deltalake's, and on Windows it is deltalake that opens
    the table's files (`_files_of`): it can't on that one. Arrow reads the rows on its own."""
    failed: list[Exception] = []

    def read() -> None:
        try:
            file.ensure_complete_metadata()
        except Exception as exc:  # the caller's, who tells it as any file's that can't be read
            failed.append(exc)

    reader = threading.Thread(target=read, daemon=True)
    start_thread(reader)
    reader.join()
    if failed:
        raise failed.pop()


def stamp(found: Located) -> str:
    """What is another once the table is written, or made anew in its place (`commits.stamp`)."""
    try:
        return commits.stamp(found.path)
    except OSError as exc:
        raise damage.why_unopened(found, exc) from None


def has_stamp(log: ReadOnlyPath, mark: str) -> bool:
    """Whether `mark` is still the `stamp` of the table whose log this is (`commits.has_stamp`)."""
    return commits.has_stamp(log, mark)


def told(ref: TableRef, log: ReadOnlyPath) -> dict[str, Any]:
    """Which version the table is at, or the one it is named at (`@N`): the `version`, its
    `version_id` (`commits.info`) and when it was committed (`at`, None when its commit gives no
    time). Its `log` is looked at, and the table is not opened (`commits.told`). One that can't be
    looked into, or says nothing, is an OSError or a ValueError (`damage.why_unopened`)."""
    entry = commits.told(log, ref.version)
    if entry is None and ref.version is None:
        raise FileNotFoundError
    if entry is None:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "TABLE_VERSION_NOT_FOUND",
            f"the log of {ref.name} has no entry of version {ref.version}",
            f"See its versions with: toft dataset history {ref.name}",
        )
    at = _moment(entry.timestamp)
    return {"version": entry.version, "version_id": entry.id, "at": at}


def describe(found: Located) -> dict[str, Any]:
    """Version, rows, files, bytes and columns, from the Delta log (no data file is read), and
    what the version's commit says of itself (`_commit`). `rows` is None when a file's rows are
    not in the log, as another tool may leave them out. The add actions also hold each file's min
    and max values: never report those. `delta_id` is the table's own: it stays with another alias,
    in the trash and back, and one that is dropped and made anew has another."""
    import pyarrow as pa
    import pyarrow.compute as pc

    table = open_table(found)
    files = pa.table(table.get_add_actions(flatten=True))
    schema = _schema(table)
    return {
        "version": table.version(),
        "delta_id": str(table.metadata().id),
        **_commit(found, table),
        "rows": _rows_of(files),
        "files": files.num_rows,
        "bytes": int(pc.sum(files.column("size_bytes")).as_py() or 0),
        "columns": [{"name": f.name, "type": str(f.type)} for f in schema],
    }


def _rows_in(table: Any) -> int | None:
    import pyarrow as pa

    return _rows_of(pa.table(table.get_add_actions(flatten=True)))


def _rows_of(files: pa.Table) -> int | None:
    """The rows of a table's `files`, by its log; None when a file's are not in it."""
    import pyarrow.compute as pc

    if not files.num_rows:
        return 0
    counts = files.column("num_records") if "num_records" in files.column_names else None
    if counts is None or counts.null_count:
        return None
    return int(pc.sum(counts).as_py() or 0)


def column_names(found: Located) -> list[str]:
    """The names of the table's columns, from its log."""
    return list(_schema(open_table(found)).names)


def typed_columns(found: Located) -> list[tuple[str, str]]:
    """The table's columns, each name with its type, from its log."""
    return [(column.name, str(column.type)) for column in _schema(open_table(found))]


def version_id(read: Whole) -> str:
    """What tells the version that was read from another of its number (`commits.info`)."""
    return str(_commit(read.found, read.table)["version_id"])


def _commit(found: Located, table: Any) -> dict[str, Any]:
    """When, how and by which run the version `table` is at was made, its `version_id`, and what
    the write that made it tested its rows by. None of these when its log entry was cleaned up,
    as a checkpoint keeps no commit, and the id is then the table's own; `outside`: it is there,
    and names no run of toft's."""
    version = table.version()
    try:  # deltalake tells of the newest commits only, whichever version it opened
        entry = commits.info(found.path, version)
    except (OSError, ValueError) as exc:
        raise damage.why_unopened(found, exc) from None
    info, own = ({}, str(table.metadata().id)) if entry is None else entry
    made = _told_by({**info, "version": version})
    return {
        **{key: made[key] for key in ("at", "operation", "run_id")},
        "outside": entry is not None and made["run_id"] is None,
        "version_id": own,
        "tested_by": {key: _text(info.get(kept)) for key, kept in _TESTED_BY.items()},
    }


_TESTED_BY = {"contract_id": CONTRACT_KEY, "broken": BROKEN_KEY}


def _text(said: Any) -> str | None:
    return said if isinstance(said, str) else None


def history(found: Located, limit: int) -> list[dict[str, Any]]:
    """The newest `limit` versions: when, what, the rows written (a merge's are the new rows it
    was given), the toft run and whether it can still be read (`damage.readable`). Never the
    operation's parameters: a delete's or a merge's predicate can hold values."""
    table = open_table(found)
    # it counts the versions back from the newest, by the entries that say something
    damage.refuse_emptied(found, table.version(), since=table.version() - limit)
    try:
        said = list(table.history(limit))
    except (deltalake().exceptions.DeltaError, OSError) as exc:
        raise damage.why_unopened(found, exc) from None
    versions = sorted(map(_told_by, said), key=lambda c: c["version"], reverse=True)
    try:
        whole = damage.readable(found, [one["version"] for one in versions])
    except (OSError, ValueError, HandlerError):  # what the log says still stands
        whole = {}
    return [{**one, "readable": whole.get(one["version"])} for one in versions]


def _told_by(commit: Mapping[str, Any]) -> dict[str, Any]:
    """A version as `history` lists it, by what its commit says of itself. Delta asks nothing of
    that: another tool may leave any of it out, or write it another way, and it is then None."""
    counts = commit.get("operationMetrics")
    counts = counts if isinstance(counts, Mapping) else {}
    rows = str(counts.get("num_added_rows", counts.get("num_source_rows")))
    operation, run_id = commit.get("operation"), commit.get(RUN_ID_KEY)
    return {
        "version": int(commit["version"]),
        "at": _moment(commit.get("timestamp")),
        "operation": None if operation is None else str(operation),
        "rows": int(rows) if _COUNT.fullmatch(rows) else None,
        "run_id": None if run_id is None else str(run_id),
    }


def _moment(ms: Any) -> str | None:
    """A commit's time, in ms since 1970; None when it has none, or one no calendar has."""
    if not isinstance(ms, int | float) or isinstance(ms, bool):
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, UTC).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def dry_run(
    found: Located,
    data: pa.Table | pa.RecordBatchReader,
    *,
    mode: WriteMode,
    batch_rows: int,
    scratch: ScopedPath,
    onto: Onto | None = None,
) -> Written:
    """What a write would make (version, rows, batches), writing nothing to the table. The
    schema is tried as a write tries it (`fit_for_write`), and every batch is cast as a
    write casts it, so a dry run fails exactly when the write would."""
    fits = fit_for_write(found, data.schema, mode, scratch)
    require_onto(found, onto, fits.now)
    return Written(fits.version, *count(data, batch_rows, fits.fit), had=rows_had(found, mode))


def rows_had(found: Located, mode: WriteMode) -> int | None:
    """`Written.had` of an append that is not made: the rows there are now."""
    return rows_now(found) if mode == "append" else None


def rows_now(found: Located) -> int | None:
    """How many rows the table has now, by its log; None when it has no version, or does not say."""
    table = _existing(found, _read_form(found.path))
    return None if table is None else _rows_in(table)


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
    extra columns. A merge needs the table's files too (`damage.refuse_lost_files`)."""
    table = _existing(found, _read_form(found.path))
    if table is None:
        named = key_columns(found.ref.name, keys, schema, None)
        return Writable(0, Fit(found.ref.name, schema, None), keys=named)
    dl = deltalake()
    table_id, version = _identity(table)
    if mode == "overwrite":
        return Writable(version + 1, _fit(found, table, schema, None), table_id)
    current = _schema(table)
    named = key_columns(found.ref.name, keys, schema, current)
    if mode == "merge":  # it reads the table's files, and an append none
        damage.refuse_lost_files(found, table)
        damage.refuse_unmergeable(found, table)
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
    return _now(found) == seen.identity


def _now(found: Located) -> tuple[str, int] | None:
    """The table's `_identity` as it is now; None when there is no table."""
    table = _latest(found, _read_form(found.path))
    return None if table is None else _identity(table)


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


def _nobody() -> None:
    """Nobody is told."""


def write(
    found: Located,
    data: pa.Table | pa.RecordBatchReader,
    *,
    mode: WriteMode,
    run_id: str,
    batch_rows: int,
    handed_over: Callable[[], None] = _nobody,
    onto: Onto | None = None,
) -> Written:
    """Append to or overwrite a table with no contract (made if missing); overwrite replaces its
    columns too. The commit carries `run_id`. Batches go to deltalake at most `batch_rows` at a
    time; after the last one is read, and before anything commits, `handed_over` is told.

    Nothing holds other writes off. An append goes through whatever they commit meanwhile
    (`commits.Append`), and an overwrite that keeps the table's columns goes through appends,
    whose rows stay. Otherwise the table is no longer the one this write began with, and it is
    TABLE_CHANGED. So is a first write whose table another write makes, unless it is an append
    whose rows can be read again: they are appended to that one. With `onto`, rows that are made
    for one version of the table (`require_onto`), any other version is TABLE_CHANGED."""
    table = _existing(found, _write_form(found.path))
    require_onto(found, onto, None if table is None else table.version())
    one_version = onto is not None and onto.what != "any_version"
    how = {"mode": mode, "run_id": run_id, "batch_rows": batch_rows, "handed_over": handed_over}
    try:
        return _write(found, table, data, **how, alone=one_version)
    except _Beaten as beaten:
        if table is not None and not is_there(found):
            raise table_gone(found) from None
        first = beaten.rows
        again = table is None and mode == "append" and onto is None
        rows = first.once_more() if again else None
        if rows is None:
            files_left = table is None or mode == "overwrite"
            raise table_changed(found, files_left=files_left) from None
    done = write(found, rows, **how)
    return replace(done, truncated={**first.truncated, **done.truncated})


def require_onto(found: Located, onto: Onto | None, version: int | None) -> None:
    """Refuse to write rows to the table at `version` (None: it has none) when they are made for
    something else (None: nobody says for what): TABLE_CHANGED, or TABLE_GONE."""
    if onto is None or (onto.what == "no_table" and version is None):
        return
    if version is None:
        raise table_gone(found)
    if onto.what == "any_version":
        return
    if onto.what == "no_table":
        raise table_changed(found, files_left=False)
    try:
        entry = commits.info(found.path, version)
    except (OSError, ValueError) as exc:
        raise damage.why_unopened(found, exc) from None
    if entry is None or entry[1] != onto.version_id:
        raise table_changed(found, files_left=False)


def write_as_seen(
    found: Located,
    data: pa.Table | pa.RecordBatchReader,
    *,
    mode: WriteMode,
    seen: Writable,
    nulls: Collection[str],
    run_id: str,
    batch_rows: int,
    contract_id: str | None = None,
    broken: str | None = None,
    handed_over: Callable[[], None] = _nobody,
) -> Written | None:
    """Write the rows, by any `mode`, to the table as `seen` saw it: its contract was tested on
    that, and a merge's rows are matched with it (`_merge`, which takes `nulls`). The commit
    says which contract that was, and the warn-level rules that the rows broke. `handed_over` as
    `write` has it.

    None when the table is not as it was seen, now or as the write commits: another tool wrote
    it, or a write that takes no lock. deltalake would commit after some of those."""
    table = _existing(found, _write_form(found.path))
    if (None if table is None else _identity(table)) != seen.identity:
        return None
    tested = {CONTRACT_KEY: contract_id, BROKEN_KEY: broken}
    kept = {key: said for key, said in tested.items() if said is not None}
    how = {"run_id": run_id, "batch_rows": batch_rows, "kept": kept, "handed_over": handed_over}
    try:
        if mode == "merge" and table is not None:
            return _merge(found, table, data, seen=seen, nulls=nulls, **how)
        plain: WriteMode = "append" if mode == "merge" else mode
        return _write(found, table, data, mode=plain, alone=True, **how)
    except _Beaten:
        return None


class _Beaten(Exception):  # noqa: N818  # an answer, not an error
    """Another write's version came before the one of these `rows`, which has none."""

    def __init__(self, rows: _HandedOn) -> None:
        self.rows = rows


def _write(
    found: Located,
    table: Any | None,
    data: pa.Table | pa.RecordBatchReader,
    *,
    mode: WriteMode,
    run_id: str,
    batch_rows: int,
    handed_over: Callable[[], None],
    alone: bool = False,
    kept: Mapping[str, str] = MappingProxyType({}),
) -> Written:
    """Append to or overwrite `table`; None: make it. Its commit says `kept` beside the
    run. `_Beaten` when another write commits meanwhile that this one can't go after (`write`
    says which), or any at all if it must be `alone`.

    deltalake makes the table's folder before it reads a row, so a first write that fails
    removes it again (`_remove_made`), and a failed append its files."""
    dl = deltalake()
    made = not found.path.exists()
    pieces = _Pieces(data, batch_rows, None, handed_over)
    before = None if table is None else _identity(table)
    theirs = None if table is None else _schema(table)
    append: commits.Append | None = None
    try:
        current = theirs if mode == "append" else None
        pieces.fit = _fit(found, table, data.schema, current)  # TYPE_NOT_IN_DELTA first
        schema = pieces.fit.schema
        if current is not None:  # deltalake casts what does not fit
            require_append_fits(found, current, data.schema)
            append = commits.Append(found.path, table, run_id)
        others = not alone and theirs is not None and (append or theirs.equals(schema))
        columns = {"schema_mode": "overwrite"} if table is not None and mode == "overwrite" else {}
        with _counting_pool() as pool:
            rows = _HandedOn(pieces, pool)
            try:
                dl.write_deltalake(
                    _write_form(found.path) if table is None else table,
                    rows.reader() if append is None else append.marked(schema, iter(rows)),
                    mode="error" if table is None else mode,
                    commit_properties=dl.CommitProperties(
                        {RUN_ID_KEY: run_id, **kept}, max_commit_retries=None if others else 0
                    ),
                    writer_properties=dl.WriterProperties(max_row_group_size=rows.group_rows),
                    **columns,
                )
                version = 0 if table is None else table.version()
                is_done()  # so Ctrl-C comes too late from here on
            except Exception as exc:
                again = None if alone else append
                version = _in_spite_of(exc, found, rows, before, run_id, again, alone=alone)
            except BaseException as stop:
                version = _before_the_press(stop, found, before, run_id)
    except Exception as exc:
        if append is not None:
            append.discard()
        left = _remove_made(found, made)
        failed = _why_not(found, before, pieces, data.schema, exc, merging=False)
        if failed is None:
            raise
        raise _and_left(failed, left) from None
    had = None if append is None else _rows_before(table, version, pieces.rows)
    return Written(version, pieces.rows, pieces.batches, dict(pieces.fit.truncated), had)


def _rows_before(table: Any, version: int, rows: int) -> int | None:
    """How many rows the table had before the append of `rows` that made `version`; None when the
    log does not say. The rows are in it by now, so nothing that goes wrong here may say that they
    are not."""
    try:
        if table.version() != version:  # others came before it, or after
            table.load_as_version(version)
        now = _rows_in(table)
    except Exception:  # whatever deltalake makes of its log: it is only not known
        return None
    return None if now is None else now - rows


def _merge(
    found: Located,
    table: Any,
    data: pa.Table | pa.RecordBatchReader,
    *,
    seen: Writable,
    nulls: Collection[str],
    run_id: str,
    batch_rows: int,
    kept: Mapping[str, str],
    handed_over: Callable[[], None],
) -> Written:
    """Merge the rows into the table: each takes the place of every row with its key, or is
    added when there is none. Its keys come once (`duckdb.engine.new_keys`, which gives `nulls`
    too: the keys some row has no value for). No rows make no version. `_Beaten` when another
    write commits meanwhile.

    deltalake holds every row of each file with a match in memory, and Ctrl-C is answered once
    it is done."""
    dl = deltalake()
    pieces = _Pieces(data, batch_rows, seen.fit, handed_over)
    try:
        rows = _HandedOn(pieces, None)
        columns = {f"t.{ident(name)}": f"s.{ident(name)}" for name in seen.fit.schema.names}
        merging = table.merge(
            rows.reader(),
            _same_key(seen, nulls),
            source_alias="s",
            target_alias="t",
            commit_properties=dl.CommitProperties(
                {RUN_ID_KEY: run_id, **kept}, max_commit_retries=0
            ),
            writer_properties=dl.WriterProperties(max_row_group_size=rows.group_rows),
        )
        try:
            merging.when_matched_update(columns).when_not_matched_insert(columns).execute()
            version = table.version()
            is_done()
        except Exception as exc:
            version = _in_spite_of(exc, found, rows, seen.identity, run_id, alone=True)
        except BaseException as stop:
            version = _before_the_press(stop, found, seen.identity, run_id)
    except Exception as exc:
        failed = _why_not(found, seen.identity, pieces, data.schema, exc, merging=True)
        if failed is None:
            raise
        raise failed from None
    return Written(version, pieces.rows, pieces.batches, dict(seen.fit.truncated))


def _in_spite_of(
    exc: Exception,
    found: Located,
    rows: _HandedOn,
    before: tuple[str, int] | None,
    run_id: str,
    append: commits.Append | None = None,
    *,
    alone: bool,
) -> int:
    """The version of a write that `exc` ended, when it has one all the same: only the answer
    to its commit was lost, or it is an `append` that another write came before, whose files go
    into a version of their own now. `_Beaten` for any other write that one came before: the
    table is not as it was `before`. Else it is `exc` that counts."""
    if rows.failed or not _from_the_writer(exc):
        raise exc
    after = -1 if before is None else before[1]
    with _the_log_read(found):
        version = commits.made_by(found.path, run_id, after=after)
    if version is not None:
        return version
    late = alone or before is None or isinstance(exc, deltalake().exceptions.CommitFailedError)
    if not late or _now(found) == before:
        raise exc
    with _the_log_read(found):
        version = None if append is None else append.again(rows.count)
    if version is None:
        raise _Beaten(rows)
    return version


def _before_the_press(
    stop: BaseException, found: Located, before: tuple[str, int] | None, run_id: str
) -> int:
    """The version of a write that `stop` (Ctrl-C) came too late for, which goes on to its end: the
    rows are in the table, and deltalake answered only then. Else `stop`, raised; also when the look
    for it fails, whatever becomes of that."""
    version = None
    with contextlib.suppress(Exception):
        after = -1 if before is None else before[1]
        version = commits.made_by(found.path, run_id, after=after)
    if version is None or not too_late(stop):
        raise stop
    return version


@contextlib.contextmanager
def _the_log_read(found: Located) -> Iterator[None]:
    """`commits` at the table's log, for what became of a write. An entry it can't read is the
    log's fault (`damage.why_unopened`): nobody can say then that no version was made."""
    try:
        yield
    except (OSError, ValueError) as exc:
        raise damage.why_unopened(found, exc) from None


def _why_not(
    found: Located,
    before: tuple[str, int] | None,
    pieces: _Pieces,
    given: pa.Schema,
    exc: Exception,
    *,
    merging: bool,
) -> Exception | None:
    """The error of a write of `given`'s columns that `exc` ended, by its type only: deltalake's
    text can hold values. None for a bug, not the table: the Dispatcher names its type
    (UNEXPECTED_ERROR). When the table is the cause, the hint says what to do about it, and
    never to throw the table away."""
    dl = deltalake()
    if isinstance(exc, HandlerError | _Beaten):
        return exc
    if pieces.failed is not None:
        return _stream_failed(pieces.failed)
    if not _from_the_writer(exc):
        return None
    if before is not None and not is_there(found):
        return table_gone(found)
    if isinstance(exc, dl.exceptions.SchemaMismatchError):
        return schema_mismatch(found, _schema(open_table(found)), given)
    name = found.ref.name
    why, hint = (
        f" ({type(exc).__name__})",
        (
            "No version was made. Check that every value fits its column's type (see them with: "
            f"toft dataset show {name}); if it repeats, report it with the run id."
        ),
    )
    if RULE_BROKEN in str(exc):
        why = ": some of its rows break a rule of the table's own"
        hint = (
            "Another tool set the rule (a CHECK, which Delta keeps in the table's property "
            "delta.constraints.NAME). Put those rows right, or have that tool change the rule, "
            "then run it again: no version was made."
        )
    elif isinstance(exc, dl.exceptions.CommitFailedError) and _appends_only(found):
        why = ": it takes appends only"
        hint = (
            "Another tool set the table's property delta.appendOnly, so no row in it may be "
            "changed or taken away. Append the rows, or merge only rows whose keys are new, or "
            "have that tool turn the property off: no version was made."
        )
    elif merging and (damaged := _damage(found)) is not None:
        return damaged
    elif isinstance(exc, OSError) or any(words in str(exc) for words in NO_FILE_MADE):
        why = ": the lake's folder did not take its files"
        hint = (
            "No version was made. Look for a full disk, a folder you may not write in, or a file "
            "with the name of a folder in the table's (toft storage show "
            f"{found.scope} gives the lake's). Then run it again."
        )
    elif merging:
        hint = (
            "The table is as it was. Run the merge again; if it fails again, report it with the "
            "run id."
        )
    return HandlerError(
        ErrorCategory.EXTERNAL, "TABLE_NOT_WRITTEN", f"{name} was not written{why}", hint
    )


def _damage(found: Located) -> HandlerError | None:
    """What is wrong with the table when a row of it can't be read."""
    try:
        refuse_damaged_files(open_whole(found))
    except HandlerError as damaged:
        return damaged
    return None


def _appends_only(found: Located) -> bool:
    configuration = open_table(found).metadata().configuration
    return configuration.get("delta.appendOnly", "").lower() == "true"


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


def table_changed(found: Located, *, files_left: bool) -> HandlerError:
    """TABLE_CHANGED: another write came first, and this one can't go after it."""
    name = found.ref.name
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TABLE_CHANGED",
        f"{name} was changed by another write while this one ran: no version was made",
        "Run it again: it then begins with the table as it is now (toft dataset history "
        f"{name} says who changed it).{FILES_LEFT if files_left else ''}",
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
    if not made or is_there(found):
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


def _existing(found: Located, path: str) -> Any | None:
    """The table a write goes to, or None when it has none yet (the write makes it): in that
    case TABLE_UNREADABLE if a file is in its place."""
    table = _latest(found, path)
    if table is None:
        for place, what in ((found.path, "folder"), (found.path / DELTA_LOG, "Delta log")):
            if place.is_file():
                raise HandlerError(
                    ErrorCategory.EXTERNAL,
                    damage.UNREADABLE,
                    f"{found.ref.name} can't be opened: a file has the name of its {what}",
                    "The lake's folder was changed outside toft. Move that file out of it (toft "
                    f"storage show {found.scope} gives the folder), and if the table had rows, "
                    "put it back from a backup. Then run it again.",
                )
        return None
    damage.refuse_emptied(found, table.version())
    return table


def _from_the_writer(exc: Exception) -> bool:
    """A failed write as deltalake reports it: a DeltaError, an Arrow error, the file system's,
    or a bare Exception, which deltalake 1.7 raises when a value does not cast to its column."""
    import pyarrow as pa

    delta_error = deltalake().exceptions.DeltaError
    return isinstance(exc, delta_error | pa.ArrowException | OSError) or type(exc) is Exception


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
    which can hold values. Once all are handed over, `at_end` is told."""

    def __init__(
        self,
        data: pa.Table | pa.RecordBatchReader,
        size: int,
        fit: Fit | None,
        at_end: Callable[[], None] = _nobody,
    ) -> None:
        self._source = data
        self._size = size
        self.fit = fit
        self._at_end = at_end
        self.rows = 0
        self.batches = 0
        self.failed: BaseException | None = None

    @property
    def table(self) -> pa.Table | None:
        """The rows, when they are a table's."""
        import pyarrow as pa

        return self._source if isinstance(self._source, pa.Table) else None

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
                self._at_end()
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
    `QUEUED` pieces or fewer: until then it gets batches of no rows, which it passes over
    (`_wait`). Rows of a table in memory go as they are: nothing more is held.
    So do all rows with no pool: a merge keeps them until it is done."""

    def __init__(self, pieces: _Pieces, pool: pa.MemoryPool | None) -> None:
        self._pieces, self._pool = pieces, pool
        self._kept = 0  # what deltalake keeps for good, as far as was seen
        self._rest = self._copied()
        self._first: deque[pa.RecordBatch] = deque()
        self._all_here = False  # whether the first rows are all there are: then they stay here
        self._begun = False
        self.group_rows = self._sized()

    def __iter__(self) -> Iterator[pa.RecordBatch]:
        self._begun = True
        if self._all_here:
            yield from tuple(self._first)
            return
        while self._first:
            yield self._first.popleft()
        yield from self._rest

    def reader(self) -> pa.RecordBatchReader:
        import pyarrow as pa

        return pa.RecordBatchReader.from_batches(self._pieces.fit.schema, iter(self))

    def once_more(self) -> pa.Table | pa.RecordBatchReader | None:
        """The rows again, from the first: those of a table, or of a reader when deltalake has
        taken none of them, or they are few enough to be all here. None when some are gone."""
        if self._pieces.table is not None:
            return self._pieces.table
        return self.reader() if self._all_here or not self._begun else None

    @property
    def count(self) -> int:
        return self._pieces.rows

    @property
    def failed(self) -> bool:
        return self._pieces.failed is not None

    @property
    def truncated(self) -> Mapping[str, int]:
        return self._pieces.fit.truncated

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
        else:
            self._all_here = True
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
            yield from self._wait(QUEUED * max(weight, PIECE_BYTES))

    def _wait(self, most: int) -> Iterator[pa.RecordBatch]:
        """Batches of no rows, until deltalake holds `most` bytes or fewer. What it has not let
        go of after `DRAIN_S` it keeps: the write goes on, and that much more may be held.

        deltalake asks for the rows on the threads it writes them with, one a core, which every
        write of this process shares. A wait that only sleeps keeps its thread: as many of them
        as there are threads stop each other's writing, and one can keep a task that was to run
        next on its thread. After a `TURN` of batches, with rows or without, the thread goes to
        the other tasks."""
        import pyarrow as pa

        if self._pool is None:
            return
        until = time.monotonic() + DRAIN_S
        while (held := self._pool.bytes_allocated()) > self._kept + most:
            if time.monotonic() > until:
                self._kept = held
                return
            yield from [pa.RecordBatch.from_pylist([], self._pieces.fit.schema)] * TURN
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
