"""Classification: how sensitive data is, from `public` to `restricted`. A scope, a lake and a
profile carry one; every write into a scope checks the data's level against it
(`check_classification`).

A place holds data up to a level (`internal` when nobody set one); data stricter than that is
refused with CLASSIFICATION_BLOCKED unless the call passes `allow_classification` at or above
the data's level, which is then recorded as the call's override."""

from __future__ import annotations

from enum import StrEnum

from toft.core.errors import ErrorCategory, HandlerError


class Classification(StrEnum):
    """From the least sensitive to the most: the order is the order of strictness. A params
    field typed `Classification` takes the member or its text (`"internal"`)."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


LEVELS: tuple[Classification, ...] = tuple(Classification)
DEFAULT_LEVEL = Classification.INTERNAL  # data, or a place, nobody classified


def strictest(*levels: Classification | str | None) -> Classification:
    """The strictest of `levels`, None skipped; `internal` when none is left."""
    given = [Classification(level) for level in levels if level is not None]
    return max(given, key=LEVELS.index) if given else DEFAULT_LEVEL


def check_classification(
    value: Classification | str,
    target: Classification | str | None,
    allow: Classification | str | None,
    *,
    scope: str,
) -> dict[str, str] | None:
    """Whether data at level `value` may be written into scope `scope`, which holds data up to
    `target` (`internal` when None): None when it fits, the override to record when `allow`
    covers it, CLASSIFICATION_BLOCKED otherwise."""
    value, held = Classification(value), strictest(target)
    if LEVELS.index(value) <= LEVELS.index(held):
        return None
    if allow is not None and LEVELS.index(Classification(allow)) >= LEVELS.index(value):
        return {"value": str(value), "scope": str(held), "allowed": str(Classification(allow))}
    raise HandlerError(
        ErrorCategory.PERMISSION,
        "CLASSIFICATION_BLOCKED",
        f"the data is {value}; scope {scope!r} holds data up to {held}",
        f"Pass --allow-classification {value} (allow_classification='{value}') for this one "
        f"write, or raise the scope's level: toft storage mark {scope} --classification {value}",
    )
