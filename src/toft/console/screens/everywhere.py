"""What Global (screen 34) and Tenants and settings (screen 32) say of the levels side by side: how
much each holds, when it was last active and what was done in it, in numbers, days and lengths of
time.

`toft tenant overview` asks each level and lets no word of a tenant through (the tenants README), so
these are answered by the tenant commands and by no level's session. What the files take is asked of
one level at a time, as that reads every folder of it."""

from __future__ import annotations

from toft.console.screens.base import Asked, Report, Route

BY = ("week", "day", "month")  # everything that the page draws, so nothing is asked when it turns


def numbers(asked: Asked) -> Report:
    """Every level: what it holds, and its trends."""
    return asked.read("tenant.overview", by=BY)


def sizes(asked: Asked) -> Report:
    """One level again, with what its files take and how much its lakes grew."""
    return asked.read("tenant.overview", name=asked.path["level"], by=BY, sizes=True)


ROUTES = (
    Route("GET", "global", numbers, of="tenants", apart=True),
    Route("GET", "global/{level}", sizes, of="tenants", apart=True),
)
