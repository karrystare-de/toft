"""The files module's config (light: no reader)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig


@dataclass(frozen=True, kw_only=True)
class FilesConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`, `cursor_idle_s`), how much a
    workbook (a zip of XML) may unpack to (one past either limit is refused before it is
    opened), and how long a CSV row may be."""

    max_unpack_bytes: int = field(
        default=10 * 2**30,
        metadata={
            "help": "The bytes a workbook's parts may declare in all (default 10 GiB): one "
            "that declares more is WORKBOOK_TOO_LARGE before openpyxl opens it."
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

    def __post_init__(self) -> None:
        super().__post_init__()
        for name in ("max_unpack_bytes", "max_shared_strings_bytes", "max_csv_row_bytes"):
            if getattr(self, name) < 1:
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "INVALID_CONFIG",
                    f"{type(self).__name__}.{name} must be 1 or more",
                    f"Set `{name}` to a number of bytes (default: {getattr(FilesConfig, name):_}).",
                )
