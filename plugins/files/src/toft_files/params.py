"""Params of the files operations (light: no reader)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.classification import Classification
from toft.dispatch import FileSource


@dataclass(frozen=True, kw_only=True)
class SourceParams(FileSource):
    """What the fetch verbs read: a file or a pattern (orders_*.csv) in a scope, or one file
    outside toft (outside=), which is copied into the call's temp scope first."""

    classification: Classification | None = field(
        default=None,
        metadata={
            "help": "The rows' level from the calling operation, when it knows a stricter one "
            "than the file's place (a shortcut reading its own download in its temp scope).",
            "internal": True,  # set by the calling operation, never a person
        },
    )
    level_from: str | None = field(
        default=None,
        metadata={
            "help": "What sets `classification`, in a few words, for a refused write's hint "
            "(profile erp). A shortcut's own download only.",
            "internal": True,
        },
    )
