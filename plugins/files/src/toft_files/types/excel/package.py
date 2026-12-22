"""A workbook's zip package, refused before openpyxl opens it when it would cost far more
than it holds (defusedxml where it is used).

A workbook is a zip of XML parts, and a small file can hold parts that unpack to gigabytes:
openpyxl holds the shared strings whole, so a 1 MiB file could cost hundreds of MiB before a
row is read. zipfile never returns more of a part than the size the package declares for it,
so the declared sizes bound what openpyxl can read:

- a package of more than MAX_PARTS parts is WORKBOOK_UNSAFE from its end record, before
  zipfile lists them (it makes an object of each: 300,000 empty parts cost 440 MB);
- a part over 1 MiB that expands more than 100 times is WORKBOOK_UNSAFE (spreadsheet XML
  compresses about ten times; the rule is the archives' own, `archives.expands_too_much`),
  and so is a `[Content_Types].xml` over 16 MiB (it is parsed whole, below; a workbook's is
  a few KiB);
- parts that declare more than `FilesConfig.max_unpack_bytes` in all, or shared strings that
  declare more than `max_shared_strings_bytes`, are WORKBOOK_TOO_LARGE. The shared strings
  are found where openpyxl finds them, by their content type in `[Content_Types].xml`, so a
  renamed part is counted too.

A row's width is the reader's to check, as it streams the sheet (EXCEL_ROW_TOO_WIDE).
"""

from __future__ import annotations

import posixpath
import struct
from collections.abc import Callable, Sequence
from typing import IO, Any
from zipfile import ZipInfo

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sizes import human_size
from toft_files.archives import RATIO, expands_too_much
from toft_files.configs import FilesConfig

MAX_PARTS = 10_000  # a workbook of a thousand sheets holds a few thousand
# the zip's end records: the last one, and zip64's, whose locator sits right before it
END = b"PK\x05\x06"
END_SIZE = 22
END_SEARCH = END_SIZE + 0xFFFF  # the record, and the longest comment after it
ZIP64_LOCATOR, ZIP64_LOCATOR_SIZE = b"PK\x06\x07", 20
ZIP64_END = b"PK\x06\x06"
CONTENT_TYPES = "[Content_Types].xml"
# read whole to find the shared strings: a few KiB in any workbook, so a declared size past
# this is refused before a byte of it is read
MAX_CONTENT_TYPES = 16 * 2**20
SHARED_STRINGS = "xl/sharedStrings.xml"  # where Excel keeps them
SHARED_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
WORKBOOK_TYPES = tuple(  # in the order openpyxl looks for them
    f"application/vnd.{kind}.main+xml"
    for kind in (
        "ms-excel.template.macroEnabled",
        "openxmlformats-officedocument.spreadsheetml.template",
        "ms-excel.sheet.macroEnabled",
        "openxmlformats-officedocument.spreadsheetml.sheet",
    )
)
WORKBOOK = "xl/workbook.xml"  # openpyxl's, when only a Default gives the workbook's type
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RELS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
UNSAFE_HINT = (
    "The workbook expands far more than a spreadsheet does. Open and save it again in Excel, "
    "or export the sheet as CSV."
)


def refuse_too_many(raw: IO[bytes], label: str) -> None:
    """Refuse a package whose end record declares more than MAX_PARTS parts, before zipfile
    reads its directory. A file with no end record is left to zipfile, which names it."""
    declared = _declared_parts(raw)
    if declared is not None and declared > MAX_PARTS:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "WORKBOOK_UNSAFE",
            f"{label}: its package declares {declared:_} parts, more than the {MAX_PARTS:_} a "
            "workbook holds",
            UNSAFE_HINT,
        )


def _declared_parts(raw: IO[bytes]) -> int | None:
    """How many parts the zip's end record declares (zip64's, when the record says 0xFFFF),
    or None when it has none; `raw` is left at its start."""
    size = raw.seek(0, 2)
    start = max(0, size - END_SEARCH)
    raw.seek(start)
    tail = raw.read()
    at = tail.rfind(END)
    count = None
    if at >= 0 and len(tail) - at >= END_SIZE:
        count = struct.unpack_from("<H", tail, at + 10)[0]
        locator = at - ZIP64_LOCATOR_SIZE
        if count == 0xFFFF and locator >= 0 and tail[locator : locator + 4] == ZIP64_LOCATOR:
            (offset,) = struct.unpack_from("<Q", tail, locator + 8)
            raw.seek(offset)
            record = raw.read(40)
            if record[:4] == ZIP64_END and len(record) == 40:
                (count,) = struct.unpack_from("<Q", record, 32)
    raw.seek(0)
    return count


