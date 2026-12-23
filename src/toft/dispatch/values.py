"""Values between main and a runtime: Arrow IPC files in the call's temp scope.

A worker writes a call's output value with `write_value` and sends its file's name in the
result (`RuntimeResult.value_file`); main reads it back with `read_value`, memory-mapped, so
a large table is not copied. Main writes a call's input value the same way
(`write_value_in`) and names it in the ticket (`Ticket.value_in`).

Every value file is a plain file name inside the temp scope, reached through a `ScopedPath`
(`value_file`): a name that came over the channel is untrusted, so anything else, a link that
leads out of the scope included, is VALUE_NOT_IN_TEMP. A file is written to a staged file
beside it and moved into place, so a reader never sees half of it.

A child call and its caller share a table too large for a value as a Parquet file, in the
caller's own temp scope and by its name there (`shared_file`): `fetch_all` writes one
(`write_parquet`), and `dataset.write` reads one.

On Windows a memory-mapped file may not be deletable while a table still uses it: storage
leaves such a temp scope for the next sweep (see the design, "Temp scopes").
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.contracts import AnsweredPath, Ticket
from toft.core.arrow import no_file_holds
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.scoped_paths import ReadOnlyPath, ScopedPath
from toft.dispatch.channel import doctor_hint

if TYPE_CHECKING:  # imported when used: main's start-up does not need pyarrow
    import pyarrow as pa

    from toft.dispatch.handler import HandlerContext, Request

SUFFIX = ".arrow"
_NOT_A_NAME = frozenset("/:\\\x00")  # a path, a drive or a stream, not a name


def ticket_temp(ticket: Ticket) -> ScopedPath:
    """The ticket's temp scope, to write and read in."""
    return temp_scope(ticket.temp, writable=True)


def temp_scope(folder: str, *, writable: bool, placed: AnsweredPath | None = None) -> ScopedPath:
    """A call's temp scope, from its folder: the one place outside storage that makes a
    `ScopedPath`. Storage made the scope in main for the call (`storage.temp_create`), and a
    runtime has no storage to ask, so it is scoped here from the folder the ticket carries,
    named as storage names it: by its folder. `writable=False` for a handler that only reads
    what main staged there (`files.staged_file`).

    With `placed` (`answered_path`), the path a main-side read gave while planning: its scope,
    path and access, and the folder's real path as storage found it then, which every use
    compares to."""
    if placed is None:
        path = Path(folder)
        return ScopedPath(scope=path.name, folder=path, writable=writable)
    at = ReadOnlyPath(folder) if placed.read_only else Path(folder)
    return ScopedPath(
        scope=placed.scope,
        folder=at,
        relative=placed.relative,
        writable=writable,
        root=placed.root,
    )


def answered_path(placed: AnsweredPath) -> ScopedPath:
    """The `ScopedPath` a main-side read (`storage.path`) gave while planning, for the job's
    same read: made from the answer's data, never from its report. A link that replaced the
    scope's folder since is PATH_OUTSIDE_SCOPE at the use it would redirect, as in main."""
    return temp_scope(placed.folder, writable=placed.writable, placed=placed)


def write_value(value: Any, temp: ScopedPath) -> str:
    """Write `value` (a `pyarrow.Table` or `RecordBatch`) into the temp scope `temp` as an
    Arrow IPC file; returns its name. Anything else is VALUE_NOT_ARROW; a temp scope that is
    gone, or whose drive is full, gives VALUE_NOT_WRITTEN, and leaves no file behind."""
    import pyarrow as pa

    table = _table(value)
    name = f"value-{new_id().lower()}{SUFFIX}"
    try:
        with value_file(temp, name).open("wb") as sink, pa.ipc.new_file(sink, table.schema) as w:
            w.write_table(table)
    except (OSError, pa.ArrowException) as exc:  # the staged file was dropped
        raise _not_written("the call's value was", exc) from None
    return name


def _not_written(what: str, exc: BaseException) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "VALUE_NOT_WRITTEN",
        f"{what} not written ({type(exc).__name__})",
        "Make sure the call's temp scope is still there and its drive is not full, then run "
        "the call again.",
    )


def write_value_in(value: Any, temp: ScopedPath) -> str:
    """Write a call's input value, which main sends to the runtime, as `write_value` does.
    Anything but a `pyarrow.Table` or `RecordBatch` is VALUE_NOT_ARROW with a hint for the
    caller: a `RecordBatchReader` is read into a table first."""
    import pyarrow as pa

    if not isinstance(value, pa.Table | pa.RecordBatch):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "VALUE_NOT_ARROW",
            f"the call's value is a {type(value).__name__}; main sends it to the runtime as a "
            "table",
            "Pass the rows as value=: a pyarrow.Table (or RecordBatch). Read a "
            "pyarrow.RecordBatchReader into one first: value=reader.read_all().",
        )
    return write_value(value, temp)


