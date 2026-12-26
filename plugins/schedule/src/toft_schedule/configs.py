"""The schedule module's config (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.config import ModuleConfig, at_least


@dataclass(frozen=True, kw_only=True)
class ScheduleConfig(ModuleConfig):
    """How much a calendar file may hold."""

    max_file_bytes: int = field(
        default=50_000_000,
        metadata={"help": "The largest calendar file that is read, in bytes."},
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "max_file_bytes", 1)
