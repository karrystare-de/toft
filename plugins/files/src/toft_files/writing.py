"""`files.write`: the call's value, an Arrow table or stream, as a file in a scope (light:
pyarrow is imported where it is used, and openpyxl only by the Excel writer).

It runs in main, so a notebook's table never travels to a runtime. The formats are
`toft.dispatch.row_files`' (shared with db.download); Excel's is `types/excel/writer.py`.
Messages name columns and options, never a value.
"""

from __future__ import annotations

import errno
import importlib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import PurePosixPath
from typing import IO, TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.classification import DEFAULT_LEVEL
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.calls import own_temp
from toft.dispatch.files import (
    check_folder,
    fill_dir_template,
    format_of,
    options_for_writing,
    own_name,
    path_in_folder,
)
from toft.dispatch.handler import value_required_error
from toft.dispatch.row_files import RowFormat, row_format
from toft_files.params import WriteParams
from toft_files.reading import Warn

if TYPE_CHECKING:
    import pyarrow as pa

EXAMPLE = "s.files.write(table, to_scope='work', to_name='orders.parquet')"
WRITE_FROM_PYTHON = f"files.write takes an Arrow table from Python: {EXAMPLE}."
ARROW_VALUES = (
    "Pass a pyarrow Table, RecordBatch or RecordBatchReader, or any Arrow stream (a polars "
    f"DataFrame): {EXAMPLE}."
)


class Write(Handler):
    """Write the call's value, an Arrow table or stream, to a file in a scope.

    Parquet, CSV, JSON, JSON Lines, XML or Excel, from Python only:
    `s.files.write(table, to_scope="work", to_name="orders.parquet")`. The value is a pyarrow
    Table, RecordBatch or RecordBatchReader, or any Arrow stream (a polars DataFrame).
    `format` says what is written (`parquet` by default), and each has its own options
    (`csv={"delimiter": ";", "encoding": "utf-8-sig"}`, `excel={"sheet": "Orders"}`).
    `to_name` may use {date}, {time} and {run_id}, as `to_dir` may; its extension, when it
    names a format, must be `format`'s. Storage tests the target first (the scope, its level
    and `if_exists`), so a write it refuses, or skips, reads no row. The file is made in a
    temp scope, then moved into place whole. The value counts as internal:
    `allow_classification` lets it into a laxer scope, once. `dry_run=True` refuses what the
    write would and writes nothing.
    """

    name = "files.write"
    module = "files"
    params_cls = WriteParams
    safety_tier = "S1"
    value_required = WRITE_FROM_PYTHON
    history_keys = (
        "scope",
        "path",
        "format",
        "rows",
        "bytes",
        "sha256",
        "action",
        "classification",
        "dry_run",
    )

    def on_handle(self, request: Request) -> Outcome:
        p: WriteParams = request.params
        now = datetime.now().astimezone()
        name = _file_name(p, run_id=request.run_id, now=now)
        folder = fill_dir_template(p.to_dir, run_id=request.run_id, now=now)
        check_folder(folder, "to_dir")
        cut: list[Issue] = []  # what the format could not keep whole
        fmt = _format(p, cut.append)
        stream = _arrow_stream(self.name, request.value)
        fmt.refuse_columns(stream.schema)
        fmt.refuse_rows(getattr(request.value, "num_rows", 0))  # a table's; a stream can't say
        target = {
            "scope": p.to_scope,
            "path": path_in_folder(folder, name),
            "if_exists": p.if_exists,
            "allow_classification": p.allow_classification,
        }
        # storage's own refusals first: a write it refuses reads no row of the value
        found = self.context.dispatch("storage.write_file", dry_run=True, **target).report
        if p.dry_run:
            return Outcome(report=_report(p, found))
        if found["action"] == "would_skip":  # what is there stays: nothing to make
            return Outcome(report=_report(p, {**found, "action": "skipped"}))
        with own_temp(self.context, request) as temp:
            staged = temp.folder / name
            rows = _write(fmt, stream, staged)
            path = str(staged.os_path_to_read())
            done = self.context.dispatch("storage.write_file", staged=path, **target).report
        return Outcome(report=_report(p, done, rows), warnings=(*cut, *temp.left))


