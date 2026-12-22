"""What `db.download` writes, and the checks of its params (light: pyarrow is imported where it
is used).

A download writes the rows of one query (`format` parquet or csv, into `to_name`) or the DDL
of each object (`format` sql, one file each: `{object}.sql`, the object as the caller named
it, unless `to_name` says otherwise). Every name is known while planning, so the plan names
them to `Planner.download_targets`, which refuses two of one name and, under
`if_exists="fail"`, every file already there (FILE_EXISTS) before any runtime starts;
storage checks again when it moves each file into place.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import IO, TYPE_CHECKING

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import WINDOWS_NAME_RULE, name_problem
from toft.dispatch.files import CsvOptions, ParquetOptions, fill_name_template
from toft.dispatch.row_files import row_format
from toft_db.params import DownloadParams
from toft_db.platforms import Platform
from toft_db.reports import split_name

if TYPE_CHECKING:
    import pyarrow as pa

QUERY_SOURCE = "query"  # what a file of rows came from, in the call's `files` rows
_ROW_FORMATS = ("parquet", "csv")


@dataclass(frozen=True)
class PlannedFile:
    """One file a download writes: where it comes from (`source`, the object as named, or
    `query`) and the source name its `to_name` is filled from."""

    source: str
    source_name: str


def validate(p: DownloadParams, *, run_id: str, now: datetime) -> None:
    """INVALID_PARAMS for a download that names no source or two, a format its source can't
    have, rows with no `to_name` (a terminal asks for it), one `to_name` for several objects,
    or options that don't apply."""
    if (p.sql is None) == (not p.objects):
        raise _invalid(
            "a download needs one source: `sql` (its rows) or `objects` (their DDL)",
            "Pass sql='SELECT ...' with format parquet or csv, or objects=('SALES.ORDERS',) "
            "with format sql.",
        )
    if p.sql is not None and p.format not in _ROW_FORMATS:
        raise _invalid(
            "the rows of `sql` are written as parquet or csv, not sql",
            "Pass format='parquet' or format='csv'; format='sql' writes the DDL of `objects`.",
        )
    if p.objects and p.format != "sql":
        raise _invalid(
            f"the DDL of `objects` is written as sql, not {p.format}",
            "Pass format='sql' for DDL, or sql='SELECT ...' to write rows.",
        )
    if p.sql is not None:
        _refuse_unnamed_rows(p, run_id=run_id, now=now)
    for obj in p.objects:
        split_name(obj)  # OBJECT_NAME_INVALID now, before a runtime starts
    if len(p.objects) > 1 and p.to_name is not None and not _per_object(p.to_name):
        raise _invalid(
            "one `to_name` for several objects would write each over the last",
            "Keep each object's own name in it: to_name='{stem}_{date}{ext}', or leave it "
            "out for {object}.sql.",
        )
    _refuse_unnamable(p)
    csv, parquet = csv_options(p), parquet_options(p)  # each refuses its own values
    if p.format != "csv" and csv != CsvOptions():
        raise _invalid("`csv` options are given for a download that is not csv", "Drop `csv`.")
    if p.format != "parquet" and parquet != ParquetOptions():
        raise _invalid(
            "`parquet` options are given for a download that is not parquet", "Drop `parquet`."
        )
    csv.validate_for_writing()


def planned_files(p: DownloadParams) -> list[PlannedFile]:
    """The files the download writes, in order: one of rows, or one per object."""
    if p.sql is not None:
        return [PlannedFile(QUERY_SOURCE, QUERY_SOURCE)]
    return [PlannedFile(named, f"{named}.sql") for named in map(object_label, p.objects)]


def object_label(text: str) -> str:
    """An object as the caller named it, its parts joined by `.` without their quotes:
    `"Sales"."Leads"` is `Sales.Leads`."""
    return ".".join(name for name, _ in split_name(text))


def csv_options(p: DownloadParams) -> CsvOptions:
    return p.csv if isinstance(p.csv, CsvOptions) else CsvOptions.from_dict(p.csv)


def parquet_options(p: DownloadParams) -> ParquetOptions:
    if isinstance(p.parquet, ParquetOptions):
        return p.parquet
    return ParquetOptions.from_dict(p.parquet)


def write_rows(
    p: DownloadParams, platform: Platform, batches: Iterator[pa.RecordBatch], sink: IO[bytes]
) -> int:
    """Write the batches to `sink` as `p.format`, with its options, as they come; how many
    rows. A column of bytes in a CSV is TYPE_NOT_WRITABLE, its hint the cast on `platform`:
    the first batch has no rows, so it is refused before one is fetched."""
    options = csv_options(p) if p.format == "csv" else parquet_options(p)
    try:
        return row_format(p.format, options).write(batches, sink)
    except HandlerError as exc:
        if exc.code != "TYPE_NOT_WRITABLE":
            raise
        hint = (
            f"Cast it to text in the SQL, e.g. {platform.bytes_as_text}, or write the rows as "
            "Parquet (format='parquet')."
        )
        raise HandlerError(exc.category, exc.code, exc.message, hint) from None


def _refuse_unnamed_rows(p: DownloadParams, *, run_id: str, now: datetime) -> None:
    if p.to_name is None:
        raise _invalid(
            "the rows of a query have no file name of their own: `to_name` is needed",
            "Name the file: --to-name orders_{date}.parquet (to_name='orders_{date}.parquet'); "
            "in a terminal, toft db download asks for it.",
        )
    fill_name_template(p.to_name, source_name=None, run_id=run_id, now=now)  # no {name}


def _refuse_unnamable(p: DownloadParams) -> None:
    """INVALID_PARAMS for an object no file can be named after (`"a/b"`: a separator, or
    any character or name `toft.core.names` refuses) when its name is the file's: the file
    would be another object's (`safe_name` keeps a name's last part). Named by its place:
    an object is named as it was typed. Two objects of one file name are the planner's
    (`Planner.download_targets`' `sources`)."""
    if p.to_name is not None and not _per_object(p.to_name):
        return
    for place, planned in enumerate(planned_files(p), start=1):
        why = name_problem(unicodedata.normalize("NFC", planned.source_name))
        if why is not None:
            raise _invalid(
                f"object {place}'s file would be named after it, and that name {why}",
                f"Download it alone with a file name of its own (to_name='leads.sql'); a "
                f"file name has {WINDOWS_NAME_RULE}.",
            )


def _per_object(to_name: str) -> bool:
    return any(f"{{{key}}}" in to_name for key in ("name", "stem"))


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
