"""The data reader block: CSV, Parquet, JSON and Excel files into DuckDB, the same way in
every data utility (convert, dataprofile, dedupe, fileql and others), with the --format,
--sheet, --encoding and --delimiter flags.

A carrier imports argparse, codecs, csv, gzip, shutil, tempfile, unicodedata, Path and Any.
"""

from __future__ import annotations

import argparse
import codecs
import csv
import gzip
import shutil
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from kit_util import EXIT_INPUT, SCRIPT_NAME, Ctx, UtilError, bad_input, clip, need

# --- data reader block: begin (from template/blocks/data_reader.py; do not edit) ---
# Reads CSV, Parquet, JSON and Excel into DuckDB the same way in every data utility.
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *READER_ERRORS).
READER_ERRORS = (
    ("FILE_NOT_FOUND", EXIT_INPUT, "The input (or glob) matches nothing.",
     "Check the path; quote globs."),
    ("UNREADABLE", EXIT_INPUT, "The input could not be parsed.",
     "Try --format, --encoding or --delimiter."),
    ("UNSUPPORTED_FORMAT", EXIT_INPUT, "Avro, ORC and .xls inputs are not read.",
     "Convert the file first."),
    ("NO_SHEET", EXIT_INPUT, "The workbook has no sheet with that name.",
     "The message lists its sheets."),
)  # fmt: skip
CSV_SUFFIXES = (".csv", ".tsv", ".txt", ".psv", ".dat")
JSON_SUFFIXES = (".json", ".jsonl", ".ndjson")
EXCEL_SUFFIXES = (".xlsx", ".xlsm")
PARQUET_SUFFIXES = (".parquet", ".pq")
FORMATS = ("csv", "parquet", "json", "excel")


def kind_of(path: str, forced: str | None = None) -> str:
    if forced:
        return forced
    name = path.lower().removesuffix(".gz").removesuffix(".zst")
    suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if suffix in PARQUET_SUFFIXES:
        return "parquet"
    if suffix in JSON_SUFFIXES:
        return "json"
    if suffix in EXCEL_SUFFIXES:
        return "excel"
    if suffix in (".avro", ".orc", ".xls"):
        raise bad_input("UNSUPPORTED_FORMAT", f"{suffix} files are not read; convert them first.")
    return "csv"


def scratch(ctx: Ctx) -> Path:
    folder = Path(tempfile.mkdtemp(prefix=f"{SCRIPT_NAME}-"))
    ctx.stack.callback(shutil.rmtree, folder, True)
    return folder


def excel_to_csv(
    path: Path, sheet: str | None, folder: Path, seen: dict[str, Any] | None = None
) -> Path:
    """One sheet of a workbook as a UTF-8 CSV in ``folder``; ``seen`` gets the sheet read and
    every sheet's name."""
    openpyxl = need("openpyxl")
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        chosen = sheet or book.sheetnames[0]
        if chosen not in book.sheetnames:
            raise bad_input(
                "NO_SHEET", f"No sheet {chosen!r}; it has {', '.join(book.sheetnames)}."
            )
        if seen is not None:
            seen.update(sheet=chosen, sheets=list(book.sheetnames))
        target = folder / f"{path.stem}.csv"
        with target.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            width = 0
            for row in book[chosen].iter_rows(values_only=True):
                width = width or len(row)  # read-only mode drops empty trailing cells: pad back
                cells = ["" if v is None else v for v in row]
                writer.writerow(cells + [""] * (width - len(cells)))
        return target
    finally:
        book.close()


def to_utf8(path: Path, encoding: str, folder: Path) -> Path:
    """DuckDB reads UTF-8 CSV; Python knows every codec (cp1258, latin-1, utf-16...)."""
    try:
        codecs.lookup(encoding)
    except LookupError:
        raise bad_input("BAD_SETTING", f"Unknown encoding {encoding!r}.") from None
    target = folder / path.name.removesuffix(".gz")
    opener = gzip.open if path.suffix == ".gz" else open
    with (
        opener(path, "rt", encoding=encoding, errors="replace", newline="") as src,
        target.open("w", encoding="utf-8", newline="") as dst,
    ):
        for line in src:  # cp1258 keeps tones as combining marks: compose them (NFC)
            dst.write(unicodedata.normalize("NFC", line))
    return target


