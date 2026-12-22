"""The files module's config (light: no reader)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig


@dataclass(frozen=True, kw_only=True)
class FilesConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`, `cursor_idle_s`), how much an
    archive or a workbook (a zip of XML) may unpack to (one past a limit is refused before
    any of it is unpacked), and how long and how wide a CSV file's rows may be."""

    max_unpack_bytes: int = field(
        default=10 * 2**30,
        metadata={
            "help": "The bytes an archive's members, or a workbook's parts, may declare in "
            "all (default 10 GiB): more is ARCHIVE_TOO_LARGE or WORKBOOK_TOO_LARGE, before "
            "any is unpacked. files.pack holds a new zip to it too."
        },
    )
    max_shared_strings_bytes: int = field(
        default=512 * 2**20,
        metadata={
            "help": "The bytes a workbook's shared strings may declare (default 512 MiB): "
            "openpyxl holds them whole, so more is WORKBOOK_TOO_LARGE before it opens it."
        },
    )
    max_csv_row_bytes: int = field(
        default=64 * 2**20,
        metadata={
            "help": "The bytes one CSV row may hold (default 64 MiB): pyarrow parses a block "
            "at a time, which grows from 1 MiB to hold a longer row, up to this; a longer row "
            "is CSV_ROW_TOO_LONG."
        },
    )
    max_csv_columns: int = field(
        default=16_384,
        metadata={
            "help": "The columns a CSV file may have (default 16,384, a worksheet's): pyarrow "
            "holds each column's arrays (100,000 columns of one row took 800 MiB), so a wider "
            "file is CSV_TOO_WIDE once they are counted, before its rows are read."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        for name, unit in LIMITS.items():
            if getattr(self, name) < 1:
                default = getattr(FilesConfig, name)
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "INVALID_CONFIG",
                    f"{type(self).__name__}.{name} must be 1 or more",
                    f"Set `{name}` to a number of {unit} (default: {default:_}).",
                )


# each limit, and what it counts
LIMITS = {
    "max_unpack_bytes": "bytes",
    "max_shared_strings_bytes": "bytes",
    "max_csv_row_bytes": "bytes",
    "max_csv_columns": "columns",
}
