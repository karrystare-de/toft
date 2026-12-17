"""Storage's module config."""

from __future__ import annotations

from dataclasses import dataclass

from toft.core.config import ModuleConfig


@dataclass(frozen=True, kw_only=True)
class StorageConfig(ModuleConfig):
    """Storage's config: today only what every module's config holds. The trash's age limit
    and the copy limits come with the operations that read them (gc, copy_in)."""