def _file_name(p: WriteParams, *, run_id: str, now: datetime) -> str:
    """`to_name`, filled in, whose extension, when it names a format, names `format`'s."""
    name = own_name(p.to_name, run_id=run_id, now=now, example=f"orders_{{date}}.{p.format}")
    path = PurePosixPath(name)
    right = f"{path.stem}.{p.format}"
    if path.suffix.lower() == ".xlsm":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`to_name` names a workbook with macros (.xlsm), and toft writes none",
            f"Name it {path.stem}.xlsx, with format='xlsx'.",
        )
    said = format_of(name)
    if said is not None and said != p.format:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`to_name` names a {said} file, and format is {p.format}",
            f"Name it {right}, or pass format={said!r}.",
        )
    return name


def _format(p: WriteParams, warn: Warn) -> RowFormat:
    """The format with the call's options, which refuse their own mistakes; `warn` takes what
    its writer has to say of the rows."""
    options = options_for_writing(p, p.format)
    if p.format == "xlsx":
        writer = importlib.import_module("toft_files.types.excel.writer")
        return writer.sheet_format(options, warn)
    return row_format(p.format, options)


def _arrow_stream(operation: str, value: Any) -> pa.RecordBatchReader:
    """The value as a stream of batches, nothing read yet: a RecordBatchReader as it is (its
    producer's own error survives), or any other Arrow stream of rows."""
    import pyarrow as pa

    if value is None:  # as a child: main refuses a top-level call before it runs
        raise value_required_error(operation, WRITE_FROM_PYTHON)
    if isinstance(value, pa.RecordBatchReader):
        return value
    if isinstance(value, pa.Table):
        return value.to_reader()
    if isinstance(value, pa.RecordBatch):
        return pa.RecordBatchReader.from_batches(value.schema, [value])
    if hasattr(value, "__arrow_c_stream__"):
        try:
            return pa.RecordBatchReader.from_stream(value)
        except (pa.ArrowInvalid, pa.ArrowTypeError):  # a stream of arrays, not of rows
            pass
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        f"files.write needs an Arrow table or stream, and got a {type(value).__name__}",
        ARROW_VALUES,
    )


def _write(fmt: RowFormat, stream: pa.RecordBatchReader, staged: ScopedPath) -> int:
    """The value as the file `staged`; how many rows."""
    with onto_disk(staged) as sink:
        return fmt.write(_batches(stream), sink, schema=stream.schema)


@contextmanager
def onto_disk(staged: ScopedPath) -> Iterator[IO[bytes]]:
    """`staged`, a file in the call's temp scope, open to write; a full disk is DISK_FULL."""
    try:
        with staged.open("wb") as sink:
            yield sink
    except OSError as exc:
        if exc.errno != errno.ENOSPC:
            raise
        raise disk_full(staged.name) from None


def disk_full(name: str) -> HandlerError:
    """DISK_FULL: the disk filled up while a call made `name` in its temp scope."""
    return HandlerError(
        ErrorCategory.RESOURCE,
        "DISK_FULL",
        f"the disk filled up while writing {name}; nothing was written",
        "Free space on the disk that holds TOFT_HOME, then write again.",
    )


def _batches(stream: pa.RecordBatchReader) -> Iterator[pa.RecordBatch]:
    """The stream's batches. One that fails is VALUE_STREAM_FAILED, naming the error's type
    only (its text may hold data); toft's own error passes as it is."""
    batches = iter(stream)
    while True:
        try:
            batch = next(batches)
        except StopIteration:
            return
        except HandlerError:
            raise
        except Exception as exc:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "VALUE_STREAM_FAILED",
                f"reading the value failed ({type(exc).__name__}); nothing was written",
                "The value's data source failed while it was read. Fix or re-run what "
                "produced it, then write again.",
            ) from None
        yield batch


def _report(p: WriteParams, done: Mapping[str, Any], rows: int | None = None) -> dict[str, Any]:
    """files.write's report from storage.write_file's: where (`scope`, `path` in it), what
    (`format`, `rows`), the file (`bytes`, `sha256`; a skip's are what is there), `action`,
    and the value's level with any override."""
    report: dict[str, Any] = {"scope": done["scope"], "path": done["rel_path"], "format": p.format}
    if rows is not None and done["action"] != "skipped":
        report["rows"] = rows
    if "size" in done:
        report |= {"bytes": done["size"], "sha256": done["sha256"]}
    report["action"] = done["action"]
    report["classification"] = DEFAULT_LEVEL  # a value from Python is the user's own
    if "classification_override" in done:
        report["classification_override"] = done["classification_override"]
    if p.dry_run:
        report["dry_run"] = True
    return report


HANDLERS = (Write,)
