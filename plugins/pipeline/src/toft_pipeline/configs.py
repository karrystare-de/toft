"""The pipeline module's config (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.config import ModuleConfig, at_least

DRY_RUN_ROWS = 1000
MEMORY_BYTES = 2 * 2**30
LEAST_MEMORY_BYTES = 128 * 2**20  # below it DuckDB can't write one step's file


@dataclass(frozen=True, kw_only=True)
class PipelineConfig(ModuleConfig):
    """How much of each source a dry run reads, and what a step's DuckDB may take."""

    dry_run_rows: int = field(
        default=DRY_RUN_ROWS,
        metadata={
            "help": "The most rows a dry run reads from each source, when it is given no "
            "`rows` of its own (1 or more)."
        },
    )
    memory_bytes: int = field(
        default=MEMORY_BYTES,
        metadata={
            "help": "The most memory a step's DuckDB takes (128 MiB or more); a sort, a join or "
            "a group-by that needs more goes on in the run's temp folder."
        },
    )
    threads: int = field(
        default=4,
        metadata={
            "help": "The most threads a step's DuckDB uses (1 or more), and never more than the "
            "machine has. Each holds rows of its own, so more threads need more memory."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "dry_run_rows", 1)
        at_least(self, "memory_bytes", LEAST_MEMORY_BYTES)
        at_least(self, "threads", 1)
