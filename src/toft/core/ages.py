"""Ages such as `2d`, `12h`, `30m` or `90s` (gc, search, run-history filters, rule
freshness)."""

from __future__ import annotations

import re
from datetime import timedelta

from toft.core.errors import ErrorCategory, HandlerError

AGE = re.compile(r"^([0-9]{1,5})([smhd])$")  # at most 5 ASCII digits: no date sum overflows
AGE_UNITS = {"d": "days", "h": "hours", "m": "minutes", "s": "seconds"}


def parse_age(text: str, field: str) -> timedelta:
    """`2d`, `12h`, `30m`, `90s` as a timedelta; INVALID_PARAMS for anything else. The
    message names the field, never what was given."""
    m = AGE.fullmatch(text or "")
    if not m:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`{field}` is not an age",
            hint="Give an age as a whole number (at most 5 digits) and a unit: s (seconds), "
            "m (minutes), h (hours) or d (days), e.g. 90s, 30m, 1h, 2d or 90d.",
        )
    return timedelta(**{AGE_UNITS[m[2]]: int(m[1])})
