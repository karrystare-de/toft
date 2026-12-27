"""What Global (screen 34) and Tenants and settings (screen 32) say of the levels side by side: how
much each holds, when it was last active and what was done in it, in numbers, days and lengths of
time.

`toft tenant overview` asks each level and lets no word of a tenant through (the tenants README), so
these are answered by the tenant commands and by no level's session. What the files take is asked of
one level at a time, as that reads every folder of it.

In the week over all levels (`toft tenant week`) a tenant's entry is a time and a length. Personal's
are the owner's own, so its schedule tells them in full, and of no other level does it here."""

from __future__ import annotations

from typing import Any

from toft.console.screens.base import Asked, Report, Route
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL

BY = ("week", "day", "month")  # everything that the page draws, so nothing is asked when it turns

SHOWN = ("at", "levels", "trends", "unread")


def numbers(asked: Asked) -> Report:
    """Every level: what it holds, and its trends."""
    return _told(asked)


def sizes(asked: Asked) -> Report:
    """One level again, with what its files take and how much its lakes grew."""
    return _told(asked, name=asked.path["level"], sizes=True)


def week(asked: Asked) -> Report:
    """When each tenant's entries are in the week of `day`, and in this one when none is given."""
    report = asked.read("tenant.week", **asked.given)
    busy = [one for one in report["busy"] if one["level"] != PERSONAL]
    return {**{key: report[key] for key in ("from", "to", "now", "unread")}, "busy": busy}


def in_full(asked: Asked) -> Report:
    """Personal's own entries on those days, as its schedule lists them."""
    _refuse_a_tenant(asked)
    return {"entries": asked.read("schedule.list", level=PERSONAL, **asked.given)["entries"]}


def free(asked: Asked) -> Report:
    """When personal has half an hour or more on those days: the page takes from it what the tenants
    take."""
    _refuse_a_tenant(asked)
    report = asked.read("schedule.free", length="30 min", **asked.given)
    return {"free": report["free"], "hours": report["hours"], "days": report["days"]}


def _refuse_a_tenant(asked: Asked) -> None:
    if asked.level != PERSONAL:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "ONLY_PERSONAL",
            "only personal's entries are told in full beside those of the other levels",
            "Open the tenant to see what its entries are.",
        )


def _told(asked: Asked, **params: Any) -> Report:
    report = asked.read("tenant.overview", by=BY, **params)
    return {key: report[key] for key in SHOWN}


ROUTES = (
    Route("GET", "global", numbers, of="tenants", apart=True),
    Route("GET", "global/week", week, takes=("day",), of="tenants", apart=True),
    Route("GET", "global/levels/{level}", sizes, of="tenants", apart=True),
    Route("GET", "week", in_full, takes=("when",), opens=False),
    Route("GET", "week/free", free, takes=("when",), opens=False),
)
