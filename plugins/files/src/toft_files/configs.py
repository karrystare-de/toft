"""The files module's config (light: no reader)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig


@dataclass(frozen=True, kw_only=True)
class FilesConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`, `cursor_idle_s`), and how much a
    workbook (a zip of XML) may unpack to: one past either limit is refused before it is
    opened."""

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

    def __post_init__(self) -> None:
        super().__post_init__()
        for name in ("max_unpack_bytes", "max_shared_strings_bytes"):
            if getattr(self, name) < 1:
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "INVALID_CONFIG",
                    f"{type(self).__name__}.{name} must be 1 or more",
                    f"Set `{name}` to a number of bytes (default: {getattr(FilesConfig, name):_}).",
                )
