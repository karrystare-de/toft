"""The dataset module's config (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig

MAX_SAMPLE_ROWS = 1000


@dataclass(frozen=True, kw_only=True)
class DatasetConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`), and how a write is batched."""

    write_batch_rows: int = field(
        default=100_000,
        metadata={
            "help": "The most rows dataset.write hands deltalake at once: a bigger batch, or a "
            "reader's, is cut into pieces of this size, so no write needs a whole table in "
            "one piece."
        },
    )
    sample_rows: int = field(
        default=20,
        metadata={
            "help": "The most violating rows a check keeps per rule in its report (0 to "
            f"{MAX_SAMPLE_ROWS}); 0 keeps the counts only."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.write_batch_rows < 1:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_CONFIG",
                f"{type(self).__name__}.write_batch_rows must be 1 or more",
                "Set `write_batch_rows` to 1 or more (default: 100_000).",
            )
        if not 0 <= self.sample_rows <= MAX_SAMPLE_ROWS:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_CONFIG",
                f"{type(self).__name__}.sample_rows must be from 0 to {MAX_SAMPLE_ROWS}",
                f"Set `sample_rows` between 0 and {MAX_SAMPLE_ROWS} (default: 20); "
                "0 keeps counts and no sample rows.",
            )
