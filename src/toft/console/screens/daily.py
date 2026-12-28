"""Screen 11, Daily log: a level's log of a day, the days beside it, and the lines of the last log
that can be carried over into today's.

Opening the page makes nothing and is no run: it says that today has no log yet, and `start` makes
it. The log is a document: its text, its versions and its links are asked for as any document's
(`screens/documents.py`)."""

from __future__ import annotations

from toft.console.screens.base import Action, Asked, Report, Route


def day(asked: Asked) -> Report:
    """A day's log and the days around it; today's when no day is named."""
    return asked.read("docs.daily_days", **asked.path)


def days(asked: Asked) -> Report:
    """The `count` days around `day`, or those that end with today, each with its log: what the
    small month shows. `day` may be as it is typed, and the answer says which one it is."""
    return asked.read("docs.daily_days", **asked.given)


def due(asked: Asked) -> Report:
    """The tasks left to do that are late or due today."""
    return asked.read("work.list", due="..today")


def start(asked: Action) -> Report:
    return asked.do("docs.daily")


def carry(asked: Action) -> Report:
    """`lines` are numbers, as the page has them: they are not read as words of the CLI."""
    return asked.do("docs.daily_carry", from_cli=False, **asked.given)


ROUTES = (
    Route("GET", "daily", day, opens=False),
    Route("GET", "daily/days", days, takes=("day", "count")),
    Route("GET", "daily/due", due),
    Route("GET", "daily/{day}", day),
    Route("POST", "daily/start", start),
    Route("POST", "daily/carry", carry, takes=("lines", "of", "leave")),
)
