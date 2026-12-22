"""The pipeline module's config (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError

DRY_RUN_ROWS = 1000


@dataclass(frozen=True, kw_only=True)
class PipelineConfig(ModuleConfig):
    """How much of each source a dry run reads."""

    dry_run_rows: int = field(
        default=DRY_RUN_ROWS,
        metadata={
            "help": "The most rows a dry run reads from each source, when it is given no "
            "`rows` of its own (1 or more)."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.dry_run_rows < 1:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_CONFIG",
                f"{type(self).__name__}.dry_run_rows must be 1 or more",
                f"Set `dry_run_rows` to 1 or more (default: {DRY_RUN_ROWS}).",
            )
