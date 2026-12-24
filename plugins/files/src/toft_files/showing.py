"""files.show: what kind of file one is, and a short look at what it holds (light: pyarrow and
the readers are imported when a file needs them).

`look` names the file's kind by its extension, or by its first bytes when the extension names
none (`text`: UTF-8 with no NUL; else `binary`), and looks inside by kind: the first 20 rows of
CSV, JSON and JSON Lines through the readers (with their default options), with their columns;
Parquet's columns and row count from its footer, and its first 20 rows; a text file's first 20
lines; a zip or tar archive's members. Excel and XML files are not opened: a workbook's reader
belongs to the runtime, and an XML read must be told its records. A file another program holds
open, or one the user may not read, fails as a read does; one whose content the look can't
read gives a warning instead of a preview, as its kind and size are still known.

It runs in main, so what it holds is bounded by PREVIEW_BYTES: a JSON document, which is parsed
whole, is looked inside only up to that size; of JSON Lines no more is read; and a preview
holds no more, so a file whose first row alone is larger has none (NO_PREVIEW).
"""

from __future__ import annotations

import codecs
import io
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field, replace
from itertools import islice
from typing import IO, TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.core.sizes import human_size
from toft.dispatch import CsvOptions, Handler, JsonOptions, Outcome, Request, Returns
from toft.dispatch.files import format_of
from toft_files import archives, listing, sources
from toft_files.configs import FilesConfig
from toft_files.handlers import Locating, reader
from toft_files.params import ShowParams
from toft_files.reading import opened
from toft_files.sources import Input

if TYPE_CHECKING:
    import pyarrow as pa

PREVIEW_ROWS = 20  # rows, or a text file's lines
PREVIEW_BYTES = 16 * 2**20  # what a preview holds, or a JSON file may to be parsed for one
MEMBERS_SHOWN = 1_000  # an archive's members listed; `members_total` counts them all
PEEK_BYTES = 64 * 1024  # what tells text from binary, and holds a text file's first lines
UNOPENED = ("xlsx", "xml")
OPTIONS = {"csv": CsvOptions, "json": JsonOptions, "jsonl": JsonOptions}
# a reader's own fix names options (csv={...}), which show does not take: where they go
WITH_OPTIONS = "show reads with the default options: pass the ones it needs to {fetch}."


@dataclass(frozen=True)
class Look:
    """What show found: the file's kind, the report's keys for that kind, the preview (a
    table, or None), and what it met on the way."""

    kind: str
    report: dict[str, Any] = field(default_factory=dict)
    preview: pa.Table | None = None
    warnings: tuple[Issue, ...] = ()


class Show(Handler):
    """Look at a file in a scope: its kind, size and level, and a preview of what it holds.

    `toft files show raw 2026/orders.csv`. CSV, JSON and JSON Lines show their columns and
    first 20 rows (read as a fetch reads them, with the default options); Parquet its columns
    and row count from its footer, and its first 20 rows; a text file its first 20 lines; a
    zip or tar archive its members (the first 1,000, and how many). Excel and XML files show
    their kind and size only: read them with fetch-many. The preview is the call's value (a
    table; a notebook shows it after the report, and `.to_arrow()` gives it), never kept in
    run history, and the result is as strict as the file's place. A lake's files are refused.
    """

    name = "files.show"
    module = "files"
    params_cls = ShowParams
    safety_tier = "S0"
    returns = Returns.PREVIEW
    history_keys = ("scope", "path", "kind", "bytes", "level", "rows", "members_total")

    def on_handle(self, request: Request) -> Outcome:
        p: ShowParams = request.params
        item, level = sources.one_file(p.source(), Locating(self.context), "show looks at")
        seen = look(item, scope=p.scope, config=self.context.config)
        report = {
            "scope": p.scope,
            "path": item.label,
            "kind": seen.kind,
            "bytes": item.bytes,
            "level": level,
            **seen.report,
        }
        return Outcome(
            report=report, warnings=seen.warnings, value=seen.preview, classification=level
        )


HANDLERS: tuple[type[Handler], ...] = (Show,)


def kind_by_name(name: str) -> str | None:
    """The kind a file's extension names: a read's format, `zip` or `tar`; else None."""
    return archives.kind_of(name) or format_of(name)


def look(item: Input, *, scope: str, config: FilesConfig) -> Look:
    """A look at `item`, a file in `scope`."""
    item = replace(item, may_change=True)
    kind = kind_by_name(item.label)
    fetch = f"toft files fetch-many {word(scope)} {word(item.label)}"

    def unseen(kind: str, why: str, report: dict[str, Any] | None = None) -> Look:
        warning = Issue("NO_PREVIEW", f"{item.label}: {why}", f"Read it with {fetch}")
        return Look(kind, report or {}, warnings=(warning,))

    most = human_size(PREVIEW_BYTES)
    if kind in UNOPENED:
        return unseen(kind, f"show does not open {kind} files")
    if kind == "json" and item.bytes > PREVIEW_BYTES:
        held = human_size(item.bytes)
        return unseen(
            kind, f"show looks inside a JSON document of {most} at most, and it holds {held}"
        )
    try:
        if kind is None:
            return _sniffed(item)
        if kind == "parquet":
            return _parquet(item)
        if kind in ("zip", "tar"):
            return _archive(item, kind)
        return _rows(item, kind, config, fetch)
    except _RowTooLong as exc:
        why = f"its first row holds more than {most}, the most a preview holds"
        return unseen(str(kind), why, exc.report)
    except HandlerError as exc:
        if exc.category is not ErrorCategory.INVALID_INPUT:
            raise  # held open, or not readable to the user: as a read says it
        # a sniffed file that can't be read is not known to be text: binary, as the sniff says
        return Look(kind or "binary", warnings=(Issue(exc.code, exc.message, exc.hint),))


