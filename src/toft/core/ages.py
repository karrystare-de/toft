"""Ages such as `2d`, `12h`, `30m` or `90s` (gc, search, run-history filters, rule
freshness), moments (an age back from now, or an ISO time), and `stamp`, the one form a
catalog stores a time in."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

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


def parse_moment(text: str, field: str) -> datetime:
    """A moment, in UTC: an age back from now (`2d`), or an ISO time (`2026-12-01`,
    `2026-12-01T09:30`, in local time when it names no zone); INVALID_PARAMS for anything
    else, a time with no UTC time too (year 1 east of UTC). The message names the field,
    never what was given."""
    if AGE.fullmatch(text or ""):
        return datetime.now(UTC) - parse_age(text, field)
    try:
        return datetime.fromisoformat(text).astimezone(UTC)  # no zone: local time
    except (ValueError, OverflowError, OSError):  # past the calendar in UTC, or the OS's
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`{field}` is neither an age nor a time",
            hint="Use an age like 1h or 2d, or an ISO time like 2026-12-01 or 2026-12-01T09:30.",
        ) from None


def stamp(moment: datetime) -> str:
    """`moment` as a catalog stores it: in UTC, to the millisecond, one fixed form, so stored
    times compare as text (`2026-12-01T09:30:00.000+00:00`)."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds")