def value_file(temp: ScopedPath, name: str) -> ScopedPath:
    """The value file `name` in the temp scope `temp`. Only a plain file name is one: a
    folder, `..`, a root, a drive, a backslash, a NUL byte, a name Windows changes, or empty,
    is VALUE_NOT_IN_TEMP, and the name is never quoted (it came over the channel)."""
    if name in ("", ".", "..") or _NOT_A_NAME.intersection(name):
        raise _not_in_temp()
    try:
        return temp / name
    except HandlerError:  # a name Windows refuses or changes (INVALID_NAME)
        raise _not_in_temp() from None


def read_value(temp: ScopedPath, name: str) -> pa.Table:
    """The table in the value file `name` of the temp scope `temp`, memory-mapped (read in
    place, not copied). A name that is not a file in the scope, or a link that leads out of
    it, is VALUE_NOT_IN_TEMP; a missing file VALUE_NOT_FOUND; one that is not an Arrow IPC
    file VALUE_UNREADABLE."""
    import pyarrow as pa

    path = value_file(temp, name)
    try:
        real = path.os_path_to_read()
    except HandlerError:  # a link that leads out of the scope
        raise _not_in_temp() from None
    try:
        with pa.memory_map(str(real), "r") as source:
            return pa.ipc.open_file(source).read_all()
    except FileNotFoundError:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "VALUE_NOT_FOUND",
            f"the call's value file {path.name} is missing",
            "The call's temp scope was removed before its value was read. Run the call "
            "again, and keep its session open until the value is read.",
        ) from None
    except (pa.ArrowInvalid, OSError) as exc:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "VALUE_UNREADABLE",
            f"the call's value file {path.name} is not an Arrow IPC file ({type(exc).__name__})",
            "The file was damaged or not written by toft. Run the call again; if it repeats, "
            f"fix the runtime: {doctor_hint(None)}.",
        ) from None


def shared_file(context: HandlerContext, request: Request, name: str) -> ScopedPath:
    """The file `name` that child call `request` shares with its caller: a path inside the temp
    scope of the run that made the call, and nowhere else. That is the scope the caller made in
    main (`calls.own_temp`), or in a job the one all its calls share. A path that leaves it is
    PATH_OUTSIDE_SCOPE, a name no file can have INVALID_NAME, and a caller with no temp scope
    (or a call nobody made as a child) NO_CALLER_TEMP."""
    caller, planned = request.parent_run_id, request.planned
    folder = None
    if caller is not None and planned is not None and planned.temp is not None:
        folder = temp_scope(planned.temp, writable=True)
    elif caller is not None:
        folder = context.dispatcher.own_temps.get(caller)
    if folder is None:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            "NO_CALLER_TEMP",
            f"{request.operation} was given a file, and its caller has no temp scope to share",
            "A call shares a file with a child it runs inside its own temp scope "
            "(toft.dispatch.calls.own_temp). This is a toft bug: report it.",
        )
    file = folder / name
    if not file.relative:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_NAME",
            f"{request.operation} was given no file's name",
            "Name a file in the caller's temp scope, such as rows.parquet.",
        )
    return file


def write_parquet(file: ScopedPath, tables: Iterator[pa.Table]) -> int:
    """Write `tables`, which share one schema, into the new Parquet file `file`, each as a row
    group; how many rows. One table is held at a time. The file has no smallest and largest value
    of a column: Arrow leaves NaN out of them, and a reader that passes over rows by them (DuckDB)
    would lose the NaNs. A file that is there already, or can't be
    written (a full drive, a column of a type no such file holds), is VALUE_NOT_WRITTEN; what
    `tables` itself raises passes as it is. Either way no file is left."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    rows, failed = 0, None

    def given() -> Iterator[pa.Table]:
        nonlocal failed
        try:
            yield from tables
        except Exception as exc:
            failed = exc
            raise

    source = given()
    first = next(source)
    try:
        with (
            file.open("xb") as sink,
            pq.ParquetWriter(sink, first.schema, write_statistics=False) as out,
        ):
            for table in itertools.chain((first,), source):
                if table.num_rows:
                    out.write_table(table)
                rows += table.num_rows
    except (OSError, pa.ArrowException) as exc:
        if exc is failed:
            raise
        column = no_file_holds(first.schema)
        if column is not None:
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "VALUE_NOT_WRITTEN",
                f"{file.name} can't hold the column `{column.name}` ({column.type})",
                "Have the source give the column as another type, or leave it out.",
            ) from None
        raise _not_written(f"{file.name} was", exc) from None
    return rows


def _not_in_temp() -> HandlerError:
    return HandlerError(
        ErrorCategory.PERMISSION,
        "VALUE_NOT_IN_TEMP",
        "a value file is not a plain file name inside the call's temp scope",
        "A runtime reads and writes values only in its own temp scope, by file name. "
        "This is a toft bug: report it.",
    )


def _table(value: Any) -> pa.Table:
    import pyarrow as pa

    if isinstance(value, pa.Table):
        return value
    if isinstance(value, pa.RecordBatch):
        return pa.Table.from_batches([value])
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "VALUE_NOT_ARROW",
        f"the call's value is a {type(value).__name__}, which a runtime cannot send to main",
        "A runtime operation returns its data as a pyarrow.Table (or a RecordBatch). Put "
        "anything else in the report, as JSON values.",
    )