class _RowTooLong(Exception):
    """A file's first row is larger than a preview; what the report says of it still."""

    def __init__(self, report: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.report = report


def _first(
    batches: Iterable[pa.RecordBatch], report: dict[str, Any] | None = None
) -> list[pa.RecordBatch]:
    """The batches holding the first PREVIEW_ROWS rows (at least one batch, if any was given),
    or fewer once the next row would make them more than PREVIEW_BYTES: a row can be as large
    as its writer likes. _RowTooLong, with `report`, when the first one is."""
    taken: list[pa.RecordBatch] = []
    rows, room = PREVIEW_ROWS, PREVIEW_BYTES
    for batch in batches:
        whole = part = batch.slice(0, rows)
        while part.num_rows and part.nbytes > room:
            part = part.slice(0, part.num_rows - 1)
        if whole.num_rows and not part.num_rows and rows == PREVIEW_ROWS:
            raise _RowTooLong(report)
        taken.append(part)
        rows -= part.num_rows
        room -= part.nbytes
        if rows <= 0 or room <= 0 or part.num_rows < whole.num_rows:
            break
    return taken


def _columns(schema: pa.Schema) -> list[dict[str, str]]:
    return [{"name": f.name, "type": str(f.type)} for f in schema]


def _rows(item: Input, kind: str, config: FilesConfig, fetch: str) -> Look:
    """The first rows of a CSV, JSON or JSON Lines file, read as a fetch reads them."""
    import pyarrow as pa

    met: list[Issue] = []
    if kind == "jsonl":
        item = _FirstLines(item.path, item.label, item.bytes, may_change=True)
    with closing(reader(kind)((item,), OPTIONS[kind](), config, met.append)) as tagged:
        try:
            batches = _first(batch for _, batch in tagged)
        except HandlerError as exc:
            if exc.category is not ErrorCategory.INVALID_INPUT:
                raise
            hint = f"{exc.hint} {WITH_OPTIONS.format(fetch=fetch)}".lstrip()
            raise HandlerError(exc.category, exc.code, exc.message, hint) from None
    preview = pa.Table.from_batches(batches)
    report = {"columns": _columns(preview.schema), "preview_rows": preview.num_rows}
    return Look(kind, report, preview, tuple(met))


class _FirstLines(Input):
    """A JSON Lines file whose whole lines within its first PREVIEW_BYTES are all there is: a
    line is read whole, and its reader takes the types from thousands of them."""

    def open(self) -> IO[bytes]:
        with super().open() as file:
            head = file.read(PREVIEW_BYTES + 1)
        if len(head) > PREVIEW_BYTES:
            head = head[: head.rfind(b"\n") + 1]
            if not head:
                raise _RowTooLong
        return io.BytesIO(head)


def _parquet(item: Input) -> Look:
    """Parquet's columns and row count from its footer, and its first rows."""
    import pyarrow as pa

    from toft_files.types.parquet.reader import footer_and_rows

    with footer_and_rows(item, PREVIEW_ROWS) as (schema, rows, batches):
        report = {"columns": _columns(schema), "rows": rows}
        preview = pa.Table.from_batches(_first(batches, report), schema=schema)
    return Look("parquet", {**report, "preview_rows": preview.num_rows}, preview)


def _archive(item: Input, kind: str) -> Look:
    """An archive's members (folders left out): the first `MEMBERS_SHOWN`, and how many (the
    rest are counted, not kept). It is opened and listed as unpack does (`archives.opened`):
    one held open or not readable is ARCHIVE_UNREADABLE, a broken one (a tar's end included)
    ARCHIVE_CORRUPT, which `look` turns into a warning with no members."""
    shown: list[dict[str, Any]] = []
    total = 0
    with archives.opened(item, archives.MAX_COUNTED) as archive:
        for name, size in archive.files():
            total += 1
            if len(shown) < MEMBERS_SHOWN:
                shown.append({"name": listing.listed_name(name), "bytes": size})
    return Look(kind, {"members": shown, "members_total": total})


def _sniffed(item: Input) -> Look:
    """A file whose extension names no kind: text (UTF-8, a byte order mark allowed, and no
    NUL) with its first lines, else binary."""
    import pyarrow as pa

    with opened(item, "FILE_UNREADABLE") as file:
        head = file.read(PEEK_BYTES)
        whole = not file.read(1)
    try:
        text = codecs.getincrementaldecoder("utf-8-sig")().decode(head, final=whole)
    except UnicodeDecodeError:
        return Look("binary")
    if "\x00" in text:
        return Look("binary")
    # a line more than is shown: the peek may end inside the last one it holds
    lines = [line.rstrip("\n") for line in islice(io.StringIO(text, None), PREVIEW_ROWS + 1)]
    if not whole and 1 < len(lines) <= PREVIEW_ROWS:
        lines.pop()
    preview = pa.table({"line": pa.array(lines[:PREVIEW_ROWS], pa.string())})
    return Look("text", {"preview_rows": preview.num_rows}, preview)
