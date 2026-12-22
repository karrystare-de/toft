"""The query module's config (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.config import ModuleConfig, at_least


@dataclass(frozen=True, kw_only=True)
class QueriesConfig(ModuleConfig):
    """How long a saved query may be. How many rows a fetch gives is db's config
    (`DbConfig`), since db does the fetching."""

    max_text_bytes: int = field(
        default=1_000_000,
        metadata={"help": "The longest SQL a query is saved with, in bytes of UTF-8."},
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "max_text_bytes", 1)
