"""Classification: how sensitive data is, from `public` to `restricted`. A scope, a lake and a
profile carry one; the checks that refuse data stricter than its target come with the writes
that need them."""

from __future__ import annotations

from enum import StrEnum


class Classification(StrEnum):
    """From the least sensitive to the most: the order is the order of strictness. A params
    field typed `Classification` takes the member or its text (`"internal"`)."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"