def open_source(
    ctx: Ctx,
    con: Any,
    target: str,
    *,
    fmt: str | None = None,
    sheet: str | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    seen: dict[str, Any] | None = None,
) -> Any:
    """A DuckDB relation over a file or a quoted glob. ``seen``, when given, gets what was
    read: the file DuckDB read (``source``, a UTF-8 copy for another encoding), or a
    workbook's sheet and sheet names."""
    path = Path(target).expanduser()
    is_glob = any(ch in target for ch in "*?[")
    if not is_glob and not path.is_file():
        raise bad_input("FILE_NOT_FOUND", f"{target} does not exist or is not a file.")
    kind = kind_of(target, fmt)
    source = str(path)
    try:
        if kind == "excel":
            sheet_csv = excel_to_csv(path, sheet, scratch(ctx), seen)
            return con.read_csv(str(sheet_csv), delimiter=",", header=True, quotechar='"')
        if kind == "parquet":
            return con.read_parquet(source)
        if kind == "json":
            return con.read_json(source)
        if encoding and encoding.lower().replace("-", "").replace("_", "") not in (
            "utf8",
            "utf8sig",
        ):
            if is_glob:
                raise bad_input("BAD_SETTING", "--encoding works on one file, not a glob.")
            source = str(to_utf8(path, encoding, scratch(ctx)))
        if seen is not None:
            seen["source"] = source
        options = {"delimiter": delimiter} if delimiter else {}
        return con.read_csv(source, **options)
    except UtilError:
        raise
    except Exception as exc:  # noqa: BLE001 - DuckDB errors become one clear message
        first = clip(str(exc), (), 300) or type(exc).__name__
        if "No files found" in first:
            raise bad_input("FILE_NOT_FOUND", f"{target} matches no file.") from None
        raise bad_input(
            "UNREADABLE",
            f"Could not read {target} as {kind}: {first}",
            "Check the extension or --format; for old CSV exports try --encoding cp1258.",
        ) from None


def query(con: Any, sql: str, params: list[Any] | None = None) -> list[tuple]:
    """Run on its own cursor and read every row (DuckDB 2 refuses unfinished results)."""
    cursor = con.cursor()
    try:
        return cursor.execute(sql, params or []).fetchall()
    finally:
        cursor.close()


def quote_name(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def write_excel(con: Any, table: str, staging: Path, sheet: str) -> None:
    """Stream ``table`` into one sheet of a new workbook (write-only, so rows never pile up)."""
    openpyxl = need("openpyxl")
    book = openpyxl.Workbook(write_only=True)
    page = book.create_sheet(sheet)
    cursor = con.cursor()
    try:
        cursor.execute(f"SELECT * FROM {quote_name(table)}")
        page.append([d[0] for d in cursor.description])
        while rows := cursor.fetchmany(10_000):
            for row in rows:
                page.append(list(row))
    finally:
        cursor.close()
    book.save(str(staging))


def add_reader_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--format", choices=FORMATS, help="override the file extension")
    parser.add_argument("--sheet", help="Excel sheet (default the first)")
    parser.add_argument("--encoding", help="CSV encoding, e.g. cp1258, latin-1, utf-16")
    parser.add_argument("--delimiter", help="CSV delimiter when the guess is wrong, e.g. ';'")


def source_from_args(ctx: Ctx, con: Any, target: str) -> Any:
    a = ctx.args
    return open_source(ctx, con, target, fmt=a.format, sheet=a.sheet, encoding=a.encoding,
                       delimiter=a.delimiter)  # fmt: skip


# --- data reader block: end ---
