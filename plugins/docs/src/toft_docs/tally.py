"""`docs.tally`: what the global view shows of a level's documents."""

from __future__ import annotations

from toft.dispatch import Daily, Held, Span, Tallied, Tally, TallyHandler
from toft_docs.catalog import DocsCatalog
from toft_docs.params import DOCUMENT


class TallyDocuments(TallyHandler):
    """Count the level's documents, and those created and changed on each day (modules only).

    A design and a daily log are documents too, a file of the library is none. A document counts as
    changed once a day, however often it was saved on it, and not for being created. What is in the
    trash or archived is told nowhere."""

    name = "docs.tally"
    module = "docs"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = DocsCatalog.existing(self.context.tenant)
        if catalog is None:
            none = [0] * len(span)
            return Tally({Held.DOCUMENTS: 0}, {Daily.CREATED: none, Daily.CHANGED: none})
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
        here -= self.away(DOCUMENT)
        changed = {(span.day_of(row["saved_at"]), row["id"]) for row in saved if row["id"] in here}
        return Tally(
            {Held.DOCUMENTS: len(here)},
            {
                Daily.CREATED: span.count(map(span.made_on, here)),
                Daily.CHANGED: span.count(day for day, _ in changed),
            },
        )


TALLIED = Tallied(TallyDocuments.name, held=(Held.DOCUMENTS,), daily=(Daily.CREATED, Daily.CHANGED))
