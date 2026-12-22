"""The dataset module's config (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig

MAX_SAMPLE_ROWS = 1000  # samples travel in the report: the cap keeps it small


@dataclass(frozen=True, kw_only=True)
class DatasetConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`, `cursor_idle_s`), how a write is
    batched, and how many violating rows a check shows of each rule."""

    write_batch_rows: int = field(
        default=100_000,
        metadata={
            "help": "The most rows dataset.write hands deltalake at once: a bigger batch, or a "
            "reader's, is cut into pieces of this size, so no write needs a whole table in "
            "one piece. Pieces of wide rows are smaller, and those of fewer than 5,000 rows "
            "are joined."
        },
    )
    sample_rows: int = field(
        default=20,
        metadata={
            "help": "The most violating rows dataset.check shows of each rule, and the most "
            "rows of each list dataset.reconcile reports (0 to 1000; 0 shows none, and the "
            "counts stay exact)."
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
                f"{type(self).__name__}.sample_rows must be 0 to {MAX_SAMPLE_ROWS}",
                f"Set `sample_rows` to 0 to {MAX_SAMPLE_ROWS} (default: 20).",
            )
