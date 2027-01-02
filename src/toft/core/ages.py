"""toft's one clock (`now`), ages such as `2d`, `12h`, `30m` or `90s` (gc, search, run-history
filters, rule freshness), moments (an age back from now, or an ISO time), `stamp`, the one form
a catalog stores a time in (`own_stamp`: one that also tells a change from every other), and
`zone_names`, what a Linux or a macOS calls its time zone."""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from toft.core.errors import ErrorCategory, HandlerError

AGE = re.compile(r"^([0-9]{1,5})([smhd])$")  # at most 5 ASCII digits: no date sum overflows
AGE_UNITS = {"d": "days", "h": "hours", "m": "minutes", "s": "seconds"}
UTC_IS = "+00:00"  # how each stamp ends
LATELY = 30  # days: how far back "lately" goes, when nobody says
DAYS_MAX = 36_500  # a hundred years: a count of more days is no wish

# not a ContextVar: a thread that a test did not start itself is to have the test's clock too
_CLOCK: list[Callable[[], datetime]] = [lambda: datetime.now(UTC)]  # noqa: TID251  # this is it


def now() -> datetime:
    """The time, in UTC, by the one clock of this process: the computer's, or the one that a test
    put in its place. `now().astimezone()` is the owner's own time, whose day is theirs."""
    return _CLOCK[0]().astimezone(UTC)


def use_clock(clock: Callable[[], datetime]) -> Callable[[], datetime]:
    """Put `clock` in the computer's place for every thread of this process (tests, which do it
    with `toft.testing.clock_at`); gives the one it replaced. A time it gives with no zone is the
    computer's own."""
    replaced, _CLOCK[0] = _CLOCK[0], clock
    return replaced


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


def days_back(days: int) -> datetime:
    """When the last `days` days began; INVALID_PARAMS for none, and for more than `DAYS_MAX`."""
    if not 0 < days <= DAYS_MAX:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`days` is not 1 to {DAYS_MAX:,}",
            f"Give how many days to count, e.g. {LATELY}.",
        )
    return now() - timedelta(days=days)


def parse_moment(text: str, field: str) -> datetime:
    """A moment, in UTC: an age back from now (`2d`), or an ISO time (`2026-12-01`,
    `2026-12-01T09:30`, in local time when it names no zone); INVALID_PARAMS for anything
    else, a time with no UTC time too (year 1 east of UTC). The message names the field,
    never what was given."""
    if AGE.fullmatch(text or ""):
        return now() - parse_age(text, field)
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


def own_stamp(moment: datetime) -> str:
    """`stamp`, for a time that is held against the one somebody saw, to tell whether the thing was
    changed since. Two changes may have one time: a clock takes steps of up to 16 ms, and it may be
    put back. So six digits follow the milliseconds that are no time, but drawn by lot: two changes
    of the same millisecond get the same ones once in a million. They need no memory of the last
    time, which goes with a row that is deleted, or that a restore clears. Whatever reads a time
    reads this one (an older toft, SQLite, a browser), and as text it stands among the stamps where
    its millisecond does, after it."""
    at = stamp(moment)
    return f"{at[: -len(UTC_IS)]}{secrets.randbelow(1_000_000):06}{UTC_IS}"


def time_of(own: str) -> str:
    """The time of an `own_stamp` alone, as `stamp` has it: for what is held against the time of
    something else, and for people."""
    return stamp(datetime.fromisoformat(own))


LOCALTIME = "/etc/localtime"  # a link to the file of the computer's zone, on Linux and macOS


def zone_names() -> list[str]:
    """What names the time zone of a Linux or a macOS, as IANA does (`Europe/Oslo`), the first
    that counts first: the variable `TZ`, then the computer's own setting. None of them may be a
    zone, and one with a copy of its zone's file, and no link, has no name for it. Windows keeps
    its zone in the registry, by names of its own."""
    given = os.environ.get("TZ", "").lstrip(":")
    leads = os.path.realpath(LOCALTIME).replace(os.sep, "/")
    _, _, linked = leads.partition("/zoneinfo/")
    return [name for name in (given, linked.removeprefix("posix/")) if name]
