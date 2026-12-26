"""The docs module's config (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.config import ModuleConfig, at_least


@dataclass(frozen=True, kw_only=True)
class DocsConfig(ModuleConfig):
    """How long a document may be, when a page that edits one keeps a version, and when the Review
    queue asks about what nobody looked at."""

    max_text_bytes: int = field(
        default=10_000_000,
        metadata={"help": "The longest text a document holds, in bytes of UTF-8."},
    )
    version_after_s: int = field(
        default=60,
        metadata={
            "help": "Seconds without typing after which a page that edits a document asks for a "
            "version of its draft (docs.save)."
        },
    )
    stale_after_days: int = field(
        default=90,
        metadata={
            "help": "Days after which the Review queue lists what was not changed since, nor said "
            "to be still right (docs.still_right)."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "max_text_bytes", 1)
        at_least(self, "version_after_s", 1)
        at_least(self, "stale_after_days", 1)
