"""Values between main and a runtime: Arrow IPC files in the call's temp scope.

A worker writes a call's output value with `write_value` and sends its file's name in the
result (`RuntimeResult.value_file`); main reads it back with `read_value`, memory-mapped, so
a large table is not copied. Main writes a call's input value the same way
(`write_value_in`) and names it in the ticket (`Ticket.value_in`).

Every value file is a plain file name inside the temp scope, reached through a `ScopedPath`
(`value_file`): a name that came over the channel is untrusted, so anything else, a link that
leads out of the scope included, is VALUE_NOT_IN_TEMP. A file is written to a staged file
beside it and moved into place, so a reader never sees half of it.

On Windows a memory-mapped file may not be deletable while a table still uses it: storage
leaves such a temp scope for the next sweep (see the design, "Temp scopes").
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.contracts import AnsweredPath, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.scoped_paths import ReadOnlyPath, ScopedPath
from toft.dispatch.channel import doctor_hint

if TYPE_CHECKING:  # imported when used: main's start-up does not need pyarrow
    import pyarrow as pa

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
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "VALUE_NOT_WRITTEN",
            f"the call's value was not written ({type(exc).__name__})",
            "Make sure the call's temp scope is still there and its drive is not full, then run "
            "the call again.",
        ) from None
    return name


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
            f"rebuild the runtime: {doctor_hint(None)}.",
        ) from None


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
