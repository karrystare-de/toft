"""What of the last daily log can be carried over into a day's: its checklist lines that are not
ticked, and that the day's log doesn't have.

The last one is the nearest earlier day's that isn't in the trash. Its current text counts, so its
draft when it has one. An older one is not looked at: what was left there was left. The offer is
there until the owner answers it, by carrying some of the lines over or by leaving them; after that
they can still be asked for (`answered`).

A log whose text can't be read, as a page of the catalog is damaged, stops nothing but its own
offer: whoever looks at today's is told which one it is (`seen_offer`), until they left it."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft_docs.catalog import Current, DayRow, DocsCatalog, unless_damaged
from toft_docs.checklist import Unticked, unticked

OFFERED = 200  # lines that a report gives, with how many more there are
SHOWN = 300  # characters of each
UNREADABLE_LOG = "DAILY_LOG_UNREADABLE"
LINE = {"line": int, "text": str, "under": int, "times": int}


@dataclass(frozen=True)
class Offer:
    """The lines of `source`, the log of `day`, that can be carried over into the other log, as
    that was at its edit `into`."""

    source: Current
    day: str
    into: int
    lines: list[Unticked]
    answered: bool

    @property
    def key(self) -> str:
        """Which text the lines are numbered in."""
        return f"{self.source.row.id}:{self.source.row.edit}"

    def report(self) -> dict[str, Any]:
        return {
            "id": self.source.row.id,
            "day": self.day,
            "of": self.key,
            "answered": self.answered,
            "lines": [{**line_of(one), "key": one.key} for one in self.lines[:OFFERED]],
            "more": max(len(self.lines) - OFFERED, 0),
        }


def line_of(one: Unticked) -> dict[str, Any]:
    text = one.text if len(one.text) <= SHOWN else one.text[: SHOWN - 1] + "\u2026"
    return {"line": one.line, "text": text, "under": one.under, "times": one.times}


def offer_for(catalog: DocsCatalog, log: DayRow) -> Offer | None:
    """What there is to carry over into a day's log; None when there is nothing.
    DAILY_LOG_UNREADABLE when the text of either can't be read."""
    earlier = catalog.log_beside(log.day, after=False)
    if earlier is None:
        return None
    source, into = readable(catalog, earlier), readable(catalog, log)
    if source is None or into is None:  # deleted for good just now
        return None
    lines = unticked(source.text, but=into.text)
    answered = bool(log.answered)
    return Offer(source, earlier.day, into.row.edit, lines, answered) if lines else None


def seen_offer(catalog: DocsCatalog, log: DayRow) -> tuple[Offer | None, tuple[Issue, ...]]:
    """The offer for who only looks: when a log can't be read there is none, and a warning says
    so, until the owner answered."""
    try:
        return offer_for(catalog, log), ()
    except HandlerError as exc:
        if exc.code != UNREADABLE_LOG:
            raise
        return None, () if log.answered else (Issue.from_error(exc),)


def left_before(catalog: DocsCatalog, day: str) -> tuple[tuple[str, int] | None, tuple[Issue, ...]]:
    """What waits for the log of a day that has none yet: the day of the last one, and how many of
    its lines are not ticked. For who only looks, as `seen_offer` is."""
    earlier = catalog.log_beside(day, after=False)
    if earlier is None:
        return None, ()
    try:
        source = readable(catalog, earlier)
    except HandlerError as exc:
        if exc.code != UNREADABLE_LOG:
            raise
        return None, (Issue.from_error(exc),)
    many = 0 if source is None else len(unticked(source.text))
    return ((earlier.day, many) if many else None), ()


def readable(catalog: DocsCatalog, log: DayRow) -> Current | None:
    """A log's current text; None when its document is gone."""
    now = unless_damaged(partial(catalog.current, log.document_id))
    if now is None and catalog.document(log.document_id) is not None:
        raise HandlerError(
            ErrorCategory.INTERNAL,
            UNREADABLE_LOG,
            f"the text of the daily log of {log.day} can't be read: no line can be carried over",
            "See what is damaged, and what helps: toft docs doctor. The other days are whole: "
            "toft docs daily-carry --leave goes on without its lines.",
        )
    return now
