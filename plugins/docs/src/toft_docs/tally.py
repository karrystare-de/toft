"""`docs.tally`: what the global view shows of a level's documents."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date

from toft.core.ages import stamp
from toft.core.days import monday
from toft.core.ids import made_at
from toft.dispatch import Daily, Held, Span, Tallied, Tally, TallyHandler
from toft_docs.catalog import DocsCatalog
from toft_docs.params import DOCUMENT

DAILY = (Daily.CREATED, Daily.CHANGED, Daily.CHANGED_BY_WEEK, Daily.CHANGED_BY_MONTH)


class TallyDocuments(TallyHandler):
    """Count the level's documents, and those created and changed on each day (modules only).

    A design and a daily log are documents too, a file of the library is none. A document counts as
    changed once a day, however often it was saved on it, and not for being created; once a week and
    once a month, on the first day of these that it was changed on. What is in the trash or archived
    is told nowhere."""

    name = "docs.tally"
    module = "docs"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = DocsCatalog.existing(self.context.tenant)
        if catalog is None:
            return Tally({Held.DOCUMENTS: 0}, dict.fromkeys(DAILY, [0] * len(span)))
        with catalog:
            here = {
                row["id"]
                for row in catalog.query("SELECT id FROM documents WHERE trashed_at IS NULL")
            }
            saved = catalog.query(
                "SELECT document_id AS id, saved_at FROM versions WHERE version > 1"
                " AND saved_at >= ?",
                (span.begins,),
            )
        first = stamp(made_at(min(here))) if here else None
        here -= self.away(DOCUMENT)
        changed = {(span.day_of(row["saved_at"]), row["id"]) for row in saved if row["id"] in here}
        return Tally(
            {Held.DOCUMENTS: len(here)},
            {
                Daily.CREATED: span.count(map(span.made_on, here)),
                Daily.CHANGED: span.count(day for day, _ in changed),
                Daily.CHANGED_BY_WEEK: span.count(_first_days(changed, span, monday)),
                Daily.CHANGED_BY_MONTH: span.count(_first_days(changed, span, _first_of_month)),
            },
            first,
        )


def _first_days(
    changed: Iterable[tuple[int, str]], span: Span, begin_of: Callable[[date], date]
) -> Iterable[int]:
    """Of each document the first day that it was changed on, of each week or month that
    `begin_of` tells the first day of."""
    found: dict[tuple[str, date], int] = {}
    for day, id_ in changed:
        if day < len(span):
            key = id_, begin_of(span.days[day])
            found[key] = min(day, found.get(key, day))
    return found.values()


def _first_of_month(day: date) -> date:
    return day.replace(day=1)


TALLIED = Tallied(TallyDocuments.name, held=(Held.DOCUMENTS,), daily=DAILY)
