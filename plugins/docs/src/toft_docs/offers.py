"""What of the last daily log can be carried over into a day's: its checklist lines that are not
ticked, and that the day's log doesn't have.

The last one is the nearest earlier day's that isn't in the trash. Its current text counts, so its
draft when it has one. An older one is not looked at: what was left there was left. The offer is
there until the owner answers it, by carrying some of the lines over or by leaving them; after that
they can still be asked for (`answered`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from toft_docs.catalog import Current, DayRow, DocsCatalog
from toft_docs.checklist import Unticked, unticked

OFFERED = 200  # lines that a report gives, with how many more there are
SHOWN = 300  # characters of each
LINE = {"line": int, "text": str, "under": int}


@dataclass(frozen=True)
class Offer:
    """The lines of `source`, the log of `day`, that can be carried over."""

    source: Current
    day: str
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
            "lines": [line_of(one) for one in self.lines[:OFFERED]],
            "more": max(len(self.lines) - OFFERED, 0),
        }


def line_of(one: Unticked) -> dict[str, Any]:
    text = one.text if len(one.text) <= SHOWN else one.text[: SHOWN - 1] + "\u2026"
    return {"line": one.line, "text": text, "under": one.under}


def offer_for(catalog: DocsCatalog, log: DayRow) -> Offer | None:
    """What there is to carry over into a day's log; None when there is nothing."""
    earlier = catalog.log_beside(log.day, after=False)
    source = None if earlier is None else catalog.current(earlier.document_id)
    into = catalog.current(log.document_id)
    if earlier is None or source is None or into is None:
        return None
    lines = unticked(source.text, but=into.text)
    return Offer(source, earlier.day, lines, bool(log.answered)) if lines else None
