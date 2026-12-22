"""What `db.download` writes, and the checks of its params (light: pyarrow is imported where it
is used).

A download writes the rows of one query (`format` parquet or csv, into `to_name`) or the DDL
of each object (`format` sql, one file each: `{object}.sql`, the object as the caller named
it, unless `to_name` says otherwise). Every name is known while planning, so main refuses a
file that is there already under `if_exists="fail"` before any runtime starts, listing every
such file (FILE_EXISTS); storage checks again when it moves each file into place.
"""

from __future__ import annotations

import codecs
import itertools
import sys
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import IO, TYPE_CHECKING, Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import WINDOWS_NAME_RULE, name_problem
from toft.dispatch.files import CsvOptions, ParquetOptions, fill_name_template
from toft_db.params import DownloadParams
from toft_db.reports import split_name

if TYPE_CHECKING:
    import pyarrow as pa

QUERY_SOURCE = "query"  # what a file of rows came from, in the call's `files` rows
_CODECS = ("none", "snappy", "gzip", "brotli", "lz4", "zstd")
_ROW_FORMATS = ("parquet", "csv")
# where one file name is another in another case (Windows', macOS's file systems)
FOLDS_CASE = sys.platform in ("win32", "darwin")


@dataclass(frozen=True)
class Planned:
    """One file a download writes: where it comes from (`source`, the object as named, or
    `query`) and the source name its `to_name` is filled from."""

    source: str
    source_name: str


def check(p: DownloadParams, *, run_id: str, now: Any) -> None:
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
        _check_rows_name(p, run_id=run_id, now=now)
    for obj in p.objects:
        split_name(obj)  # OBJECT_NAME_INVALID now, before a runtime starts
    if len(p.objects) > 1 and p.to_name is not None and not _per_object(p.to_name):
        raise _invalid(
            "one `to_name` for several objects would write each over the last",
            "Keep each object's own name in it: to_name='{stem}_{date}{ext}', or leave it "
            "out for {object}.sql.",
        )
    if p.objects:
        _refuse_shared_names(p, run_id=run_id, now=now)
    csv, parquet = csv_options(p), parquet_options(p)
    if p.format != "csv" and csv != CsvOptions():
        raise _invalid("`csv` options are given for a download that is not csv", "Drop `csv`.")
    if p.format != "parquet" and parquet != ParquetOptions():
        raise _invalid(
            "`parquet` options are given for a download that is not parquet", "Drop `parquet`."
        )
    if csv.skip_rows or csv.null_values != ("",):
        raise _invalid(
            "`skip_rows` and `null_values` say how a CSV file is read, not written",
            "Drop them: a written CSV file has its header first, and an empty field for null.",
        )
    if csv.quote != '"':
        raise _invalid(
            'a CSV file is written with the quote ", the one CSV writers know',
            "Drop `quote` from the csv options.",
        )
    if parquet.compression not in _CODECS:
        raise _invalid(
            "the parquet options' compression is not a codec Parquet knows",
            f"Use one of: {', '.join(_CODECS)}.",
        )


def planned_files(p: DownloadParams) -> list[Planned]:
    """The files the download writes, in order: one of rows, or one per object."""
    if p.sql is not None:
        return [Planned(QUERY_SOURCE, QUERY_SOURCE)]
    return [Planned(named, f"{named}.sql") for named in map(object_label, p.objects)]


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


def write_rows(p: DownloadParams, batches: Iterator[pa.RecordBatch], sink: IO[bytes]) -> int:
    """Write the batches to `sink` as `p.format`, as they come; how many rows."""
    first = next(batches)
    rows, writer = 0, _writer(p, first.schema, sink)
    try:
        for batch in itertools.chain((first,), batches):
            writer.write_batch(batch)
            rows += batch.num_rows
    finally:
        writer.close()
    return rows


def _writer(p: DownloadParams, schema: pa.Schema, sink: IO[bytes]) -> Any:
    if p.format == "parquet":
        import pyarrow.parquet as pq

        codec = parquet_options(p).compression
        return pq.ParquetWriter(sink, schema, compression=None if codec == "none" else codec)
    import pyarrow.csv as pacsv

    options = csv_options(p)
    out = sink if codecs.lookup(options.encoding).name == "utf-8" else _Transcoded(sink, options)
    write = pacsv.WriteOptions(include_header=options.header, delimiter=options.delimiter)
    return pacsv.CSVWriter(out, schema, write_options=write)


class _Transcoded:
    """A sink for Arrow's CSV writer, which writes UTF-8: each write re-encoded into the
    csv options' encoding (an error for a character it lacks names the encoding only)."""

    def __init__(self, sink: IO[bytes], options: CsvOptions) -> None:
        self._sink = sink
        self._encoding = options.encoding
        self._decoder = codecs.getincrementaldecoder("utf-8")()
        self.closed = False

    def write(self, data: Any) -> int:
        text = self._decoder.decode(bytes(data))
        try:
            self._sink.write(text.encode(self._encoding))
        except UnicodeEncodeError:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "ENCODING_FAILED",
                f"a value holds a character {self._encoding} cannot write",
                "Write the file as utf-8 (the default), or as an encoding that has every "
                "character of the rows.",
            ) from None
        return len(data)

    def flush(self) -> None:
        self._sink.flush()

    def close(self) -> None:
        self.closed = True


def _check_rows_name(p: DownloadParams, *, run_id: str, now: Any) -> None:
    if p.to_name is None:
        raise _invalid(
            "the rows of a query have no file name of their own: `to_name` is needed",
            "Name the file: --to-name orders_{date}.parquet (to_name='orders_{date}.parquet'); "
            "in a terminal, toft db download asks for it.",
        )
    fill_name_template(p.to_name, source_name=None, run_id=run_id, now=now)  # no {name}


def _refuse_shared_names(p: DownloadParams, *, run_id: str, now: Any) -> None:
    """INVALID_PARAMS for an object no file can be named after (`"a/b"`: a separator, or any
    character or name `toft.core.names` refuses) when its name is the file's, and for two
    objects that would be written to one file (`"a.b"` and `a.b`; `orders` and `ORDERS`
    where names fold case). Each is named by its place: an object is named as it was typed."""
    seen: dict[str, int] = {}
    for place, planned in enumerate(planned_files(p), start=1):
        if p.to_name is None or _per_object(p.to_name):
            why = name_problem(unicodedata.normalize("NFC", planned.source_name))
            if why is not None:
                raise _invalid(
                    f"object {place}'s file would be named after it, and that name {why}",
                    f"Download it alone with a file name of its own (to_name='leads.sql'); a "
                    f"file name has {WINDOWS_NAME_RULE}.",
                )
        name = planned.source_name
        if p.to_name is not None:
            name = fill_name_template(p.to_name, source_name=name, run_id=run_id, now=now)
        key = unicodedata.normalize("NFC", name)
        key = key.casefold() if FOLDS_CASE else key
        if key in seen:
            raise _invalid(
                f"objects {seen[key]} and {place} would both be written to the file {name}",
                "Download them apart, each with a to_name of its own (to_name='leads.sql'), "
                "or list each object once.",
            )
        seen[key] = place


def _per_object(to_name: str) -> bool:
    return any(f"{{{key}}}" in to_name for key in ("name", "stem"))


def _invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)