def refuse_unsafe(
    parts: Sequence[ZipInfo], read: Callable[[str], bytes], label: str, limits: FilesConfig
) -> None:
    """Refuse the workbook whose package lists `parts` (`read` gives a part's bytes) when its
    parts would cost far more than the file does. zipfile and XML errors pass through, for
    the reader to name."""
    for part in parts:
        if expands_too_much(part.file_size, part.compress_size):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "WORKBOOK_UNSAFE",
                f"{label}: its part {part.filename} unpacks to {human_size(part.file_size)} "
                f"from {human_size(part.compress_size)}, more than {RATIO} times",
                UNSAFE_HINT,
            )
    for part in parts:
        if part.filename == CONTENT_TYPES and part.file_size > MAX_CONTENT_TYPES:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "WORKBOOK_UNSAFE",
                f"{label}: its part {CONTENT_TYPES} unpacks to {human_size(part.file_size)}, "
                f"more than the {human_size(MAX_CONTENT_TYPES)} a workbook's content types "
                "need",
                UNSAFE_HINT,
            )
    total = sum(part.file_size for part in parts)
    if total > limits.max_unpack_bytes:
        raise _too_large(
            f"{label} unpacks to {human_size(total)}",
            "max_unpack_bytes",
            limits.max_unpack_bytes,
        )
    sizes = {part.filename: part.file_size for part in parts}
    for name in _shared_strings(read, sizes):
        if sizes.get(name, 0) > limits.max_shared_strings_bytes:
            raise _too_large(
                f"{label}: its shared strings ({name}), which are held in memory whole, "
                f"unpack to {human_size(sizes[name])}",
                "max_shared_strings_bytes",
                limits.max_shared_strings_bytes,
            )


def _shared_strings(read: Callable[[str], bytes], sizes: dict[str, int]) -> set[str]:
    """The parts holding shared strings: Excel's, and each `[Content_Types].xml` gives that
    content type (openpyxl reads the first)."""
    from defusedxml.ElementTree import fromstring

    names = {SHARED_STRINGS}
    if CONTENT_TYPES in sizes:  # without it openpyxl refuses the workbook itself
        for element in fromstring(read(CONTENT_TYPES)).iter():
            if element.tag.rsplit("}", 1)[-1] == "Override" and (
                element.get("ContentType") == SHARED_TYPE
            ):
                names.add((element.get("PartName") or "").removeprefix("/"))
    return names


def sheet_parts(read: Callable[[str], bytes]) -> dict[str, str]:
    """Each sheet's title, casefolded, and the name of its part, found as openpyxl finds
    them (the workbook by its content type, a sheet by the workbook's relationships), so the
    reader's own pass reads the part openpyxl reads. Nothing for a package openpyxl refuses;
    zipfile and XML errors pass through, for the reader to name."""
    from defusedxml.ElementTree import fromstring

    workbook = _workbook_part(fromstring(read(CONTENT_TYPES)))
    if workbook is None:
        return {}
    folder, name = posixpath.split(workbook)
    targets: dict[str | None, str] = {}
    for rel in fromstring(read(posixpath.join(folder, "_rels", f"{name}.rels"))).iter(
        RELS + "Relationship"
    ):
        target = rel.get("Target") or ""
        if rel.get("TargetMode") != "External":
            joined = posixpath.normpath(posixpath.join(folder, target))
            targets[rel.get("Id")] = target[1:] if target.startswith("/") else joined
    return {
        (sheet.get("name") or "").casefold(): targets[sheet.get(REL_ID)]
        for sheet in fromstring(read(workbook)).iter(MAIN + "sheet")
        if sheet.get(REL_ID) in targets
    }


def _workbook_part(types: Any) -> str | None:
    """The workbook's part, from `[Content_Types].xml` (`types`): the first part of the
    first workbook type it overrides, else Excel's when a Default gives a workbook type."""
    declared = [(e.tag.rsplit("}", 1)[-1], e.get("ContentType"), e) for e in types.iter()]
    for kind in WORKBOOK_TYPES:
        for tag, content_type, element in declared:
            if tag == "Override" and content_type == kind:
                return (element.get("PartName") or "").removeprefix("/")
    if any(tag == "Default" and t in WORKBOOK_TYPES for tag, t, _ in declared):
        return WORKBOOK
    return None


def _too_large(what: str, field: str, limit: int) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "WORKBOOK_TOO_LARGE",
        f"{what}, more than FilesConfig {field} allows ({human_size(limit)})",
        f"Export the sheet as CSV and read that, or raise the limit: "
        f"toft.init(files=FilesConfig({field}=N)).",
    )
